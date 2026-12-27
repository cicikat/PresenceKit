"""Validate and import a private Minecraft wardrobe pack."""
import base64
import json
import re
import tempfile
from pathlib import Path

from core.activity import minecraft_wardrobe as wardrobe
from core.activity.game_art import inspect_png, unpack
from core.safe_write import safe_write_json


def import_outfit(parts):
    from core.activity.minecraft_preview import geometry
    files = {}
    for path, data in unpack(parts):
        name = path.split("/")[-1]
        if (not re.fullmatch(r"[\w .-]{1,120}\.(?:bbmodel|png|json|lua)", name)
                or name.rstrip(" .") != name or Path(name).is_reserved()
                or name.casefold() in files):
            raise ValueError("filename")
        files[name.casefold()] = (name, data)
    (model_name, raw), = [v for k, v in files.items() if k.endswith(".bbmodel")]
    if len(raw) > 4_194_304:
        raise ValueError("model_size")
    model = json.loads(raw)
    if not isinstance(model, dict):
        raise ValueError("model")
    if "avatar.json" not in files:
        files["avatar.json"] = ("avatar.json", json.dumps({"name": Path(model_name).stem}).encode())
    if "script.lua" not in files:
        files["script.lua"] = ("script.lua", b"vanilla_model.PLAYER:setVisible(false)")
    with tempfile.TemporaryDirectory() as stage:
        folder = Path(stage)
        for name, data in files.values():
            if name.endswith(".png"):
                inspect_png(data, texture=True)
            (folder / name).write_bytes(data)
        _, checked = wardrobe.read_pack(folder)
        label = json.loads(checked["avatar.json"]).get("name") or Path(model_name).stem
        if not isinstance(label, str) or not label.strip():
            raise ValueError("name")
        texture = geometry(model, checked["script.lua"])["texture"]
        inspect_png(base64.b64decode(texture.split(",", 1)[1], validate=True), texture=True)
        with wardrobe._scan_lock:
            key = wardrobe.import_pack(folder)
            catalog = wardrobe.catalog()
            catalog.setdefault(key, label.strip()[:80])
            if not safe_write_json(wardrobe.root() / "catalog.json", catalog):
                raise OSError("catalog_write")
        return {"key": key, "name": catalog[key]}
