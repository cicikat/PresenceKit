"""PK-18: exercise only synthetic, scoped data and fake transports."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from core import llm_protocol, reality_clock
from core.event_context import EventContext
from core.input_provenance import InputProvenance, bind
from core.memory import episodic_memory, mid_term, short_term
from core.memory.fixation_capture import capture_turn
from core.memory.scope import MemoryScope
from core.memory.session_working_memory import (
    MessageRecord, SessionWorkingMemory, WorkingMemoryStore, store_for_scope,
)
from core.memory.working_recall import render_fused_events
from core.reply_context import render_reply_context
from core.write_envelope import stamp_user_chat
from tests.fixtures.public_assets import TEST_CHAR_ID
from tests.test_fetch_context_lowinfo_gate import (
    chars_tree, registry, _make_pipeline, _write_active, _apply_base_stubs,
)
from tests.test_tool_discovery import harness, turn, call
from tests.test_tool_loop import _patch_tool_loop_config

ZONE = timezone(timedelta(hours=8))
OLD = datetime(2026, 12, 12, 20, 13, tzinfo=ZONE).timestamp()
TEXT = "今天我还在纠结真实感。"
NOW = "今天已经很轻松啦，画条鱼吧"
SESSION = dict(owner_id="u1", character_id=TEST_CHAR_ID, session_id=f"reality:u1:{TEST_CHAR_ID}")


def freeze(monkeypatch, dt, zone="UTC+08:00"):
    cfg = _patch_tool_loop_config(monkeypatch, exclude_tools=[], max_steps=3)
    cfg["chat"] = {"timezone": zone}
    monkeypatch.setattr(reality_clock, "_utc_now", lambda: dt.astimezone(timezone.utc))
    monkeypatch.setattr(episodic_memory, "time", SimpleNamespace(time=dt.timestamp))


@pytest.mark.parametrize("hour,minute,expected", [(23, 59, "几小时前"), (0, 1, "昨天(12-12)"), (1, 0, "昨天(12-12)")])
def test_natural_day_before_elapsed_hours(monkeypatch, hour, minute, expected):
    now = datetime(2026, 12, 12 if hour == 23 else 13, hour, minute, tzinfo=ZONE)
    freeze(monkeypatch, now)
    row = dict(summary=TEXT, occurred_at=OLD, timestamp=now.timestamp())
    assert expected in episodic_memory.format_for_prompt([row], char_name="Fixture")
    assert "时间不详" in episodic_memory.format_for_prompt([{"summary": TEXT}], char_name="Fixture")
    if hour == 1:
        freeze(monkeypatch, now, "UTC")
        assert "几小时前" in episodic_memory.format_for_prompt([row], char_name="Fixture")
        assert "昨天" not in episodic_memory.format_for_prompt([row], char_name="Fixture")


def test_anchor_reload_legacy_and_clipping(tmp_path, monkeypatch):
    now = datetime(2026, 12, 13, 1, tzinfo=ZONE)
    freeze(monkeypatch, now)

    def load():
        return SessionWorkingMemory(WorkingMemoryStore(tmp_path), config={})

    load().apply_turn(**SESSION, message=MessageRecord("first", TEXT, OLD))
    load().apply_turn(**SESSION, message=MessageRecord("second", NOW, now.timestamp()))
    anchor = load().build_thread_anchor(**SESSION)
    assert anchor.count("真实感") == 1 and "2026-12-12" in anchor and "2026-12-13" in anchor
    assert not load().build_thread_anchor(**SESSION, covered=[TEXT, NOW])
    m = load()
    state = m.load_state(**SESSION)
    del state["active_thread"]["excerpt_ends"]
    assert m.save_state(state, expected_version=state["version"])
    legacy = load().build_thread_anchor(**SESSION)
    assert not legacy  # No source boundary, no injected text or invented date.
    for i in range(6):
        load().apply_turn(**SESSION, message=MessageRecord(f"t{i}", f"今天继续画鱼{i}。" + "鱼"*120, now.timestamp()))
    state = load().load_state(**SESSION)["active_thread"]
    assert len(state["summary"]) <= 240 and state["excerpt_ends"][-1][0] == len(state["summary"])
    assert "2026-12-13" in load().build_thread_anchor(**SESSION)


@pytest.mark.parametrize("zone, stamp", [("UTC+08:00", "2026-12-12 20:13"), ("UTC-06:30", "2026-12-12 05:43")])
def test_verified_quote_and_fused_event_share_zone(monkeypatch, zone, stamp):
    freeze(monkeypatch, datetime(2026, 12, 13, 1, tzinfo=ZONE), zone)
    row = dict(event_id="e", turn_id="t", occurred_at=OLD, actor="user", memory_text=TEXT)
    monkeypatch.setattr("core.memory.event_query.recall_events_by_id", lambda *a: [row])
    scope = MemoryScope.reality_scope("u1", TEST_CHAR_ID)
    candidate = dict(source_type="event", source_id="e", rrf_score=1, channels=["Q1_current"])
    rendered = render_fused_events(scope, [candidate])["event_text"]
    assert stamp in rendered and "用户" in rendered and TEXT in rendered and "Q1_current" not in rendered
    quoted = dict(text=TEXT, message_id="t:user", author="user", verification_status="verified",
                  ts=OLD, datetime="stale display time")
    assert stamp.replace(" ", "T") in render_reply_context(quoted)
    assert "stale display time" not in render_reply_context(quoted)
    assert stamp not in render_reply_context(dict(quoted, verification_status="unverified"))
    row.pop("occurred_at")
    assert "时间不详" in render_fused_events(scope, [candidate])["event_text"]


@pytest.mark.asyncio
async def test_cross_midnight_capture_to_prompt(sandbox, registry, monkeypatch):
    now = datetime(2026, 12, 13, 0, 1, tzinfo=ZONE)
    before = now.timestamp() - 120
    event = EventContext.from_ingress(uid="u1", char_id=TEST_CHAR_ID, ingress_event_id="synthetic",
        dedupe_key="synthetic", source="owner_channel", channel="desktop", kind="user_message",
        actor="user", occurred_at=before)
    capture_turn("u1", TEXT, "我听见了。", char_id=TEST_CHAR_ID, event_context=event,
                 occurred_at=now.timestamp(), envelope=stamp_user_chat(), require_evidence=True)
    history = short_term.load_for_prompt("u1", char_id=TEST_CHAR_ID)
    assert [m["timestamp"] for m in history] == [before, now.timestamp()]
    pipeline = _make_pipeline(TEST_CHAR_ID, registry)
    _write_active(sandbox, TEST_CHAR_ID)
    _apply_base_stubs(monkeypatch)
    monkeypatch.setattr(short_term, "load_for_prompt", lambda *a, **kw: history)
    monkeypatch.setattr("core.memory.embedding.embed", AsyncMock(return_value=[[0.0]*1024]))
    freeze(monkeypatch, now)
    ctx = await pipeline.context.fetch("u1", NOW)
    assert not ctx.get("working_memory_diag", {}).get("recall_error_type")
    assert TEXT not in ctx["thread_anchor_text"] and NOW not in ctx["thread_anchor_text"]
    prompt = pipeline.build_prompt("u1", NOW, ctx, char_id=TEST_CHAR_ID)[0]
    projected = [m["content"] for m in prompt if m["_layer"] == "9_history" and m["role"] != "system"]
    assert projected == ["[2026-12-12] " + TEXT, "[2026-12-13] 我听见了。"]
    assert history[0]["content"] == TEXT and prompt[-1]["content"] == NOW
    scope = MemoryScope.reality_scope("u1", TEST_CHAR_ID)
    saved = SessionWorkingMemory(store_for_scope(scope)).build_thread_anchor(**SESSION)
    assert "2026-12-12" in saved and "2026-12-13" not in saved


@pytest.mark.asyncio
@pytest.mark.parametrize("stable", [False, True])
async def test_prompt_wire_keeps_current_last_and_one_execution(harness, monkeypatch, stable):
    from tests.test_tool_loop import _make_pipeline
    from tests.test_reality_clock_and_reply_delta import _build
    script, requests, executions, _ = harness
    freeze(monkeypatch, datetime(2026, 12, 13, 1, tzinfo=ZONE))
    pipe = _make_pipeline()
    with bind(InputProvenance("owner_channel", "fixture", "desktop")):
        for padding in (0, 29400):
            h = [dict(role="user", content=TEXT, timestamp=OLD), dict(role="assistant", content="好"+"鱼"*padding, timestamp=OLD)]
            messages = _build(pipe, NOW, h)
            script.extend([turn(call("load_tools_info")), turn(call("web_search", {"query":"test"})), turn(content="好")])
            await pipe.tools.run(messages, uid="u1", char_id="c1", session_state=object(),
                                 stable_owner_prompt_prefix=stable, allowed_tool_names=frozenset({"web_search"}))
            sent = requests[-3]["messages"]
            for wire in (llm_protocol.chat_completions_input(sent), llm_protocol.responses_input(sent),
                         llm_protocol.anthropic_messages_input(sent)[1]):
                assert "[2026-12-12 20:13] " + TEXT in str(wire)
                assert wire[-1]["role"] == "user" and NOW in str(wire[-1])
    assert len(requests) == 6 and [c[0] for c in executions] == ["web_search"] * 2

@pytest.mark.asyncio
async def test_deferred_summary_uses_ingress_not_worker_date(sandbox, registry, monkeypatch):
    from core.memory.fixation_midterm import handler_summarize_to_midterm
    from core.write_envelope import WriteEnvelope, SourceType

    now = datetime(2026, 12, 13, 0, 1, tzinfo=ZONE)
    before = now.timestamp() - 120
    pipeline = _make_pipeline(TEST_CHAR_ID, registry)
    _write_active(sandbox, TEST_CHAR_ID)
    freeze(monkeypatch, now)
    event = EventContext.from_ingress(uid="u1", char_id=TEST_CHAR_ID, ingress_event_id="synthetic",
        dedupe_key="synthetic", source="owner_channel", channel="desktop", kind="user_message",
        actor="user", occurred_at=before)
    queued = {}
    monkeypatch.setattr("core.post_process.slow_queue.enqueue",
                        lambda name, payload, **kw: queued.update({name: payload}))
    summarize = AsyncMock(return_value="今天讨论了真实感。")
    monkeypatch.setattr("core.llm_client.summarize_turn", summarize)
    monkeypatch.setattr("core.memory.fixation_pipeline._complete_summary_followups", lambda *a: None)
    args = dict(user_id="u1", content=TEXT, reply="知道啦。", envelope=WriteEnvelope(
        source=SourceType.INGEST, can_write_memory=True, can_affect_mood=False))
    critical = await pipeline.effects.capture_critical(event_context=event, **args)
    await pipeline.effects.run_deferred_effects(critical_result=critical, **args)
    task = queued["summarize_to_midterm"]
    assert task["source_at"] == before
    await handler_summarize_to_midterm(task)
    await handler_summarize_to_midterm(task)
    assert summarize.await_count == 1
    assert "2026-12-12 23:59" in mid_term.format_for_prompt("u1", char_id=TEST_CHAR_ID)
