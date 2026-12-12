"""Synthetic scoped owner path, live SQLite event reads and protocol projections."""
import asyncio
import json
import re
import pytest

from core import llm_protocol, turn_evidence as te
from core.owner_chat.prompt_projection import project, RECALL
from core.tools.event_tools import expand_event_window_wrapper as window, search_events_wrapper as search
from tests.fixtures.public_assets import TEST_CHAR_ID as C
from tests.test_memory_event_read_tools import _seed, _json
from tests.test_reality_clock_and_reply_delta import _build
from tests.test_tool_discovery import harness, turn, call
from tests.test_tool_loop import _make_pipeline, _patch_tool_loop_config


def options(char_id=C):
    return {"prompt_orchestration": {"enabled": True, "character_ids": [char_id]}}


@pytest.mark.asyncio
async def test_references_expire_and_revalidate_scoped_reads(sandbox, monkeypatch):
    config = _patch_tool_loop_config(monkeypatch)
    config["chat"] = {"timezone": "UTC+08:00"}
    _seed("one", sandbox)
    done = asyncio.Event()

    async def after_close(key):
        await done.wait()
        return te.resolve("one", C, key)

    @te.isolated_refs
    async def exercise(stale=None):
        refs = te.begin("one", C, options(), eligible=True)
        key = refs.issue(["tool-event-2"])
        for old in ("r3", "pr3", stale):
            if old:
                assert _json(await search("one", old, char_id=C))["reason"] == "reference_expired_search_again"
        for uid, role in [("one", "peer"), ("two", C)]:
            assert _json(await window(uid, key, char_id=role))["reason"] == "reference_expired_search_again"
        result = await window("one", key, before=0, after=0, char_id=C)
        assert "tool-event" not in result.safe_summary and "tool-turn" not in result.safe_summary
        assert "tool-event-2" in result.raw_data and _json(result)["event"]["event_id"] == key
        assert _json(result)["event"]["actor"] == "assistant"
        missing = refs.issue(["deleted-event"])
        assert _json(await window("one", missing, char_id=C))["reason"] == "event_not_found"
        bundle = refs.issue(["tool-event-1", "tool-event-3"])
        result = _json(await window("one", bundle, char_id=C))
        assert result["selection"] == "choose_by_reference" and len(result["items"]) == 2
        result = _json(await search("one", "2023-11-15", char_id=C))
        assert result["selection"] == "choose_by_reference"
        assert [r["evidence_text"] for r in result["items"]] == ["evidence 0", "evidence 1", "evidence 2"]
        assert result["items"][1]["event_id"] == key
        assert not _json(await search("one", "2023-11-14", char_id=C))["items"]
        assert _json(await search("one", "2023-02-30", char_id=C))["reason"] == "invalid_date"
        return key, asyncio.create_task(after_close(key))

    first, task = await exercise()
    second, task2 = await exercise(first)
    assert first != second
    done.set()
    assert await task == await task2 == ()
    assert te.current("one", C) is None


def row(layer, content, role="user", **kw):
    return {"_layer": layer, "role": role, "content": content, **kw}


def event(key, body):
    return dict(ref=dict(source_type="event", source_id=key, source_refs=[key], visibility="allowed"),
                text=f"[event_id={key}] {body}", excerpt=body, speaker="角色 2026-12-12 23:59")


def evidence():
    ev = [event("turn-9:user", "重复召回"), event("hidden-key", "昨天约好看雨")]
    return [
        row("6b_event_search", "\n".join(r["text"] for r in ev), _typed_evidence=ev),
        row("mid_term", "summary", _summary_rows=[("重复摘要", ["hidden-key"]), ("另一件事", ["unique-id"])]),
        row("thread_anchor", "话题摘录：秘密原文", _thread_states=["待办承诺：修伞", "话题摘录：秘密原文"]),
    ]


def test_ledger_quota_whole_turns_and_short_refs():
    history = [row("9_history", role + str(i) + "字"*50, role, _turn_id=f"turn-{i}",
                   _history_day="2026-12-12") for i in range(10) for role in ("user", "assistant")]
    refs = te.References("one", C)
    result, receipt = project(evidence() + history, refs, history_cap=150)
    assert [m.get("_turn_id") for m in result[-2:]] == ["turn-9", "turn-9"]
    assert result[-2]["content"].startswith("[2026-12-12]")
    content = str(llm_protocol.chat_completions_input(result))
    assert "重复" not in content and "秘密原文" not in content
    assert "昨天约好看雨" in content and "修伞" not in content and "另一件事" in content
    assert "hidden-key" not in content and "unique-id" not in content
    assert receipt["unique"] == {"9_history": 2, "6b_event_search": 1, "mid_term": 1}
    assert receipt["recall_chars"] <= RECALL and receipt["duplicates_or_quota"] == {
        "6b_event_search": 1, "mid_term": 1}
    assert list(refs.lookup.values()) == [("hidden-key",), ("unique-id",)]


@pytest.mark.asyncio
async def test_owner_wire_scoped_layout_and_tool_continuation(harness, monkeypatch):
    script, requests, executions, _ = harness
    config = _patch_tool_loop_config(monkeypatch, exclude_tools=[], max_steps=3, **options("c1"))
    config["scheduler"] = {"owner_id": "u1"}
    pipe = _make_pipeline()
    sent_refs = []

    async def inspect():
        sent_refs.append(te.current("u1", "c1"))
        return turn(content="好呀")

    for q in ("你真实吗", "我难受，想抱抱", "小世界怎么样", "晚安"):
        original = _build(pipe, q, [])
        messages = [*original[:-1], *evidence(), original[-1]]
        script.extend([turn(call("load_tools_category", {"category": "info"})), inspect])
        await pipe.tools.run(messages, uid="u1", char_id="c1", session_state=object(), stable_owner_prompt_prefix=True,
                             allowed_tool_names=frozenset({"web_search"}))
        sent = requests[-2]["messages"]
        assert sent_refs[-1] and sent_refs[-1].closed
        assert sent[-1]["content"] == q
        for wire in (llm_protocol.chat_completions_input(sent), llm_protocol.responses_input(sent),
                     llm_protocol.anthropic_messages_input(sent)[1]):
            assert q in str(wire[-1]) and "hidden-key" not in str(wire)
            assert "秘密原文" not in str(wire) and str(wire).count("昨天约好看雨") == 1
        for layer in ("1_system_prompt", "2_char_desc", "7_mes_example_item"):
            assert [m["content"] for m in sent if m.get("_layer") == layer] == [
                m["content"] for m in original if m.get("_layer") == layer]
        assert re.search(r"r[0-9a-f]{16}-1", str(requests[-1]["messages"]))
    assert not executions
    config["tool_loop"].update(options("other"))
    script.append(inspect)
    await pipe.tools.run(messages, uid="u1", char_id="c1", session_state=object(), stable_owner_prompt_prefix=True,
                         allowed_tool_names=frozenset({"web_search"}))
    assert sent_refs[-1] is None and "秘密原文" in str(requests[-1]["messages"])


@pytest.mark.asyncio
async def test_dispatcher_rejects_expired_reference_without_unknown_write_exit(sandbox, monkeypatch):
    from core.tool_dispatcher import execute_structured
    from tests.test_memory_event_read_tools import _Session
    _seed("one", sandbox)
    monkeypatch.setattr("core.tool_runtime.policy._is_tool_enabled", lambda _name: True)
    monkeypatch.setattr("core.self_management.policy.tool_allowed", lambda *_: True)

    @te.isolated_refs
    async def run(old=None):
        refs = te.begin("one", C, options(), eligible=True)
        key = refs.issue(["tool-event-2"])
        result = await execute_structured(
            "expand_event_window", {"event_id": old or key, "before": 0, "after": 0},
            "one", "one", False, _Session(), origin="assistant_loop", char_id=C)
        if old:
            assert result.status == "tool_failed" and "reference_expired_search_again" in result.result
        else:
            assert result.status == "tool_executed" and key in result.result
            assert "tool-event-2" not in result.result and "evidence 1" in result.result
        return key
    await run(await run())


def test_typed_projection_from_storage_and_builder(sandbox, monkeypatch):
    from core.memory import mid_term
    from core.memory.working_recall import render_fused_events
    from core.memory.scope import MemoryScope
    from core import prompt_builder
    from types import SimpleNamespace
    _seed("one", sandbox)
    monkeypatch.setattr(mid_term, "load", lambda *a, **kw: [
        {"summary": "二次概述", "source_event_ids": ["tool-event-2"], "ts": 1700000001},
        {"summary": "独立概述", "source_event_ids": ["tool-event-3"], "ts": 1700000002}])
    monkeypatch.setattr(mid_term, "load_layered", lambda *a, **kw: [])
    summary = mid_term.format_for_prompt("one", char_id=C, history=[])
    scope = MemoryScope.reality_scope("one", C)
    selected = render_fused_events(scope, [{"source_type": "event", "source_id": "tool-event-2"}])
    assert selected["event_text"] and len(summary.rows) == 2
    char = SimpleNamespace(name="Fixture", system_prompt="测试", description="", personality="",
                           scenario="", mes_example="")
    msgs = prompt_builder.build(char, "one", "今天呢", [], {}, {}, [], char_id=C, current_time="2026-12-13",
                                event_search_result=selected["event_text"], typed_evidence=selected["evidence"],
                                mid_term_context=summary, tags=set())[0]
    refs = te.References("one", C)
    projected, receipt = project(msgs, refs)
    payload = str(llm_protocol.chat_completions_input(projected))
    assert "tool-event" not in payload and "二次概述" not in payload
    assert "独立概述" in payload and "evidence 1" in payload and "角色" in payload
    assert receipt["unique"] == {"6b_event_search": 1, "mid_term": 1}


@pytest.mark.asyncio
async def test_owner_prefix_stable_across_questions_and_directory_changes(harness, monkeypatch):
    from tests.test_owner_prompt_cache_layout import build, common
    from core.input_provenance import InputProvenance, bind
    script, requests, _, run = harness
    cfg = _patch_tool_loop_config(monkeypatch, exclude_tools=[], **options("c1"))
    cfg["scheduler"] = {"owner_id": "u1"}
    with bind(InputProvenance("owner_channel", "fixture", "desktop")):
        for marker, tool in (("A", "web_search"), ("B", "get_episodic")):
            script.append(turn(content="收到"))
            await run.tools.run(build(marker), uid="u1", char_id="c1", session_state=object(),
                                allowed_tool_names=frozenset({tool}))
    first, second = [r["messages"] for r in requests]
    assert common(first, second) >= 7
    assert [r["_layer"] for r in first[:7]] == ["1.5_fact_boundary", "1_system_prompt", "2_char_desc",
                                                *(["7_mes_example_item"]*4)]
    assert first[-1]["content"] != second[-1]["content"] and requests[0]["tools"] != requests[1]["tools"]


def test_long_turn_caps_and_unknown_dates():
    refs = te.References("one", C)
    rows = [event("key"+str(i), "鱼"*256) for i in range(10)]
    anchor = row("thread_anchor", "untrusted", _thread_states=["待办承诺：修伞", "目标："+"字"*800])
    result, receipt = project([row("6b_event_search", "\n".join(e["text"] for e in rows), _typed_evidence=rows),
                               anchor, row("9_history", "假原文", _turn_id="old"),
                               row("9_history", "问题", _turn_id="latest"),
                               row("9_history", "答"*7500, "assistant", _turn_id="latest")], refs)
    assert 0 < receipt["recall_chars"] <= RECALL and 0 < len(refs.lookup) < len(rows)
    assert result[-2]["content"] == "问题" and result[-1]["content"] == "答"*7500
    assert not any(r.get("_layer") == "thread_anchor" for r in result) and "修伞" not in str(result)


@pytest.mark.parametrize("when,hours", [("2026-03-08", 23), ("2026-11-01", 25)])
def test_day_bounds_follow_dst_not_today_offset(monkeypatch, when, hours):
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    try:
        ZoneInfo("America/Los_Angeles")
    except ZoneInfoNotFoundError:
        pytest.skip("IANA data required for daylight saving dates")
    config = _patch_tool_loop_config(monkeypatch)
    config["chat"] = {"timezone": "America/Los_Angeles"}
    start, end = te.day_bounds(when)
    assert round(end - start) == hours * 3600
