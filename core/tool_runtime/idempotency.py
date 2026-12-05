"""Process-local idempotency registry for tool writes (Batch 04 · B2).

A write tool may declare ``idempotency_key`` on its spec to derive a
caller-supplied submission key from its arguments.  The execution runtime
records the first successful outcome under
``(user_id, char_id, tool_name, key)``; a duplicate submission inside the
TTL returns that receipt — annotated with
``failure_code="duplicate_submission"`` — instead of executing twice and
creating duplicate data.

Scope notes: this registry is deliberately process-local and short-lived.
It covers the realistic duplicate paths (model retry inside a turn, Path A
double-submit, loop re-entry) without inventing a new durable store.
Durable, cross-restart idempotency remains the owning domain's contract
(for example self-management action ids), unchanged by this registry.
"""
from __future__ import annotations

import dataclasses
import threading
import time

from core.tool_runtime.contracts import ToolExecutionOutcome

DEFAULT_TTL_S = 300.0

_LOCK = threading.Lock()
_ENTRIES: dict[tuple[str, str, str, str], tuple[float, ToolExecutionOutcome]] = {}


def _ttl_s() -> float:
    try:
        from core import config_loader

        cfg = config_loader.get_config() or {}
        section = cfg.get("tool_preflight", {}) if isinstance(cfg, dict) else {}
        if isinstance(section, dict):
            value = float(section.get("idempotency_ttl_s", DEFAULT_TTL_S))
            return value if value > 0 else DEFAULT_TTL_S
    except Exception:
        pass
    return DEFAULT_TTL_S


def lookup(user_id: str, char_id: str, tool_name: str, key: str) -> ToolExecutionOutcome | None:
    """Return the live first-execution receipt for a duplicate, else None."""
    now = time.monotonic()
    with _LOCK:
        entry = _ENTRIES.get((user_id, char_id, tool_name, key))
        if entry is None:
            return None
        recorded_at, outcome = entry
        if now - recorded_at > _ttl_s():
            _ENTRIES.pop((user_id, char_id, tool_name, key), None)
            return None
        return outcome


def record(user_id: str, char_id: str, tool_name: str, key: str,
           outcome: ToolExecutionOutcome) -> None:
    """Record a successful first execution for duplicate detection."""
    if outcome.status != "tool_executed":
        return
    with _LOCK:
        _ENTRIES[(user_id, char_id, tool_name, key)] = (time.monotonic(), outcome)


def duplicate_receipt(outcome: ToolExecutionOutcome) -> ToolExecutionOutcome:
    """Annotate a stored first receipt as a duplicate-submission replay."""
    return dataclasses.replace(
        outcome,
        failure_code="duplicate_submission",
        failure_reason="重复提交已拦截：该写操作已执行过，返回首次执行回执，未重复执行。",
    )


def clear() -> None:
    """Drop all receipts (tests and operator resets)."""
    with _LOCK:
        _ENTRIES.clear()
