"""Chat, model, and repeated replay must agree on each projection."""
from tests.test_dream_lifecycle_boundary import rig
from tests.test_dream_scenario_graph import route
from tests.test_dream_world_lore import _plan, _publish_and_enter, fragment
from tests.test_dream_world_transforms import rule


async def test_reviewed_turn_preserves_sources_and_never_replays_rules(route):
    plan = _plan([fragment(0, "world", "STATION")])
    plan["capabilities"] = ["status"]
    plan["variables"] = [dict(id=key, label=key, type="string", initial=value,
                              visibility=visibility, writers=[])
                         for key, value, visibility in (("ticket", "blue", "public"),
                                                         ("note", "PRIVATE", "player"))]
    plan["transforms"] = [rule("^Scenario Character", "Guest"), rule("Guest", "Visitor", "context"),
                          rule("train", "train!", "display")]
    original = "{{char}} {{getvar::ticket}} {{getvar::note}}"
    route.model.return_value = "{{char}} train"
    async with route.client as api:
        did = await _publish_and_enter(api, route, plan)
        response = await api.post("/dream/chat", json=dict(dream_id=did, message=original))
        assert response.is_success, response.text
        body = response.json()
        assert body["reply"] == "Scenario Character train!"
        assert body["original_reply"] == route.model.return_value
        messages = route.model.await_args.args[0]
        sent = [m["content"] for m in messages if m["role"] == "user"][-1]
        assert "Visitor blue {{getvar::note}}" in sent and "PRIVATE" not in sent
        assert (await api.post("/dream/exit")).is_success
        for _ in range(2):
            archive = await api.get("/dream/archive/" + did)
            assert archive.is_success, archive.text
            user, assistant = archive.json()["messages"][-2:]
            assert user["content"] == original
            assert assistant["content"] == body["original_reply"]
            assert assistant["display_content"] == body["reply"]
            assert assistant["segments"] == body["segments"]
