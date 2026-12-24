"""Windows x64 offline play using an existing, launcher-installed Fabric 1.21.1."""
from __future__ import annotations

import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from dataclasses import dataclass

from core.activity.minecraft_settings import offline_uuid


def _read(path):
    return json.loads(path.read_text("utf-8-sig"))


def _library(root, name):
    parts = name.split(":")
    if len(parts) not in (3, 4) or not all(re.fullmatch(r"[\w][\w.+-]*", x) for x in parts):
        raise ValueError("Invalid launcher library coordinate")
    group, artifact, version = parts[:3]
    return root / group.replace(".", "/") / artifact / version / ("-".join(parts[1:]) + ".jar")


def classpath(home, fabric, vanilla, client):
    libraries = {}
    for lib in fabric["libraries"] + vanilla["libraries"]:
        # 1.21.1 packages the native DLLs as classifier jars on the classpath.
        if lib.get("rules") and lib["rules"] != [{"action": "allow", "os": {"name": "windows"}}]:
            continue
        name = lib["name"]
        if ":natives-" in name and not name.endswith(":natives-windows"):
            continue
        path = _library(home / "libraries", name)
        group, artifact, _, *classifier = name.split(":")
        libraries.setdefault((group, artifact, *classifier), path)
    paths = [*libraries.values(), client]
    for path in paths:
        if not path.is_file():
            raise ValueError(f"Missing {path.name}. Start this Fabric profile in the launcher once.")
    return os.pathsep.join(map(str, paths))


def java21():
    runtime = "java-runtime-delta/windows-x64/java-runtime-delta/bin/java.exe"
    local = Path.home() / "AppData/Local"
    candidates = [local / "Packages/Microsoft.4297127D64EC6_8wekyb3d8bbwe/LocalCache/Local/runtime" / runtime,
                  Path(os.environ["APPDATA"]) / ".minecraft/runtime" / runtime,
                  Path(os.environ["ProgramFiles"]) / "Minecraft Launcher/runtime" / runtime,
                  Path(os.environ["ProgramFiles(x86)"]) / "Minecraft Launcher/runtime" / runtime]
    for path in candidates:
        if path.is_file():
            return path
    raise ValueError("Minecraft Java 21 runtime not found. Launch Fabric 1.21.1 from the official launcher first.")


def last_player(game):
    # Fabric rotates latest.log before the render thread reports the current player.
    logs = game / "logs"
    for archived in (False, True):
        log = logs / "latest.log"
        if archived:
            log = max(logs.glob("????-??-??-*.log.gz"), key=lambda p: p.stat().st_mtime, default=None)
        if log is None or not log.is_file():
            continue
        try:
            with (gzip.open if archived else open)(log, "rt", encoding="utf-8", errors="replace") as stream:
                match = re.search(r"(?m)^\[\d\d:\d\d:\d\d\] \[Render thread/INFO\]: Setting user: (\w{1,16})$",
                                  stream.read(512 * 1024), re.ASCII)
                if match:
                    return match[1]
        except (EOFError, OSError):
            continue
    return ""


@dataclass
class Client:
    game: Path
    command: list[str]

    def check(self):
        # Validate the JVM arguments and resolve the entry point without running Minecraft.
        subprocess.run([self.command[0], "--dry-run", *self.command[1:]], cwd=self.game, check=True)

    def launch(self):
        return subprocess.Popen(self.command, cwd=self.game, stdin=subprocess.DEVNULL)


def prepare(home, instances, selected, player, port, java):
    profiles = _read(home / "launcher_profiles.json")["profiles"]
    matches = {}
    for profile in profiles.values():
        version = profile.get("lastVersionId", "")
        if not re.fullmatch(r"fabric-loader-[0-9.]+-1\.21\.1", version):
            continue
        for key, (_, game) in instances.items():
            if (not selected or selected == key) and Path(profile.get("gameDir") or home) == game:
                matches[key, version] = game
    if len(matches) != 1:
        raise ValueError("Expected one Fabric 1.21.1 Figura profile. Select one with --instance.")
    ((key, version), game), = matches.items()
    player = player or last_player(game)
    if not re.fullmatch(r"[A-Za-z0-9_]{1,16}", player):
        raise ValueError("Specify your exact whitelisted Java profile name with --player NAME.")
    if not 1024 <= port <= 65535:
        raise ValueError("Invalid local port")
    folder = home / "versions" / version
    fabric = _read(folder / (version + ".json"))
    vanilla = _read(home / "versions/1.21.1/1.21.1.json")
    main = "net.fabricmc.loader.impl.launch.knot.KnotClient"
    if fabric.get("inheritsFrom") != "1.21.1" or fabric.get("mainClass") != main:
        raise ValueError("Unsupported Fabric profile")
    client = folder / (version + ".jar")
    if not client.is_file():
        client = home / "versions/1.21.1/1.21.1.jar"
    if hashlib.sha1(client.read_bytes(), usedforsecurity=False).hexdigest() != vanilla["downloads"]["client"]["sha1"]:
        raise ValueError("Local client does not match the installed Minecraft 1.21.1 manifest")
    assets = vanilla["assetIndex"]["id"]
    if assets != "17" or not (home / "assets/indexes/17.json").is_file():
        raise ValueError("Minecraft 1.21.1 assets are missing")
    print(f"Offline player: {player} | Fabric 1.21.1 | 127.0.0.1:{port}", flush=True)
    # The client CLI requires a placeholder even for a local, unauthenticated session.
    return key, Client(game, [
        str(java), "-Xmx3G", "-cp", classpath(home, fabric, vanilla, client), main,
        "--username", player, "--uuid", offline_uuid(player), "--userType", "legacy",
        "--accessToken", "0", "--version", version, "--gameDir", str(game),
        "--assetsDir", str(home / "assets"), "--assetIndex", assets,
        "--quickPlayMultiplayer", f"127.0.0.1:{port}",
    ])
