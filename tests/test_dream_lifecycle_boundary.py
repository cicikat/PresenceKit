"""PK-12: fake only model/delivery edges, exercise real ASGI, state and log."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from fastapi import FastAPI
import httpx
import pytest

from admin.character_dependencies import require_character_reader
from admin.routers.dream import router
from core.character_session import CharacterSession
from core.dream import dream_state as ds, dream_log, reality_continuation as rc, exit_observability as obs
from core.turn_sink import TurnResult
from tests.fixtures.public_assets import TEST_CHAR_ID as CHAR, install_public_character_cards

UID = "owner_dream_boundary"


@pytest.fixture
def rig(sandbox, monkeypatch):
    install_public_character_cards(sandbox)
    pipeline = SimpleNamespace(
        character_state=CharacterSession(MagicMock(), None, CHAR),
        context=SimpleNamespace(fetch=AsyncMock(return_value={})),
        build_prompt=MagicMock(return_value=([], {})),
        generation=SimpleNamespace(run_llm=AsyncMock(return_value="fiction")),
        effects=object(),
    )
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_character_reader] = lambda: lambda: pipeline.character_state
    for route in router.routes:
        for dep in route.dependant.dependencies:
            if hasattr(dep.call, "_required_scopes"):
                app.dependency_overrides[dep.call] = lambda: True
    monkeypatch.setattr("core.pipeline_registry.get", lambda: pipeline)
    monkeypatch.setattr("admin.routers.dream_common._owner_uid", lambda: UID)
    monkeypatch.setattr("core.dream.dream_context.build_snapshot", AsyncMock(return_value={}))
    monkeypatch.setattr("core.dream.dream_prompt.build_dream_prompt", lambda **kw: [])
    monkeypatch.setattr("core.dream.dream_pipeline._generate_summary_bg", AsyncMock())
    monkeypatch.setattr("core.dream.dream_pipeline._load_presets_text", lambda *_: ("", "ok"))
    model, push = AsyncMock(return_value="fiction"), AsyncMock()
    monkeypatch.setattr("core.llm_client.chat", model)
    monkeypatch.setattr("channels.ui_push.pseudo_stream_push", push)
    return SimpleNamespace(
        client=httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture"),
        pl=pipeline, model=model, push=push,
    )


async def enter(client):
    result = await client.post("/dream/enter", json={})
    assert result.status_code == 200, result.text
    return result.json()["dream_id"]


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["ordinary", "accept", "retained", "empty", "switch", "resume"])
async def test_late_results_have_no_authority_over_next_session(rig, monkeypatch, kind):
    """Neither normal, accepted nor failed retention responses may resurrect old state."""
    from core.dream import session_control
    monkeypatch.setattr(session_control, "time", SimpleNamespace(time=lambda: 1700000000))
    invoked, release = asyncio.Event(), asyncio.Event()

    async def stalled(*args, **kwargs):
        invoked.set()
        await release.wait()
        if kind == "empty":
            return None
        if kind == "accept":
            return 'fiction\n<dream_control>{"exit":"accept"}</dream_control>'
        return "fiction"

    async with rig.client as client:
        old = await enter(client)
        token = {"dream_id": old}
        if kind in ("retained", "empty", "resume"):
            monkeypatch.setattr("core.dream.dream_pipeline._should_retain", lambda _: True)
            monkeypatch.setattr("core.dream.dream_pipeline._generate_retention_line", stalled)
            request = client.post("/dream/wake", json=token)
        else:
            rig.model.side_effect = stalled
            request = client.post("/dream/chat", json={**token, "message": "我要醒"})
        task = asyncio.create_task(request)
        await asyncio.wait_for(invoked.wait(), 4)
        if kind == "switch":
            rig.pl.character_state.active_character_id = "fixture_other"
        elif kind == "resume":
            resumed = await client.post("/dream/resume", json=token)
            assert resumed.json()["resumed"]
        else:
            if kind == "accept":
                closed = await asyncio.wait_for(client.post("/dream/chat", json={"message": "/stop"}), 2)
                assert closed.json()["force_exited"]
            else:
                closed = await asyncio.wait_for(client.post("/dream/exit"), 2)
                assert closed.json()["exited"]
            assert await enter(client) != old
            for route in ("exit", "resume", "wake", "chat"):
                denied = await client.post("/dream/" + route, json={**token, "message": "stale"})
                assert denied.status_code == 409, (route, denied.text)
        before = ds.read_state(UID)
        release.set()
        assert (await asyncio.wait_for(task, 4)).status_code == 409
        assert before == ds.read_state(UID)
        assert not dream_log.read_current(UID, char_id=CHAR)
        rig.push.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("message", ["/stop", "我要醒"])
async def test_archive_error_retry_preserves_legacy_transcript(rig, monkeypatch, message):
    """Missing IDs still work, but /stop or accepted close must not fabricate success."""
    async with rig.client as client:
        did = await enter(client)
        assert (await client.post("/dream/chat", json={"message": "legacy"})).status_code == 200
        assert rig.push.await_args.kwargs["char_id"] == CHAR
        rig.push.reset_mock()
        rig.model.return_value = 'fixture\n<dream_control>{"exit":"accept"}</dream_control>'
        with monkeypatch.context() as m:
            m.setattr(dream_log, "archive_current", lambda *args, **kwargs: False)
            failed = await client.post("/dream/chat", json={"message": message})
            assert failed.status_code == 409 and failed.json()["detail"] == "dream_archive_failed"
            assert ds.read_state(UID)["status"] == "DREAM_CLOSING"
            rig.push.assert_not_awaited()
            assert len(dream_log.read_current(UID, char_id=CHAR)) >= 2
        assert (await client.post("/dream/exit", json={"dream_id": did})).json()["exited"]
        assert not dream_log.read_current(UID, char_id=CHAR)


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["empty", "partial", "raised", "missing", "restart", "role"])
async def test_continuation_receipts_are_not_client_acks(rig, monkeypatch, outcome):
    """No memory replay on failed/unknown delivery; restart only before sink handoff."""
    did = "dream_owner_1690000000"
    ds.write_state(UID, dict(status="REALITY_AFTERGLOW", last_dream_id=did, char_id=CHAR))
    sink = AsyncMock(return_value=TurnResult("t", True, ["desktop"] if outcome == "partial" else [],
                                              fanout_failures={"mobile": "failed"}))
    if outcome == "raised":
        sink.side_effect = TimeoutError()
    elif outcome == "missing":
        sink.return_value = None
    elif outcome == "role":
        async def switch(*args, **kwargs):
            rig.pl.character_state.active_character_id = "fixture_other"
            return "fiction"
        rig.pl.generation.run_llm.side_effect = switch
    monkeypatch.setattr("core.turn_sink.record_assistant_turn", sink)
    if outcome == "restart":
        obs.record(UID, did, char_id=CHAR, delivery_kind=obs.DELIVERY_CONTINUATION,
                   lifecycle="pending", reason_code="continuation_queued")
        assert await rc.recover_pending() == 1
    else:
        assert rc.enqueue(UID, did, char_id=CHAR)
    await rc._tasks[UID, did]
    result = obs.get_record(did, char_id=CHAR, delivery_kind=obs.DELIVERY_CONTINUATION)
    if outcome == "partial":
        assert result["lifecycle"] == "sent" and result["delivery_status"] == "accepted"
        assert ds.read_state(UID)["last_greeted_dream_id"] == did
    else:
        assert not ds.read_state(UID).get("last_greeted_dream_id")
        if outcome == "role":
            assert result["lifecycle"] == "cancelled"
        elif outcome in ("raised", "missing"):
            assert result["delivery_status"] == "outcome_unknown"
        else:
            assert result["delivery_status"] == "failed" and result["written_to_memory"]
    assert not rc.enqueue(UID, did, char_id=CHAR)
    assert await rc.recover_pending() == 0
    assert sink.await_count == (0 if outcome == "role" else 1)


@pytest.mark.asyncio
async def test_role_switch_does_not_rebind_dream(rig, monkeypatch):
    """Reality B may keep viewing an A dream, but cannot address it as B."""
    async with rig.client as client:
        did = await enter(client)
        rig.pl.character_state.active_character_id = "fixture_other"
        monkeypatch.setattr("core.character_loader.load", lambda cid: SimpleNamespace(name=cid))
        invalid = await client.post("/dream/chat", json={"message": "wrong", "char_id": "fixture_other"})
        assert invalid.status_code == 409
        rig.model.assert_not_awaited()
        valid = await client.post("/dream/chat", json={"message": "same dream", "char_id": CHAR, "dream_id": did})
        assert valid.status_code == 200
        assert rig.model.await_args.kwargs["char_id"] == rig.push.await_args.kwargs["char_id"] == CHAR
        assert not dream_log.read_current(UID, char_id="fixture_other")
        assert (await client.post("/dream/exit")).json()["exited"]


@pytest.mark.asyncio
async def test_stream_stops_before_reentry_can_receive_old_content(rig, monkeypatch):
    """An accepted exit with an interrupted animation must not schedule a stale continuation."""
    queue = MagicMock()
    monkeypatch.setattr(rc, "enqueue", queue)
    async with rig.client as client:
        await enter(client)
        rig.model.return_value = 'fiction\n<dream_control>{"exit":"accept"}</dream_control>'

        async def switched(*args, still_current, **kwargs):
            assert still_current()
            await enter(client)
            assert not still_current()

        rig.push.side_effect = switched
        assert (await client.post("/dream/chat", json={"message": "我要醒"})).status_code == 409
        rig.push.assert_awaited_once()
        queue.assert_not_called()
        assert ds.read_state(UID)["status"] == "DREAM_ACTIVE"


@pytest.mark.asyncio
async def test_group_snapshot_wait_cannot_bypass_solo_retention(sandbox, monkeypatch):
    """The second group fence must see a solo retention opened while it awaited a snapshot."""
    from admin.routers import group_dream
    from core.stage.store import create_stage
    from core.stage.dream_state import is_active
    from tests.fixtures.public_assets import TEST_PEER_CHAR_ID
    from fastapi import HTTPException

    group = "group_fence"
    create_stage(group, UID, [CHAR, TEST_PEER_CHAR_ID], domain="reality")

    async def snapshot(*args):
        ds.write_state(UID, {"status": "DREAM_EXIT_REQUESTED", "dream_id": "pinned", "char_id": CHAR})
        return {}

    monkeypatch.setattr(group_dream, "_build_per_char_snapshots", snapshot)
    with pytest.raises(HTTPException) as exc:
        await group_dream.group_dream_enter(group, {})
    assert exc.value.detail["code"] == "SOLO_DREAM_ACTIVE"
    assert not is_active(group)
    assert ds.get_reality_guard_status(UID) == ds.DreamGuardStatus.BLOCK_ACTIVE
