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
    assert "昨天约好看雨" in content and "修伞" in content and "另一件事" in content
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
