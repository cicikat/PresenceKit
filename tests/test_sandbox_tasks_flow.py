"""Phase 3 回归：主端派活 → 异步完工 → 信号唤醒 → 产物落盘的完整闭环。

覆盖：sandbox.enabled=false 时 fail-closed 且工具隐藏；开启后 start 立即回执、
Runner 异步完工、TaskManager/WorkSession 终态对齐、enqueue_signal 唤醒主脑、
产物经 chat_artifacts 受控落盘、cancel 立即停止、观测快照脱敏。
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from core.agent_runtime import sandbox_tasks
from core.agent_runtime.models import TaskPrincipal
from core.agent_runtime.sandbox_provider import LocalTempSandboxProvider

UID = "sandbox-owner"
CHAR = "sandbox-character"
PRINCIPAL = TaskPrincipal.reality(UID, CHAR)


def _turn(*calls):
    return SimpleNamespace(content="", tool_calls=list(calls), assistant_message=None)


def _call(call_id, name, **arguments):
    return {"id": call_id, "name": name, "arguments": arguments}


class _LLM:
    def __init__(self, turns):
        self._turns = list(turns)

    async def __call__(self, messages, tools, *, call_category="chat"):
        if self._turns:
            return self._turns.pop(0)
        return SimpleNamespace(content="done", tool_calls=[], assistant_message=None)


def _enable(monkeypatch, *, enabled=True):
    cfg = {"sandbox": {
        "enabled": enabled,
        "provider": "remote_http",
        "endpoint": "https://node.example.test:8710",
        "cmd_timeout_s": 5,
        "task_ttl_s": 600,
        "max_steps": 10,
    }}
    monkeypatch.setattr("core.config_loader.get_config", lambda: cfg)
    return cfg


@pytest.fixture(autouse=True)
def _sandbox_seams():
    sandbox_tasks.set_provider_override(LocalTempSandboxProvider())
    yield
    sandbox_tasks.set_provider_override(None)
    sandbox_tasks.set_chat_turn_override(None)


async def _wait_terminal(task_id: str, timeout=10.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        view = sandbox_tasks.get_sandbox_task(PRINCIPAL, task_id, collect_artifacts=False)
        if view["status"] in {"completed", "failed", "cancelled", "timeout", "outcome_unknown"}:
            return view
        await asyncio.sleep(0.05)
    raise AssertionError("sandbox task did not reach a terminal state")


async def test_disabled_fails_closed(sandbox, monkeypatch):
    _enable(monkeypatch, enabled=False)
    with pytest.raises(sandbox_tasks.SandboxTaskError) as excinfo:
        await sandbox_tasks.start_sandbox_task(
            PRINCIPAL, goal="do something", request_id="req-disabled-1")
    assert excinfo.value.code == "sandbox_not_enabled"
    snap = sandbox_tasks.capability_snapshot()
    assert snap["enabled"] is False


async def test_full_flow_signal_and_artifact(sandbox, monkeypatch):
    _enable(monkeypatch)
    sandbox_tasks.set_chat_turn_override(_LLM([
        _turn(_call("c1", "sandbox_write_file", path="result.txt", content="42")),
        _turn(_call("c2", "sandbox_submit_result", summary="produced result.txt",
                    artifacts=["result.txt"])),
    ]))
    receipt = await sandbox_tasks.start_sandbox_task(
        PRINCIPAL, goal="write 42 into result.txt", request_id="req-flow-0001")
    assert receipt["status"] == "running"
    task_id = receipt["task_id"]
    view = await _wait_terminal(task_id)
    assert view["status"] == "completed"
    assert view["summary"] == "produced result.txt"
    assert view["steps_used"] == 2
    # 产物经 chat_artifacts 受控落盘
    assert view["artifacts"] and view["artifacts"][0]["artifact_id"]
    from core.tools import chat_artifacts
    record = chat_artifacts.get_artifact_record(
        view["artifacts"][0]["artifact_id"], uid=UID, char_id=CHAR)
    assert record is not None and record["filename"] == "result.txt"
    # TaskManager 终态对齐
    from core.agent_runtime import task_manager
    tm_view = task_manager.get_task(PRINCIPAL, task_id)
    assert tm_view["status"] == "succeeded"
    # 异步唤醒信号已入队（主脑经 autonomy 消费，不裸丢原文）
    from core.autonomy.store import drain_pending_signals
    signals = drain_pending_signals(UID, CHAR)
    sandbox_signals = [s for s in signals if s.source == "sandbox_task_completed"]
    assert len(sandbox_signals) == 1
    evidence = sandbox_signals[0].evidence[0]
    assert evidence["fact"] == "sandbox_task_completed"
    assert evidence["read_tool"] == "get_sandbox_task"
    assert evidence["status"] == "completed"


async def test_cancel_stops_task(sandbox, monkeypatch):
    _enable(monkeypatch)

    class _SlowLLM:
        async def __call__(self, messages, tools, *, call_category="chat"):
            await asyncio.sleep(0.2)
            return _turn(_call("c1", "sandbox_bash", command="true"))

    sandbox_tasks.set_chat_turn_override(_SlowLLM())
    receipt = await sandbox_tasks.start_sandbox_task(
        PRINCIPAL, goal="loop forever", request_id="req-cancel-01")
    task_id = receipt["task_id"]
    await asyncio.sleep(0.1)
    view = sandbox_tasks.cancel_sandbox_task(PRINCIPAL, task_id)
    assert view["status"] in {"cancelling", "cancelled"}
    final = await _wait_terminal(task_id)
    assert final["status"] == "cancelled"


async def test_tool_wrappers_and_registry(sandbox, monkeypatch):
    _enable(monkeypatch)
    from core.tool_runtime.registry import build_registry
    from core.tool_runtime.state import _TOOL_REGISTRY
    from core.tools.files_agents_definitions import (
        _get_sandbox_task_wrapper,
        _start_sandbox_task_wrapper,
    )

    build_registry(_TOOL_REGISTRY)
    for name in ("start_sandbox_task", "get_sandbox_task", "cancel_sandbox_task"):
        assert name in _TOOL_REGISTRY
        assert "invoke" in _TOOL_REGISTRY[name]
        assert _TOOL_REGISTRY[name]["examples"] and _TOOL_REGISTRY[name]["keywords"]
    for internal in ("sandbox_bash", "sandbox_read_file", "sandbox_submit_result"):
        assert internal not in _TOOL_REGISTRY
    # 开关开启且已配置时 start 工具可见
    assert _TOOL_REGISTRY["start_sandbox_task"]["is_enabled"]() is True

    sandbox_tasks.set_chat_turn_override(_LLM([
        _turn(_call("c1", "sandbox_submit_result", summary="wrapped ok")),
    ]))
    raw = await _start_sandbox_task_wrapper(
        goal="quick check", request_id="req-wrap-0001",
        user_id=UID, char_id=CHAR, origin="tool")
    payload = json.loads(raw)
    assert payload["status"] == "running"
    view = await _wait_terminal(payload["task_id"])
    assert view["status"] == "completed"
    raw = await _get_sandbox_task_wrapper(
        payload["task_id"], user_id=UID, char_id=CHAR, origin="tool")
    assert json.loads(raw)["summary"] == "wrapped ok"


async def test_tool_hidden_when_disabled(sandbox, monkeypatch):
    _enable(monkeypatch, enabled=False)
    from core.tool_runtime.registry import build_registry
    from core.tool_runtime.state import _TOOL_REGISTRY

    build_registry(_TOOL_REGISTRY)
    assert _TOOL_REGISTRY["start_sandbox_task"]["is_enabled"]() is False
    assert _TOOL_REGISTRY["get_sandbox_task"]["is_enabled"]() is False


def test_observability_snapshot_is_redacted(sandbox, monkeypatch):
    _enable(monkeypatch)
    from core.agent_runtime import sandbox_store

    record = {
        "task_id": "b" * 32, "uid": UID, "char_id": CHAR,
        "status": "completed", "created_at": 1.0, "updated_at": 2.0,
        "audit": [{"step": 1, "tool": "sandbox_bash", "ok": True, "exit_code": 0,
                   "snippet": "private user text that must not leak"}],
        "result": {"status": "completed", "summary": "private summary text",
                   "steps_used": 3, "duration_s": 1.5, "artifacts": [],
                   "error_code": "", "quota_hits": {"cmd_timeout": 1}},
    }
    sandbox_store.save_record(record)
    snap = sandbox_tasks.observability_snapshot()
    assert snap["by_status"] == {"completed": 1}
    assert snap["avg_steps"] == 3
    assert snap["quota_hits"] == 1
    blob = json.dumps(snap, ensure_ascii=False)
    assert "private user text" not in blob
    assert "private summary text" not in blob
    assert str(sandbox_store.task_record_path(UID, CHAR, "b" * 32)) not in blob


def test_f2_reserved_slots_exist():
    """Phase 4 预留位：waiting_user_confirm 状态与同构底座契约在册，不开发执行器。"""
    from core.agent_runtime.sandbox_contracts import SANDBOX_TASK_STATUSES

    assert "waiting_user_confirm" in SANDBOX_TASK_STATUSES
    assert "outcome_unknown" in SANDBOX_TASK_STATUSES
    from core.agent_runtime.models import TaskPrincipal

    principal = TaskPrincipal.reality("u1", "c1")
    assert principal.realm == "reality"
