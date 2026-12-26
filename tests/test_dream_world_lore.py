"""Reviewed lore reaches the next real dream prompt only after confirmation."""
import pytest

from tests.test_dream_lifecycle_boundary import rig
from tests.test_dream_scenario_graph import route
from tests.test_world_cast import URL, fragment


POLICY = dict(version=1, budget=6000, depth=4, limit=64)


def _plan(entries, **changes):
    return dict(label="雨夜站台", capabilities=[], entries=entries, lore={**POLICY, **changes})


async def _publish_and_enter(client, route, plan, performance=None):
    preview = await client.post(URL, json={"plan": plan})
    assert preview.is_success, preview.text
    assert not preview.json()["saved"]
    assert (await client.get(URL)).json()["worlds"] == []
    confirmed = await client.post(URL, json=dict(plan=plan, confirm=preview.json()["revision"]))
    assert confirmed.is_success and confirmed.json()["saved"], confirmed.text
    cast = dict(world=confirmed.json()["world"])
    if performance:
        cast["performance"] = performance
    entered = await client.post("/dream/enter", json=dict(dream_mode="sandbox", cast=cast))
    assert entered.is_success, entered.text
    route.model.assert_not_awaited()
    return entered.json()["dream_id"]


async def _system(client, route, did, message):
    route.model.reset_mock()
    response = await client.post("/dream/chat", json=dict(dream_id=did, message=message))
    assert response.is_success, response.text
    route.model.assert_awaited_once()
    call = route.model.await_args
    assert call.kwargs["call_category"] == "chat"
    return "\n".join(m["content"] for m in call.args[0] if m["role"] == "system")


@pytest.mark.parametrize("performance", [None, "role"])
async def test_direct_and_resident_triggers_expand_once_in_authored_order(route, performance):
    # The two source references for A stand for the card and standalone worldbook.
    entries = [
        fragment(0, "world", "RESIDENT_SOLAR"),
        fragment(70, "world", "A_MOON", ["rAiL[1]", "SECOND_HIT"]),
        fragment(10, "world", "B_RAIL[1]", ["moon"]),
        fragment(20, "world", "C_HARBOR", ["solar"]),
        fragment(30, "world", "D_TIDE", ["harbor"]),
        fragment(40, "world", "RESIDENT_SOLAR", ["second_hit"]),
        fragment(50, "world", "REGEX_ONLY", ["rail.1"]),
    ]
    entries.append({**entries[1], "ref": "b" * 64 + ":70"})
    async with route.client as client:
        did = await _publish_and_enter(client, route, _plan(entries), performance)
        text = await _system(client, route, did, "rail[1] SECOND_HIT")
        assert text.count("RESIDENT_SOLAR") == 1
        ordered = ["B_RAIL[1]", "C_HARBOR", "D_TIDE", "A_MOON"]
        assert all(text.count(token) == 1 for token in ordered)
        assert [text.index(token) for token in ordered] == sorted(text.index(token) for token in ordered)
        assert "REGEX_ONLY" not in text


@pytest.mark.parametrize("depth,limit,expected", [
    (0, 64, ["FIRST_GATE", "DIRECT_LIGHT"]),
    (1, 64, ["NEXT_LAMP", "FIRST_GATE", "DIRECT_LIGHT"]),
    (4, 2, ["FIRST_GATE", "DIRECT_LIGHT"]),
    (4, 3, ["NEXT_LAMP", "FIRST_GATE", "DIRECT_LIGHT"]),
    (4, 4, ["LAST_STATION", "NEXT_LAMP", "FIRST_GATE", "DIRECT_LIGHT"]),
])
async def test_depth_and_count_limit_admit_direct_hits_before_later_waves(route, depth, limit, expected):
    entries = [
        fragment(40, "world", "FIRST_GATE", ["signal42"]),
        fragment(41, "world", "FIRST_GATE", ["signal42"]),
        {**fragment(42, "world", "DIRECT_LIGHT", ["signal42"]), "order": 40},
        fragment(20, "world", "NEXT_LAMP", ["first_gate"]),
        fragment(10, "world", "LAST_STATION", ["next_lamp"]),
    ]
    async with route.client as client:
        did = await _publish_and_enter(client, route, _plan(entries, depth=depth, limit=limit))
        text = await _system(client, route, did, "SIGNAL42")
        for entry in entries:
            assert text.count(entry["text"]) == int(entry["text"] in expected)
        assert text.index("FIRST_GATE") < text.index("DIRECT_LIGHT")


async def test_unicode_budget_skips_oversize_trigger_and_resident_has_own_budget(route):
    entries = [
        fragment(1, "world", "RESIDENT_" + "雪" * 100),
        fragment(2, "world", "OVERSIZE_BELL", ["ticket42"]),
        fragment(3, "world", "🚂雪", ["ticket42"]),
        fragment(4, "world", "鼓", ["bell"]),
        fragment(5, "world", "灯", ["🚂"]),
        fragment(6, "world", "笛", ["🚂"]),
    ]
    async with route.client as client:
        did = await _publish_and_enter(client, route, _plan(entries, budget=3))
        text = await _system(client, route, did, "Ticket42")
        assert entries[0]["text"] in text and "世界 · 🚂雪" in text and "世界 · 灯" in text
        assert all(token not in text for token in ("OVERSIZE_BELL", "世界 · 鼓", "世界 · 笛"))


async def test_recent_history_expires_after_five_messages(route):
    entries = [fragment(1, "world", "REMEMBER_SIGNAL", ["ticket42"])]
    async with route.client as client:
        did = await _publish_and_enter(client, route, _plan(entries))
        for i in range(4):
            text = await _system(client, route, did, "ticket42" if i == 0 else "继续")
            assert ("REMEMBER_SIGNAL" in text) == (i < 3)


async def test_legacy_cast_has_only_direct_matching_and_selected_material(route):
    draft = _plan([
        fragment(0, "world", "RESIDENT_CLOCK"),
        fragment(1, "world", "DIRECT_BELL", ["station42"]),
        fragment(2, "world", "NOT_RECURSIVE", ["direct_bell", "resident_clock"]),
        fragment(3, "optional", "NOT_SELECTED"),
    ])
    del draft["lore"]
    async with route.client as client:
        did = await _publish_and_enter(client, route, draft)
        text = await _system(client, route, did, "STATION42")
        assert "RESIDENT_CLOCK" in text and "DIRECT_BELL" in text
        assert "NOT_RECURSIVE" not in text and "NOT_SELECTED" not in text


@pytest.mark.parametrize("invalid", [
    dict(version=2), dict(depth=True), dict(depth=5), dict(depth=-1),
    dict(budget=0), dict(budget=6001), dict(limit=0), dict(limit=65), dict(limit="3"),
])
async def test_invalid_lore_policy_is_rejected_before_publish(route, invalid):
    async with route.client as client:
        draft = _plan([fragment(0, "world", "STATIC")], **invalid)
        assert (await client.post(URL, json={"plan": draft})).status_code == 422
        assert (await client.get(URL)).json()["worlds"] == []
        route.model.assert_not_awaited()


async def test_disabled_source_cannot_be_silently_published_as_active(route):
    draft = _plan([{**fragment(1, "world", "DISABLED_SOURCE", ["ticket42"]), "enabled": False}])
    async with route.client as client:
        response = await client.post(URL, json={"plan": draft})
        assert response.status_code == 422
        assert (await client.get(URL)).json()["worlds"] == []
        route.model.assert_not_awaited()
