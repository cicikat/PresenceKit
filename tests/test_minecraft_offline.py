"""Local launcher tests use only generated files and fake SSH processes."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import sys

import pytest

from core.activity.minecraft_settings import offline_uuid
from integrations.minecraft.client import connect, offline


@pytest.fixture
def installed(tmp_path):
    home = tmp_path / ".minecraft"
    version = "fabric-loader-0.20.1-1.21.1"
    game = tmp_path / "Fabric game"

    def put(path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")

    put(home / "launcher_profiles.json", {"profiles": {"game": {
        "lastVersionId": version, "gameDir": str(game)}}})
    put(home / "versions" / version / (version + ".json"), {
        "inheritsFrom": "1.21.1", "mainClass": "net.fabricmc.loader.impl.launch.knot.KnotClient",
        "libraries": [{"name": "example:loader:1"}]})
    (home / "versions" / version / (version + ".jar")).write_bytes(b"fixture")
    put(home / "versions/1.21.1/1.21.1.json", {
        "assetIndex": {"id": "17"},
        "downloads": {"client": {"sha1": hashlib.sha1(b"fixture", usedforsecurity=False).hexdigest()}},
        "libraries": [{"name": "example:loader:0"}, {"name": "example:bin:1:natives-linux"},
                      {"name": "example:bin:1:natives-windows"}]})
    put(home / "assets/indexes/17.json", {})
    put(home / "libraries/example/loader/1/loader-1.jar", {})
    put(home / "libraries/example/bin/1/bin-1-natives-windows.jar", {})
    (game / "logs").mkdir(parents=True)
    (game / "logs/latest.log").write_text("[11:21:43] [Render thread/INFO]: Setting user: Test_User\n")
    return home, {"test": ("Fabric", game)}


def test_offline_check_finds_installed_client_without_starting_ssh(installed, monkeypatch):
    home, instances = installed
    monkeypatch.setenv("APPDATA", str(home.parent))
    monkeypatch.setattr(connect.w, "instances", lambda: instances)
    monkeypatch.setattr(offline, "java21", lambda: Path("java.exe"))
    monkeypatch.setattr(sys, "argv", ["connect.py", "--offline", "--check", "--local-port", "25566"])
    calls = []
    monkeypatch.setattr(offline.subprocess, "run", lambda cmd, **kw: calls.append((cmd, kw)))
    connect.main()
    (args, kwargs), = calls
    assert args[1] == "--dry-run" and kwargs["cwd"] == instances["test"][1]
    assert args[args.index("--username") + 1] == "Test_User"
    assert args[args.index("--uuid") + 1] == offline_uuid("Test_User")
    assert args[args.index("--accessToken") + 1] == "0"
    assert args[args.index("--quickPlayMultiplayer") + 1] == "127.0.0.1:25566"
    jars = [Path(x).name for x in args[args.index("-cp") + 1].split(os.pathsep)]
    assert jars[:2] == ["loader-1.jar", "bin-1-natives-windows.jar"]


def test_log_rotation_preserves_player_and_prefers_current_session(installed):
    _, instances = installed
    game = instances["test"][1]
    latest = game / "logs/latest.log"
    (game / "logs/2026-01-01-1.log.gz").write_bytes(gzip.compress(latest.read_bytes()))
    latest.write_text("[12:00:00] [main/INFO]: Loading Minecraft\n")
    assert offline.last_player(game) == "Test_User"
    latest.write_text("[12:00:01] [Render thread/INFO]: Setting user: New_User\n")
    assert offline.last_player(game) == "New_User"


def test_offline_rejects_invalid_name_and_wrong_jar(installed):
    home, instances = installed
    with pytest.raises(ValueError, match="whitelisted"):
        offline.prepare(home, instances, None, "../other", 25566, "java")
    next((home / "versions").glob("*/*.jar")).write_bytes(b"wrong version")
    with pytest.raises(ValueError, match="manifest"):
        offline.prepare(home, instances, None, "Test_User", 25566, "java")


@pytest.mark.parametrize("protocol", [767, 999])
def test_only_start_game_after_matching_tunnel_and_clean_up(protocol, monkeypatch):
    from unittest.mock import MagicMock
    tunnel = MagicMock()
    tunnel.poll.return_value = None
    process = MagicMock()
    process.return_value.__enter__.return_value = tunnel
    monkeypatch.setattr(connect.subprocess, "Popen", process)
    monkeypatch.setattr(connect, "check_game", lambda port: protocol)
    client = MagicMock()
    client.launch.return_value.poll.return_value = 0
    if protocol == 767:
        connect.play(["ssh"], "fixture", "/test", 25566, None, client=client)
        client.launch.assert_called_once()
    else:
        with pytest.raises(ConnectionError, match="cancelled"):
            connect.play(["ssh"], "fixture", "/test", 25566, None, client=client)
        client.launch.assert_not_called()
    assert "127.0.0.1:25566:127.0.0.1:25565" in process.call_args.args[0]
    tunnel.terminate.assert_called_once()
