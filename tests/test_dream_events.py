"""World clocks and declarative events through mounted solo Dream routes."""
import pytest

from tests.test_dream_lifecycle_boundary import rig
from tests.test_dream_variables import action, open_world, player_payload, values
from tests.test_world_cast import URL, fragment


def condition(key, op, value):
    return dict(id=key, op=op, value=value)


def change(key, value, op="set"):
    return dict(id=key, op=op, value=value)


def coast():
    return {
        "label": "海边小镇", "capabilities": ["choices", "status"],
        "entries": [fragment(0, "world", "灯塔脚下有一间旧书店。")],
        "clock": {"start": 1070, "step": 10},
        "variables": [
            dict(id="paused", label="暂停", type="bool", initial=False, visibility="public", writers=["player"]),
            dict(id="key", label="钥匙", type="bool", initial=False, visibility="player", writers=["player"]),
            dict(id="inside", label="店内", type="bool", initial=False, visibility="public", writers=["player"]),
            dict(id="shop", label="书店", type="string", initial="打烊", visibility="public", writers=["director"]),
            dict(id="clerk", label="店主", type="string", initial="码头", visibility="public", writers=["director"]),
            dict(id="guard_secret", label="隐蔽警戒", type="string", initial="暗哨已就位",
                 visibility="director", writers=["director"]),
        ],
        "actions": [
            dict(id="pause", label="暂停时钟", changes=[change("paused", True)]),
            dict(id="resume", label="恢复时钟", changes=[change("paused", False)]),
            dict(id="take", label="取钥匙", changes=[change("key", True)]),
            dict(id="enter", label="进店", changes=[change("inside", True)], when={
                "all": [condition("key", "eq", True), condition("shop", "eq", "营业")],
            }),
        ],
        "events": [
            dict(id="arrival", when=condition("shop", "eq", "营业"), changes=[change("clerk", "柜台")]),
            dict(id="open_shop", when={"all": [
                condition("$minute", "ge", 1080), {"not": condition("$day", "gt", 1)},
                condition("guard_secret", "eq", "暗哨已就位"),
            ]}, changes=[change("shop", "营业")]),
        ],
    }


async def advance(client, card, choice=None):
    body = action(card, choice) if choice else {"dream_id": card["dream_id"], "message": "沿街散步"}
    result = await client.post("/dream/chat", json=body)
    assert result.is_success, result.text
    return player_payload(result)["scene_card"]


async def test_paused_clock_shop_keys_and_readonly_replay(rig):
    """Opening can trigger an earlier event, but neither reads nor paused chats advance time."""
    rig.model.return_value = "海面有一层薄雾。"
    async with rig.client as client:
        card = await open_world(client, coast())
        did = card["dream_id"]
        assert card["time"] == "第1天 17:50"
        paused = await advance(client, card, "var_pause")
        waiting = await advance(client, paused)
        assert values(waiting)["暂停"] == "是" and values(waiting)["书店"] == "打烊"
        resumed = await advance(client, waiting, "var_resume")
        assert values(resumed)["暂停"] == "否" and resumed["time"] == card["time"]
        opened = await advance(client, resumed)
        assert opened["time"] == "第1天 18:00"
        assert values(opened)["书店"] == "营业" and values(opened)["店主"] == "柜台"
        assert opened["timeline"] == [{"index": 1, "time": 1080}, {"index": 0, "time": 1080}]
        assert all(c["id"] != "var_enter" for c in opened["choices"])
        forged = await client.post("/dream/chat", json=action(opened, "var_enter"))
        assert forged.status_code == 409
        key = await advance(client, opened, "var_take")
        assert key["time"] == opened["time"] and values(key)["钥匙"] == "是"
        next_turn = await advance(client, key)
        assert any(c["id"] == "var_enter" for c in next_turn["choices"])
        inside = await advance(client, next_turn, "var_enter")
        assert values(inside)["店内"] == "是" and inside["time"] == "第1天 18:10"
        assert player_payload(await client.post("/dream/exit"))["exited"]
        active = await open_world(client, coast())
        for _ in range(2):
            replay = player_payload(await client.get("/dream/archive/" + did))
            assert replay["messages"][0]["content"] == "窗外传来雨声。"
            times = [row["scene_view"]["time"] for row in replay["messages"][1:] if row["role"] == "assistant"]
            assert times == ["第1天 17:50", "第1天 18:00", "第1天 18:10"]
            live = player_payload(await client.get("/dream/state"))["scene_card"]
            assert live["time"] == active["time"] and values(live) == values(active)
        assert (await client.post("/dream/exit")).json()["exited"]


async def test_daily_and_cooldown_follow_world_minutes(rig):
    """An edge during cooldown cannot fire twice or reset the once-per-day limit."""
    plan = coast()
    plan["clock"]["start"] = 1410
    plan["actions"] = []
    plan["variables"] = [
        dict(id=key, label=key, type="int", initial=0, visibility="public", writers=["director"])
        for key in ("daily", "bells", "once")
    ]
    trigger = {"any": [condition("$time", "eq", t) for t in (1410, 1430, 1450, 1470)]}
    plan["events"] = [
        dict(id="market", when=trigger, changes=[change("daily", 1, "add")], once=False, daily=True),
        dict(id="bell", when=trigger, changes=[change("bells", 1, "add")], once=False, cooldown=30),
        dict(id="welcome", when=trigger, changes=[change("once", 1, "add")]),
    ]
    async with rig.client as client:
        card = await open_world(client, plan)
        for minute in range(1410, 1471, 10):
            if minute != 1410:
                card = await advance(client, card)
            count = "1" if minute < 1450 else "2"
            assert values(card)["daily"] == values(card)["bells"] == count
            assert values(card)["once"] == "1"
            if minute == 1450:
                assert card["time"] == "第2天 00:10"
                assert card["timeline"] == [{"index": 0, "time": 1450}, {"index": 1, "time": 1450}]
        assert (await client.post("/dream/exit")).json()["exited"]


@pytest.mark.parametrize("via_action", [True, False])
async def test_event_cycle_preserves_last_turn(rig, via_action):
    """Cyclic writes must roll back both the triggering change and any pending transcript."""
    plan = coast()
    start = condition("key", "eq", True) if via_action else condition("$time", "ge", 1090)
    plan["events"] = [
        dict(id="open", when={"all": [start, condition("shop", "eq", "打烊")]},
             changes=[change("shop", "营业")], once=False),
        dict(id="close", when=condition("shop", "eq", "营业"), changes=[change("shop", "打烊")], once=False),
    ]
    async with rig.client as client:
        first = await open_world(client, plan)
        current = await advance(client, first)
        did = current["dream_id"]
        request = action(current, "var_take") if via_action else {"dream_id": did, "message": "作废的回合"}
        conflict = await client.post("/dream/chat", json=request)
        assert conflict.status_code == 409, conflict.text
        player_payload(conflict)
        after = player_payload(await client.get("/dream/state"))["scene_card"]
        assert after["turn"] == current["turn"] and after["time"] == current["time"]
        assert values(after) == values(current) and not after.get("receipt")
        assert (await client.post("/dream/exit")).json()["exited"]
        replay = player_payload(await client.get("/dream/archive/" + did))
        assert [row["content"] for row in replay["messages"]] == ["窗外传来雨声。", "沿街散步", rig.model.return_value]


@pytest.mark.parametrize("invalid", ["private_condition", "wrong_writer", "expression"])
async def test_reject_unsafe_rules(rig, invalid):
    """Reject action-based secret probes, director writes without permission and code-like rules."""
    plan = coast()
    if invalid == "private_condition":
        plan["actions"][0]["when"] = condition("guard_secret", "eq", "暗哨已就位")
    elif invalid == "wrong_writer":
        plan["events"][0]["changes"] = [change("inside", True)]
    else:
        plan["events"][0]["when"] = {"eval": "1 + 1"}
    async with rig.client as client:
        rejected = await client.post(URL, json={"plan": plan})
        assert rejected.status_code == 422
        player_payload(rejected)
        assert (await client.get(URL)).json()["worlds"] == []
