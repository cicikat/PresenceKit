import pytest

from core.gaming.registry import games
from core.gaming.runtime import Command, Rejected, Runtime, Scope


class Body:
    def __init__(self):
        self.sent = []

    async def execute(self, command):
        self.sent.append(command.action)
        if command.action == "stop":
            raise TimeoutError
        return {"command_id": command.id, "status": "running"}

    async def disconnect(self, scope):
        return {"closed": scope.session}


@pytest.mark.parametrize("skill", ["follow", "end_turn"])
async def test_obsolete_turns_revoked_actions_and_unknown_stop_do_not_replay(skill):
    body = Body()
    scope = Scope("owner", "character", "fixture", "world", "one", "epoch")
    allowed = frozenset({skill, "stop"})
    runtime = Runtime(scope, body, allowed)
    old = runtime.observe(1, allowed, allowed, {})
    denied = runtime.observe(2, allowed, {"stop"}, {})
    for view in (old, denied):
        with pytest.raises(Rejected):
            await runtime.submit(Command(view, skill))
    current = runtime.observe(3, allowed, allowed, {})
    command = Command(current, skill)
    await runtime.submit(command)
    with pytest.raises(Rejected):
        await runtime.submit(command)
    stop = Command(current, "stop")
    with pytest.raises(TimeoutError):
        await runtime.submit(stop, pause=True)
    assert runtime.pending_stop == stop.id
    with pytest.raises(Rejected):
        await runtime.submit(Command(current, skill))
    await runtime.disconnect()
    with pytest.raises(Rejected):
        runtime.observe(4, allowed, allowed, {})
    assert body.sent == [skill, "stop"]


async def test_external_companion_cannot_acquire_control_from_scene():
    body = Body()
    runtime = Runtime(Scope("owner", "character", "stardew-companion", "farm", "s", "e"),
                      body, games()["stardew-companion"].skills)
    view = runtime.observe(1, {"follow"}, {"follow"}, {})
    with pytest.raises(Rejected):
        await runtime.submit(Command(view, "follow"))
    assert not body.sent


def test_private_launcher_uses_saved_names_port_and_explicit_consent(monkeypatch, tmp_path):
    import json
    from types import SimpleNamespace
    from integrations.minecraft import private

    cfg = dict(enabled=True, host="world", username="FixtureBody", owner_name="FixtureOwner",
               auth="offline", version="1.21.1", world_id="other", bridge_url="http://127.0.0.1:3310")
    monkeypatch.setattr(private, "get_config", lambda: {"minecraft": cfg})
    monkeypatch.setenv("PRESENCEKIT_MINECRAFT_TOKEN_FILE", str(tmp_path / "key"))
    calls = []

    def run(cmd, **kwargs):
        if "up" in cmd:
            calls.append(kwargs["env"])
        return SimpleNamespace(returncode=0, stdout="linux")

    monkeypatch.setattr(private.subprocess, "run", run)
    monkeypatch.setattr("builtins.input", lambda _: "no")
    private.local()
    assert not calls and not (tmp_path / "key").exists()
    monkeypatch.setattr("builtins.input", lambda _: "YES")
    private.local()
    assert calls[0]["MINECRAFT_BRIDGE_PORT"] == "3310"
    assert calls[0]["MC_LEVEL"] == "other"
    assert calls[0]["MC_MODE"] == "survival"
    assert calls[0]["MC_SEED"].isdigit()
    cfg.update(world_id="flat2", game_mode="creative", difficulty="peaceful", pvp=True,
               seed="-9223372036854775808", level_type="flat", generate_structures=False, force_gamemode=True)
    private.local()
    assert {k: v for k, v in calls[1].items() if k in {
        "MC_LEVEL", "MC_MODE", "MC_LEVEL_TYPE", "MC_SEED", "MC_PVP", "MC_DIFFICULTY",
        "MC_GENERATE_STRUCTURES", "MC_FORCE_GAMEMODE"}} == {
        "MC_LEVEL": "flat2", "MC_MODE": "creative", "MC_LEVEL_TYPE": "minecraft:flat",
        "MC_SEED": cfg["seed"], "MC_PVP": "true", "MC_DIFFICULTY": "peaceful",
        "MC_GENERATE_STRUCTURES": "false", "MC_FORCE_GAMEMODE": "true"}
    assert [p["name"] for p in json.loads((tmp_path / ".env.minecraft.players.json").read_text())] == [
        "FixtureOwner", "FixtureBody"]


def test_private_world_settings_have_panel_inputs_and_round_trip_fields():
    import re
    from pathlib import Path
    from core.activity.minecraft_settings import MinecraftSettings

    root = Path(__file__).resolve().parents[1] / "admin" / "static"
    page = (root / "pages" / "character-behavior.html").read_text(encoding="utf-8")
    script = (root / "js" / "minecraft.js").read_text(encoding="utf-8")
    groups = re.findall(r"const MC_\w+_FIELDS = \[(.*?)\]", script)
    names = {key for group in groups for key in re.findall(r"'(\w+)'", group)}
    assert names == set(MinecraftSettings.model_fields)
    assert all(page.count(f'id="mc-{key}"') == 1 for key in names)
