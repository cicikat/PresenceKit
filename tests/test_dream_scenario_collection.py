"""Exercise authored endings and graph saves through the mounted solo Dream API."""
import json

import pytest

from core import config_loader
from tests.test_dream_lifecycle_boundary import CHAR, rig
from tests.test_dream_scenario_graph import route

BOOK = "rain_collection"
ENTER = dict(script_id=BOOK, dream_mode="scenario", scenario_graph_version=1)
HIDDEN = dict(id="truth", kind="hidden", title="午夜钟声", text="日记里夹着一枚怀表。", art="moon")
MISSED = dict(id="late", kind="missed", title="错过", text="只剩雨声。", art="rain")
NORMAL = dict(id="home", kind="normal", title="归途", text="天亮了。", art="dawn")


def manor():
    def stage(key, signs, edges):
        return dict(id=key, name=key, dramatic_task="检查来信", entry_pressure="雨声",
                    exit_signs=signs, edges=edges)

    return dict(id=BOOK, title="雨夜庄园", graph_version=1, stages=[
        stage("hall", ["离开", "走楼梯", "翻日记"], [
            dict(on_hit="E1", to="end"), dict(on_hit="E2", to="stairs"), dict(on_hit="E3", to="diary"),
        ]),
        stage("stairs", ["推开门"], [dict(on_hit="E1", to="end")]),
        stage("diary", ["合上日记"], [dict(on_hit="E1", to="end")]),
        stage("end", ["离开庄园"], []),
    ], collection=dict(carry=["badge"], endings=[
        dict(HIDDEN, requires=["diary"], reward="badge"),
        dict(MISSED, requires=["stairs"]),
        dict(NORMAL, reward="ticket"),
    ]))


def sealed(payload):
    wire = json.dumps(payload, ensure_ascii=False)
    for field in ("title", "text", "art"):
        assert HIDDEN[field] not in wire


async def state(client):
    response = await client.get("/dream/state")
    assert response.is_success, response.text
    return response.json()


async def turn(route, hit=None, *, locked=True):
    block = json.dumps(dict(hit=[hit] if hit else []))
    route.model.return_value = "雨停了。<scenario_control>" + block + "</scenario_control>"
    response = await route.client.post("/dream/chat", json={"message": "往前走。"})
    assert response.is_success and response.json()["reply"] == "雨停了。", response.text
    current = await state(route.client)
    if locked:
        sealed([response.json(), current])
    return current


async def test_one_archive_three_endings_and_fresh_inventory(route, sandbox, monkeypatch):
    config = dict(config_loader.get_config())
    config["dream"] = {**config.get("dream", {}), "branching_enabled": True}
    monkeypatch.setattr(config_loader, "get_config", lambda: config)
    async with route.client as client:
        draft = await client.post("/dream/scenarios", json=dict(id=BOOK, document=manor()))
        assert draft.is_success, draft.text
        sealed((await client.get("/dream/scenarios")).json())
        entered = await client.post("/dream/enter", json=ENTER)
        assert entered.is_success, entered.text
        did = entered.json()["dream_id"]
        initial = await state(client)
        sealed([entered.json(), initial])
        assert initial["scenario"]["graph"]["read"] is False
        assert (await turn(route))["scenario"]["current_stage_id"] == "hall"
        assert (await client.post("/dream/exit")).is_success
        path = sandbox.dreams_archive_dir(char_id=CHAR) / f"dream_{did}.jsonl"
        original = path.read_bytes()
        detail = (await client.get("/dream/archive/" + did)).json()
        sealed(detail)
        assert detail["scenario_graph_version"] == 1 and detail["branchable_turns"] == [1]
        spec = dict(char_id=CHAR, fork=dict(dream_id=did, turn=1))
        assert (await client.post("/dream/enter", json=spec)).status_code == 409

        unlocked = {}
        for hit, expected in (("E1", NORMAL), ("E2", MISSED), ("E3", HIDDEN), ("E3", HIDDEN)):
            route.model.reset_mock()
            fork = await client.post("/dream/enter", json=dict(spec, scenario_graph_version=1))
            assert fork.is_success and fork.json()["dream_id"] != did, fork.text
            route.model.assert_not_awaited()
            locked = HIDDEN["id"] not in unlocked
            current = await turn(route, hit, locked=locked)
            if hit != "E1":
                current = await turn(route, "E1", locked=locked)
            assert current["scenario"]["current_stage_id"] == "end"
            assert not current["scenario"]["graph"].get("ending")
            completed = await turn(route, "E1", locked=expected != HIDDEN)
            assert completed["scenario"]["graph"]["ending"] == expected
            unlocked[expected["id"]] = expected
            gallery = completed["galleries"][BOOK]
            assert len(gallery["endings"]) == len(unlocked)
            assert {row["id"]: row for row in gallery["endings"]} == unlocked
            route.model.reset_mock()
            for _ in range(2):
                assert (await state(client))["galleries"][BOOK] == gallery
            route.model.assert_not_awaited()
            assert (await client.post("/dream/exit")).is_success
            assert path.read_bytes() == original

        assert gallery["rewards"].count("badge") == 1
        assert {"hall", "diary", "stairs", "end"} <= set(gallery["read"])
        assert (await client.post("/dream/enter", json=ENTER)).is_success
        fresh = (await state(client))["scenario"]
        assert fresh["current_stage_id"] == "hall" and fresh["graph"]["read"] is True
        assert fresh["graph"]["items"] == ["badge"] and not fresh["graph"].get("ending")
        assert (await client.post("/dream/exit")).is_success
        assert path.read_bytes() == original

        with monkeypatch.context() as patch:
            patch.setattr("admin.routers.dream_common._owner_uid", lambda: "another_reader")
            sealed(await state(client))
        revised = dict(manor(), title="雨夜庄园新版")
        assert (await client.put("/dream/scenarios/" + BOOK, json=dict(document=revised))).is_success
        assert (await client.post("/dream/enter", json=ENTER)).is_success
        reset = await state(client)
        sealed(reset)
        assert not reset["scenario"]["graph"]["read"] and not reset["scenario"]["graph"]["items"]
        assert (await client.post("/dream/exit")).is_success


async def test_invalid_collection_never_publishes(route):
    async with route.client as client:
        for invalid in (dict(art="https://invalid.example/cover"), dict(requires=["missing"]),
                        dict(kind="unknown"), dict(id=NORMAL["id"])):
            plan = manor()
            plan["collection"]["endings"][0].update(invalid)
            response = await client.post("/dream/scenarios", json=dict(id=BOOK, document=plan))
            assert response.status_code == 422, response.text
        plan = manor()
        plan["collection"]["endings"].pop()
        response = await client.post("/dream/scenarios", json=dict(id=BOOK, document=plan))
        assert response.status_code == 422
        assert not (await client.get("/dream/scenarios")).json()["scenarios"]
        route.model.assert_not_awaited()


async def test_completed_checkpoint_restores_ending_without_settling_again(route, monkeypatch):
    monkeypatch.setattr("core.dream.branching.enabled", lambda: True)
    async with route.client as client:
        assert (await client.post("/dream/scenarios", json=dict(id=BOOK, document=manor()))).is_success
        did = (await client.post("/dream/enter", json=ENTER)).json()["dream_id"]
        await turn(route, "E1")
        result = await turn(route, "E1")
        assert (await client.post("/dream/exit")).is_success
        route.model.reset_mock()
        monkeypatch.setattr("core.dream.scenario_collection.safe_write_json",
                            lambda *args, **kw: pytest.fail("reading a save must not settle again"))
        spec = dict(char_id=CHAR, scenario_graph_version=1, fork=dict(dream_id=did, turn=2))
        assert (await client.post("/dream/enter", json=spec)).is_success
        loaded = await state(client)
        assert loaded["scenario"]["graph"] == result["scenario"]["graph"]
        assert loaded["galleries"] == result["galleries"]
        route.model.assert_not_awaited()
        assert (await client.post("/dream/exit")).is_success
