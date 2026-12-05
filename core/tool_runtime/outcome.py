"""Generic tool outcome and receipt handling."""
from __future__ import annotations

from dataclasses import dataclass
import logging
import json
import re
from difflib import get_close_matches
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
    """Internal diagnostic log: tool/origin, exception type, redacted message
    and stack (exc_info) so the call site can be located.  The exception
    message is redacted first — secrets and absolute paths never reach the
    log through this entry, and nothing here is shown to the Agent."""
    try:
        import traceback as _tb
        from core.errors.redaction import redact_diagnostic, redact_text
        safe_message = redact_text(error)
        # Format the stack ourselves and redact it: passing exc_info would
        # let the raw exception text (secrets, paths) bypass redaction when
        # a handler without the global redacting formatter renders it.
        safe_trace = redact_diagnostic(
            "".join(_tb.format_exception(type(error), error, error.__traceback__))
        ) if isinstance(error, BaseException) else ""
    except Exception:
        safe_message, safe_trace = "<unavailable>", ""
    logger.error(
        "[tool_dispatcher.execute] tool=%s origin=%s error_type=%s error=%s\n%s",
        tool_name, origin, type(error).__name__, safe_message, safe_trace,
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
        failure_code=("unknown_tool" if status == "tool_unknown" else status)
        if status not in {"tool_executed", "confirmation_required", "discovery", "outcome_unknown"} else None,
        failure_reason=("调用未完成，请核对当前权限、参数与可用状态。"
                        if status not in {"tool_executed", "confirmation_required", "discovery", "outcome_unknown"} else None),
    )


def safe_failure_reason(value: str) -> str:
    """Bound diagnostics; exceptions themselves must never be passed here."""
    value = re.sub(r'(?i)(?:https?|wss?)://\S+', '<address>', str(value))
    value = re.sub(r'(?i)(?:[a-z]:[\\/]|/(?:home|opt|tmp|etc|users|private)/)\S+', '<path>', value)
    value = re.sub(r'(?i)(?:bearer\s+\S+|(?:token|secret|password|api[_-]?key)\s*[:=]\s*\S+)', '<redacted>', value)
    return ' '.join(value.split())[:400]


def failure_outcome(code: str, reason: str, *, suggestions=(), status=None, missing_parameters=()):
    reason = safe_failure_reason(reason)
    suggestions = tuple(name for name in suggestions if re.fullmatch(r'[\w.-]{1,128}', name))[:3]
    payload = {'failure_code': code, 'reason': reason, 'suggestions': list(suggestions)}
    return ToolExecutionOutcome(
        status=status or code, result=json.dumps(payload, ensure_ascii=False),
        missing_parameters=tuple(missing_parameters), failure_code=code,
        failure_reason=reason, suggestions=suggestions,
    )


_CODE_TOKEN_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")


def tool_result_failure(tool_result, *, default_status: str = "tool_failed"):
    """Build the outcome for a ToolResult that reports failure (E0-03).

    Producers store either a stable code token in meta.failure_reason
    (e.g. ``permission_denied`` / ``record_not_found``) or an explicit
    meta.failure_code plus a human reason.  Both must survive into the
    ToolExecutionOutcome (and from there into tool_audit / action_trace);
    earlier conversion branches dropped them and substituted a generic
    ``tool_failed``.  Returns None when the ToolResult does not report
    failure.  ``outcome_unknown`` is preserved as its own status and is
    never downgraded to a plain failure.
    """
    meta = getattr(tool_result, "meta", None) or {}
    execution_status = str(meta.get("execution_status") or "")
    validity = str(meta.get("validity") or "")
    if execution_status not in {"failed", "outcome_unknown"} and validity != "outcome_unknown":
        return None
    status = "outcome_unknown" if (
        execution_status == "outcome_unknown" or validity == "outcome_unknown"
    ) else default_status
    raw_code = str(meta.get("failure_code") or meta.get("error_code") or "")
    raw_reason = str(meta.get("failure_reason") or "")
    code = raw_code if _CODE_TOKEN_RE.match(raw_code) else ""
    reason = raw_reason
    if not code and _CODE_TOKEN_RE.match(raw_reason):
        code, reason = raw_reason, ""
    if not reason:
        summary = str(getattr(tool_result, "safe_summary", "") or "")
        reason = summary or "调用未完成，请核对当前权限、参数与可用状态。"
    if status == "outcome_unknown":
        return ToolExecutionOutcome(
            status="outcome_unknown",
            result=str(getattr(tool_result, "safe_summary", "") or ""),
            failure_code=code or "outcome_unknown",
            failure_reason=safe_failure_reason(reason),
        )
    return failure_outcome(code or "tool_failed", reason, status=status)


def rejected_call(tool_name, tool_args, uid, char_id, *, origin, offered_names,
                  available_names=None, category=None, code=None, reason_override=None):
    """Audit a rejected protocol call without executing it or widening its surface."""
    pool = set(offered_names if available_names is None else available_names)
    if category and tool_name in pool:
        code = code or 'unoffered_call'
        reason = f'本轮未提供该工具的定义。先调用 load_tools_{category}，等下一轮拿到 schema 后再调用；本次未执行。'
        suggestions = [f'load_tools_{category}'] if f'load_tools_{category}' in offered_names else []
    else:
        code = code or ('unknown_tool' if tool_name not in _TOOL_REGISTRY else 'tool_not_allowed')
        reason = {
            'unknown_tool': '不存在该名称的工具。请核对名称并使用当前提供的工具。',
            'timeout': '工具等待超时，未取得可确认的结果。',
            'tool_failed': '工具执行链内部失败，未取得可确认的结果。',
        }.get(code, '本轮未提供或无权调用该工具；本次未执行。')
        suggestions = get_close_matches(str(tool_name), sorted(pool), n=3, cutoff=.6)
    result = failure_outcome(code, reason_override or reason, suggestions=suggestions,
                             status='tool_unknown' if code == 'unknown_tool' else 'tool_failed')
    from core.tool_audit import record
    record(uid, char_id, tool=tool_name, args=tool_args, origin=origin, outcome=result)
    return result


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
