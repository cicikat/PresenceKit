"""Phase 2 回归：Sandbox Subagent Runner 多步循环与隔离边界。

覆盖：多步工具自纠后提交结果、步数硬预算收口、TTL 超时、取消即时中断、
Worker 失联落 outcome_unknown、预算提醒注入、messages 零角色/记忆内容、
内部工具集不混入主聊注册表、审计条目有界脱敏。
"""

from __future__ import annotations

import asyncio
import sys
from types import SimpleNamespace

import pytest

from core.agent_runtime.sandbox_contracts import SandboxQuota, SandboxTaskRequest
from core.agent_runtime.sandbox_provider import (
    LocalTempSandboxProvider,
    SandboxProviderError,
)
from core.agent_runtime.sandbox_worker import (
    SANDBOX_SYSTEM_PROMPT,
    SANDBOX_TOOL_NAMES,
    SandboxWorkerRunner,
)


def _turn(*calls):
    return SimpleNamespace(content="", tool_calls=list(calls), assistant_message=None)


def _call(call_id, name, **arguments):
    return {"id": call_id, "name": name, "arguments": arguments}


class _ScriptedLLM:
    def __init__(self, turns):
        self._turns = list(turns)
        self.calls: list[list[dict]] = []
        self.categories: list[str] = []

    async def __call__(self, messages, tools, *, call_category="chat"):
        self.calls.append([dict(m) for m in messages])
        self.categories.append(call_category)
        assert {t["function"]["name"] for t in tools} == SANDBOX_TOOL_NAMES
        if self._turns:
            return self._turns.pop(0)
        return SimpleNamespace(content="done", tool_calls=[], assistant_message=None)


def _request(quota=None, **overrides):
    values = {
        "task_id": "a" * 32,
        "uid": "sandbox-owner",
        "char_id": "sandbox-character",
        "goal": "write the number 42 into result.txt and verify it",
        "quota": quota or SandboxQuota(cmd_timeout_s=5),
    }
    values.update(overrides)
    return SandboxTaskRequest(**values)


async def test_multi_step_self_correction_and_submit():
    llm = _ScriptedLLM([
        _turn(_call("c1", "sandbox_bash", command="exit 3")),
        _turn(_call("c2", "sandbox_write_file", path="result.txt", content="42")),
        _turn(_call("c3", "sandbox_bash", command=f"{sys.executable} -c \"import pathlib; print(pathlib.Path('result.txt').read_text(), end='')\"")),
        _turn(_call("c4", "sandbox_submit_result", summary="wrote and verified 42",
                    artifacts=["result.txt"])),
    ])
    runner = SandboxWorkerRunner(LocalTempSandboxProvider(), chat_turn=llm)
    outcome = await runner.run(_request())
    result = outcome.result
    assert result.status == "completed"
    assert result.steps_used == 4
    assert result.summary == "wrote and verified 42"
    assert outcome.artifact_bytes["result.txt"] == b"42"
    assert result.artifacts == [{"path": "result.txt", "status": "ready", "size": 2}]
    # 第一步 bash 失败被如实记录，之后自纠成功
    assert outcome.audit[0]["tool"] == "sandbox_bash" and outcome.audit[0]["ok"] is False
    assert outcome.audit[0]["exit_code"] == 3
    assert all(entry["ok"] for entry in outcome.audit[1:])
    assert llm.categories == ["sandbox_worker"] * 4


async def test_messages_have_no_persona_or_memory_content():
    llm = _ScriptedLLM([
        _turn(_call("c1", "sandbox_submit_result", summary="ok")),
    ])
    runner = SandboxWorkerRunner(LocalTempSandboxProvider(), chat_turn=llm)
    await runner.run(_request())
    first = llm.calls[0]
    assert first[0] == {"role": "system", "content": SANDBOX_SYSTEM_PROMPT}
    joined = "\n".join(str(m.get("content") or "") for m in first)
    for forbidden in ("prompt_persona", "prompt_memory_layers", "episodic", "mood", "short_term"):
        assert forbidden not in joined


def test_runner_module_does_not_import_persona_or_memory_layers():
    import core.agent_runtime.sandbox_worker as module

    with open(module.__file__, encoding="utf-8") as fh:
        source = fh.read()
    import_lines = [line for line in source.splitlines()
                    if line.startswith(("import ", "from "))]
    for forbidden in ("prompt_persona", "prompt_memory_layers", "episodic", "mood_state", "short_term"):
        assert not any(forbidden in line for line in import_lines), forbidden


async def test_step_budget_exhaustion_fails_honestly():
    llm = _ScriptedLLM([
        _turn(_call("c1", "sandbox_bash", command="true")),
        _turn(_call("c2", "sandbox_bash", command="true")),
        _turn(_call("c3", "sandbox_bash", command="true")),
    ])
    runner = SandboxWorkerRunner(
        LocalTempSandboxProvider(), chat_turn=llm)
    outcome = await runner.run(_request(quota=SandboxQuota(cmd_timeout_s=5, max_steps=3)))
    assert outcome.result.status == "failed"
    assert outcome.result.error_code == "sandbox_step_budget_exhausted"
    assert outcome.result.steps_used == 3
    # 临近预算时注入收口提醒
    last_messages = llm.calls[-1]
    assert any("Budget reminder" in str(m.get("content") or "") for m in last_messages)


async def test_cancel_stops_loop_immediately():
    event = asyncio.Event()

    class _CancellingLLM(_ScriptedLLM):
        async def __call__(self, messages, tools, *, call_category="chat"):
            event.set()
            return await super().__call__(messages, tools, call_category=call_category)

    llm = _CancellingLLM([_turn(_call("c1", "sandbox_bash", command="true"))])
    runner = SandboxWorkerRunner(LocalTempSandboxProvider(), chat_turn=llm)
    outcome = await runner.run(_request(), cancel_event=event)
    assert outcome.result.status == "cancelled"
    assert outcome.result.steps_used == 1


async def test_ttl_timeout_status():
    llm = _ScriptedLLM([_turn(_call("c1", "sandbox_bash", command="true"))])
    runner = SandboxWorkerRunner(LocalTempSandboxProvider(), chat_turn=llm)
    outcome = await runner.run(_request(quota=SandboxQuota(task_ttl_s=0, cmd_timeout_s=5)))
    assert outcome.result.status == "timeout"
    assert outcome.result.error_code == "sandbox_task_ttl_exceeded"


async def test_worker_loss_is_outcome_unknown():
    class _DeadProvider(LocalTempSandboxProvider):
        async def exec_command(self, session_id, command, *, timeout_s=None):
            raise SandboxProviderError("sandbox_worker_unavailable")

    llm = _ScriptedLLM([_turn(_call("c1", "sandbox_bash", command="true"))])
    runner = SandboxWorkerRunner(_DeadProvider(), chat_turn=llm)
    outcome = await runner.run(_request())
    assert outcome.result.status == "outcome_unknown"
    assert outcome.result.error_code == "sandbox_worker_unavailable"


async def test_llm_exception_lands_in_error_detail_redacted():
    """LLM 调用抛错：error_code 不变，原始异常（类型+消息）经脱敏进 error_detail。

    防的回归：上游报错只落笼统 sandbox_llm_error、任务记录查不到真因；
    同时保证异常文本里的密钥样式字符串不会原样落盘。
    """
    secret = "sk-proj-abcdefgh12345678abcd"

    class _FailingLLM(_ScriptedLLM):
        async def __call__(self, messages, tools, *, call_category="chat"):
            raise RuntimeError(f"upstream 429: group saturated (key {secret})")

    runner = SandboxWorkerRunner(LocalTempSandboxProvider(), chat_turn=_FailingLLM([]))
    outcome = await runner.run(_request())
    result = outcome.result
    assert result.status == "failed"
    assert result.error_code == "sandbox_llm_error"
    assert result.summary == "Model call failed."
    assert "RuntimeError" in result.error_detail
    assert "upstream 429: group saturated" in result.error_detail
    assert secret not in result.error_detail
    # to_dict 带出新字段，落盘/观测链不需要再做特殊处理
    assert result.to_dict()["error_detail"] == result.error_detail


def test_result_error_detail_defaults_and_legacy_from_dict():
    """error_detail 默认空；旧记录缺字段时 from_dict 容错为 ""，往返不丢。"""
    from core.agent_runtime.sandbox_contracts import SandboxTaskResult

    legacy = SandboxTaskResult.from_dict({"task_id": "t", "status": "failed"})
    assert legacy.error_detail == ""
    fresh = SandboxTaskResult(
        task_id="t", status="failed", error_detail="RuntimeError: boom")
    assert SandboxTaskResult.from_dict(fresh.to_dict()).error_detail == "RuntimeError: boom"


async def test_internal_tools_not_in_main_registry():
    from core.tool_runtime.state import _TOOL_REGISTRY

    for name in SANDBOX_TOOL_NAMES:
        assert name not in _TOOL_REGISTRY


def test_audit_entries_are_bounded_and_redacted():
    from core.agent_runtime import sandbox_store

    record: dict = {"task_id": "t", "audit": []}
    sandbox_store.append_audit(record, {
        "tool": "sandbox_bash", "ok": True, "exit_code": 0,
        "snippet": "x" * 5000,
    })
    entry = record["audit"][0]
    assert len(entry["snippet"]) <= sandbox_store.MAX_AUDIT_SNIPPET_CHARS
    assert set(entry) == {"at", "step", "tool", "ok", "exit_code", "duration_s", "snippet"}
