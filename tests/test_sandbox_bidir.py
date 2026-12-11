"""PR-2 回归：主↔子代理双向交互升级。

覆盖：sandbox_ask_supervisor 冻结落 waiting_input（会话不销毁、状态落盘、
唤醒信号走既有 Autonomy 队列）、reply_sandbox_task 原地续接与步数累计、
容器已回收时诚实落 failed + sandbox_session_not_found（outcome_unknown
语义）、credential_ids 经 Vault 校验拒绝未知 ID（PR-3 更新）、format_live_status_hint
三类任务覆盖 + 无任务空串 + reported_at 打标后不再出现、四个沙盒工具
云沙盒工具分类发现。
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from core.agent_runtime import sandbox_store, sandbox_tasks
from core.agent_runtime.models import TaskPrincipal
from core.agent_runtime.sandbox_provider import LocalTempSandboxProvider

UID = "bidir-owner"
CHAR = "bidir-character"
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


def _enable(monkeypatch):
    cfg = {"sandbox": {
        "enabled": True,
        "provider": "remote_http",
        "endpoint": "https://node.example.test:8710",
        "cmd_timeout_s": 5,
        "task_ttl_s": 600,
        "max_steps": 10,
    }}
    monkeypatch.setattr("core.config_loader.get_config", lambda: cfg)
    return cfg


@pytest.fixture(autouse=True)
def _provider():
    provider = LocalTempSandboxProvider()
    sandbox_tasks.set_provider_override(provider)
    yield provider
    sandbox_tasks.set_provider_override(None)
    sandbox_tasks.set_chat_turn_override(None)


async def _wait_status(task_id: str, statuses: set[str], timeout=10.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        view = sandbox_tasks.get_sandbox_task(PRINCIPAL, task_id, collect_artifacts=False)
        if view["status"] in statuses:
            return view
        await asyncio.sleep(0.05)
    raise AssertionError(f"sandbox task did not reach {statuses}")


async def _start_parked(monkeypatch, provider, extra_turns=()):
    """Start a task whose subagent parks itself with a question on step 1."""
    _enable(monkeypatch)
    sandbox_tasks.set_chat_turn_override(_LLM([
        _turn(_call("c1", "sandbox_ask_supervisor",
                    question="Which output format should I use?",
                    need_credential=False)),
        *extra_turns,
    ]))
    receipt = await sandbox_tasks.start_sandbox_task(
        PRINCIPAL, goal="produce a report", request_id="req-bidir-0001")
    view = await _wait_status(receipt["task_id"], {"waiting_input"})
    return receipt["task_id"], view


async def test_waiting_input_parks_without_destroying_session(sandbox, monkeypatch, _provider):
    task_id, view = await _start_parked(monkeypatch, _provider)
    assert view["status"] == "waiting_input"
    assert view["waiting_question"] == "Which output format should I use?"
    assert view["need_credential"] is False
    record = sandbox_store.load_record(UID, CHAR, task_id)
    assert record["status"] == "waiting_input"
    waiting = record["waiting"]
    assert waiting["steps_used"] == 1
    assert waiting["messages"], "frozen messages must be persisted"
    # 会话未销毁：provider 里仍能查到冻结的 session
    assert waiting["session_id"] in _provider._sessions
    # waiting_input 是任务状态而非结果终态
    from core.agent_runtime.sandbox_contracts import (
        SANDBOX_RESULT_STATUSES,
        SANDBOX_TASK_STATUSES,
        SandboxTaskResult,
    )
    assert "waiting_input" in SANDBOX_TASK_STATUSES
    assert "waiting_input" not in SANDBOX_RESULT_STATUSES
    with pytest.raises(ValueError):
        SandboxTaskResult(task_id=task_id, status="waiting_input")
    # 唤醒走既有 Autonomy 信号队列，新增 source 与完成信号并存
    from core.autonomy.store import drain_pending_signals
    signals = drain_pending_signals(UID, CHAR)
    waiting_signals = [s for s in signals if s.source == "sandbox_task_waiting_input"]
    assert len(waiting_signals) == 1
    assert waiting_signals[0].evidence[0]["read_tool"] == "reply_sandbox_task"
    # 状态条能看到追问
    hint = sandbox_tasks.format_live_status_hint(UID, CHAR)
    assert "Which output format" in hint


async def test_reply_resumes_in_place_and_completes(sandbox, monkeypatch, _provider):
    task_id, _ = await _start_parked(monkeypatch, _provider, extra_turns=[
        _turn(_call("c2", "sandbox_submit_result", summary="used markdown")),
    ])
    record = sandbox_store.load_record(UID, CHAR, task_id)
    session_id = record["waiting"]["session_id"]
    receipt = await sandbox_tasks.reply_sandbox_task(
        PRINCIPAL, task_id, reply_text="Use markdown.")
    assert receipt == {"task_id": task_id, "status": "running", "resumed": True}
    view = await _wait_status(task_id, {"completed"})
    assert view["summary"] == "used markdown"
    # 步数累计：提问 1 步 + 续接提交 1 步
    assert view["steps_used"] == 2
    # 完工后原会话按常销毁
    assert session_id not in _provider._sessions
    # get 已打 reported_at（终态读取）→ 状态条不再刷屏
    assert view["reported_at"] is not None
    assert task_id[:8] not in sandbox_tasks.format_live_status_hint(UID, CHAR)


async def test_reply_after_session_recycled_fails_honestly(sandbox, monkeypatch, _provider):
    task_id, _ = await _start_parked(monkeypatch, _provider)
    record = sandbox_store.load_record(UID, CHAR, task_id)
    await _provider.destroy_session(record["waiting"]["session_id"])
    view = await sandbox_tasks.reply_sandbox_task(
        PRINCIPAL, task_id, reply_text="Use markdown.")
    assert view["status"] == "failed"
    assert view["error_code"] == "sandbox_session_not_found"
    assert "outcome_unknown" in view["summary"]
    record = sandbox_store.load_record(UID, CHAR, task_id)
    assert record["status"] == "failed"


async def test_reply_rejects_unknown_credential_ids(sandbox, monkeypatch, _provider):
    # PR-3 起 credential_ids 走真实 Vault 校验：不存在的 ID 明确拒绝。
    task_id, _ = await _start_parked(monkeypatch, _provider)
    with pytest.raises(sandbox_tasks.SandboxTaskError) as excinfo:
        await sandbox_tasks.reply_sandbox_task(
            PRINCIPAL, task_id, reply_text="x", credential_ids=["cred-1"])
    assert excinfo.value.code == "credential_disabled_or_missing"
    # 任务仍停在 waiting_input，没有被静默吞掉
    assert sandbox_store.load_record(UID, CHAR, task_id)["status"] == "waiting_input"


async def test_reply_requires_waiting_input(sandbox, monkeypatch, _provider):
    _enable(monkeypatch)
    sandbox_tasks.set_chat_turn_override(_LLM([
        _turn(_call("c1", "sandbox_submit_result", summary="instant")),
    ]))
    receipt = await sandbox_tasks.start_sandbox_task(
        PRINCIPAL, goal="quick", request_id="req-bidir-0002")
    await _wait_status(receipt["task_id"], {"completed"})
    with pytest.raises(sandbox_tasks.SandboxTaskError) as excinfo:
        await sandbox_tasks.reply_sandbox_task(PRINCIPAL, receipt["task_id"], reply_text="late")
    assert excinfo.value.code == "sandbox_task_not_waiting_input"
    with pytest.raises(sandbox_tasks.SandboxTaskError) as excinfo:
        await sandbox_tasks.reply_sandbox_task(PRINCIPAL, "f" * 32, reply_text="ghost")
    assert excinfo.value.code == "sandbox_task_not_found"


async def test_cancel_waiting_task_lands_cancelled(sandbox, monkeypatch, _provider):
    task_id, _ = await _start_parked(monkeypatch, _provider)
    view = sandbox_tasks.cancel_sandbox_task(PRINCIPAL, task_id)
    assert view["status"] == "cancelled"
    assert sandbox_store.load_record(UID, CHAR, task_id)["status"] == "cancelled"


def test_live_status_hint_covers_three_kinds_and_reported(sandbox):
    def _record(task_id, status, **extra):
        record = {
            "task_id": task_id, "uid": UID, "char_id": CHAR, "status": status,
            "created_at": 1.0, "updated_at": extra.pop("updated_at", 1.0),
            "audit": [], "result": None,
        }
        record.update(extra)
        sandbox_store.save_record(record)

    assert sandbox_tasks.format_live_status_hint(UID, CHAR) == ""
    _record("a" * 32, "running", updated_at=4.0)
    _record("b" * 32, "waiting_input", updated_at=3.0,
            waiting={"question": "Need the API base URL?", "need_credential": False})
    # 无 reported_at 字段的老记录（向后兼容）视为未转述
    _record("c" * 32, "completed", updated_at=2.0,
            result={"status": "completed", "summary": "old style result"})
    _record("d" * 32, "failed", updated_at=1.0, reported_at=123.0,
            result={"status": "failed", "summary": "already reported"})
    hint = sandbox_tasks.format_live_status_hint(UID, CHAR)
    lines = hint.splitlines()
    assert 1 <= len(lines) <= 4
    assert "aaaaaaaa" in hint and "正在后台运行" in hint
    assert "Need the API base URL?" in hint
    assert "old style result" in hint
    assert "already reported" not in hint


def test_sandbox_tools_share_cloud_discovery_entry(sandbox, monkeypatch):
    _enable(monkeypatch)
    from core.tool_runtime.registry import build_registry, get_loop_direct_tool_names
    from core.tool_runtime.state import _TOOL_REGISTRY

    build_registry(_TOOL_REGISTRY)
    for name in ("start_sandbox_task", "get_sandbox_task",
                 "cancel_sandbox_task", "reply_sandbox_task"):
        assert name in _TOOL_REGISTRY, name
        assert _TOOL_REGISTRY[name]["discovery_group"] == "cloud_tasks", name
        assert "invoke" in _TOOL_REGISTRY[name], name
        assert _TOOL_REGISTRY[name]["examples"] and _TOOL_REGISTRY[name]["keywords"], name
        assert name not in get_loop_direct_tool_names(), name
    assert _TOOL_REGISTRY["reply_sandbox_task"]["is_enabled"]() is True
    # 子代理内部工具不进主注册表
    assert "sandbox_ask_supervisor" not in _TOOL_REGISTRY
