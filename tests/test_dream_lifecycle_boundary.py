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
async def rig(sandbox, monkeypatch):
    # A contended asyncio.Lock belongs to the test's event loop.
    from core import conversation_gate
    from core.dream import initiative as jobs
    monkeypatch.setitem(conversation_gate._conversation_locks, UID, asyncio.Lock())
    monkeypatch.setattr(jobs, "_openings", {})
    monkeypatch.setattr(jobs, "_drafts", {})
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
    # Keep autonomous calls observable independently of player-triggered turns.
    initiative = AsyncMock(return_value="窗外传来雨声。")
    monkeypatch.setattr("core.dream.initiative.ask", initiative)
    monkeypatch.setattr("core.llm_client.chat", model)
    monkeypatch.setattr("channels.ui_push.pseudo_stream_push", push)
    yield SimpleNamespace(
        app=app, client=httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture"),
        pl=pipeline, model=model, push=push, initiative=initiative,
    )
    pending = list(jobs._openings.values()) + [slot["task"] for slot in jobs._drafts.values()]
    for job in pending:
        job.cancel()
    await asyncio.gather(*pending, return_exceptions=True)


async def enter(client):
    result = await client.post("/dream/enter", json={})
    assert result.status_code == 200, result.text
    return result.json()["dream_id"]


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["ordinary", "accept", "retained", "empty", "switch", "resume", "reload"])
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
        if kind == "reload":
            rig.pl.character_state.character = SimpleNamespace(name="same_role_new_card")
        elif kind == "switch":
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
            allow_next = asyncio.Event()
            async def next_opening(*args, **kwargs):
                await allow_next.wait()
                return "新的雨声。"
            rig.initiative.side_effect = next_opening
            assert await enter(client) != old
            for route in ("exit", "resume", "wake", "chat"):
                denied = await client.post("/dream/" + route, json={**token, "message": "stale"})
                assert denied.status_code == 409, (route, denied.text)
        before = ds.read_state(UID)
        release.set()
        assert (await asyncio.wait_for(task, 4)).status_code == 409
        assert before == ds.read_state(UID)
        if before["dream_id"] != old:
            assert not dream_log.read_current(UID, char_id=CHAR)
            allow_next.set()
            from core.dream import initiative
            await initiative._openings[UID, before["dream_id"]]
            expected = "新的雨声。"
        else:
            expected = "窗外传来雨声。"
        rows = dream_log.read_current(UID, char_id=CHAR)
        assert len(rows) == 1 and rows[0]["opening"] and rows[0]["content"] == expected
        assert rows[0]["dream_id"] == before["dream_id"]
        rig.push.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("message", ["/stop", "我要醒"])
async def test_archive_error_retry_preserves_legacy_transcript(rig, monkeypatch, message):
    """Missing IDs still work, but /stop or accepted close must not fabricate success."""
    async with rig.client as client:
        did = await enter(client)
        assert (await client.post("/dream/chat", json={"message": "legacy"})).status_code == 200
        rig.push.assert_not_awaited()
        assert ds.read_state(UID)["char_id"] == CHAR
        assert dream_log.read_current(UID, char_id=CHAR)[-1]["msg_id"]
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
        monkeypatch.setattr("core.character_context.selected_character_id_or_none", lambda: CHAR)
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
    """Reality B cannot submit an old A request. Returning to A restores access."""
    async with rig.client as client:
        did = await enter(client)
        rig.pl.character_state.active_character_id = "fixture_other"
        monkeypatch.setattr("core.character_loader.load", lambda cid: SimpleNamespace(name=cid))
        invalid = await client.post("/dream/chat", json={"message": "wrong", "char_id": "fixture_other"})
        assert invalid.status_code == 409
        rig.model.assert_not_awaited()
        original = {"message": "same dream", "char_id": CHAR, "dream_id": did}
        assert (await client.post("/dream/chat", json=original)).status_code == 409
        rig.model.assert_not_awaited()
        for route in ("wake", "resume"):
            assert (await client.post("/dream/" + route, json={"dream_id": did})).status_code == 409
        rig.pl.character_state.active_character_id = CHAR
        valid = await client.post("/dream/chat", json=original)
        assert valid.status_code == 200
        assert rig.model.await_args.kwargs["char_id"] == CHAR
        assert dream_log.read_current(UID, char_id=CHAR)[-1]["msg_id"] == valid.json()["msg_id"]
        rig.push.assert_not_awaited()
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

        async def switched(*args, **kwargs):
            yield "fiction"
            await client.post("/dream/exit")
            await enter(client)
            yield "stale"

        stream = AsyncMock()
        monkeypatch.setattr("channels.ui_push.any_connected", lambda: True)
        monkeypatch.setattr("channels.ui_push.push_stream_delta", stream)
        monkeypatch.setattr("core.llm_client.chat_stream", switched)
        assert (await client.post("/dream/chat", json={"message": "我要醒"})).status_code == 409
        assert [call.args[1] for call in stream.await_args_list] == ["fiction"]
        rig.push.assert_not_awaited()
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


@pytest.mark.asyncio
@pytest.mark.parametrize("soft", [True, False])
async def test_fork_from_visible_archive_restores_only_selected_prefix(rig, sandbox, monkeypatch, soft):
    """A fork is a separate dream, never a rewrite, new Reality snapshot or outgoing greeting."""
    from core.dream import branching, dream_context, dream_pipeline
    from core.scheduler.triggers import dream_exit
    from core import config_loader

    config = dict(config_loader.get_config())
    config["dream"] = {**config.get("dream", {}), "branching_enabled": True}
    monkeypatch.setattr(config_loader, "get_config", lambda: config)
    rig.pl.character_state.character = SimpleNamespace(name="Fixture", system_prompt="role A")
    prompts = []

    def capture(**kwargs):
        prompts.append(kwargs)
        return []

    monkeypatch.setattr("core.dream.dream_prompt.build_dream_prompt", capture)
    dream_context.build_snapshot.return_value = {"recent_reality_context": "PRIVATE_SNAPSHOT"}
    async with rig.client as client:
        did = await enter(client)
        for text in ("opening", "future"):
            assert (await client.post("/dream/chat", json={"message": text})).status_code == 200
        await client.post("/dream/exit")
        await asyncio.sleep(0)
        dream_pipeline._generate_summary_bg.reset_mock()
        dream_context.build_snapshot.reset_mock()
        archive = sandbox.dreams_archive_dir(char_id=CHAR) / f"dream_{did}.jsonl"
        original = archive.read_bytes()
        assert b"PRIVATE_SNAPSHOT" not in original and b"role A" not in original
        page = await client.get("/dream/archive/" + did)
        assert page.status_code == 200 and page.json()["branchable_turns"] == [1, 2]
        assert "branch_point" not in page.text
        spec = {"fork": {"dream_id": did, "turn": 1}}
        for value in (0, -1, True, "1", 3):
            invalid = await client.post("/dream/enter", json={"fork": {"dream_id": did, "turn": value}})
            assert invalid.status_code in (409, 422)
        with monkeypatch.context() as m:
            m.setattr("admin.routers.dream_common._owner_uid", lambda: "not_the_owner")
            assert (await client.post("/dream/enter", json=spec)).status_code == 409
        rig.pl.character_state.character.system_prompt = "changed"
        assert (await client.post("/dream/enter", json=spec)).status_code == 409
        rig.pl.character_state.character.system_prompt = "role A"
        fork = await client.post("/dream/enter", json=spec)
        assert fork.status_code == 200, fork.text
        fresh = fork.json()["dream_id"]
        assert fresh != did and fork.json()["branch_from"] == spec["fork"]
        assert (await client.post("/dream/enter", json=spec)).status_code == 409
        assert ds.read_state(UID)["context_snapshot"] == {}
        dream_context.build_snapshot.assert_not_called()
        config["dream"]["branching_enabled"] = False  # rollback must not leak an in-flight fork
        if soft:
            rig.model.return_value = 'end\n<dream_control>{"exit":"accept"}</dream_control>'
        reply = await client.post("/dream/chat", json={"dream_id": fresh, "message": "我要醒" if soft else "branch"})
        assert reply.status_code == 200 and not reply.json()["continuation_eligible"]
        assert [r["content"] for r in prompts[-1]["dream_history"]] == ["窗外传来雨声。", "opening", "fiction"]
        if not soft:
            hard = await client.post("/dream/exit", json={"dream_id": fresh})
            assert hard.json()["archive_only"]
        await asyncio.sleep(0)
        assert ds.read_state(UID)["status"] == "REALITY_CHAT"
        assert not rc.enqueue(UID, fresh, char_id=CHAR)
        assert dream_exit.propose({"uid": UID, "char_id": CHAR}) is None
        assert not obs.get_record(fresh, char_id=CHAR)
        dream_pipeline._generate_summary_bg.assert_not_called()
        assert original == archive.read_bytes()
        result = await client.get("/dream/archive/" + fresh)
        assert result.status_code == 200 and len(result.json()["messages"]) == 5
        assert "future" not in result.text
        assert not branching.enabled()


@pytest.mark.asyncio
async def test_default_off_keeps_legacy_archive_read_only(rig, monkeypatch):
    """No extra capability is advertised or inferred for archives without checkpoints."""
    from core.dream import branching
    async with rig.client as client:
        assert not branching.enabled()
        did = await enter(client)
        await client.post("/dream/chat", json={"message": "legacy"})
        await client.post("/dream/exit")
        spec = {"fork": {"dream_id": did, "turn": 1}}
        assert "branchable_turns" not in (await client.get("/dream/archive/" + did)).json()
        assert (await client.post("/dream/enter", json=spec)).json()["detail"] == "dream_branch_disabled"
        monkeypatch.setattr(branching, "enabled", lambda: True)
        assert (await client.get("/dream/archive/" + did)).json()["branchable_turns"] == []
        assert (await client.post("/dream/enter", json=spec)).status_code == 409

@pytest.mark.asyncio
async def test_station_choices_and_fork(rig, sandbox, monkeypatch):
    """Only one send per card. A fork restores that turn's inventory, never later changes."""
    from core import config_loader
    from core.dream.archive_reader import query
    from tests.test_world_cast import plan
    config = dict(config_loader.get_config())
    config["dream"] = {**config.get("dream", {}), "branching_enabled": True}
    monkeypatch.setattr(config_loader, "get_config", lambda: config)
    rig.pl.character_state.character = SimpleNamespace(name="Fixture", system_prompt="role A")

    def action(card, name):
        return {"dream_id": card["dream_id"], "choice": {"id": name, "turn": card["turn"], "token": card["token"]}}

    async with rig.client as client:
        url = "/dream/world-casts"
        draft = plan()
        rev = (await client.post(url, json={"plan": draft})).json()["revision"]
        world = (await client.post(url, json={"plan": draft, "confirm": rev})).json()["world"]
        cast = {"world": world, "opening": draft["entries"][1]["ref"]}
        entered = (await client.post("/dream/enter", json={"cast": cast})).json()
        did = entered["dream_id"]
        assert entered["scene_card"]["turn"] == 0
        async def chat(payload):
            return await client.post("/dream/chat", json=payload)
        first = (await chat({"message": "自由发言"})).json()["scene_card"]
        assert first["turn"] == 1
        for name in ("ask", "invent"):
            assert (await chat(action(first, name))).status_code == 409
        # Invalid or expired controls must never mutate inventory or invoke the model.
        for extra in ({"url": "invalid"}, {"token": "0" * 81}, {"turn": True}):
            invalid = action(first, "mark")
            invalid["choice"].update(extra)
            assert (await chat(invalid)).status_code == 409
        with monkeypatch.context() as patch:
            patch.setattr("core.dream.scene_cards.time", SimpleNamespace(time=lambda: int(first["token"].split(".")[0])))
            assert (await chat(action(first, "mark"))).status_code == 409
        rig.pl.character_state.active_character_id = "fixture_other"
        assert (await chat(action(first, "mark"))).status_code == 409
        rig.pl.character_state.active_character_id = CHAR
        marked = (await chat(action(first, "mark"))).json()["scene_card"]
        assert marked["status"][:1] == [{"label": "书签", "value": "已标记"}]
        assert marked["presentation"] == "journal-v1"
        assert not marked["location"] and "站台" not in str(marked["choices"])
        assert (await chat(action(first, "mark"))).status_code == 409
        assert rig.model.await_count == 1
        sent = action(marked, "go")
        assert (await chat(sent)).json()["scene_card"]["turn"] == 2
        assert (await chat(sent)).status_code == 409
        assert rig.model.await_count == 2
        await client.post("/dream/exit")
        archive = sandbox.dreams_archive_dir(char_id=CHAR) / f"dream_{did}.jsonl"
        before = archive.read_bytes()
        assert first["token"].encode() not in before
        page = (await client.get("/dream/archive/" + did)).json()
        assert page["branchable_turns"] == [1, 2]
        assert page["messages"][-1]["scene_view"]["status"][0]["value"] == "已标记"
        fork = (await client.post("/dream/enter", json={"fork": {"dream_id": did, "turn": 1}})).json()
        assert fork["scene_card"]["status"][0]["value"] == "无"
        assert (await chat(sent)).status_code == 409
        assert (await chat({"message": "另一条路"})).status_code == 200
        await client.post("/dream/exit")
        assert archive.read_bytes() == before
        assert not query(UID, CHAR, keyword="另一条路")["items"]
