"""Scenario studio previews must not commit drafts, expose secrets or play a turn."""
import json

import pytest
import yaml

from tests.test_dream_lifecycle_boundary import CHAR, UID, rig
from tests.test_dream_scenario_collection import BOOK, ENTER, HIDDEN, manor
from tests.test_dream_scenario_director import CLUE, SECRET
from tests.test_dream_scenario_graph import route

VALIDATE = "/dream/scenarios/validate"
HANDWRITTEN = "找出信封上印章的来历"
FUTURE = "楼梯下藏着一把旧锁"


def manuscript():
    plan = manor()
    plan.update(director=True, private_truths=[dict(id="killer", truth=SECRET)])
    plan["stages"][0].update(dramatic_task=HANDWRITTEN, director_events=[dict(after_turn=1, clue=CLUE)])
    plan["stages"][1]["entry_pressure"] = FUTURE
    return plan


def preview(kind):
    return dict(document=manuscript(), preview=dict(stage_id="hall", kind=kind))


def assert_public(text):
    assert HANDWRITTEN in text
    for secret in (SECRET, CLUE, FUTURE, HIDDEN["title"], HIDDEN["text"]):
        assert secret not in text


async def test_rehearsal_uses_unsaved_stage_without_touching_live_play(route, sandbox):
    async with route.client as client:
        saved = await client.post("/dream/scenarios", json=dict(id=BOOK, document=manor()))
        assert saved.is_success, saved.text
        entered = await client.post("/dream/enter", json=ENTER)
        assert entered.is_success, entered.text
        script = sandbox.dream_scenarios_dir() / f"{BOOK}.yaml"
        live = sandbox.dream_state_path(UID)
        archive = sandbox.dreams_archive_dir(char_id=CHAR)

        def snapshot():
            return script.read_bytes(), live.read_bytes(), {p: p.read_bytes() for p in archive.rglob("*") if p.is_file()}

        before = snapshot()
        response = await client.post(VALIDATE, json=preview("rehearse"))
        assert response.is_success, response.text
        stage = response.json()["preview"]
        assert stage["stage_id"] == "hall" and stage["exits"]
        assert_public(stage["prompt"])
        assert snapshot() == before
        route.model.assert_not_awaited()
        route.push.assert_not_awaited()
        assert (await client.post("/dream/exit")).is_success


async def test_draft_receives_only_selected_public_material_and_preserves_source(route, sandbox):
    suggestion = dict(dramatic_task="对照旧信检查印章", entry_pressure="雨水打湿了信角")
    route.model.return_value = json.dumps(suggestion, ensure_ascii=False)
    async with route.client as client:
        request = preview("draft")
        result = await client.post(VALIDATE, json=request)
        assert result.is_success, result.text
        output = result.json()
        assert output["preview"] == suggestion
        assert output["document"] == request["document"] == yaml.safe_load(output["yaml"])
        route.model.assert_awaited_once()
        call = route.model.await_args
        assert_public(str((call.args, call.kwargs)))
        assert not (sandbox.dream_scenarios_dir() / f"{BOOK}.yaml").exists()
        assert not sandbox.dream_state_path(UID).exists()


@pytest.mark.parametrize("reply", [
    "not JSON",
    '{"dramatic_task":"半份草稿"}',
    '{"dramatic_task":"调查","entry_pressure":"雨","next_stage":"end"}',
])
async def test_malformed_draft_is_never_accepted(route, reply):
    route.model.return_value = reply
    async with route.client as client:
        result = await client.post(VALIDATE, json=preview("draft"))
        assert result.status_code == 422, result.text
        assert not (await client.get("/dream/scenarios")).json()["scenarios"]


@pytest.mark.parametrize("field", ["variable_ids", "npc_ids", "asset_ids", "ending"])
async def test_invalid_references_and_mutually_exclusive_ending_block_preview_and_save(route, field):
    plan = manuscript()
    if field == "ending":
        # Both nodes exist, but neither can reach the other before the common final stage.
        plan["collection"]["endings"][0]["requires"] = ["diary", "stairs"]
    else:
        plan["stages"][0][field] = ["missing"]
    async with route.client as client:
        draft = await client.post(VALIDATE, json=dict(document=plan, preview=dict(stage_id="hall", kind="draft")))
        assert draft.status_code == 422, draft.text
        save = await client.post("/dream/scenarios", json=dict(id=BOOK, document=plan))
        assert save.status_code == 422, save.text
        assert not (await client.get("/dream/scenarios")).json()["scenarios"]
        route.model.assert_not_awaited()


@pytest.mark.parametrize("field", ["variable_ids", "npc_ids", "asset_ids"])
async def test_graph_without_collection_still_checks_references(route, field):
    plan = manuscript()
    plan.pop("collection")
    plan["stages"][0][field] = ["missing"]
    async with route.client as client:
        response = await client.post("/dream/scenarios", json=dict(id=BOOK, document=plan))
        assert response.status_code == 422
        assert "hall" in response.json()["detail"] and field in response.json()["detail"]
        assert not (await client.get("/dream/scenarios")).json()["scenarios"]
        route.model.assert_not_awaited()


async def test_stage_materials_limited_to_actor_visibility_and_current_references(route):
    plan = manuscript()
    plan.pop("collection")
    plan.update(
        variables=[
            dict(id="trust", label="信任值", type="int", initial=17, format="{value}点",
                 visibility="public", writers=["player"]),
            dict(id="past", label="他的记忆", type="string", initial="在旧港见过管家",
                 visibility="character", writers=["character"]),
            dict(id="code", label="暗门密码", type="string", initial="青铜密码",
                 visibility="player", writers=["player"]),
            dict(id="truth", label="幕后身份", type="string", initial="水手的弟弟",
                 visibility="director", writers=["director"]),
            dict(id="future", label="旧档案", type="string", initial="渡口证词",
                 visibility="public", writers=["character"]),
        ],
        npcs=[dict(id="butler", name="老管家", description="一手提着风灯"),
              dict(id="unknown", name="远方访客", description="右手握着车票")],
        assets=[dict(id="paper", label="泛黄的信纸"), dict(id="hidden", label="深蓝围巾")],
    )
    plan["stages"][0].update(variable_ids=["trust", "past", "code", "truth"],
                              npc_ids=["butler"], asset_ids=["paper"])
    plan["stages"][1].update(variable_ids=["future"], npc_ids=["unknown"], asset_ids=["hidden"])
    shown = ("信任值", "17点", "他的记忆", "在旧港见过管家", "老管家", "一手提着风灯", "泛黄的信纸")
    private = ("暗门密码", "青铜密码", "幕后身份", "水手的弟弟", "旧档案", "渡口证词", "远方访客", "深蓝围巾")
    async with route.client as client:
        rehearsal = await client.post(VALIDATE, json=dict(document=plan, preview=dict(stage_id="hall", kind="rehearse")))
        assert rehearsal.is_success, rehearsal.text
        route.model.return_value = json.dumps(dict(dramatic_task="观察来客", entry_pressure="灯光晃动"))
        draft = await client.post(VALIDATE, json=dict(document=plan, preview=dict(stage_id="hall", kind="draft")))
        assert draft.is_success, draft.text
        assert all(value not in str(route.model.await_args) for value in shown + private)
        assert (await client.post("/dream/scenarios", json=dict(id=BOOK, document=plan))).is_success
        assert (await client.post("/dream/enter", json=ENTER)).is_success
        route.model.return_value = '我们走吧。<scenario_control>{"hit":["E1"]}</scenario_control>'
        reply = await client.post("/dream/chat", json=dict(message="我决定离开。"))
        assert reply.is_success, reply.text
        for prompt in (rehearsal.json()["preview"]["prompt"], str(route.model.await_args.args[0])):
            assert_public(prompt)
            assert all(value in prompt for value in shown)
            assert not any(value in prompt for value in private)
        assert (await client.post("/dream/exit")).is_success
