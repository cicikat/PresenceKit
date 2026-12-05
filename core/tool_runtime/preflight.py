"""Deterministic preflight contract for tool execution (Batch 04 · B2).

WORKORDER §14 requires every tool call to pass deterministic preconditions
before execution and a verification step after it, with each failure form
reported through a structured receipt.  This module maps the nine failure
forms onto the existing EIR outcome contract
(:func:`core.tool_runtime.outcome.failure_outcome` and the
``ToolExecutionOutcome`` fields) — it does not introduce a parallel error
format:

===============================  ======================  ==================
form                             failure_code            produced by
===============================  ======================  ==================
tool does not exist              unknown_tool            execution (existing)
parameters incomplete/invalid    missing_parameters /    execution (existing)
                                 arguments_invalid
permission denied                permission_denied       policy gates
external service unavailable     service_unavailable     availability_check
data version conflict            version_conflict        version_check /
                                                         VersionConflictError
duplicate submission             duplicate_submission    idempotency registry
partial success                  partial_success         meta execution_status
execution timeout                timeout                 timeout_s / TimeoutError
success claimed but not stored   write_not_verified      verify_result hook
===============================  ======================  ==================

Domain behaviour stays in tool specs: the runtime only interprets the
declared hooks (``availability_check`` / ``version_check`` /
``idempotency_key`` / ``verify_result`` / ``timeout_s``).  Preflight never
decides business logic and never widens an existing permission gate.

Kill switch: ``tool_preflight.enabled=false`` in config returns every path
to the pre-batch behaviour (no availability/version/idempotency checks, no
write verification, no enforced per-tool timeout).
"""
from __future__ import annotations

import inspect
import logging
from typing import Any

from core.tool_runtime.contracts import ToolExecutionOutcome
from core.tool_runtime.outcome import failure_outcome

logger = logging.getLogger("core.tool_dispatcher")

#: Failure codes a model can correct on the next loop round by fixing the
#: tool name or the arguments.  The tool loop charges rounds whose outcomes
#: are all in this set to the retry budget instead of the business budget.
CORRECTABLE_FAILURE_CODES = frozenset({
    "unknown_tool", "arguments_invalid", "missing_parameters", "tool_not_allowed",
    "unoffered_call",
})


def preflight_enabled() -> bool:
    """Resolve the batch-04 kill switch; defaults on, fail-open to on."""
    try:
        from core import config_loader

        cfg = config_loader.get_config() or {}
        section = cfg.get("tool_preflight", {}) if isinstance(cfg, dict) else {}
        if isinstance(section, dict):
            return bool(section.get("enabled", True))
    except Exception:
        logger.debug("[tool_preflight] config read failed; defaulting on", exc_info=True)
    return True


def configured_timeout_s(spec: dict) -> float | None:
    """Per-tool timeout: spec wins, then config ``tool_preflight.timeout_s``."""
    value = spec.get("timeout_s")
    if value is None:
        try:
            from core import config_loader

            cfg = config_loader.get_config() or {}
            section = cfg.get("tool_preflight", {}) if isinstance(cfg, dict) else {}
            if isinstance(section, dict):
                value = section.get("timeout_s")
        except Exception:
            value = None
    try:
        timeout = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return timeout if timeout > 0 else None


async def _resolve(value):
    if inspect.isawaitable(value):
        return await value
    return value


async def check_availability(tool_name: str, spec: dict, scope) -> ToolExecutionOutcome | None:
    """Run the spec's external-service availability probe, if declared.

    A probe that raises is treated as "service unavailable": a broken probe
    must never wave a call through to a service it could not confirm.
    """
    hook = spec.get("availability_check")
    if not callable(hook):
        return None
    try:
        reason = await _resolve(hook(scope))
    except Exception:
        logger.warning("[tool_preflight] availability probe failed closed: tool=%s",
                       tool_name, exc_info=True)
        return failure_outcome(
            "service_unavailable",
            "工具依赖的外部服务当前不可用，本次未执行。",
            status="tool_failed",
        )
    if reason:
        return failure_outcome("service_unavailable", str(reason), status="tool_failed")
    return None


async def check_version(tool_name: str, spec: dict, tool_args: dict, scope) -> ToolExecutionOutcome | None:
    """Run the spec's optimistic-concurrency pre-check, if declared."""
    hook = spec.get("version_check")
    if not callable(hook):
        return None
    try:
        reason = await _resolve(hook(tool_args, scope))
    except Exception:
        logger.warning("[tool_preflight] version check failed closed: tool=%s",
                       tool_name, exc_info=True)
        return failure_outcome(
            "version_conflict",
            "数据版本无法确认，本次未执行；请重新读取最新状态后再提交。",
            status="tool_failed",
        )
    if reason:
        return failure_outcome("version_conflict", str(reason), status="tool_failed")
    return None


def derive_idempotency_key(tool_name: str, spec: dict, tool_args: dict) -> str | None:
    """Derive the caller-supplied idempotency key for a write, if declared."""
    hook = spec.get("idempotency_key")
    if not callable(hook):
        return None
    try:
        key = hook(tool_args)
    except Exception:
        logger.debug("[tool_preflight] idempotency key hook failed: tool=%s",
                     tool_name, exc_info=True)
        return None
    return str(key) if key else None


async def verify_write(tool_name: str, spec: dict, tool_args: dict, result: Any, scope) -> str:
    """Verify a claimed write actually landed, via the spec's read-back hook.

    Returns ``"skipped"`` (no hook, or the hook abstains with ``None``),
    ``"verified"``, ``"not_verified"`` (the hook positively reports the
    write is absent) or ``"unknown"`` (the hook itself failed, so the
    outcome cannot be confirmed either way).
    """
    hook = spec.get("verify_result")
    if not callable(hook):
        return "skipped"
    try:
        verdict = await _resolve(hook(tool_args, result, scope))
    except Exception:
        logger.warning("[tool_preflight] write verification failed: tool=%s",
                       tool_name, exc_info=True)
        return "unknown"
    if verdict is None:
        return "skipped"
    return "verified" if verdict else "not_verified"
