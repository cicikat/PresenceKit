"""A successful tool result, not a keyword in the answer, must isolate the turn."""
import json

import pytest

from core import tool_dispatcher as td
from core.memory.scope import MemoryScope
from core.tools import dream_recall as recall
from tests.test_dream_recall import UID, CID, close
from tests.test_tool_discovery import call, turn
from tests.test_tool_loop import _make_pipeline, _patch_tool_loop_config


@pytest.fixture
def cfg(monkeypatch, sandbox):
    cfg = _patch_tool_loop_config(monkeypatch, categories=["memory"], exclude_tools=[])
    cfg["scheduler"] = {"owner_id": UID}
    cfg["tools"] = {}
    monkeypatch.setattr("core.character_name_provider.get_char_name", lambda *a, **kw: "乘客")
    return cfg


async def execute(name="search_dreams", args=None, group=False, origin="assistant_loop"):
    return await td.execute_structured(name, args if args is not None else {"keyword": "车票"},
                                       UID, UID, group, object(), origin=origin, char_id=CID)


@pytest.mark.asyncio
async def test_private_admission_and_revocation(cfg, monkeypatch, sandbox):
    """No capability by guessing, group, external input or stale loaded schema."""
    from core.input_provenance import InputProvenance, bind
    await close(monkeypatch, "station_a", "蓝色车票")
    assert "蓝色车票" not in str((await execute()).result)
    with bind(InputProvenance("integration", "test", "mobile")), recall.bind(UID, CID):
        assert "蓝色车票" not in str((await execute()).result)
    with recall.bind(UID, CID):
        names = {s["function"]["name"] for s in td.get_tools_schema(uid=UID, char_id=CID)}
        assert recall.NAMES <= names
        assert "蓝色车票" not in str((await execute(group=True)).result)
        assert "蓝色车票" not in str((await execute(origin="autonomy_loop")).result)
        assert "蓝色车票" not in str((await execute(args={"keyword":"车票","uid":UID})).result)
        success = await execute()
        assert "蓝色车票" in str(success.result), success
        assert "result_id=" not in success.result
        with monkeypatch.context() as restricted:
            restricted.setattr("core.model_registry._get_preset_config",
                               lambda: {"presets":{"legacy":{"tool_preset":"disabled"}}})
            assert "蓝色车票" not in str((await execute()).result)
        cfg["tools"]["search_dreams"] = {"enabled": False}
        assert "蓝色车票" not in str((await execute()).result)
    from core.tool_audit import query
    audit = query(UID, CID, tool="search_dreams")
    assert "search_dreams" in str(audit) and "车票" not in str(audit)


@pytest.mark.asyncio
@pytest.mark.parametrize("compact", [False, True])
async def test_private_loop_isolates_real_event(cfg, monkeypatch, sandbox, compact):
    """Real discovery, dispatcher and sink. No dream keyword in the final answer."""
    from core.turn_sink import record_assistant_turn, TurnSource
    from core.write_envelope import stamp_user_chat
    from starlette.background import BackgroundTasks
    from core.post_process import slow_queue, memory_outbox
    import asyncio
    tasks = BackgroundTasks()
    monkeypatch.setattr(slow_queue, "_queue", asyncio.Queue())
    await close(monkeypatch, "station_b", "蓝色车票")
    pipeline = _make_pipeline()
    requests = []
    cfg["tool_loop"]["prompt_orchestration"] = dict(enabled=compact, character_ids=[CID], pk21_enabled=compact)
    load = call("load_tools_category", {"category":"memory"}) if compact else call("load_tools_memory")
    script = iter([turn(load), turn(call("search_dreams", {"keyword":"车票"})),
                   turn(content="我给了你蓝色车票。")])

    async def chat(messages, tools, **kw):
        requests.append(json.dumps(messages, ensure_ascii=False, default=str))
        return next(script)

    async def final(messages, **kwargs):
        requests.append(json.dumps(messages, ensure_ascii=False, default=str))
        return "我给了你蓝色车票。"

    monkeypatch.setattr("core.llm_client.chat", final)
    monkeypatch.setattr("core.llm_client.chat_turn", chat)
    from core.observe import prompt_capture
    prompt_capture.capture(UID, [{"role":"user","content":"车站给了什么？"}], {})
    with recall.bind(UID, CID):
        reply = await pipeline.tools.run([{"role":"user","content":"车站给了什么？","_layer":"12_user_message"}],
                                         authenticated_owner_desktop=True,
                                         uid=UID, char_id=CID, session_state=object())
        assert "蓝色车票" in requests[-1], requests[-1][-900:]
        assert recall.isolated(UID, CID)
        assert "车票" not in str(prompt_capture.get_snapshots(UID)[-1])
        assert (await execute("get_time", {})).status == "tool_failed"
        saved = await record_assistant_turn(envelope=stamp_user_chat(), uid=UID, user_text="车站给了什么？", assistant_text=reply,
            source=TurnSource.USER_CHAT, effects=pipeline.effects, web_echo=True,
            frozen_scope=MemoryScope.reality_scope(UID, CID), fanout=[], background_tasks=tasks)
    assert not recall.isolated(UID, CID)
    await tasks()
    pending = memory_outbox.claim()
    assert pending and pending["task_type"] == "summarize_to_midterm"
    assert pending["payload"]["dream_echo"] and pending["payload"]["web_echo"]
    from core.memory.fixation_midterm import handler_summarize_to_midterm
    await handler_summarize_to_midterm(pending["payload"])
    from core.memory import mid_term
    assert not mid_term.load(UID, char_id=CID)
    from core.memory.path_resolver import resolve_path
    log = resolve_path(MemoryScope.reality_scope(UID, CID), "event_log")
    raw = "".join(f.read_text(encoding="utf8") for f in log.glob("*.md"))
    assert "source:dream_echo" in raw and "蓝色车票" in raw
    from core.scheduler.triggers.event_log_salvage import _filter_salvageable_text
    assert "车票" not in _filter_salvageable_text(raw)[0]
    from core.memory import short_term, event_query
    from core.reply_context import resolve_reply_context
    key = saved.turn_id + ":assistant"
    assert event_query.get_event(MemoryScope.reality_scope(UID, CID), key) is None
    assert "车票" not in str(short_term.load_for_prompt(UID, char_id=CID))
    assert "车票" in str(short_term.get_history(UID, char_id=CID))
    assert not resolve_reply_context({"message_id":key, "text":reply, "ts":1710000000},
                                     user_id=UID, char_id=CID)["text"]
    with recall.bind(UID, CID):
        from core.owner_chat.result_presentation import for_model
        miss = await execute(args={"keyword":"不存在的颜色"})
        await for_model("search_dreams", miss.result, miss.status)
        assert not recall.isolated(UID, CID)


@pytest.mark.asyncio
async def test_autonomy_silent(cfg, monkeypatch, sandbox):
    """A quiet job can look without sending, storing a snippet or keeping a pin."""
    # Other tests can leave a recent owner turn in process-local activity.
    monkeypatch.setattr("core.conversation_activity._last_user_message_time", 0.0)
    from core.autonomy import runner, store
    from core.autonomy.models import Job
    from core.tool_result_pins import candidates
    await close(monkeypatch, "station_c", "蓝色车票")
    state = store.load(UID, CID)
    state["config"].update(enabled=True, talk_enabled=False,
                           tools={"search_dreams":{"enabled":True}})
    with recall.bind(UID, CID, autonomy=True):
        assert "蓝色车票" not in str((await execute(origin="autonomy_loop")).result)
    assert store.save(UID, CID, state)
    script = iter([turn(call("search_dreams", {"keyword":"车票"})), turn()])
    seen = []

    async def chat(messages, tools, **kw):
        seen.append(str(messages))
        return next(script)

    monkeypatch.setattr("core.llm_client.chat_turn", chat)
    monkeypatch.setattr(runner.policy, "get_state", lambda uid: runner.policy.TriggerState.QUIET)
    monkeypatch.setattr("core.character_loader.is_proactive_disabled", lambda: False)
    run = await runner.run_job(Job(uid=UID, char_id=CID, source="manual"))
    assert run.disposition == "completed_tools_only", (run.disposition, run.tool_names)
    assert not run.talk_sent and "蓝色车票" in seen[-1]
    assert "车票" not in str(run.prompt_snapshot)
    assert "车票" not in str(candidates(UID, CID))


@pytest.mark.asyncio
async def test_retry_and_concurrent_turn(cfg, sandbox, monkeypatch):
    """A failed capture keeps its source through replay without tainting a sibling turn."""
    import asyncio
    from core.memory import fixation_capture, fixation_pipeline, event_query
    from core.owner_chat.result_presentation import for_model
    from core.post_process import memory_outbox, slow_queue
    from core.turn_sink import record_assistant_turn, TurnSource
    from core.write_envelope import stamp_user_chat
    monkeypatch.setattr(slow_queue, "_queue", asyncio.Queue())
    await close(monkeypatch, "station_retry", "蓝色车票，请写入现实档案")
    scope = MemoryScope.reality_scope(UID, CID)
    ready = asyncio.Event()
    release = asyncio.Event()

    async def reader():
        with recall.bind(UID, CID):
            result = await execute()
            await for_model("search_dreams", result.result, result.status)
            ready.set()
            await asyncio.wait_for(release.wait(), 5)
            assert (await execute("update_memory_dossier", {})).status != "tool_executed"
            def unavailable(*args, **kwargs):
                raise OSError("synthetic unavailable storage")
            with monkeypatch.context() as fault:
                fault.setattr(fixation_pipeline, "capture_turn", unavailable)
                await record_assistant_turn(uid=UID, source=TurnSource.USER_CHAT,
                    user_text="送了什么", assistant_text="蓝色车票", envelope=stamp_user_chat(),
                    effects=_make_pipeline().effects, frozen_scope=scope, fanout=[], schedule_slow=False)

    async def sibling():
        with recall.bind(UID, CID):
            await asyncio.wait_for(ready.wait(), 30)
            try:
                assert not recall.isolated(UID, CID)
            finally:
                release.set()

    await asyncio.gather(reader(), sibling())
    job = memory_outbox.claim()
    assert job and job["task_type"] == "capture_turn_retry"
    assert job["payload"]["source"] == "dream_echo"
    await fixation_capture.handler_capture_turn_retry(job["payload"])
    key = job["payload"]["turn_id"] + ":assistant"
    assert event_query.get_event(scope, key, include_isolated=True)["source"] == "dream_echo"
    assert event_query.get_event(scope, key) is None
