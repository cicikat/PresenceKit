"""Draft extensions get a public projection, never the whole scene or its authority."""
from tests.test_dream_lifecycle_boundary import rig
from tests.test_dream_variables import action, manor_plan, open_world, player_payload


async def test_public_adapter_changes_with_scene_but_is_absent_from_replay(rig):
    async with rig.client as api:
        card = await open_world(api, manor_plan())
        assert {"label": "铜钥匙", "value": "否"} in card["status"]
        assert card["draft_adapter"] == {"version": 1, "rows": [{"label": "信任", "value": "10点"}]}
        request = action(card, "var_take")
        for extra in ("draft_adapter", "script", "event"):
            assert (await api.post("/dream/chat", json={**request, extra: {}})).status_code == 409
        after = player_payload(await api.post("/dream/chat", json=request))["scene_card"]
        assert after["draft_adapter"] == {"version": 1, "rows": [{"label": "信任", "value": "15点"}]}
        rig.model.assert_not_awaited()
        assert (await api.post("/dream/chat", json={"message": "继续"})).is_success
        assert (await api.post("/dream/exit")).is_success
        replay = player_payload(await api.get("/dream/archive/" + card["dream_id"]))
        assert "draft_adapter" not in replay["messages"][-1]["scene_view"]


async def test_private_only_scene_offers_no_adapter(rig):
    async with rig.client as api:
        plan = manor_plan()
        plan["variables"][0]["visibility"] = "player"
        card = await open_world(api, plan)
        assert card["choices"] and "draft_adapter" not in card
