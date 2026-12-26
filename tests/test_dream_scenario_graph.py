"""Exercise graph authoring, entry negotiation and per-route knowledge through HTTP."""
import json

import pytest

from core.dream import dream_prompt
from core.dream.dream_prompt import build_dream_prompt
from tests.test_dream_lifecycle_boundary import rig
from tests.test_dream_scenario_profile import _character


def rain():
    def stage(key, signs, edges, **extra):
        return dict(id=key, name=key, dramatic_task="调查来信", entry_pressure="大雨",
                    exit_signs=signs, edges=edges, **extra)
    return dict(id="rain_graph", title="雨夜庄园", graph_version=1, stages=[
        stage("hall", ["相信来客", "独自潜入"], [
            dict(to="stairs", on_hit="E2"),
            dict(to="guest", on_hit="E1", until=1, priority=2),
        ]),
        stage("guest", ["同行"], [dict(to="study", on_hit="E1")], clue="客人左手有墨迹"),
        stage("stairs", ["上楼"], [dict(to="study", on_hit="E1")], clue="楼梯缺一块木板"),
        stage("study", ["查看记录"], [dict(to="end", on_hit="E1", requires=["guest"])]),
        stage("end", ["合上书"], []),
    ])


@pytest.fixture
def route(rig, sandbox, monkeypatch):
    monkeypatch.setattr("core.dream.scenario_loader._SCRIPTS_BASE", sandbox.dream_scenarios_dir())
    monkeypatch.setattr(dream_prompt, "build_dream_prompt", build_dream_prompt)
    rig.pl.character_state.character = _character()
    return rig


async def publish(client):
    response = await client.post("/dream/scenarios", json=dict(id="rain_graph", document=rain()))
    assert response.is_success, response.text


ENTER = dict(dream_mode="scenario", script_id="rain_graph")


async def test_graph_requires_supported_version(route):
    async with route.client as client:
        await publish(client)
        listing = (await client.get("/dream/scenarios")).json()["scenarios"]
        assert next(i for i in listing if i["id"] == "rain_graph")["graph_version"] == 1
        for version in (None, True, 2):
            body = dict(ENTER) if version is None else dict(ENTER, scenario_graph_version=version)
            result = await client.post("/dream/enter", json=body)
            assert result.status_code == 409 and "升级" in result.json()["detail"]
        route.model.assert_not_awaited()


@pytest.mark.parametrize("branch", ["guest", "stairs"])
async def test_graph_merge_keeps_only_visited_clues(route, branch):
    async with route.client as client:
        await publish(client)
        result = await client.post("/dream/enter", json=dict(ENTER, scenario_graph_version=1))
        assert result.is_success, result.text

        async def turn(*hits, **extras):
            block = json.dumps(dict(hit=hits, **extras))
            route.model.return_value = "雨还在下。<scenario_control>" + block + "</scenario_control>"
            response = await client.post("/dream/chat", json=dict(message="继续调查。"))
            assert response.is_success and response.json()["reply"] == "雨还在下。"
            return (await client.get("/dream/state")).json()["scenario"]

        if branch == "stairs":
            assert (await turn("E1", next_stage="end"))["current_stage_id"] == "hall"
            expired = await turn("E1")
            assert expired["current_stage_id"] == "hall" and expired["graph"]["hint"]
        assert (await turn("E2", "E1", "E1"))["current_stage_id"] == branch
        merged = await turn("E1")
        assert merged["current_stage_id"] == "study"
        assert bool(merged["graph"]["hint"]) == (branch == "stairs")
        known, unknown = ("客人左手有墨迹", "楼梯缺一块木板")
        if branch == "stairs":
            known, unknown = unknown, known
        assert merged["graph"]["clues"] == [known] and unknown not in str(merged)
        after = await turn("E1")
        prompt = str(route.model.await_args.args[0])
        assert known in prompt and unknown not in prompt
        if branch == "guest":
            assert after["current_stage_id"] == "end"
            assert (await turn("E1"))["ending_state"] == "completed"
        else:
            assert after["current_stage_id"] == "study" and after["graph"]["hint"]
        assert (await client.post("/dream/exit")).is_success


async def test_bad_graph_never_publishes(route):
    async with route.client as client:
        for invalid in (dict(to="missing"), dict(to="hall"), dict(on_hit="E3"),
                        dict(until=False), dict(requires=["unknown"]), dict(skip=True)):
            plan = rain()
            plan["stages"][0]["edges"][0].update(invalid)
            response = await client.post("/dream/scenarios", json=dict(id=plan["id"], document=plan))
            assert response.status_code == 422, response.text
        assert not (await client.get("/dream/scenarios")).json()["scenarios"]


async def test_tied_exits_use_authored_order_not_model_order(route):
    plan = rain()
    plan["stages"][0]["edges"][1]["priority"] = 0
    async with route.client as client:
        assert (await client.post("/dream/scenarios", json=dict(id=plan["id"], document=plan))).is_success
        assert (await client.post("/dream/enter", json=dict(ENTER, scenario_graph_version=1))).is_success
        route.model.return_value = '上楼。<scenario_control>{"hit":["E1","E2"]}</scenario_control>'
        assert (await client.post("/dream/chat", json=dict(message="调查。"))).is_success
        assert (await client.get("/dream/state")).json()["scenario"]["current_stage_id"] == "stairs"
        assert (await client.post("/dream/exit")).is_success
