"""Exercise authored variables through publication, live cards, model requests and replay."""
import json

import pytest

from core import character_loader
from core.dream import dream_prompt
from core.dream.dream_prompt import build_dream_prompt
from tests.test_dream_lifecycle_boundary import CHAR, rig
from tests.test_world_cast import URL, fragment


def manor_plan():
    return {
        "label": "雨夜庄园", "capabilities": ["choices", "status"],
        "entries": [fragment(0, "world", "一扇锁着的书房门。")],
        "variables": [
            dict(id="trust", label="信任", type="int", initial=10, min=0, max=100,
                 visibility="public", writers=["player"], format="{value}点"),
            dict(id="key", label="铜钥匙", type="bool", initial=False,
                 visibility="player", writers=["player"], format="{value}"),
            dict(id="memory", label="旧约定", type="string", initial="在北塔相见",
                 visibility="character", writers=["character"], format="{value}"),
            dict(id="guard_secret", label="隐蔽警戒", type="string", initial="暗哨已就位",
                 visibility="director", writers=["director"], format="{value}"),
        ],
        "actions": [
            dict(id="take", label="捡起物品", changes=[
                dict(id="trust", op="add", value=5), dict(id="key", op="set", value=True),
            ]),
            dict(id="risk", label="强行打开", changes=[
                dict(id="key", op="set", value=True), dict(id="trust", op="add", value=95),
            ]),
        ],
    }


def player_payload(response):
    """Check the complete wire payload, including metadata outside the rendered card."""
    payload = response.json()
    raw = json.dumps(payload, ensure_ascii=False)
    for secret in ("guard_secret", "隐蔽警戒", "暗哨已就位", "旧约定", "在北塔相见"):
        assert secret not in raw
    return payload


async def open_world(client, plan):
    preview = await client.post(URL, json={"plan": plan})
    assert preview.is_success, preview.text
    published = await client.post(URL, json={"plan": plan, "confirm": player_payload(preview)["revision"]})
    assert published.is_success, published.text
    world = player_payload(published)["world"]
    assert any(row["world"] == world for row in player_payload(await client.get(URL))["worlds"])
    entered = await client.post("/dream/enter", json={"cast": {"world": world}})
    assert entered.is_success, entered.text
    return player_payload(entered)["scene_card"]


def action(card, name):
    return {"dream_id": card["dream_id"], "choice": {
        "turn": card["turn"], "token": card["token"], "id": name,
    }}


def values(card):
    return {row["label"]: row["value"] for row in card["status"]}


async def test_atomic_choice_receipt_and_visibility(rig, monkeypatch):
    """A lost response cannot add twice, disclose a hidden value or invalidate a later turn."""
    monkeypatch.setattr(dream_prompt, "build_dream_prompt", build_dream_prompt)
    rig.pl.character_state.character = character_loader.load(CHAR)
    rig.model.return_value = "门缝里透出一线光。"
    async with rig.client as client:
        card = await open_world(client, manor_plan())
        did = card["dream_id"]
        before = values(card)
        assert before["信任"] == "10点" and before["铜钥匙"] == "否"
        actions = {row["id"] for row in card["choices"] if row["action"] == "state"}
        assert {"var_take", "var_risk"} <= actions
        request = action(card, "var_take")
        forged = dict(request, choice=dict(request["choice"], writer="director"))
        for invalid in (forged, action(card, "var_risk")):
            denied = await client.post("/dream/chat", json=invalid)
            assert denied.status_code == 409, denied.text
            player_payload(denied)
            current = player_payload(await client.get("/dream/state"))["scene_card"]
            assert values(current) == before and not current.get("receipt")

        for _ in range(2):
            result = await client.post("/dream/chat", json=request)
            assert result.is_success, result.text
            updated = player_payload(result)["scene_card"]
            assert updated["receipt"] == {"id": "var_take", "turn": 0}
            assert values(updated)["信任"] == "15点" and values(updated)["铜钥匙"] == "是"
        current = player_payload(await client.get("/dream/state"))["scene_card"]
        assert current["receipt"] == updated["receipt"] and values(current) == values(updated)
        rig.model.assert_not_awaited()

        result = await client.post("/dream/chat", json={"dream_id": did, "message": "门那边有什么？"})
        assert result.is_success, result.text
        assert values(player_payload(result)["scene_card"]) == values(updated)
        prompt = "\n".join(row["content"] for row in rig.model.await_args.args[0])
        assert "信任" in prompt and "15点" in prompt and "在北塔相见" in prompt
        for secret in ("铜钥匙", "guard_secret", "隐蔽警戒", "暗哨已就位"):
            assert secret not in prompt
        assert (await client.post("/dream/chat", json=request)).status_code == 409

        assert player_payload(await client.post("/dream/exit"))["exited"]
        replay = player_payload(await client.get("/dream/archive/" + did))
        view = replay["messages"][-1]["scene_view"]
        assert values(view) == values(updated)
        assert not view["choices"] and "token" not in view
        fresh = await open_world(client, manor_plan())
        assert values(fresh) == before and fresh["dream_id"] != did
        assert (await client.post("/dream/chat", json=request)).status_code == 409
        assert (await client.post("/dream/exit")).json()["exited"]


@pytest.mark.parametrize("invalid", ["boolean_number", "bad_initial", "format", "wrong_writer"])
async def test_reject_unsafe_variable_plan(rig, invalid):
    """Invalid defaults, expressions and unauthorized writes must not become selectable worlds."""
    plan = manor_plan()
    if invalid == "boolean_number":
        plan["variables"][0]["initial"] = True
    elif invalid == "bad_initial":
        plan["variables"][0]["initial"] = 101
    elif invalid == "format":
        plan["variables"][0]["format"] = "{value.__class__}"
    else:
        plan["variables"][0]["writers"] = ["director"]
    async with rig.client as client:
        failed = await client.post(URL, json={"plan": plan})
        assert failed.status_code == 422, failed.text
        player_payload(failed)
        assert (await client.get(URL)).json()["worlds"] == []
