"""PK-21: no live provider, no user exports, no writes outside test sandboxes."""
from datetime import datetime, timezone, timedelta
import json
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest

from core import reality_clock, turn_evidence as te
from core.owner_chat.prompt_projection import project
from core.owner_chat import result_presentation as rp
from core.owner_chat.result_refs import resolve_parameters, issue
from core.owner_chat.result_clock import fresh, label, project_dates
from tests.test_pk20_orchestration import options, row
from core.tool_dispatcher import execute_structured as real_dispatch
from tests.test_tool_discovery import call, turn, harness
from tests.test_tool_loop import _patch_tool_loop_config, _patch_tools_schema, _make_pipeline
from tests.test_reality_clock_and_reply_delta import _build

NOW = datetime(2026, 12, 13, 1, 2, tzinfo=timezone(timedelta(hours=8)))
RAW = "1abc" * 8


def config():
    cfg = options("c1")
    cfg["prompt_orchestration"]["pk21_enabled"] = True
    return cfg


@pytest.fixture
def active(monkeypatch):
    monkeypatch.setattr("core.config_loader.get_config", lambda: {"chat": {"timezone": "UTC+08:00"}})
    monkeypatch.setattr(reality_clock, "_utc_now", lambda: NOW.astimezone(timezone.utc))
    token = te._scope.set(None)
    refs = te.begin("u1", "c1", config(), eligible=True)
    try:
        yield refs
    finally:
        refs.close()
        te._scope.reset(token)


@pytest.mark.asyncio
@pytest.mark.parametrize("name,payload,expected", [
    ("pin_self_wakeup", {"wake_at": NOW.timestamp()+86400, "pin_id": RAW, "enabled": True}, ["明天 01:02", "启用：是"]),
    ("cancel_self_wakeup", {"cancelled": False, "pin_id": RAW}, ["已取消：否"]),
    ("pin_tool_result", {"remaining_rounds": 3, "result_id": RAW}, ["剩余轮次：3"]),
    ("list_tool_result_pins", {"pins": [{"id": RAW, "remaining": 1}]}, ["剩余轮次：1", "结果编号：s"]),
    ("start_sandbox_task", {"task_id": RAW, "status": "accepted"}, ["已受理，待结果", "任务编号：t"]),
    ("get_sandbox_task", {"task_id": RAW, "status": "failed", "error": "缺图"}, ["失败", "缺图"]),
    ("read_memory_dossier", {"dossier_id": RAW, "summary": "决定改期"}, ["档案编号：d", "决定改期"]),
    ("space_get", {"space_id": RAW, "title": "稿件"}, ["稿件", "空间编号：v"]),
    ("read_watch", {"date": "2026-05-30", "heart_rate": 80}, ["历史查询", "2026-05-30", "心率：80"]),
    ("list_reminders", {"due_at": NOW.timestamp()-3900, "schedule_id": RAW}, ["昨天 23:57", "提醒编号：a"]),
])
async def test_ten_receipts(active, name, payload, expected):
    raw = json.dumps(dict(payload, self_paths=[], note="", sandbox_task_ids=[], remaining=None), ensure_ascii=False)
    result = await rp.for_model(name, f"工具已执行：{name}，result_id={RAW}（驻留）\n结果：{raw}", "tool_executed")
    assert "今天 01:02" in result and all(item in result for item in expected)
    assert not re.search(r"[a-f0-9]{16,}|1[56789]\d{8}|：；|true|false|null|笔记路径|关联任务", result)
    assert resolve_parameters("u1", "c1", {"result_id": re.search("结果编号 (.+?)；", result)[1]}) == {"result_id": RAW}


def test_scoped_descriptors_no_payload_or_schema_mutation(active):
    key = issue(active, "task_id", RAW)
    assert resolve_parameters("u1", "c1", {"task_id": key, "path": key}) == {"task_id": RAW, "path": key}
    for uid, char, field in [("u1", "c1", "pin_id"), ("u2", "c1", "task_id"), ("u1", "c2", "task_id")]:
        with pytest.raises(ValueError):
            resolve_parameters(uid, char, {field: key})
    event = issue(active, "event_id", RAW)
    assert te.resolve("u1", "c1", event) == (RAW,)
    assert te.resolve("u1", "c2", event) == ()
    assert resolve_parameters("u1", "c1", {"event_id": event})["event_id"] == event
    active.close()
    other = te.begin("u1", "c1", config(), eligible=True)
    assert issue(other, "task_id", "new") != key
    with pytest.raises(ValueError):
        resolve_parameters("u1", "c1", {"task_id": key})
    assert te.resolve("u1", "c1", event) == ()


def test_age_gates_and_pins(active):
    stamp = NOW.timestamp()
    assert fresh("observe_user_screen", "", stamp-300, NOW)
    assert not fresh("observe_user_screen", "", stamp-301, NOW)
    assert fresh("get_battery", "", stamp-3600, NOW)
    assert not fresh("get_battery", "", stamp-3900, NOW)
    assert fresh("read_watch", "2026-12-12 01:02", stamp, NOW)
    assert not fresh("read_watch", "2026-12-12 01:01", stamp, NOW)
    assert not fresh("read_watch", "最近心率 88", stamp, NOW)
    def pin(body, rounds):
        return row("10.9_pinned_tool_results", RAW, _safe_receipt=("read_watch", stamp, body, RAW, rounds))
    messages = [pin("2026-05-30 23:17 测量98", 5), pin("2026-12-12 23:17 测量85", 0),
                pin("2026-12-12 23:17 测量83", 1)]
    rows, _ = project(messages, active)
    assert len(rows) == 1 and "昨天 23:17 测量83" in str(rows) and "剩余1轮" in str(rows)
    assert RAW not in str(rows) and messages[0]["content"] == RAW


def test_history_clock_budget_and_no_loss(active):
    stamp = NOW.timestamp()
    body = "[2026-12-12] " + "原稿" * 680
    rows = [
        row("9_history", body, _history_ts=stamp-3900, _history_day="2026-12-12", _event_key="used"),
        row("9_history", "首句。" + "散文。" * 200 + "决定改期。" + "下雨。" * 200 + "尾句。", "assistant",
            _history_ts=stamp, _history_day="2026-12-13"),
        row("9_anti_repeat", "长约束"),
        row("11_author_note", "备注"),
        row("12_time_hint", "报时只以本轮系统时钟为准。"),
        row("mid_term", "summary", _summary_rows=[(str(n)+"字"*100, [str(n)]) for n in range(19)] +
            [("冗余", ["used"])]),
        row("thread_anchor", "主题", _timed_states=["目标：[2026-12-12 23:00]重读", "主题：[日期不详]歌"]),
    ]
    result, info = project(rows, active)
    s = str(result)
    assert "昨天 23:57" in s and "今天 01:02" in s and body in s
    assert "重读" not in s and "[无日期]" not in s and "冗余" not in s
    assert all(x in s for x in ("首句。", "决定改期。", "尾句。", "备注", "报时只以本轮系统时钟"))
    assert "9_anti_repeat" not in s and "12_time_hint" not in s
    assert len(result[1]["content"]) < 900 and info["recall_chars"] <= 640
    assert project_dates("2025-12-09 10:00", NOW) == "2025-12-09 10:00"
    assert label(NOW - timedelta(days=3), NOW) == "12-10 01:02"


def test_dst_elapsed_seconds(monkeypatch):
    from zoneinfo import ZoneInfo
    zone = ZoneInfo("America/New_York")
    monkeypatch.setattr("core.config_loader.get_config", lambda: {"chat": {"timezone": "America/New_York"}})
    now = datetime(2026, 3, 8, 3, 1, tzinfo=zone)
    assert project_dates("2026-03-08T06:59:00Z", now) == "今天 01:59"
    assert fresh("observe_user_screen", "", now.timestamp() - 120, now)
    assert not fresh("read_watch", "2026-10-31 04:00", None, datetime(2026, 11, 1, 4, tzinfo=zone))


@pytest.mark.asyncio
async def test_long_extractive_cache_and_fail_closed(active, monkeypatch):
    rp._CACHE.clear()
    driver = AsyncMock(return_value=SimpleNamespace(content="[0,2]"))
    monkeypatch.setattr("core.llm_client.chat_turn", driver)
    original = "明天 10:07 不能去\n" + "省略" * 810 + "\n还剩 2 项"
    assert "节选" in await rp._condense(active, "self_read", original)
    assert driver.await_count == 0
    active.read_plan = SimpleNamespace(preset="test", schemas={"self_read": {}})
    for _ in range(2):
        result = await rp._condense(active, "self_read", original)
        assert result == "要点（节选）：明天 10:07 不能去\n还剩 2 项"
    assert driver.await_count == 1 and driver.call_args.kwargs["call_category"] == "tool_executor"
    driver.return_value = SimpleNamespace(content="[0]")
    assert "还剩 2 项" in await rp._condense(active, "self_read", original+"呀")
    driver.side_effect = TimeoutError()
    assert "还剩 2 项" in await rp._condense(active, "self_read", original+"呢")
    assert not rp._verified_selection(["未去", "安排"], [1])


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", [0, 20, 21])
async def test_replay_paths_not_provider_hit_rate(harness, monkeypatch, mode):
    script, requests, executions, _ = harness
    cfg = _patch_tool_loop_config(monkeypatch, exclude_tools=[], categories=["info"], max_steps=3,
                                  **({} if not mode else options("c1") if mode == 20 else config()))
    cfg["scheduler"] = {"owner_id": "u1"}
    _patch_tools_schema(monkeypatch, ["start_sandbox_task"])
    pipe = _make_pipeline()
    for q, delegate in [("晚安", False), ("把资料做成报告", True), ("今天好冷", False), ("后台做个页面", True)]:
        if delegate:
            load = call("load_tools_category", {"category": "cloud_tasks"}) if mode else call("load_tools_cloud_tasks")
            script.extend([turn(load), turn(call("start_sandbox_task", {"goal": q}))])
        script.append(turn(content="好"))
        before = len(requests)
        count = len(executions)
        await pipe.tools.run(_build(pipe, q, []), uid="u1", char_id="c1", session_state=object(),
                             stable_owner_prompt_prefix=True, allowed_tool_names=frozenset({"start_sandbox_task"}))
        first = requests[before]
        assert ("派子代理 →" in str(first["messages"])) == (mode == 21)
        assert "start_sandbox_task" not in first["names"]
        assert len(executions) == count + int(delegate)
        assert len(requests) - before == (3 if delegate else 1)
        if delegate:
            assert executions[-1][0] == "start_sandbox_task"


@pytest.mark.asyncio
async def test_real_scoped_pin_round_trip(sandbox, harness, monkeypatch):
    from core import tool_result_pins as pins, tool_dispatcher
    from core.tools.tool_result import ToolResult
    script, requests, _, _ = harness
    cfg = _patch_tool_loop_config(monkeypatch, exclude_tools=[], categories=["memory", "info", "self"],
                                  max_steps=4, **config())
    cfg["scheduler"] = {"owner_id": "u1"}
    monkeypatch.setattr(pins, "_owner", lambda uid: uid == "u1")
    monkeypatch.setattr(pins, "allowed", lambda *args: True)
    monkeypatch.setattr("core.tool_runtime.policy._is_tool_enabled", lambda name: True)
    _patch_tools_schema(monkeypatch, ["pin_tool_result", "list_tool_result_pins"])
    monkeypatch.setattr(tool_dispatcher, "execute_structured", real_dispatch)
    original = pins.retain("u1", "c1", "self_read", ToolResult(
        raw_data="never-display-this", safe_summary="两份草稿", meta={"validity": "current_turn"}))
    group = tool_dispatcher._TOOL_REGISTRY["list_tool_result_pins"]
    category = group.get("discovery_group") or group["category"]
    observed = []

    async def save():
        data = requests[-1]["messages"][-1]["content"]
        observed.append(data)
        match = re.search(r"结果编号：(s[A-Za-z0-9_-]{10}-\d+)", data)
        if not match:
            return turn(content="没有编号")
        return turn(call("pin_tool_result", {"result_id": match[1], "rounds": 2}))

    pipe = _make_pipeline()
    script.extend([turn(call("load_tools_category", {"category": category})),
                   turn(call("list_tool_result_pins")), save, turn(content="好")])
    await pipe.tools.run(_build(pipe, "暂存上次的两份草稿", []), uid="u1", char_id="c1", session_state=object(),
                         stable_owner_prompt_prefix=True, allowed_tool_names=frozenset({"pin_tool_result", "list_tool_result_pins"}))
    assert observed and "结果编号：" in observed[0]
    assert original and original not in str(requests) and "never-display-this" not in str(requests)
    assert [(r["id"], r["remaining"]) for r in pins.view("u1", "c1")] == [(original, 2)]
    assert not pins.view("u1", "other")
