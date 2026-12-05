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


async def test_llm_failure_error_detail_visible_in_read_chain(sandbox, monkeypatch):
    """LLM 失败任务：真因经落盘后在主端读取与观测详情两条链都看得到。

    防的回归：error_detail 只写进 result 对象、被 _public_record /
    observability_task_detail 的显式字段挑选过滤掉，面板和主脑仍看不到。
    """
    _enable(monkeypatch)

    class _FailingLLM:
        async def __call__(self, messages, tools, *, call_category="chat"):
            raise RuntimeError("upstream 429: group saturated")

    sandbox_tasks.set_chat_turn_override(_FailingLLM())
    receipt = await sandbox_tasks.start_sandbox_task(
        PRINCIPAL, goal="will fail at the model call", request_id="req-llm-fail-01")
    view = await _wait_terminal(receipt["task_id"])
    assert view["status"] == "failed"
    assert view["error_code"] == "sandbox_llm_error"
    assert "RuntimeError" in view["error_detail"]
    assert "upstream 429: group saturated" in view["error_detail"]
    detail = sandbox_tasks.observability_task_detail(receipt["task_id"])
    assert detail is not None
    assert detail["error_detail"] == view["error_detail"]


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


async def test_autonomy_wake_collects_sandbox_artifacts(sandbox, monkeypatch):
    """B2 回归：沙盒完成信号唤醒 autonomy 后，主脑调 get_sandbox_task 收集到的
    产物必须能被 talk_owner 送出路径带走（turn_sink 在送出时 drain 本轮收集）；
    若 _run_locked 不开 begin_turn_collection，_collect 会因收集未开启而空转丢附件。
    第二段验证：没 talk 送出的轮次，finally 兜底 drain 清零、不串下一轮。"""
    _enable(monkeypatch)
    sandbox_tasks.set_chat_turn_override(_LLM([
        _turn(_call("c1", "sandbox_write_file", path="result.txt", content="42")),
        _turn(_call("c2", "sandbox_submit_result", summary="produced result.txt",
                    artifacts=["result.txt"])),
    ]))
    receipt = await sandbox_tasks.start_sandbox_task(
        PRINCIPAL, goal="write 42 into result.txt", request_id="req-wake-0001")
    view = await _wait_terminal(receipt["task_id"])
    assert view["status"] == "completed"
    artifact_id = view["artifacts"][0]["artifact_id"]
    from core.autonomy.store import drain_pending_signals
    signals = drain_pending_signals(UID, CHAR)
    assert any(s.source == "sandbox_task_completed" for s in signals)

    from core.autonomy import runner, store
    from core.autonomy.models import Job, Run
    from core.tools import chat_artifacts

    state = store.load(UID, CHAR)
    state["config"]["enabled"] = True
    monkeypatch.setattr("core.autonomy.runner._user_became_active", lambda _uid: False)
    monkeypatch.setattr(runner.policy, "admission", lambda *a, **k: None)
    monkeypatch.setattr(runner.policy, "allowed_tools", lambda *a, **k: [
        {"type": "function", "function": {"name": "get_sandbox_task", "parameters": {}}}])
    monkeypatch.setattr(runner.talk_gate, "check", lambda *a, **k: ("allow", "ok"))
    drained: dict = {}

    async def fake_send(uid, char_id, text, **kwargs):
        # 复刻 turn_sink 送出时的收口动作：drain 本轮收集并随消息带出
        drained["items"] = chat_artifacts.drain_turn_artifacts()
        drained["text"] = text
        return True, "ok"

    monkeypatch.setattr(runner.talk_gate, "send", fake_send)

    async def fake_execute(name, args, job, session, cfg, run):
        assert name == "get_sandbox_task"
        return sandbox_tasks.get_sandbox_task(PRINCIPAL, receipt["task_id"]), "ok"

    monkeypatch.setattr(runner, "_execute_tool", fake_execute)

    def _script(*turns):
        calls = iter(turns)

        async def chat_turn(*a, **k):
            return next(calls)
        return chat_turn

    get_call = SimpleNamespace(
        tool_calls=[{"id": "t1", "name": "get_sandbox_task",
                     "arguments": {"task_id": receipt["task_id"]}}],
        continuation_items=[], assistant_message={})
    talk_call = SimpleNamespace(
        tool_calls=[{"id": "t2", "name": "talk_owner",
                     "arguments": {"text": "沙盒任务完成了，结果文件已经带回。",
                                   "reason": "current observation"}}],
        continuation_items=[], assistant_message={})
    empty_turn = SimpleNamespace(tool_calls=[], continuation_items=[], assistant_message={})

    monkeypatch.setattr("core.llm_client.chat_turn", _script(get_call, talk_call))
    run = await runner._run_locked(
        Job(uid=UID, char_id=CHAR, source="signal"), state,
        Run(uid=UID, char_id=CHAR, source="signal", job_id="job-wake"))
    assert run.talk_sent is True
    assert [item["id"] for item in drained["items"]] == [artifact_id]
    assert chat_artifacts.peek_turn_artifacts() == []

    # 无 talk 送出的轮次：收集到的产物必须被 finally 兜底清零，不串轮
    monkeypatch.setattr("core.llm_client.chat_turn", _script(get_call, empty_turn))
    run2 = await runner._run_locked(
        Job(uid=UID, char_id=CHAR, source="signal"), state,
        Run(uid=UID, char_id=CHAR, source="signal", job_id="job-wake-2"))
    assert run2.talk_sent is False
    assert chat_artifacts.peek_turn_artifacts() == []
