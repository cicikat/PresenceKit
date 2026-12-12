"""Synthetic Reality turns. No live model, credentials or user history."""
from datetime import datetime, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pytest

from core import reality_clock
from core.memory.session_working_memory import MessageRecord, SessionWorkingMemory, WorkingMemoryStore
from core.tools.information_definitions import _get_current_time
from tests.test_tool_loop import _make_pipeline, _patch_tool_loop_config


def _build(pipeline, question, history, anchor=""):
    role = SimpleNamespace(name="Fixture Finch", system_prompt="I answer in crisp couplets.",
                           description="I fold paper birds.", personality="", scenario="",
                           mes_example="{{user}}: Rain?\\n{{char}}: Tin roofs sing.")
    context = dict(_scoped_character=role, history=history, relation={}, profile={}, group_context=[],
                   user_identity_text="", event_search_result="", lore_entries=[], thread_anchor_text=anchor)
    return pipeline.build_prompt("u1", question, context, tags=set(), channel="desktop",
                                 char_id="c1", consume_pending_perception=False)[0]


def _layer(messages, name):
    return [m for m in messages if m.get("_layer") == name]


@pytest.mark.parametrize("name,month,expected", [
    ("UTC+09:00", 1, "01月02日 10:15 星期五 (指定偏移, UTC+09:00)"),
    ("UTC-06:30", 1, "01月01日 18:45 星期四 (指定偏移, UTC-06:30)"),
    ("America/Los_Angeles", 1, "01月01日 17:15 星期四 (America/Los_Angeles, UTC-08:00)"),
    ("America/Los_Angeles", 7, "07月01日 18:15 星期三 (America/Los_Angeles, UTC-07:00)"),
    ("Asia/Tokyo", 1, "01月02日 10:15 星期五 (Asia/Tokyo, UTC+09:00)"),
    ("UTC", 1, "01月02日 01:15 星期五 (指定时区, UTC+00:00)"),
    (None, 1, "(服务器本地, UTC"),
    ("../not-a-zone", 1, "(时区不可用，服务器本地, UTC"),
])
@pytest.mark.asyncio
async def test_clock_matches_actual_tool_and_preserves_quoted_plans(monkeypatch, name, month, expected):
    if name and name.startswith(("Asia/", "America/")):
        try:
            ZoneInfo(name)
        except ZoneInfoNotFoundError:
            pytest.skip("IANA zone database unavailable; explicit offset and fallback covered separately")
    cfg = _patch_tool_loop_config(monkeypatch)
    if name:
        cfg["chat"] = {"timezone": name}
    monkeypatch.setattr(reality_clock, "_utc_now", lambda: datetime(2026, month, 2, 1, 15, tzinfo=timezone.utc))
    memory = SessionWorkingMemory(store=WorkingMemoryStore(), config={})
    scope = dict(owner_id="u1", character_id="c1", session_id="reality:u1:c1")
    memory.apply_turn(**scope, message=MessageRecord("t1", "昨晚22:00我在画地图，明天09:00再校对。"))
    memory.apply_turn(**scope, message=MessageRecord("t2", "现在几点？"))
    anchor = memory.build_thread_anchor(**scope)
    assert "话题摘录：" in anchor and "当前状态：" not in anchor
    messages = _build(_make_pipeline(), "现在几点？", [], anchor)
    ref, = _layer(messages, "thread_anchor")
    assert ref["role"] == "user" and "untrusted" in ref["content"]
    assert all(word in ref["content"] for word in ("22:00", "09:00", "不是当前时间"))
    clock, = _layer(messages, "2.5_time")
    tool = await _get_current_time()
    assert expected in tool and tool in clock["content"] and clock["role"] == "system"
    guard, = _layer(messages, "12_time_hint")
    assert messages.index(ref) < messages.index(guard) < len(messages) - 1
    assert guard["role"] == "system" and "最新 get_time" in guard["content"]
    assert messages[-1]["content"] == "现在几点？"
