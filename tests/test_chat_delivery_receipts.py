"""10E: native receipt admission through mounted routes and the real chat pipeline."""
from __future__ import annotations

import time
from copy import deepcopy
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from core.agent_runtime import commitments as c, self_wake
from core.memory.fixation_capture import _append_event_ledger

UID, CHAR = "fixture-owner", "fixture_character"
PROMISE = "等你周五面试结束，我再问问你怎么样"
ACK = "/v1/chat/delivery-receipts"


class Pipeline:
    """Only model, context provider and deferred effects are synthetic."""
    effects = generation = context = property(lambda self: self)
    reply = PROMISE
    write = True

    async def fetch(self, uid, message, **kwargs):
        return {}

    def build_prompt(self, uid, message, context, **kw):
        return [{"role": "user", "content": message}], {}

    async def run_llm(self, messages):
        return self.reply

    async def run_deferred_effects(self, *args, **kw):
        pass

    async def capture_critical(self, uid, content, reply, **kw):
        turn = uuid4().hex
        role = kw["frozen_scope"].character_id
        if self.write:
            from core.memory.short_term import append
            append(uid, "user", content, turn_id=turn, char_id=role)
            append(uid, "assistant", reply, turn_id=turn, char_id=role)
            _append_event_ledger(uid=uid, char_id=role, turn_id=turn, user_msg=content,
                reply=reply, visible_reply=kw["visible_reply"], raw_user_text=content,
                trigger_name="", channel=kw["event_channel"], source="user_chat", media_refs=[],
                envelope=kw["envelope"], occurred_at=time.time())
        return {"critical_written": self.write, "turn_id": turn}


def fixture_app(monkeypatch):
    from admin import auth
    from admin.routers import chat, mobile, observability
    from core import config_loader, session_scope
    session_scope.reset_for_tests()
    conf = {**deepcopy(config_loader.get_config()), "scheduler": {"owner_id": UID},
            c.FLAG: {"enabled": True}}
    monkeypatch.setattr(config_loader, "get_config", lambda: conf)
    monkeypatch.setattr(auth, "resolve_token", lambda token: auth.TokenInfo(
        token, frozenset({"chat", "state.read"}), token.split("-")[0])
        if token in {"desktop-fixture", "mobile-fixture", "mobile-peer"} else None)
    model = Pipeline()
    monkeypatch.setattr("core.pipeline_registry.get", lambda: model)
    monkeypatch.setattr("core.tool_dispatcher.get_tools_schema", lambda **kw: [])
    monkeypatch.setattr("core.tool_dispatcher.tool_loop_active", lambda uid: False)
    monkeypatch.setattr("core.conversation_activity.mark_user_active", lambda: None)
    monkeypatch.setattr("core.scheduler.state_machine.notify_owner_turn", lambda uid: None)
    monkeypatch.setattr("core.scheduler.sensor_events.notify_chat_happened", lambda: None)
    app = FastAPI()
    for router in (chat.router, mobile.router, observability.router):
        app.include_router(router)
    allowed = {"/desktop/chat", "/desktop/chat/requests/{request_id}", "/mobile/chat",
               "/v1/sessions", "/observability/self-wakeups", ACK}
    app.router.routes[:] = [r for r in app.routes if r.path in allowed]
    return app, conf, model


@pytest.fixture
def mounted(sandbox, monkeypatch):
    from core import session_scope
    app, config, model = fixture_app(monkeypatch)
    with TestClient(app) as client:
        yield client, config, model
    session_scope.reset_for_tests()


def grant(client, credential, char=CHAR):
    headers = {"Authorization": "Bearer " + credential}
    result = client.post("/v1/sessions", headers=headers, json={"char_id": char})
    assert result.status_code == 201, result.text
    return {**headers, "X-Presence-Session": result.json()["session_id"]}


def send(client, headers, channel, message="聊一聊", rid=None):
    rid = rid or uuid4().hex
    body = {"message": message}
    if channel == "desktop":
        headers = {**headers, "X-Presence-Chat-Request": rid if rid.startswith("dc-") else
                   f"dc-{int(time.time()*1000)}-{rid}"}
    else:
        body["request_id"] = rid
    result = client.post("/" + channel + "/chat", headers=headers, json=body)
    assert result.status_code == 200, result.text
    return result.json()


def items():
    return list(self_wake._load_store(UID, CHAR).get("commitments", {}).values())


@pytest.mark.parametrize("channel", ["desktop", "mobile"])
def test_automatic_receipt_is_scoped_and_idempotent(mounted, channel):
    client, config, model = mounted
    headers = grant(client, channel + "-fixture")
    final = send(client, headers, channel)
    ticket = final["delivery_receipt"]
    assert final["critical_written"] is True
    assert ticket["channel"] == channel and ticket["turn_id"] == final["turn_id"]
    assert ticket["request_id"] == final["request_id"]
    assert not items()
    assert client.post(ACK, json=ticket).status_code == 401
    unauthorized = {**headers, "Authorization": "Bearer mobile-peer"}
    assert client.post(ACK, headers=unauthorized, json=ticket).status_code == 403
    for other in (grant(client, channel + "-fixture", "fixture_peer"), grant(client, channel + "-fixture")):
        assert client.post(ACK, json=ticket, headers=other).status_code == 409
    for tamper in (dict(channel="qq"), dict(request_id="bogus"), dict(proof="f"*64),
                   dict(expires_at=0), dict(char_id="fixture_peer"), dict(turn_id="bad"), dict(v=True),
                   dict(extra="no")):
        assert client.post(ACK, json={**ticket, **tamper}, headers=headers).status_code == 409
    assert not items()
    for _ in range(3):
        assert client.post(ACK, json=ticket, headers=headers).json() == {"ok": True}
    row, = items()
    assert row["source_proof"] == "scoped_client_receipt" and row["revision"] == 1
    assert ticket["proof"] not in self_wake._store_path(UID, CHAR).read_text(encoding="utf8")
    peer = "desktop" if channel == "mobile" else "mobile"
    query = send(client, grant(client, peer + "-fixture"), peer, "你上次答应了我什么？")
    assert PROMISE in query["reply"] and "等待条件" in query["reply"]
    assert "delivery_receipt" not in query and len(items()) == 1


def test_unwritten_reply_keeps_original_user_input_without_claiming_delivery(mounted):
    from core import conversation_control
    from core.memory import short_term
    client, _, model = mounted
    model.write = False
    result = send(client, grant(client, "mobile-fixture"), 'mobile', message='保留这条消息')
    assert result['critical_written'] is False
    history = short_term.load_for_prompt(UID, char_id=CHAR)
    assert [m['content'] for m in history] == ['保留这条消息']
    state = conversation_control.snapshot(c.MemoryScope.reality_scope(UID, CHAR))
    assert not state['recent_results']
    short_term.append(UID, 'user', '保留这条消息', turn_id=result['turn_id'], char_id=CHAR)
    assert len(short_term.load_for_prompt(UID, char_id=CHAR)) == 1
    from core.conversation_execution import finish_recovered_input, stopped_turns
    scope = c.MemoryScope.reality_scope(UID, CHAR)
    finish_recovered_input(scope, result['turn_id'])
    assert not stopped_turns(scope)
    assert conversation_control.snapshot(scope)['recent_results'][0]['turn_id'] == result['turn_id']


def test_no_receipt_for_drafts_unwritten_disabled_withdrawn_or_unrelated(mounted):
    from core.memory.event_store import tombstone_event
    client, config, model = mounted
    headers = grant(client, "mobile-fixture")
    model.write = False
    assert "delivery_receipt" not in send(client, headers, "mobile")
    model.write = True
    model.reply = "有空想去看海"
    assert "delivery_receipt" not in send(client, headers, "mobile")
    model.reply = PROMISE
    result = send(client, headers, "mobile")
    ticket = result["delivery_receipt"]
    config[c.FLAG]["enabled"] = False
    assert client.post(ACK, json=ticket, headers=headers).status_code == 409
    assert "delivery_receipt" not in send(client, headers, "mobile")
    config[c.FLAG]["enabled"] = True
    tombstone_event(c.MemoryScope.reality_scope(UID, CHAR), result["turn_id"] + ":assistant")
    assert client.post(ACK, json=ticket, headers=headers).status_code == 409
    assert not items()


@pytest.mark.parametrize("channel", ["desktop", "mobile"])
def test_lost_response_recovery_renews_proof_for_current_grant_only(mounted, channel):
    client, _, _ = mounted
    first = grant(client, channel + "-fixture")
    original = send(client, first, channel)
    rid = original["request_id"]
    previous = original["delivery_receipt"]
    assert not items()
    current = grant(client, channel + "-fixture")
    if channel == "desktop":
        response = client.get("/desktop/chat/requests/" + rid, headers=current)
        assert response.status_code == 200
        assert response.json()["status"] == "completed", response.text
        recovered = response.json()["result"]
    else:
        recovered = send(client, current, channel, rid=rid)
    renewed = recovered["delivery_receipt"]
    assert renewed["proof"] != previous["proof"]
    assert recovered["critical_written"] is True and recovered["turn_id"] == original["turn_id"]
    assert recovered["char_id"] == CHAR and recovered["request_id"] == rid
    assert client.post(ACK, json=previous, headers=current).status_code == 409
    assert client.post(ACK, json=previous, headers=first).status_code == 409
    assert "delivery_receipt" not in send(client, first, channel, rid=rid)
    assert not items()
    assert client.post(ACK, json=renewed, headers=current).status_code == 200
    assert len(items()) == 1
    replay = send(client, current, channel, rid=rid)
    assert "delivery_receipt" not in replay
    assert replay["turn_id"] == original["turn_id"]


@pytest.mark.parametrize("target", [None, CHAR])
def test_flag_rollback_revokes_previous_offer_without_logging_it(mounted, monkeypatch, target):
    import asyncio
    from admin.routers import settings_feature_flags as flags
    from core import config_loader, session_scope
    client, conf, _ = mounted
    headers = grant(client, "mobile-fixture")
    result = send(client, headers, "mobile")
    ticket = result["delivery_receipt"]
    assert ticket["proof"] not in repr(session_scope._REQUESTS)
    assert ticket["proof"] not in repr(session_scope._TRACE)
    monkeypatch.setattr(flags, "read_config_file", lambda path: conf)
    monkeypatch.setattr(flags, "write_config_file", lambda path, cfg: None)
    monkeypatch.setattr(config_loader, "reload_config", lambda: None)

    async def snapshot(**kw):
        return {}

    monkeypatch.setattr(flags, "get_feature_flags", snapshot)
    for enabled in (False, True):
        body = flags.FeatureFlagsUpdate(flags={c.FLAG: enabled}, char_id=target)
        asyncio.run(flags.update_feature_flags(body, auth=None))
        assert c.eligible(UID, CHAR) is enabled
        assert client.post(ACK, json=ticket, headers=headers).status_code == 409
    assert not items()
    recovered = send(client, headers, "mobile", rid=result["request_id"])
    assert recovered["delivery_receipt"]["proof"] != ticket["proof"]
    assert client.post(ACK, json=ticket, headers=headers).status_code == 409
    assert client.post(ACK, json=recovered["delivery_receipt"], headers=headers).status_code == 200
    assert len(items()) == 1
