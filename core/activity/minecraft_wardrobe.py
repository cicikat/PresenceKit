"""Local Figura wardrobe. Only the administrator can import or grant outfits."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
import threading
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from core.safe_write import safe_write_json, safe_write_text
from core.character_name_provider import get_char_name
from core.sandbox import get_paths


def root() -> Path:
    return get_paths().userdata_root() / "minecraft"


def instances() -> dict[str, tuple[str, Path]]:
    home = Path(os.environ.get("APPDATA", Path.home())) / ".minecraft"
    paths = {home: "Minecraft"}
    try:
        profiles = json.loads((home / "launcher_profiles.json").read_text("utf-8-sig"))["profiles"]
        for entry in profiles.values():
            if isinstance(entry, dict) and isinstance(entry.get("gameDir"), str):
                game = Path(entry["gameDir"])
                if game.is_absolute() and not str(game).startswith(("//", "\\\\")):
                    paths[game] = str(entry.get("name") or game.name)[:80]
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        pass
    extra = os.environ.get("PRESENCEKIT_MINECRAFT_DIRS", "")
    for directory in filter(None, extra.split(os.pathsep)):
        game = Path(directory)
        paths[game] = game.name
    result = {}
    for game, name in paths.items():
        if (game / "figura" / "avatars").is_dir() or any((game / "mods").glob("figura-*.jar")):
            key = hashlib.sha256(os.path.normcase(str(game.resolve())).encode()).hexdigest()[:16]
            result[key] = name, game
    return result


# Support simple local Blockbench packs. Never import arbitrary scripts from modpacks.
_SCRIPT = re.compile(
    r'vanilla_model\.PLAYER:setVisible\(false\)'
    r'(?:\s+local veil = models\.model\.Head\.Veil\s+veil:setPrimaryRenderType\("TRANSLUCENT"\)'
    r'\s+veil:setOpacity\(0\.\d+\))?'
)


def read_pack(folder: Path) -> tuple[str, dict[str, bytes]]:
    files = {}
    total = 0
    for item in folder.iterdir():
        if item.is_symlink() or not item.is_file() or item.resolve().parent != folder.resolve():
            raise ValueError("unsupported_layout")
        if item.name not in {"avatar.json", "script.lua"} and item.suffix not in {".bbmodel", ".png"}:
            raise ValueError("unsupported_file")
        total += item.stat().st_size
        if total > 16 * 1024 * 1024 or len(files) >= 64:
            raise ValueError("pack_too_large")
        files[item.name] = item.read_bytes()
    if not any(k.endswith(".bbmodel") for k in files) or not isinstance(json.loads(files["avatar.json"]), dict):
        raise ValueError("invalid_pack")
    if "script.lua" in files and not _SCRIPT.fullmatch(files["script.lua"].decode("utf-8-sig").strip()):
        raise ValueError("unsupported_script")
    digest = hashlib.sha256()
    for name, data in sorted(files.items()):
        digest.update(name.encode() + b"\0" + hashlib.sha256(data).digest())
    return digest.hexdigest(), files


def import_pack(folder: Path) -> str:
    key, files = read_pack(folder)
    target = root() / "avatars" / key
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as staging:
            for name, data in files.items():
                (Path(staging) / name).write_bytes(data)
            Path(staging).rename(target)
    return key


def read_json(path):
    if not path.is_file():
        return {}
    return json.loads(path.read_text("utf-8"))


def catalog() -> dict[str, str]:
    return read_json(root() / "catalog.json")


_scan_lock = threading.Lock()


def scan() -> dict:
    with _scan_lock:
        return _scan()


def _scan() -> dict:
    entries = catalog()
    skipped = 0
    for _, game in instances().values():
        base = game / "figura" / "avatars"
        if not base.is_dir():
            continue
        for folder in sorted(base.iterdir()):
            if not folder.is_dir() or folder.is_symlink() or folder.resolve().parent != base.resolve():
                continue
            try:
                key = import_pack(folder)
                entries[key] = folder.name[:80]
            except (OSError, ValueError, KeyError):
                skipped += 1
    if not safe_write_json(root() / "catalog.json", entries):
        raise OSError("catalog_write_failed")
    return {"imported": len(entries), "skipped": skipped}


class Choice(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    instance: str = Field(pattern="^[0-9a-f]{16}$")
    owner: str = ""
    agent: str = ""
    allowed: list[str] = Field(default_factory=list, max_length=32)

    @model_validator(mode="after")
    def separate(self):
        if self.owner and self.owner in [self.agent, *self.allowed]:
            raise ValueError("owner_outfit_reserved")
        return self


def preferences(uid, char_id):
    return get_paths().activity_sessions_root(uid=uid, char_id=char_id, activity_type="minecraft") / "wardrobe.json"


def profiles():
    result = read_json(root() / "remote-instances.json")
    for key, (name, game) in instances().items():
        result[key] = {"id": key, "name": name, "installed": (game / "mods" / "presence-wardrobe.jar").is_file()}
    return result


def save(uid, char_id, choice: Choice):
    known = catalog()
    if choice.instance not in profiles() or any(
        key and (key not in known or not (root() / "avatars" / key).is_dir())
        for key in [choice.owner, choice.agent, *choice.allowed]
    ) or "" in choice.allowed:
        raise ValueError("unknown_wardrobe_item")
    path = preferences(uid, char_id)
    prefs = read_json(path)
    prefs[choice.instance] = choice.model_dump()
    prefs["selected"] = choice.instance
    if not safe_write_json(path, prefs):
        raise OSError("wardrobe_write_failed")


def active(prefs):
    # A running modpack takes precedence over the last edited instance.
    def recent(key):
        file = root() / (key + ".seen")
        return file.stat().st_mtime if file.exists() else 0
    online = [k for k in prefs if k != "selected" and recent(k) > time.time() - 12]
    return max(online, key=recent) if online else prefs.get("selected")


def view(uid, char_id):
    prefs = read_json(preferences(uid, char_id))
    return {"instances": list(profiles().values()),
            "outfits": catalog(), "selected": active(prefs),
            "choices": {k: v for k, v in prefs.items() if k != "selected"}}


def context(uid, char_id):
    prefs = read_json(preferences(uid, char_id))
    choice = prefs.get(active(prefs), {})
    if not choice.get("allowed"):
        return {}
    names = catalog()
    return {"instance": choice["instance"], "wearing": names.get(choice["agent"], ""),
            "options": {key: names[key] for key in choice["allowed"] if key in names}}


def change(uid, char_id, expected, outfit):
    path = preferences(uid, char_id)
    prefs = read_json(path)
    key = active(prefs)
    if not expected or key != expected["instance"] or outfit not in expected["options"] or context(uid, char_id) != expected:
        raise ValueError("outfit_not_allowed")
    prefs[key]["agent"] = outfit
    if not safe_write_json(path, prefs):
        raise OSError("wardrobe_write_failed")


def publish(binding, owner_uuid, snapshot):
    prefs = read_json(preferences(binding.uid, binding.char_id))
    if not prefs:
        # A name alone needs no outfit selection. Only bind an unambiguous live client.
        clients = [p.stem for p in root().glob("*.seen") if re.fullmatch("[a-f0-9]{16}", p.stem)
                   and abs(time.time() - p.stat().st_mtime) < 12]
        if len(clients) != 1:
            clear(binding)
            return None
        key = clients[0]
        choice = Choice(instance=key)
    else:
        key = active(prefs)
        choice = Choice.model_validate(prefs[key])
    if binding.wardrobe_instance and binding.wardrobe_instance != key:
        clear(binding)
    binding.wardrobe_instance = key
    file = root() / (key + ".live")
    if snapshot.get("status") != "connected":
        clear(binding)
        return "idle"
    try:
        owner, agent = UUID(owner_uuid), UUID(str(snapshot.get("bot_uuid") or ""))
        if owner == agent:
            raise ValueError
    except ValueError:
        clear(binding)
        return "waiting_for_distinct_players"
    lease = "\n".join([str(owner), str(agent), choice.owner or "-", choice.agent or "-", binding.session_id])
    try:
        alias = get_char_name(binding.char_id).strip()
    except (ValueError, KeyError, OSError, RuntimeError):
        alias = ""
    if re.fullmatch(r"[\w ·-]{1,32}", alias):
        lease += "\n" + alias
    if file.is_file() and file.read_text("utf-8") == lease:
        file.touch()
    elif not safe_write_text(file, lease):
        return "write_failed"
    seen = root() / (key + ".seen")
    if seen.is_file() and seen.stat().st_mtime > time.time() - 12:
        status = seen.read_text("utf-8").splitlines()
        if len(status) == 2 and status[0] == hashlib.sha256(lease.encode()).hexdigest() and status[1] in {
            "loaded", "waiting_for_players", "load_failed", "loading"
        }:
            return status[1]
    return "waiting_for_client"


def clear(binding):
    if binding.wardrobe_instance:
        (root() / (binding.wardrobe_instance + ".live")).unlink(missing_ok=True)
        binding.wardrobe_instance = ""
