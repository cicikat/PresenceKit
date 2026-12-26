"""Exercise the director via mounted routes and inspect the actual two model inputs."""
import asyncio
import json

import pytest
import yaml

from core.dream import dream_prompt, scenario_reconciler as worker
from core.dream.dream_prompt import build_dream_prompt
from tests.test_dream_lifecycle_boundary import rig
from tests.test_dream_scenario_profile import _character

SECRET = "凶手是钟表匠"
CLUE = "门缝里落下一枚铜齿轮。"


@pytest.fixture
def manor(rig, sandbox, monkeypatch):
    rig.pl.character_state.character = _character()
    monkeypatch.setattr(dream_prompt, "build_dream_prompt", build_dream_prompt)
    data = dict(id="rain", title="雨夜庄园", director=True,
                private_truths=[dict(id="killer", truth=SECRET)],
                stages=[dict(id="hall", name="大厅", dramatic_task="检查来信", entry_pressure="暴雨",
                             director_events=[dict(after_turn=1, clue=CLUE)], exit_signs=["来信已拆开"]),
                        dict(id="garden", name="花园", dramatic_task="找人", entry_pressure="天黑", exit_signs=["找到来客"])])
    root = sandbox.dream_scenarios_dir()
    monkeypatch.setattr("core.dream.scenario_loader._SCRIPTS_BASE", root)
    root.mkdir(exist_ok=True, parents=True)
    (root / "rain.yaml").write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf8")
    return rig


async def speak(client):
    response = await client.post("/dream/chat", json={"message": "我站在门旁。"})
    assert response.is_success, response.text
    assert response.json()["reply"] == "我在听雨。"


async def settle():
    if worker._TASKS:
        await asyncio.wait_for(asyncio.gather(*list(worker._TASKS)), 4)


@pytest.mark.parametrize("outcome", ["chosen", "illegal", "timeout", "late", "switch", "skip"])
async def test_director_stays_private_and_only_releases_verified_clues(manor, outcome):
    actors, directors = [], []
    started, release = asyncio.Event(), asyncio.Event()

    async def model(messages, *, call_category, **kwargs):
        if call_category == "chat":
            actors.append(str(messages))
            return '我在听雨。<scenario_control>{"hit":[]}</scenario_control>'
        assert call_category == "scenario_reconcile"
        directors.append(str(messages))
        started.set()
        if outcome in ("late", "switch"):
            await release.wait()
        if outcome == "timeout":
            raise asyncio.TimeoutError
        if outcome == "illegal":
            return '{"event":"C1","advance_next":true,"text":"非法文本"}'
        if outcome == "skip":
            return '{"event":"none"}'
        return '{"event":"C1"}'

    manor.model.side_effect = model
    async with manor.client as client:
        entered = await client.post("/dream/enter", json=dict(dream_mode="scenario", script_id="rain"))
        assert entered.is_success, entered.text
        try:
            await speak(client)
            assert SECRET not in actors[0] and CLUE not in actors[0]
            original = manor.pl.character_state.active_character_id
            if outcome in ("late", "switch"):
                await asyncio.wait_for(started.wait(), 3)
                if outcome == "switch":
                    manor.pl.character_state.active_character_id = "other"
                else:
                    await speak(client)
                release.set()
            await settle()
            manor.pl.character_state.active_character_id = original
            await speak(client)
            await settle()
            assert len(directors) == 1 and SECRET in directors[0] and CLUE in directors[0]
            assert len(actors) == (3 if outcome == "late" else 2)
            assert all(SECRET not in m and "非法文本" not in m for m in actors)
            assert (CLUE in actors[-1]) is (outcome == "chosen")
            state = (await client.get("/dream/state")).json()
            assert state["scenario"]["current_stage_id"] == "hall"
            ops = (await client.get("/dream/operations")).json()["scenario_reconciliation"]
            assert ops["director_calls"] == 1
            assert ops["latest"]["reconciler_status"] == {
                "timeout": "failed", "illegal": "failed", "late": "stale", "switch": "stale",
            }.get(outcome, "completed")
            assert SECRET not in json.dumps([ops, state], ensure_ascii=False)
        finally:
            release.set()
            await worker.shutdown()
            await client.post("/dream/exit")


async def test_director_authoring_rejects_private_or_executable_events(manor, sandbox):
    document = yaml.safe_load((sandbox.dream_scenarios_dir() / "rain.yaml").read_text(encoding="utf8"))
    async with manor.client as client:
        url = "/dream/scenarios/validate"
        result = await client.post(url, json={"document": document})
        assert result.is_success, result.text
        assert yaml.safe_load(result.json()["yaml"]) == document
        for event in (dict(after_turn=True, clue=CLUE), dict(after_turn=0, clue=CLUE),
                      dict(after_turn=1, clue=SECRET), dict(after_turn=1, clue="<script>"),
                      dict(after_turn=1, clue=CLUE, next_stage="garden")):
            document["stages"][0]["director_events"] = [event]
            rejected = await client.post(url, json={"document": document})
            assert rejected.status_code == 422 and SECRET not in rejected.text
        manor.model.assert_not_awaited()
