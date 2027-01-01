"""The same seaside template supports independent lives and disposable replays."""
import asyncio

from tests.test_dream_lifecycle_boundary import CHAR, rig
from tests.test_dream_scenario_graph import route
from tests.test_world_cast import URL


async def create(api, key="first"):
    response = await api.post(URL, json={"home": dict(action="create", idea="海边的小屋，门口挂着蓝风铃。", request_id=key)})
    assert response.is_success, response.text
    return response.json()["home"]


async def change(api, row, action):
    response = await api.post(URL, json={"home": dict(action=action, id=row["id"], revision=row["revision"])})
    assert response.is_success, response.text
    return response.json()["home"]


async def enter(api, row, index):
    cast = dict(world=row["world"], traits=[], opening="",
                home=dict(id=row["id"], revision=row["revision"], opening=index))
    return await api.post("/dream/enter", json=dict(dream_mode="sandbox", cast=cast))


async def test_seaside_restart_fresh_instance_and_archive_removal(route, sandbox):
    async with route.client as api:
        first = await create(api)
        assert first == await create(api)
        assert first["day"] == 1 and first["offline"] == "pause"
        second = await create(api, "other")
        assert second["world"] == first["world"] and second["id"] != first["id"]
        entered = await enter(api, first, 0)
        assert entered.is_success, entered.text
        did = entered.json()["dream_id"]
        assert (await api.get("/dream/state")).json()["long_home_id"] == first["id"]
        home = first
        for action in ("plant", "move", "furnish", "visit"):
            home = await change(api, home, action)
        assert home["house"] != first["house"] and home["neighbor"] == first["neighbor"] + 1
        assert "木桌" in home["furniture"]
        assert (await api.post("/dream/chat", json=dict(dream_id=did, message="回家"))).is_success
        system = str(route.model.await_args.args[0])
        assert all(item in system for item in (home["house"], "木桌", "已播种"))
        assert home["openings"][0] in str(route.initiative.await_args_list[0])
        assert home["openings"][0] not in system
        assert (await api.post("/dream/exit")).is_success
        assert "long_home_id" not in (await api.get("/dream/state")).json()
        archive = sandbox.dreams_archive_dir(char_id=CHAR) / f"dream_{did}.jsonl"
        archive.unlink()
        listing = (await api.get(URL)).json()
        assert listing["homes_version"] == 1 and home in listing["homes"] and second in listing["homes"]
        payload = {"home": dict(action="advance", id=home["id"], revision=home["revision"])}
        results = await asyncio.gather(*(api.post(URL, json=payload) for _ in range(2)))
        assert sorted(r.status_code for r in results) == [200,409]
        updated = next(r.json()["home"] for r in results if r.is_success)
        assert updated["day"] == 2 and updated["plant"] == "发芽"
        restored = await enter(api, updated, 1)
        assert restored.is_success and restored.json()["dream_id"] != did
        assert (await api.post("/dream/chat", json={"message":"早安"})).is_success
        assert home["openings"][1] in str(route.initiative.await_args_list[-1])
        assert all(text in str(route.model.await_args.args[0]) for text in ("木桌", "发芽"))
        assert second in (await api.get(URL)).json()["homes"]


async def test_pause_and_elapsed_days_are_bounded(route, monkeypatch):
    from core.dream import long_home
    from types import SimpleNamespace
    now = [1800000000]
    monkeypatch.setattr(long_home, "time", SimpleNamespace(time=lambda: now[0]))
    async with route.client as api:
        row = await create(api)
        row = await change(api, row, "daily")
        row = await change(api, row, "pause")
        now[0] += 86400 * 30
        assert not (await enter(api, row, 0)).is_success
        row = await change(api, row, "resume")
        assert row["day"] == 1
        now[0] += 86400 * 10
        assert (await enter(api, row, 1)).is_success
        after, = (await api.get(URL)).json()["homes"]
        assert after["day"] == 8
        assert (await api.post("/dream/exit")).is_success
        assert (await enter(api, after, 0)).is_success
        assert (await api.get(URL)).json()["homes"] == [after]


async def test_branch_keeps_snapshot_without_linking_to_live_home(route, monkeypatch):
    from core.dream import branching
    monkeypatch.setattr(branching, "enabled", lambda: True)
    async with route.client as api:
        row = await create(api)
        did = (await enter(api, row, 0)).json()["dream_id"]
        assert (await api.post("/dream/chat", json={"message":"看花园"})).is_success
        assert (await api.post("/dream/exit")).is_success
        planted = await change(api, row, "plant")
        branch = await api.post("/dream/enter", json={"fork": dict(dream_id=did, turn=1)})
        assert branch.is_success, branch.text
        assert "long_home_id" not in (await api.get("/dream/state")).json()
        assert (await api.post("/dream/chat", json={"message":"窗外呢"})).is_success
        assert "空地" in str(route.model.await_args.args[0])
        assert (await api.get(URL)).json()["homes"] == [planted]
