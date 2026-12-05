"""E0-03: ToolResult failure semantics must survive the whole chain.

ToolResult(meta={execution_status: failed, failure_reason: <code>})
  -> ToolExecutionOutcome -> tool_audit -> action_trace
must keep the same stable failure code and safe reason.  Guards the
regression where conversion branches dropped meta.failure_reason and
replaced e.g. permission_denied with a generic tool_failed, and where a
failure ToolResult with a safe_summary was mistaken for success.
"""
from __future__ import annotations

import importlib
import logging

import pytest


@pytest.fixture(autouse=True)
def _registry():
    import core.tool_dispatcher as td
    if not td._TOOL_REGISTRY:
        importlib.reload(td)


def _config(monkeypatch):
    monkeypatch.setattr(
        "core.config_loader.get_config",
        lambda: {"tools": {}, "scheduler": {"owner_id": ""}},
    )


async def _run(monkeypatch, func):
    import core.tool_dispatcher as td
    from core.session_state import SessionState
    monkeypatch.setitem(td._TOOL_REGISTRY["get_time"], "func", func)
    return await td.execute_structured(
        tool_name="get_time", tool_args={}, user_id="u_e03", target_id="u_e03",
        is_group=False, session_state=SessionState(), origin="user_live",
        char_id="char_e03",
    )


def _tool_result(meta, summary="执行未完成"):
    from core.tools.tool_result import ToolResult
    return ToolResult(raw_data="", safe_summary=summary, meta=meta)


@pytest.mark.asyncio
async def test_finance_style_permission_denied_reaches_outcome_and_audit(sandbox, monkeypatch):
    _config(monkeypatch)

    async def denied(**kwargs):
        return _tool_result(
            {"execution_status": "failed", "failure_reason": "permission_denied"},
            summary="财务记录未授权读取，不能据此认定没有记录。",
        )

    outcome = await _run(monkeypatch, denied)
    assert outcome.status == "tool_failed"
    assert outcome.failure_code == "permission_denied"

    from core.tool_audit import query
    rows = query("u_e03", "char_e03")
    assert rows and rows[0]["error_code"] == "permission_denied"


@pytest.mark.asyncio
async def test_life_media_style_record_not_found_reaches_outcome(sandbox, monkeypatch):
    _config(monkeypatch)

    async def missing(**kwargs):
        return _tool_result(
            {"execution_status": "failed", "failure_reason": "record_not_found"},
            summary="生活记录不存在或已撤回。",
        )

    outcome = await _run(monkeypatch, missing)
    assert outcome.status == "tool_failed"
    assert outcome.failure_code == "record_not_found"
    assert outcome.failure_reason  # safe reason preserved, not dropped


@pytest.mark.asyncio
async def test_failure_reason_text_reaches_audit_and_trace_agree(sandbox, monkeypatch):
    _config(monkeypatch)

    async def failed(**kwargs):
        return _tool_result(
            {"execution_status": "failed", "failure_code": "dependency_unavailable",
             "failure_reason": "upstream service offline"},
            summary="依赖不可用",
        )

    outcome = await _run(monkeypatch, failed)
    assert outcome.failure_code == "dependency_unavailable"
    assert outcome.failure_reason == "upstream service offline"

    from core.tool_audit import query
    rows = query("u_e03", "char_e03")
    assert rows[0]["error_code"] == outcome.failure_code
    assert rows[0]["failure_reason"] == outcome.failure_reason


@pytest.mark.asyncio
async def test_outcome_unknown_tool_result_is_not_replayed_or_failed(sandbox, monkeypatch):
    _config(monkeypatch)

    async def unknown(**kwargs):
        return _tool_result(
            {"execution_status": "outcome_unknown", "validity": "outcome_unknown",
             "failure_reason": "dispatched_then_disconnected"},
            summary="结果未知",
        )

    outcome = await _run(monkeypatch, unknown)
    assert outcome.status == "outcome_unknown"
    assert outcome.failure_code != "tool_failed"


@pytest.mark.asyncio
async def test_internal_exception_gets_redacted_diagnostic_log(sandbox, monkeypatch, caplog):
    _config(monkeypatch)
    secret = "sk-live-1234567890abcdef"

    async def boom(**kwargs):
        raise TypeError(f"bad arg token={secret} at /home/hatch/private/x.py")

    with caplog.at_level(logging.ERROR, logger="core.tool_dispatcher"):
        outcome = await _run(monkeypatch, boom)
    assert outcome.status == "tool_failed"
    blob = caplog.text
    assert "get_time" in blob and "TypeError" in blob
    assert "Traceback" in blob  # internal diagnostics must locate the call site
    assert secret not in blob
    assert "/home/hatch" not in blob
    assert secret not in (outcome.result or "")
    assert "/home/hatch" not in (outcome.result or "")


@pytest.mark.asyncio
async def test_mcp_style_hint_is_preserved(sandbox, monkeypatch):
    _config(monkeypatch)

    async def mcp_fail(**kwargs):
        raise RuntimeError("MCP 工具返回错误: command 参数必填")

    outcome = await _run(monkeypatch, mcp_fail)
    assert outcome.status == "tool_failed"
    assert "command 参数必填" in (outcome.result or "")
