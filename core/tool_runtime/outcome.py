"""Generic tool outcome and receipt handling."""
from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Any

from core.tool_runtime.contracts import ToolExecutionOutcome
from core.tool_runtime.state import _TOOL_REGISTRY

logger = logging.getLogger("core.tool_dispatcher")
_MCP_SERVER_ERROR_PREFIX = "MCP 工具返回错误: "


def _log_execute_failure_context(tool_name: str, tool_args: dict, origin: str) -> None:
    """Content-free diagnostics, including tools with private arguments."""
    argument_count = len(tool_args) if isinstance(tool_args, dict) else 0
    logger.error(
        "[tool_dispatcher.execute] failure context: tool=%s origin=%s argument_count=%d",
        tool_name, origin, argument_count,
    )


def log_execution_error(tool_name, origin, error):
    logger.error(
        "[tool_dispatcher.execute] tool=%s origin=%s error_type=%s",
        tool_name, origin, type(error).__name__,
    )


def _mcp_server_reported_error(error: Exception) -> str | None:
    """Return an actionable server error without exposing transport failures."""
    if isinstance(error, RuntimeError) and str(error).startswith(_MCP_SERVER_ERROR_PREFIX):
        return str(error)[len(_MCP_SERVER_ERROR_PREFIX):].strip() or None
    return None


def _execution_outcome(
    status: str,
    result: str | None = None,
    confirmation_request: str | None = None,
    *,
    missing_parameters: list[str] | tuple[str, ...] = (),
) -> ToolExecutionOutcome:
    return ToolExecutionOutcome(
        status=status,
        result=result,
        confirmation_request=confirmation_request,
        missing_parameters=tuple(missing_parameters),
    )


def private_receipt(tool_name):
    """Whether an action trace must omit tool arguments and result content."""
    return bool(_TOOL_REGISTRY.get(tool_name, {}).get("private_receipt", False))


def scoped_event_tool(tool_name):
    """Whether the trace records only a scoped event receipt, not content."""
    return bool(_TOOL_REGISTRY.get(tool_name, {}).get("scoped_event_trace", False))


@dataclass(frozen=True)
class ResultDisposition:
    status: str
    trace_status: str | None
    observer_status: str | None


def _receipt_disposition(tool_result) -> ResultDisposition:
    validity = (tool_result.meta or {}).get("validity")
    if validity == "current_turn":
        return ResultDisposition("tool_executed", "ok", "finished")
    if validity == "outcome_unknown":
        return ResultDisposition("outcome_unknown", None, "outcome_unknown")
    return ResultDisposition("tool_failed", "failed", "failed")


def classify_result(tool_name, result, tool_result):
    """Interpret the result contract declared by the registered tool spec."""
    spec = _TOOL_REGISTRY.get(tool_name, {})
    if (tool_result.meta or {}).get("execution_status") == "failed":
        return ResultDisposition("tool_failed", "failed", "failed")

    classifier = spec.get("classify_result")
    if callable(classifier):
        try:
            disposition = classifier(result, tool_result)
            if disposition is not None:
                return disposition
        except Exception:
            logger.warning("[tool_dispatcher] result classifier failed: tool=%s", tool_name, exc_info=True)
            return ResultDisposition("tool_failed", "failed", "failed")

    validity_mode = spec.get("receipt_validity_mode")
    if validity_mode == "required":
        return _receipt_disposition(tool_result)
    if validity_mode == "tool_result":
        from core.tools.tool_result import ToolResult
        if isinstance(result, ToolResult):
            return _receipt_disposition(tool_result)
    if validity_mode == "scoped":
        validity = (tool_result.meta or {}).get("validity")
        if validity != "current_turn":
            status = "outcome_unknown" if validity == "outcome_unknown" else "tool_failed"
            return ResultDisposition(status, "failed", None)
    return None


def failure_hint(tool_name, error, char_id):
    """Resolve an actionable domain hint without importing domain modules."""
    spec = _TOOL_REGISTRY.get(tool_name, {})
    hint_fn = spec.get("failure_hint_fn")
    if callable(hint_fn):
        try:
            hint = hint_fn(error, char_id)
            if hint:
                return str(hint)
        except Exception:
            logger.debug("[tool_dispatcher] failure hint hook failed: tool=%s", tool_name, exc_info=True)
    return _mcp_server_reported_error(error)
