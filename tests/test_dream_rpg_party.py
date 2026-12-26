"""RPG party v1 through the mounted dream and turn routes."""
import json
from pathlib import Path

import pytest

from admin.routers import dream_rpg
from core.dream import rpg_store
from tests.test_dream_lifecycle_boundary import CHAR, UID, rig
from tests.test_dream_rpg_engine import _roll


ENTER = dict(dream_mode="rpg", script_id="prison_demo")
PLAYER_SECRET = "PRIVATE-BLUE-KEY"
CHARACTER_SECRET = "PRIVATE-RED-KEY"


def _party():
    def card(job, background, observe):
        return dict(job=job, trait="细心", background=background,
                    attributes=dict(body=2, mind=1, agility=1),
                    skills=dict(observe=observe, persuade=5 - observe, fight=0))

    return dict(version=1, player=card("侦探", PLAYER_SECRET, 4),
                character=card("医生", CHARACTER_SECRET, 1))


@pytest.fixture
def table(rig, monkeypatch):
    rig.app.include_router(dream_rpg.router)
    for route in dream_rpg.router.routes:
        for dep in route.dependant.dependencies:
            if hasattr(dep.call, "_required_scopes"):
                rig.app.dependency_overrides[dep.call] = lambda: True
    monkeypatch.setattr(dream_rpg, "_uid", lambda: UID)
    return rig


async def _state(client):
    response = await client.get("/dream/state")
    assert response.is_success, response.text
    return response.json()


@pytest.mark.parametrize("actor,changes", [
    ("player", dict(observe=5)),  # over budget
    ("character", dict(observe=0)),  # under budget
    ("character", dict(observe=True)),  # bool compares equal to 1
    ("player", dict(observe=6, persuade=-1)),  # still sums to nine
])
async def test_invalid_party_cannot_start_session(table, actor, changes):
    party = _party()
    party[actor]["skills"].update(changes)
    async with table.client as client:
        result = await client.post("/dream/enter", json=dict(ENTER, rpg_party=party))
        assert result.status_code in (409, 422), result.text
        assert not (await _state(client))["dream_id"]
        assert (await client.get("/dream/rpg/state")).json()["session"] is None
        table.model.assert_not_awaited()


async def test_party_uses_module_budget(table, sandbox, monkeypatch):
    directory = sandbox.dream_scenarios_dir()
    directory.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("core.dream.scenario_loader._SCRIPTS_BASE", directory)
    source = Path(__file__).parent / "fixtures" / "dream_scenarios" / "prison_demo.yaml"
    path = directory / source.name
    path.write_text(source.read_text(encoding="utf-8") + "\nrpg_points: 10\n", encoding="utf-8")
    async with table.client as client:
        scenarios = (await client.get("/dream/scenarios")).json()["scenarios"]
        assert next(s for s in scenarios if s["id"] == "prison_demo")["rpg_points"] == 10
        party = _party()
        denied = await client.post("/dream/enter", json=dict(ENTER, rpg_party=party))
        assert denied.status_code in (409, 422), denied.text
        for actor in ("character", "player"):
            party[actor]["skills"]["fight"] = 1
        accepted = await client.post("/dream/enter", json=dict(ENTER, rpg_party=party))
        assert accepted.is_success, accepted.text


async def test_party_visibility_actor_modifiers_and_exit(table):
    prompts = {"rpg_kp": [], "chat": []}
    actors = iter(("player", "character"))

    async def respond(messages, *, call_category, **kwargs):
        prompts[call_category].append(json.dumps(messages, ensure_ascii=False))
        if call_category == "chat":
            return "我也看看。"
        proposal = _roll()
        proposal["roll_spec"].update(actor=next(actors), skill="observe", modifier=42)
        proposal["character_should_respond"] = True
        return json.dumps(proposal)

    table.model.side_effect = respond
    async with table.client as client:
        party = _party()
        entered = await client.post("/dream/enter", json=dict(ENTER, rpg_party=party))
        assert entered.is_success, entered.text
        did = entered.json()["dream_id"]
        state = await _state(client)
        visible = state["rpg_party"]
        assert visible["version"] == 1
        assert CHARACTER_SECRET not in str(state)
        for actor in ("player", "character"):
            expected = dict(party[actor], hp=12, sanity=11, statuses=[])
            if actor == "character":
                del expected["background"]
            assert visible[actor] == expected

        for revision in range(2):
            body = dict(dream_id=did, request_id=f"look_{revision}", lane="character",
                        message="检查门锁", expected_scene_revision=revision)
            result = await client.post("/dream/rpg/turn", json=body)
            assert result.is_success and result.json()["status"] == "completed", result.text
            assert (await _state(client))["rpg_party"] == visible

        assert len(prompts["rpg_kp"]) == len(prompts["chat"]) == 2
        for prompt in prompts["rpg_kp"]:
            assert PLAYER_SECRET in prompt and CHARACTER_SECRET in prompt
        for prompt in prompts["chat"]:
            assert CHARACTER_SECRET in prompt and PLAYER_SECRET not in prompt

        dice = rpg_store.read_dice(UID, did, char_id=CHAR)
        assert [row["roll_spec"]["modifier"] for row in dice] == [4, 1]
        assert [row["total"] - sum(row["faces"]) for row in dice] == [4, 1]
        events = rpg_store.read_events(UID, did, char_id=CHAR)
        transcript = await client.get("/dream/rpg/transcript", params={"dream_id": did})
        assert events and transcript.is_success
        for secret in (PLAYER_SECRET, CHARACTER_SECRET):
            assert secret not in str((events, dice, transcript.text))
        assert (await client.post("/dream/exit", json={"dream_id": did})).json()["exited"]
        assert "rpg_party" not in await _state(client)


async def test_legacy_session_without_party_still_replays(table):
    table.model.return_value = json.dumps(_roll())
    async with table.client as client:
        entered = await client.post("/dream/enter", json=ENTER)
        assert entered.is_success, entered.text
        did = entered.json()["dream_id"]
        assert "rpg_party" not in await _state(client)
        body = dict(dream_id=did, request_id="legacy", lane="kp", message="检查门锁",
                    expected_scene_revision=0)
        first = (await client.post("/dream/rpg/turn", json=body)).json()
        replay = (await client.post("/dream/rpg/turn", json=body)).json()
        assert first["status"] == replay["status"] == "completed"
        assert first["dice_roll_ids"] == replay["dice_roll_ids"]
        assert len(rpg_store.read_dice(UID, did, char_id=CHAR)) == 1


async def test_injury_reload_and_missing_private_record(table):
    async with table.client as client:
        response = await client.post("/dream/enter", json=dict(ENTER, rpg_party=_party()))
        did = response.json()["dream_id"]
        core, _ = rpg_store.load(UID, did, char_id=CHAR)
        path = rpg_store.session_dir(UID, did, char_id=CHAR) / "party.json"
        data = json.loads(path.read_bytes())
        data["party"]["player"].update(hp=5, statuses=["擦伤"])
        path.write_bytes(json.dumps(data).encode())
        for _ in range(2):
            card = (await _state(client))["rpg_party"]["player"]
            assert card["hp"] == 5 and card["statuses"] == ["擦伤"]
        from dataclasses import replace
        from core.dream import rpg_party
        with pytest.raises(ValueError):
            rpg_party.view(replace(core, char_id="other"), "player")
        path.unlink()
        assert (await client.get("/dream/state")).status_code == 409
