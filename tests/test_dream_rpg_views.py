"""Two private investigations, selective disclosure and bounded companion turns."""
import asyncio
import json
from pathlib import Path

import pytest

from core.dream import rpg_store
from tests.test_dream_lifecycle_boundary import CHAR, UID, rig
from tests.test_dream_rpg_party import ENTER, table


TURN = "/dream/rpg/turn"
PHOTO = "PHOTO_4276"
PROOF = "PROOF_8013"
NOTE = "NOTE_2641"
PLACE = dict(version=1, player="arrival", character="negotiation")


def _install(sandbox, monkeypatch, places):
    directory = sandbox.dream_scenarios_dir()
    directory.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("core.dream.scenario_loader._SCRIPTS_BASE", directory)
    source = Path(__file__).parent / "fixtures" / "dream_scenarios" / "prison_demo.yaml"
    text = source.read_text(encoding="utf-8") + "\nrpg_views: " + json.dumps(places) + "\n"
    (directory / source.name).write_text(text, encoding="utf-8")


@pytest.fixture
def split(table, sandbox, monkeypatch):
    _install(sandbox, monkeypatch, PLACE)
    return table


def _verdict(**facts):
    projections = {scope: [dict(fact_id=key, value=value, knowledge="known")]
                   for scope, (key, value) in facts.items()}
    return json.dumps(dict(request_id="search", decision="automatic_success",
                           check_type="observe", reason_code="visible", character_should_respond=False,
                           outcome_branches=dict(success=dict(projections=projections))))


async def _enter(client):
    response = await client.post("/dream/enter", json=ENTER)
    assert response.is_success, response.text
    return response.json()["dream_id"]


async def _session(client):
    response = await client.get("/dream/rpg/state")
    assert response.is_success, response.text
    assert PROOF not in response.text and NOTE not in response.text
    return response.json()["session"]


def _body(session, request_id, action, message=None):
    body = dict(dream_id=session["dream_id"], request_id=request_id, lane="kp",
                expected_scene_revision=session["scene_revision"], message=message or action)
    if action:
        body["action"] = action
    return body


async def _turn(client, body, status="completed"):
    response = await client.post(TURN, json=body)
    assert response.status_code == 200 and response.json()["status"] == status, response.text
    assert PROOF not in response.text and NOTE not in response.text
    return response.json()


async def _deny(client, session, request_id, action, message=None):
    denied = await _turn(client, _body(session, request_id, action, message), "failed")
    assert denied["error"] == "RPG_KNOWLEDGE_CONFLICT"
    current = await _session(client)
    assert current["scene_revision"] == session["scene_revision"]
    assert current["views"] == session["views"]


async def test_two_views_meet_share_one_fact_and_replay(split):
    character_prompts = []
    kp_prompts = []

    async def respond(messages, *, call_category, **kwargs):
        prompt = json.dumps(messages, ensure_ascii=False)
        if call_category == "chat":
            character_prompts.append(prompt)
            intent = "SEARCH_PRIVATE_SHELF" if len(character_prompts) == 1 else "LOOK_TOGETHER"
            return json.dumps(dict(kind="act", text=intent))
        kp_prompts.append(prompt)
        if len(kp_prompts) == 1:
            return _verdict(player=("photo", PHOTO), character=("proof", PROOF))
        return _verdict(character=("note", NOTE))

    split.model.side_effect = respond
    async with split.client as client:
        did = await _enter(client)
        start = await _session(client)
        views = start["views"]
        assert views["version"] == 1 and views["place"] == "arrival" and not views["together"]
        assert {"arrival", "negotiation"} <= set(views["places"])
        assert views["private_facts"] == [] and views["auto_left"] == 2
        await _turn(client, _body(start, "search", None, "SEARCH_PRIVATE_DRAWER"))
        found = await _session(client)
        assert found["views"]["private_facts"] == [{"id": "photo", "value": PHOTO}]
        await _deny(client, found, "too_far", "share", "photo")
        first = _body(found, "solo", "auto")
        receipt = await _turn(client, first)
        assert "SEARCH_PRIVATE_SHELF" not in str(receipt)
        assert len(character_prompts) == 1 and PROOF in character_prompts[0]
        assert PHOTO not in character_prompts[0] and "SEARCH_PRIVATE_DRAWER" not in character_prompts[0]
        assert len(kp_prompts) == 2 and "SEARCH_PRIVATE_SHELF" in kp_prompts[-1]
        solo = await _session(client)
        assert solo["views"]["auto_left"] == 1
        events = rpg_store.read_events(UID, did, char_id=CHAR)
        replay = await _turn(client, first)
        assert replay["round_id"] == receipt["round_id"]
        assert rpg_store.read_events(UID, did, char_id=CHAR) == events
        assert (await _session(client))["views"] == solo["views"]
        assert len(character_prompts) == 1 and len(kp_prompts) == 2

        await _turn(client, _body(solo, "meet", "move", "negotiation"))
        together = await _session(client)
        assert together["views"]["together"] and together["views"]["place"] == "negotiation"
        await _deny(client, together, "not_mine", "share", "proof")
        await _turn(client, _body(together, "tell", "share", "photo"))
        told = await _session(client)
        assert PHOTO in str(told["views"]["witnessed"])
        await _turn(client, _body(told, "listen", "auto"))
        assert len(character_prompts) == 2
        assert all(fact in character_prompts[-1] for fact in (PHOTO, PROOF, NOTE))
        await _session(client)
        log = await client.get("/dream/rpg/transcript", params={"dream_id": did})
        assert log.is_success
        assert all(secret not in log.text for secret in (PROOF, NOTE, "SEARCH_PRIVATE_SHELF"))


async def test_refuse_wait_and_manual_reset(split):
    choices = iter(("refuse", "wait"))

    async def respond(messages, *, call_category, **kwargs):
        if call_category == "chat":
            return json.dumps(dict(kind=next(choices), text="先不动"))
        return _verdict(player=("photo", PHOTO))

    split.model.side_effect = respond
    async with split.client as client:
        await _enter(client)
        session = await _session(client)
        for left in (1, 0):
            await _turn(client, _body(session, f"ask_{left}", "auto"))
            session = await _session(client)
            assert session["views"]["auto_left"] == left
        await _deny(client, session, "limit", "auto")
        assert [call.kwargs["call_category"] for call in split.model.await_args_list] == ["chat", "chat"]
        await _turn(client, _body(session, "resume", None, "调查抽屉"))
        assert (await _session(client))["views"]["auto_left"] == 2


async def test_stop_discards_late_check(split):
    started, release = asyncio.Event(), asyncio.Event()

    async def delayed(messages, *, call_category, **kwargs):
        if call_category == "chat":
            started.set()
            await release.wait()
            return json.dumps(dict(kind="check", text="LATE_CHECK"))
        return _verdict(character=("proof", PROOF))

    split.model.side_effect = delayed
    async with split.client as client:
        did = await _enter(client)
        session = await _session(client)
        pending = asyncio.create_task(_turn(client, _body(session, "late", "auto"), "failed"))
        try:
            await asyncio.wait_for(started.wait(), 3)
            stop = await asyncio.wait_for(_turn(client, _body(session, "pause", "stop")), 3)
            assert stop["scene_revision"] == session["scene_revision"]
        finally:
            release.set()
            await asyncio.wait_for(pending, 3)
        assert (await _session(client))["scene_revision"] == session["scene_revision"]
        assert not rpg_store.read_events(UID, did, char_id=CHAR)
        split.model.assert_awaited_once()


async def test_invalid_start_rejected(table, sandbox, monkeypatch):
    _install(sandbox, monkeypatch, dict(PLACE, character="unknown_stage"))
    async with table.client as client:
        response = await client.post("/dream/enter", json=ENTER)
        assert response.status_code in (409, 422), response.text
        assert await _session(client) is None


async def test_legacy_rpg_omits_views(table):
    async with table.client as client:
        await _enter(client)
        assert "views" not in await _session(client)


async def test_meeting_does_not_authorize_kp_to_publish_private_evidence(split):
    split.model.return_value = _verdict(player=("photo", PHOTO), character=("proof", PROOF))
    async with split.client as client:
        did = await _enter(client)
        await _turn(client, _body(await _session(client), "search", None, "搜寻证物"))
        await _turn(client, _body(await _session(client), "meet", "move", "negotiation"))
        session = await _session(client)
        assert session["views"]["together"]
        before = rpg_store.read_events(UID, did, char_id=CHAR)
        split.model.return_value = _verdict(public=("announcement", "曝光私密证物 " + PROOF))
        await _deny(client, session, "publish", None, "汇报公开消息")
        assert rpg_store.read_events(UID, did, char_id=CHAR) == before


async def test_companion_explicit_share_publishes_only_its_own_selected_fact(split):
    split.model.return_value = _verdict(player=("photo", PHOTO), character=("proof", PROOF))
    async with split.client as client:
        await _enter(client)
        await _turn(client, _body(await _session(client), "look", None, "调查"))
        await _turn(client, _body(await _session(client), "meet", "move", "negotiation"))
        session = await _session(client)
        split.model.return_value = json.dumps(dict(kind="share", text="说明证据", fact_id="photo"))
        await _deny(client, session, "steal", "auto")
        split.model.return_value = json.dumps(dict(kind="share", text="说明证据", fact_id="proof"))
        result = await client.post(TURN, json=_body(session, "show", "auto"))
        assert result.json()["status"] == "completed"
        assert PROOF in result.text and PHOTO not in result.text
        assert PHOTO not in str(split.model.await_args)
