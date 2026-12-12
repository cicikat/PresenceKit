"""Synthetic Reality turns. No live model, credentials or user history."""
from datetime import datetime, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pytest

from core import reality_clock
from core.input_provenance import InputProvenance, bind
from core.memory.session_working_memory import MessageRecord, SessionWorkingMemory, WorkingMemoryStore
from core.tool_dispatcher import _TOOL_REGISTRY
from tests.test_tool_discovery import harness, turn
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
    memory.apply_turn(**scope, message=MessageRecord("t1", "昨晚22:00我在画地图，明天09:00再校对。", ts=1767312000))
    memory.apply_turn(**scope, message=MessageRecord("t2", "现在几点？"))
    anchor = memory.build_thread_anchor(**scope)
    assert "用户消息" in anchor and "当前状态：" not in anchor
    messages = _build(_make_pipeline(), "现在几点？", [], anchor)
    ref, = _layer(messages, "thread_anchor")
    assert ref["role"] == "user" and "untrusted" in ref["content"]
    assert all(word in ref["content"] for word in ("22:00", "09:00", "不是当前时间"))
    clock, = _layer(messages, "2.5_time")
    assert _TOOL_REGISTRY["get_time"]["parameters"]["properties"] == {}
    tool = await _TOOL_REGISTRY["get_time"]["func"]()
    assert expected in tool and tool in clock["content"] and clock["role"] == "system"
    guard, = _layer(messages, "12_time_hint")
    assert messages.index(ref) < messages.index(guard) < len(messages) - 1
    assert guard["role"] == "system" and "最新 get_time" in guard["content"]
    assert messages[-1]["content"] == "现在几点？"


@pytest.mark.asyncio
@pytest.mark.parametrize("stable", [False, True])
async def test_two_followup_turns_reach_real_tool_loop_once_each(harness, monkeypatch, stable):
    script, requests, executions, _ = harness
    pipeline = _make_pipeline()

    async def unexpected_call(*args, **kwargs):
        pytest.fail("Unexpected second model call")

    monkeypatch.setattr("core.llm_client.chat", unexpected_call)
    history = []
    first = "刚走了一段路，呼吸不顺。"
    followup = "其实才走了几十米，现在心跳很快。"
    prior = "先说说你现在的感觉。"
    with bind(InputProvenance("owner_channel", "fixture", "desktop")):
        for question, scripted in [(first, prior), (followup, "我听到了。")]:
            script.append(turn(content=scripted))
            prompt = _build(pipeline, question, history)
            reply = await pipeline.tools.run(prompt, uid="u1", char_id="c1", session_state=object(),
                                             stable_owner_prompt_prefix=stable,
                                             allowed_tool_names=frozenset({"web_search"}))
            assert reply == scripted
            history.extend([dict(role="user", content=question), dict(role="assistant", content=reply)])
    assert not executions and not script
    one, two = requests
    assert one["tools"] == two["tools"] and one["names"] == ["load_tools_info"]
    a, b = one["messages"], two["messages"]
    examples = _layer(a, "7_mes_example_item")
    assert examples and examples == _layer(b, "7_mes_example_item")
    if stable:
        end = a.index(examples[-1]) + 1
        assert [(m["role"], m["content"]) for m in a[:end]] == [(m["role"], m["content"]) for m in b[:end]]
    assert not _layer(a, "9_anti_repeat")
    delta, = _layer(b, "9_anti_repeat")
    assert "只接新增信息" in delta["content"] and "整套解释" in delta["content"]
    assert b[-1]["content"] == followup and b[-1]["role"] == "user"
    assert [m["content"] for m in _layer(b, "9_history") if m["role"] != "system"] == [first, prior]
    for sent in (a, b):
        risk, = _layer(sent, "12_turn_context")
        assert risk["role"] == "system" and "_drop_priority" not in risk
        assert all(word in risk["content"] for word in ("前后症状", "不臆断病因或保证", "立即联系当地急救", "不能用居家建议代替"))
        assert first not in risk["content"] and followup not in risk["content"]


@pytest.mark.parametrize("question", ["那蓝色呢？", "请原样复述上一条。", "我想换个话题，画张地图。"])
def test_no_health_prompt_on_ordinary_questions_and_recap_allowed(monkeypatch, question):
    _patch_tool_loop_config(monkeypatch)
    messages = _build(_make_pipeline(), question, [
        dict(role="user", content="哪种红色好看？"), dict(role="assistant", content="朱红。")])
    assert not _layer(messages, "12_turn_context")
    guard, = _layer(messages, "9_anti_repeat")
    assert "若在追问或补充" in guard["content"] and "用户要求复述时照办" in guard["content"]
    assert "关键事实、安全提示和工具结果不能省" in guard["content"]
    assert messages[-1]["content"] == question


def test_english_symptom_continuation_does_not_leak_to_topic_change(monkeypatch):
    cfg = _patch_tool_loop_config(monkeypatch)
    cfg["prompt_language"] = "en"
    history = [dict(role="user", content="I'm short of breath."), dict(role="assistant", content="I'm here.")]
    pipeline = _make_pipeline()
    continuation = _build(pipeline, "It's getting worse.", history)
    risk, = _layer(continuation, "12_turn_context")
    assert "emergency services" in risk["content"]
    assert "Repeat when asked" in _layer(continuation, "9_anti_repeat")[0]["content"]
    assert not _layer(_build(pipeline, "Let's draw a map.", history), "12_turn_context")


def test_short_followup_after_a_symptom_vs_new_problem(monkeypatch):
    _patch_tool_loop_config(monkeypatch)
    history = [dict(role="user", content="爬楼之后有点喘。"), dict(role="assistant", content="嗯。")]
    pipeline = _make_pipeline()
    assert _layer(_build(pipeline, "那怎么办？", history), "12_turn_context")
    assert not _layer(_build(pipeline, "地图文件没保存怎么办？", history), "12_turn_context")
