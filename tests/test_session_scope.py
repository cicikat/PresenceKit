from __future__ import annotations

from core.owner_chat.service import run_owner_chat_turn
import asyncio
from types import SimpleNamespace

import pytest


@pytest.fixture(autouse=True)
def _reset():
    from core import session_scope

    session_scope.reset_for_tests()
    yield
    session_scope.reset_for_tests()


def _grant(monkeypatch, *, label="desktop-token", char_id="character_a"):
    from core import session_scope

    monkeypatch.setattr(session_scope, "_owner_id", lambda: "owner")
    monkeypatch.setattr(session_scope, "_validate_character", lambda value: str(value))
    return session_scope.create_session(token_label=label, char_id=char_id)


@pytest.mark.asyncio
async def test_real_unicode_session_identity_replay_and_revocation(tmp_path, monkeypatch):
    """Real registry/loader admission preserves Unicode grants and isolates late retries."""
    import json
    from core import session_scope, asset_registry, config_loader, sandbox
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sandbox, "_instance", sandbox.paths_for_installation(tmp_path))
    monkeypatch.setattr(config_loader, "get_config", lambda: {"scheduler": {"owner_id": "fixture_owner"}})
    root = tmp_path / "userdata/characters/cards"
    root.mkdir(parents=True, exist_ok=True)
    for cid in ("fixture_ascii", "角色测试", "Cafe\u0301", "fixture.v1", "fixture_template"):
        (root / f"{cid}.json").write_text(json.dumps({"name": "Display " + cid}), encoding="utf-8")
    monkeypatch.setattr(asset_registry, "_registry", asset_registry.AssetRegistry())
    grants = {cid: session_scope.create_session(token_label="synthetic-token", char_id=cid)
              for cid in ("fixture_ascii", "角色测试", "Cafe\u0301", "fixture.v1")}
    assert {g.char_id for g in grants.values()} == set(grants)
    calls = []
    async def execute():
        calls.append("executed")
        return {"turn_id": "fixture_turn", "reply": "synthetic reply"}
    a, b = grants["fixture_ascii"], grants["角色测试"]
    for grant in (a, b, a):
        _, response = await session_scope.execute_request(grant=grant, request_id="fixture_request", payload={}, executor=execute)
        assert response["char_id"] == grant.char_id
    assert calls == ["executed", "executed"]
    for invalid in ("Display 角色测试", "fixture_template", "missing", "../fixture", "角色测试 "):
        with pytest.raises(session_scope.SessionScopeError):
            session_scope.create_session(token_label="synthetic-token", char_id=invalid)
    with pytest.raises(session_scope.SessionScopeError):
        session_scope.resolve_session(b.session_id, token_label="another-token")
    with pytest.raises(session_scope.SessionScopeError):
        await session_scope.execute_request(grant=b, request_id="请求", payload={}, executor=execute)
    monkeypatch.setattr(config_loader, "get_config", lambda: {"scheduler": {"owner_id": "other_owner"}})
    with pytest.raises(session_scope.SessionScopeError):
        session_scope.resolve_session(b.session_id, token_label="synthetic-token")
    assert calls == ["executed", "executed"]


@pytest.mark.asyncio
async def test_rebinding_same_scope_replays_request_without_second_execution(monkeypatch):
    from core import session_scope
    first = _grant(monkeypatch)
    rebound = _grant(monkeypatch)
    other = _grant(monkeypatch, char_id='character_b')
    assert first.session_id != rebound.session_id
    calls = []
    async def execute():
        calls.append(True)
        return {'turn_id': 'turn-' + str(len(calls)), 'reply': 'ok'}
    await session_scope.execute_request(grant=first, request_id='req_rebind', payload={'message': 'hello'}, executor=execute)
    _, replay = await session_scope.execute_request(grant=rebound, request_id='req_rebind', payload={'message': 'hello'}, executor=execute)
    assert len(calls) == 1
    assert replay['turn_id'] == 'turn-1'
    assert replay['session_id'] == rebound.session_id
    await session_scope.execute_request(grant=other, request_id='req_rebind', payload={'message': 'hello'}, executor=execute)
    assert len(calls) == 2
    with pytest.raises(session_scope.SessionScopeError) as conflict:
        await session_scope.execute_request(grant=rebound, request_id='req_rebind', payload={'message': 'changed'}, executor=execute)
    assert conflict.value.code == 'request_payload_conflict'


@pytest.mark.asyncio
async def test_history_receipt_projection_is_owner_character_scoped_and_bounded(monkeypatch):
    from core import session_scope
    grant = _grant(monkeypatch)
    async def execute():
        return {'turn_id': 'turn', 'reply': 'private'}
    await session_scope.execute_request(grant=grant, request_id='req_fixture', payload={}, executor=execute)
    assert session_scope.completed_requests_for_turns(owner_id='owner', char_id='character_a') == {'turn': 'req_fixture'}
    assert session_scope.completed_requests_for_turns(owner_id='other', char_id='character_a') == {}
    assert session_scope.completed_requests_for_turns(owner_id='owner', char_id='other') == {}
    for row in session_scope._REQUESTS.values():
        row['updated_at'] = 0
    assert session_scope.completed_requests_for_turns(owner_id='owner', char_id='character_a') == {}


def test_session_is_bound_to_token_owner_and_character(monkeypatch):
    from core import session_scope

    grant = _grant(monkeypatch)
    assert session_scope.resolve_session(
        grant.session_id, token_label="desktop-token"
    ).memory_scope.character_id == "character_a"

    with pytest.raises(session_scope.SessionScopeError) as denied:
        session_scope.resolve_session(grant.session_id, token_label="mobile-token")
    assert (denied.value.status_code, denied.value.code) == (403, "character_not_authorized")

    monkeypatch.setattr(session_scope, "_owner_id", lambda: "different-owner")
    with pytest.raises(session_scope.SessionScopeError) as revoked:
        session_scope.resolve_session(grant.session_id, token_label="desktop-token")
    assert (revoked.value.status_code, revoked.value.code) == (403, "character_revoked")


@pytest.mark.asyncio
async def test_request_id_replays_once_and_rejects_payload_conflict(monkeypatch):
    from core import session_scope

    grant = _grant(monkeypatch)
    calls = []

    async def execute():
        calls.append(True)
        return {"reply": "ok", "turn_id": "turn-a", "msg_id": "msg-a"}

    _rid, first = await session_scope.execute_request(
        grant=grant, request_id="request-1", payload={"message": "hello"}, executor=execute,
    )
    _rid, replay = await session_scope.execute_request(
        grant=grant, request_id="request-1", payload={"message": "hello"}, executor=execute,
    )
    assert calls == [True]
    assert replay == first
    assert first["request_id"] == "request-1"
    assert first["session_id"] == grant.session_id
    assert first["char_id"] == "character_a"

    with pytest.raises(session_scope.SessionScopeError) as conflict:
        await session_scope.execute_request(
            grant=grant, request_id="request-1", payload={"message": "changed"}, executor=execute,
        )
    assert (conflict.value.status_code, conflict.value.code) == (409, "request_payload_conflict")


@pytest.mark.asyncio
async def test_concurrent_retry_is_in_flight(monkeypatch):
    from core import session_scope

    grant = _grant(monkeypatch)
    started = asyncio.Event()
    release = asyncio.Event()

    async def execute():
        started.set()
        await release.wait()
        return {"reply": "done"}

    first = asyncio.create_task(session_scope.execute_request(
        grant=grant, request_id="request-2", payload={"message": "hello"}, executor=execute,
    ))
    await started.wait()
    with pytest.raises(session_scope.SessionScopeError) as inflight:
        await session_scope.execute_request(
            grant=grant, request_id="request-2", payload={"message": "hello"}, executor=execute,
        )
    assert (inflight.value.status_code, inflight.value.code) == (202, "in_flight")
    release.set()
    await first


@pytest.mark.asyncio
async def test_cancelled_wait_does_not_cancel_execution_and_retry_replays(monkeypatch):
    from core import session_scope

    grant = _grant(monkeypatch)
    started = asyncio.Event()
    release = asyncio.Event()

    async def execute():
        started.set()
        await release.wait()
        return {"reply": "late", "turn_id": "turn-late"}

    waiter = asyncio.create_task(session_scope.execute_request(
        grant=grant, request_id="request-timeout", payload={"message": "hello"}, executor=execute,
    ))
    await started.wait()
    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter
    with pytest.raises(session_scope.SessionScopeError) as inflight:
        await session_scope.execute_request(
            grant=grant, request_id="request-timeout", payload={"message": "hello"}, executor=execute,
        )
    assert inflight.value.code == "in_flight"
    release.set()
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    _rid, replay = await session_scope.execute_request(
        grant=grant, request_id="request-timeout", payload={"message": "hello"}, executor=execute,
    )
    assert replay["turn_id"] == "turn-late"


def test_two_clients_keep_distinct_character_grants_when_live_active_changes(monkeypatch):
    from core import session_scope

    monkeypatch.setattr(session_scope, "_owner_id", lambda: "owner")
    monkeypatch.setattr(session_scope, "_validate_character", lambda value: str(value))
    desktop = session_scope.create_session(token_label="desktop", char_id="character_a")
    mobile = session_scope.create_session(token_label="mobile", char_id="character_b")
    # No active-character read participates in resolution; a third live role
    # therefore cannot reassign either already-issued grant.
    assert session_scope.resolve_session(desktop.session_id, token_label="desktop").char_id == "character_a"
    assert session_scope.resolve_session(mobile.session_id, token_label="mobile").char_id == "character_b"


@pytest.mark.asyncio
async def test_owner_chat_passes_frozen_character_to_non_stream_llm(monkeypatch):
    from admin.routers import chat
    from core.memory.scope import MemoryScope

    llm_char_ids = []

    class Pipeline:
        effects = property(lambda self: self)
        generation = property(lambda self: self)
        context = property(lambda self: self)
        character = SimpleNamespace(name="Active")

        async def fetch(self, *_args, **_kwargs):
            return {"_scoped_character": SimpleNamespace(name="Scoped")}

        def build_prompt(self, *_args, **_kwargs):
            return [], {}

        async def run_llm(self, _messages, *, char_id=None, is_proactive=False):
            llm_char_ids.append(char_id)
            return "scoped reply"

    scope = MemoryScope.reality_scope("owner", "character_b")
    monkeypatch.setattr("core.pipeline_registry.get", lambda: Pipeline())
    monkeypatch.setattr("core.config_loader.get_config", lambda: {"scheduler": {"owner_id": "owner"}})
    monkeypatch.setattr("core.conversation_activity.mark_user_active", lambda: None)
    monkeypatch.setattr("core.scheduler.state_machine.notify_owner_turn", lambda _uid: None)
    monkeypatch.setattr("core.scheduler.proactive_ledger.record_user_message", lambda _uid: None)
    monkeypatch.setattr("core.tool_dispatcher.tool_loop_active", lambda _uid: False)
    monkeypatch.setattr('core.owner_chat.prepare._probe_and_execute_tools', lambda *_args, **_kwargs: asyncio.sleep(0, result=None))
    monkeypatch.setattr("channels.ui_push.any_connected", lambda: False)
    monkeypatch.setattr("channels.registry.get", lambda _name: None)
    monkeypatch.setattr("core.coplay.session.is_active", lambda *_args, **_kwargs: False)

    async def sink(**_kwargs):
        return SimpleNamespace(
            turn_id="turn-b", msg_id="msg-b", written_to_memory=True,
            artifacts=[], emotion="neutral",
        )

    monkeypatch.setattr("core.turn_sink.record_assistant_turn", sink)
    result = await run_owner_chat_turn(
        "hello", "mobile", live_origin_channel="mobile", frozen_scope=scope,
        request_id="request-b",
    )
    assert llm_char_ids == ["character_b"]
    assert result["char_id"] == "character_b"
    assert result["request_id"] == "request-b"


@pytest.mark.asyncio
async def test_stream_start_carries_frozen_scope_and_request_id(monkeypatch):
    from channels import desktop_ws, device_ws

    desktop_frames = []
    device_frames = []
    monkeypatch.setattr(desktop_ws, "_send_json", lambda payload: asyncio.sleep(0, result=desktop_frames.append(payload) or True))
    monkeypatch.setattr(device_ws, "enqueue_json", lambda payload: device_frames.append(payload) or True)

    await desktop_ws.push_stream_start(
        "msg-1", char_id="character_a", domain="reality", request_id="request-1",
    )
    await device_ws.push_stream_start(
        "msg-1", char_id="character_a", domain="reality", request_id="request-1",
    )
    for frame in (desktop_frames[0], device_frames[0]):
        assert frame["msg_id"] == "msg-1"
        assert frame["char_id"] == "character_a"
        assert frame["domain"] == "reality"
        assert frame["request_id"] == "request-1"


def test_observability_is_metadata_only(monkeypatch):
    from core import session_scope

    _grant(monkeypatch)
    snapshot = session_scope.observability_snapshot()
    assert snapshot["capability"] == "v1"
    assert snapshot["effective"] is True
    assert snapshot["active_sessions"] == 1
    assert "message" not in repr(snapshot).lower()

@pytest.mark.asyncio
async def test_chat_failure_before_side_effects_retries_same_id(monkeypatch):
    from core import session_scope
    grant = _grant(monkeypatch)
    calls = 0
    async def execute():
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("model unavailable")
        return {"reply": "recovered", "turn_id": "retry-turn"}
    args = dict(grant=grant, request_id="safe-retry", payload={"kind": "mobile_chat", "message": "hello"}, executor=execute)
    with pytest.raises(RuntimeError):
        await session_scope.execute_request(**args)
    _, result = await session_scope.execute_request(**args)
    _, replay = await session_scope.execute_request(**args)
    assert result["turn_id"] == replay["turn_id"] == "retry-turn"
    assert calls == 2
    assert any(e["event"] == "request_retry" for e in session_scope.observability_snapshot()["entries"])


@pytest.mark.asyncio
@pytest.mark.parametrize("child_task", [False, True])
async def test_chat_failure_after_side_effect_boundary_never_reexecutes(monkeypatch, child_task):
    from core import session_scope
    grant = _grant(monkeypatch)
    calls = 0
    async def side_effect():
        session_scope.mark_request_side_effects_started()
    async def execute():
        nonlocal calls
        calls += 1
        if child_task:
            await asyncio.create_task(side_effect())
        else:
            await side_effect()
        raise RuntimeError("reply failed after tool")
    args = dict(grant=grant, request_id="unsafe-retry", payload={"kind": "mobile_chat", "message": "hello"}, executor=execute)
    with pytest.raises(RuntimeError):
        await session_scope.execute_request(**args)
    with pytest.raises(session_scope.SessionScopeError) as error:
        await session_scope.execute_request(**args)
    assert error.value.code == "execution_outcome_unknown"
    assert calls == 1


@pytest.mark.asyncio
async def test_safe_failed_retry_still_rejects_changed_payload(monkeypatch):
    from core import session_scope
    grant = _grant(monkeypatch)
    async def execute():
        raise RuntimeError("before execution")
    with pytest.raises(RuntimeError):
        await session_scope.execute_request(grant=grant, request_id="safe-conflict", payload={"kind": "mobile_chat", "message": "one"}, executor=execute)
    with pytest.raises(session_scope.SessionScopeError) as error:
        await session_scope.execute_request(grant=grant, request_id="safe-conflict", payload={"kind": "mobile_chat", "message": "two"}, executor=execute)
    assert error.value.code == "request_payload_conflict"

@pytest.mark.asyncio
async def test_context_failure_stops_sibling_probe_before_retry(monkeypatch):
    from admin.routers import chat
    from core.memory.scope import MemoryScope
    started = asyncio.Event()
    stopped = asyncio.Event()
    class Pipeline:
        effects = property(lambda self: self)
        context = property(lambda self: self)
        character = SimpleNamespace(name="Scoped")
        async def fetch(self, *args, **kwargs):
            await started.wait()
            raise RuntimeError("context unavailable")
    async def probe(*args, **kwargs):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()
    monkeypatch.setattr("core.config_loader.get_config", lambda: {"scheduler": {"owner_id": "owner"}})
    monkeypatch.setattr("core.conversation_activity.mark_user_active", lambda: None)
    monkeypatch.setattr("core.scheduler.state_machine.notify_owner_turn", lambda uid: None)
    monkeypatch.setattr("core.scheduler.proactive_ledger.record_user_message", lambda uid: None)
    monkeypatch.setattr("core.tool_dispatcher.tool_loop_active", lambda uid: False)
    monkeypatch.setattr('core.owner_chat.prepare._probe_and_execute_tools', probe)
    monkeypatch.setattr("core.pipeline_registry.get", lambda: Pipeline())
    with pytest.raises(RuntimeError, match="context unavailable"):
        await run_owner_chat_turn("hello", "mobile",
            frozen_scope=MemoryScope.reality_scope("owner", "character_a"))
    assert stopped.is_set()
