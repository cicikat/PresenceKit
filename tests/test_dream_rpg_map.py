"""Exercise map ownership and branch replay through the RPG turn boundary."""
import asyncio
import json

import pytest
import yaml

from core.dream import rpg_map
from tests.test_dream_lifecycle_boundary import rig
from tests.test_dream_rpg_party import table
from tests.test_dream_rpg_views import TURN, _body, _deny, _enter, _install, _session, _turn


@pytest.fixture
def mountain(sandbox, monkeypatch):
    _install(sandbox, monkeypatch, dict(version=1, player="arrival", character="arrival"))
    path = sandbox.dream_scenarios_dir() / "prison_demo.yaml"
    script = yaml.safe_load(path.read_text(encoding="utf-8"))
    script["rpg_map"] = dict(
        version=1, supplies=1,
        links=[dict(a="arrival", b="negotiation", key="brass"),
               dict(a="negotiation", b="fracture")],
        items=[
            dict(id="brass", label="铜钥匙", kind="key", owner="character", tradable=True),
            dict(id="diary", label="PRIVATE_BOOK", kind="gear", owner="character"),
            dict(id="lamp", label="提灯", kind="gear", owner="arrival"),
            dict(id="bread", label="干粮", kind="food", owner="player"),
            dict(id="compass", label="REMOTE_COMPASS", kind="gear", owner="fracture"),
            dict(id="medal", label="BATTLE_REWARD", kind="gear", owner="drop"),
        ],
        quests=[dict(id="summit", label="登顶", steps=["arrival", "negotiation", "fracture"])],
    )
    path.write_text(json.dumps(script, ensure_ascii=False), encoding="utf-8")
    return script


def _ids(view, field="inventory"):
    return [item["id"] for item in view[field]]


async def _step(client, session, action, message):
    request = f"{action}_{session['scene_revision']}"
    await _turn(client, _body(session, request, action, message))
    return await _session(client)


async def test_concurrent_exchange_unlocks_once_and_branch_restores_before_exchange(table, mountain):
    async with table.client as client:
        did = await _enter(client)
        start = await _session(client)
        views = start["views"]
        world = views["map"]
        assert world["version"] == 1 and world["visited"] == ["arrival"]
        assert world["routes"] == [{"to": "negotiation", "locked": True}]
        assert set(views["places"]) == {"arrival", "negotiation"}
        assert all(hidden not in str(start) for hidden in ("PRIVATE_BOOK", "REMOTE_COMPASS", "BATTLE_REWARD"))
        assert _ids(world) == ["bread"] and _ids(world, "offers") == ["brass"]
        assert _ids(world, "ground") == ["lamp"]
        assert world["quests"][0]["done"] == 1
        await _deny(client, start, "locked", "move", "negotiation")
        await _deny(client, start, "skip", "move", "fracture")
        await _deny(client, start, "remote", "pickup", "compass")
        await _deny(client, start, "private", "take", "diary")

        requests = [_body(start, f"swap_{i}", "take", "brass") for i in range(2)]
        responses = await asyncio.gather(*(client.post(TURN, json=body) for body in requests))
        assert sorted(r.status_code for r in responses) == [200, 409]
        winner = next(r.json() for r in responses if r.status_code == 200)
        assert winner["status"] == "completed"
        assert next(r.json() for r in responses if r.status_code == 409)["detail"]["code"] == "RPG_REVISION_CONFLICT"
        owned = await _session(client)
        inventory = owned["views"]["map"]
        assert _ids(inventory).count("brass") == 1 and not inventory["offers"]
        assert inventory["routes"] == [{"to": "negotiation", "locked": False}]
        await _deny(client, owned, "take_twice", "take", "brass")
        moved = await _step(client, owned, "move", "negotiation")
        assert not moved["views"]["together"]
        assert moved["views"]["map"]["supplies"] == 0
        assert moved["views"]["map"]["quests"][0]["done"] == 2
        await _deny(client, moved, "distant", "give", "brass")
        await _deny(client, moved, "hungry", "move", "fracture")
        fed = await _step(client, moved, "consume", "bread")
        assert fed["views"]["map"]["supplies"] == 3
        assert "bread" not in _ids(fed["views"]["map"])
        await _deny(client, fed, "eat_twice", "consume", "bread")
        summit = await _step(client, fed, "move", "fracture")
        final = summit["views"]["map"]
        assert final["supplies"] == 2 and _ids(final, "ground") == ["compass"]
        assert final["quests"][0]["done"] == final["quests"][0]["total"] == 3
        assert set(final["visited"]) == {"arrival", "negotiation", "fracture"}

        correction = dict(dream_id=did, operation="branch", request_id="fork_before_trade",
                          target_round_id=winner["round_id"], reason="重新出发",
                          expected_scene_revision=summit["scene_revision"])
        branch = await client.post("/dream/rpg/corrections", json=correction)
        assert branch.is_success, branch.text
        restored = await _session(client)
        assert restored["active_branch_id"] != summit["active_branch_id"]
        assert restored["views"] == views
        table.model.assert_not_awaited()


async def test_ground_equipment_and_giving_back_relocks_door(table, mountain):
    async with table.client as client:
        await _enter(client)
        start = await _session(client)
        await _deny(client, start, "unowned", "equip", "lamp")
        held = await _step(client, start, "pickup", "lamp")
        assert not held["views"]["map"]["ground"]
        await _deny(client, held, "duplicate", "pickup", "lamp")
        await _deny(client, held, "not_food", "consume", "lamp")
        await _deny(client, held, "not_tradable", "give", "lamp")
        for expected in (True, False):
            held = await _step(client, held, "equip", "lamp")
            gear = [item for item in held["views"]["map"]["inventory"] if item["id"] == "lamp"]
            assert len(gear) == 1 and gear[0]["equipped"] is expected
        owned = await _step(client, held, "take", "brass")
        returned = await _step(client, owned, "give", "brass")
        world = returned["views"]["map"]
        assert "brass" not in _ids(world) and _ids(world, "offers") == ["brass"]
        await _deny(client, returned, "no_key", "move", "negotiation")
        table.model.assert_not_awaited()


async def test_companion_must_hold_key_to_move(table, mountain):
    table.model.return_value = json.dumps(dict(kind="move", text="negotiation"))
    async with table.client as client:
        await _enter(client)
        owned = await _step(client, await _session(client), "take", "brass")
        await _deny(client, owned, "locked_companion", "auto")
        returned = await _step(client, owned, "give", "brass")
        apart = await _step(client, returned, "auto", "auto")
        assert not apart["views"]["together"] and apart["views"]["place"] == "arrival"
        assert apart["views"]["map"]["supplies"] == 1
        assert not apart["views"]["map"]["offers"]
        assert [c.kwargs["call_category"] for c in table.model.await_args_list] == ["chat", "chat"]


@pytest.mark.parametrize("winner,loser", [("player", "character"), ("character", "player")])
def test_first_victory_awards_drop_only_once(mountain, winner, loser):
    history = [{"combat": dict(target=target, first="player", damage=2)} for target in (loser, winner)]
    assert "medal" not in _ids(rpg_map.view(mountain, [], winner))
    assert _ids(rpg_map.view(mountain, history, winner)).count("medal") == 1
    assert "medal" not in _ids(rpg_map.view(mountain, history, loser))
