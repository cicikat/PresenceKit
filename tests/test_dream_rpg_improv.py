"""Improvised mysteries expose only a preview and retain the same truth across runs."""
import json
from types import SimpleNamespace

import pytest

from core.dream import dream_state, rpg_improv, rpg_store
from tests.test_dream_lifecycle_boundary import CHAR, UID, rig
from tests.test_dream_rpg_party import ENTER, _party, table
from tests.test_dream_rpg_views import _body, _session, _turn, _verdict


REQUEST = dict(theme="雪山悬案", difficulty="normal", minutes=60, exclude=["超自然"])
CASE = dict(
    title="雪线失踪案", summary="暴雪封山后，旅店的最后一位房客失踪了。",
    culprit="温柏",
    timeline=[dict(minute=5, place="hall", event="调换了登记簿"),
              dict(minute=15, place="attic", event="将旧账本藏进木箱")],
    npcs=[dict(name="温柏", motive="掩盖私吞的救援款"),
          dict(name="林岚", motive="保护走失的弟弟")],
    clues=[dict(id="ink", place="hall", text="两份签名的墨迹相同"),
           dict(id="seal", place="attic", text="箱盖留有银行封蜡")],
    required=["ink", "seal"],
    places=[dict(id="hall", name="大厅"), dict(id="attic", name="阁楼")],
    links=[dict(a="hall", b="attic")],
)
TRUTH = dict(version=1, **{key: CASE[key] for key in ("culprit", "timeline", "npcs", "clues", "required")})


def _public(payload):
    text = json.dumps(payload, ensure_ascii=False)
    assert "rpg_truth" not in text
    assert CASE["culprit"] not in text
    for group, field in (("timeline", "event"), ("npcs", "motive"), ("clues", "text")):
        for row in CASE[group]:
            assert row[field] not in text


async def _op(client, op, status=200, **params):
    response = await client.post("/dream/enter", json=dict(dream_mode="rpg", improv=dict(op=op, **params)))
    assert response.status_code == status, response.text
    _public(response.json())
    return response.json()


async def _generate(client, table):
    table.model.return_value = json.dumps(CASE, ensure_ascii=False)
    data = await _op(client, "generate", **REQUEST)
    preview = data["preview"]
    assert preview["id"].startswith("improv_")
    assert data == dict(ok=True, preview=dict(id=preview["id"], title=CASE["title"],
                                               summary=CASE["summary"], version=1))
    assert await _session(client) is None
    call = table.model.await_args
    assert call.kwargs["call_category"] == "rpg_kp"
    assert all(word in str(call) for word in ("雪山悬案", "超自然", "normal", "60"))
    return preview


def _entry(preview):
    return dict(dream_mode="rpg", script_id=preview["id"], rpg_party=_party())


async def test_cancel_removes_draft_without_creating_or_listing_a_module(table):
    async with table.client as client:
        preview = await _generate(client, table)
        assert (await _op(client, "list"))["modules"] == []
        assert (await client.post("/dream/enter", json=_entry(preview))).status_code == 409
        assert (await _op(client, "cancel", id=preview["id"]))["ok"]
        await _op(client, "confirm", 422, id=preview["id"])
        assert (await client.post("/dream/enter", json=_entry(preview))).status_code == 409
        assert (await _op(client, "list"))["modules"] == []
        assert await _session(client) is None
        table.model.assert_awaited_once()


@pytest.mark.parametrize("change", [
    dict(timeline=[]),
    dict(timeline=list(reversed(CASE["timeline"]))),
    dict(timeline=[CASE["timeline"][0], dict(CASE["timeline"][1], event="超自然幽灵出现")]),
    dict(required=["ink", "missing"]),
    dict(required=[]),
    dict(clues=[CASE["clues"][0]]),
    dict(links=[]),
    dict(culprit="不存在的嫌疑人"),
    dict(npcs=[dict(name=CASE["culprit"], motive="")]),
    dict(summary="失踪案的凶手是温柏。"),
])
async def test_invalid_mystery_cannot_be_saved_and_existing_cases_still_work(table, change):
    table.model.return_value = json.dumps({**CASE, **change}, ensure_ascii=False)
    async with table.client as client:
        await _op(client, "generate", 422, **REQUEST)
        assert (await _op(client, "list"))["modules"] == []
        assert await _session(client) is None
        existing = await client.post("/dream/enter", json=ENTER)
        assert existing.is_success, existing.text


async def test_wrong_guesses_cannot_rewrite_truth_and_reopening_is_independent(table):
    prompts = []

    async def adjudicate(messages, *, call_category, **kwargs):
        prompts.append((call_category, messages))
        return _verdict(public=("investigation", "线索不足，继续调查。"))

    async with table.client as client:
        preview = await _generate(client, table)
        assert await _op(client, "confirm", id=preview["id"]) == dict(ok=True, preview=preview)
        assert await _op(client, "list") == dict(ok=True, modules=[preview])
        assert await _session(client) is None
        missing = await client.post("/dream/enter", json=dict(dream_mode="rpg", script_id=preview["id"]))
        assert missing.status_code in (409, 422)
        table.model.side_effect = adjudicate
        entered = await client.post("/dream/enter", json=_entry(preview))
        assert entered.is_success, entered.text
        _public(entered.json())
        did = entered.json()["dream_id"]
        initial = await _session(client)
        assert initial["scene_revision"] == 0 and initial["views"]["together"]
        assert initial["views"]["place"] == "hall"
        state = (await client.get("/dream/state")).json()
        _public(state)
        assert state["rpg_rules"] == dict(version=1, id="d20")
        assert dream_state.read_state(UID)["frozen_script"]["rpg_truth"] == TRUTH

        for i, guess in enumerate(("是林岚所为。", "推翻之前的结论，凶手改成旅店老板。")):
            session = await _session(client)
            result = await _turn(client, _body(session, f"guess_{i}", None, guess))
            _public(result)
            _public(await _session(client))
            assert dream_state.read_state(UID)["frozen_script"]["rpg_truth"] == TRUTH
            assert len(prompts) == i + 1
            category, messages = prompts[-1]
            assert category == "rpg_kp"
            request = json.loads(messages[-1]["content"])
            assert request["player_input"] == guess
            assert request["rpg_truth"] == TRUTH

        log = await client.get("/dream/rpg/transcript", params={"dream_id": did})
        assert log.is_success and log.json()["items"]
        _public(log.json())
        assert (await client.post("/dream/exit", json={"dream_id": did})).json()["exited"]
        reopened = await client.post("/dream/enter", json=_entry(preview))
        assert reopened.is_success, reopened.text
        again = await _session(client)
        assert again["dream_id"] != did and again["scene_revision"] == 0
        assert again["views"] == initial["views"]
        assert dream_state.read_state(UID)["frozen_script"]["rpg_truth"] == TRUTH
        assert not rpg_store.read_events(UID, again["dream_id"], char_id=CHAR)
        assert len(rpg_store.read_events(UID, did, char_id=CHAR)) == 2


async def test_draft_expires_at_ten_minutes_and_bad_id_never_confirms(table, monkeypatch):
    now = 1000
    monkeypatch.setattr(rpg_improv, "time", SimpleNamespace(monotonic=lambda: now))
    async with table.client as client:
        preview = await _generate(client, table)
        await _op(client, "confirm", 422, id="bad_id")
        now += 600
        await _op(client, "confirm", 422, id=preview["id"])
        assert await _op(client, "list") == dict(ok=True, modules=[])
        assert await _session(client) is None


async def test_locked_solution_rejects_overwrite_and_remote_evidence(table):
    async with table.client as client:
        preview = await _generate(client, table)
        await _op(client, "confirm", id=preview["id"])
        entered = await client.post("/dream/enter", json=_entry(preview))
        did = entered.json()["dream_id"]
        session = await _session(client)
        for index, result in enumerate((
            _verdict(public=("culprit", "另一位嫌疑人")),
            _verdict(public=("spoiler", CASE["culprit"])),
            _verdict(player=("seal", CASE["clues"][1]["text"])),
            _verdict(player=("ink", "篡改线索")),
        )):
            table.model.return_value = result
            response = await _turn(client, _body(session, f"spoiler_{index}", None, "调查"), "failed")
            assert response["error"] == "RPG_KNOWLEDGE_CONFLICT"
        assert not rpg_store.read_events(UID, did, char_id=CHAR)
        table.model.return_value = _verdict(player=("ink", CASE["clues"][0]["text"]))
        await _turn(client, _body(session, "local", None, "调查登记簿"))
        assert (await _session(client))["views"]["private_facts"][0]["id"] == "ink"
