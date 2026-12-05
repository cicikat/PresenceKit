"""Unified error model (EIR-1.0 / E0-00).

One structured representation for every failure in PresenceKit.  Business
modules own recovery; this model only standardises *what happened*, *where*,
*how far execution got* and *whether a retry is safe in this context*.

Safety invariants enforced here (not left to callers):
- ``execution_state == "outcome_unknown"`` can never be ``retryable`` — a
  side effect may already have happened, so automatic replay is forbidden.
- Cancellation is never retryable through this model.
- ``details`` are passed through the allowlist redactor before they are
  stored, so secrets / prompts / absolute paths cannot ride along.
"""
from __future__ import annotations

import re
import secrets
from dataclasses import dataclass, field
from typing import Any

CONTRACT_VERSION = "1.0"

CATEGORIES = frozenset({
    "authentication", "authorization", "validation", "rate_limit", "network",
    "timeout", "dependency", "protocol", "execution", "storage", "conflict",
    "resource_exhausted", "cancelled", "internal",
})
SEVERITIES = frozenset({"info", "warning", "error", "critical"})
EXECUTION_STATES = frozenset({
    "not_started", "in_progress", "succeeded", "failed", "outcome_unknown",
    "not_applicable",
})
_CODE_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(8)}"


@dataclass
class ErrorInfo:
    code: str
    category: str
    severity: str
    source: str
    operation: str
    safe_message: str = ""
    message_key: str = ""
    retryable: bool = False
    retry_after_ms: int | None = None
    execution_state: str = "failed"
    error_id: str = field(default_factory=lambda: new_id("err"))
    trace_id: str | None = None
    span_id: str | None = None
    parent_span_id: str | None = None
    request_id: str | None = None
    turn_id: str | None = None
    logical_call_id: str | None = None
    attempt_id: str | None = None
    task_id: str | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not _CODE_RE.match(self.code or ""):
            raise ValueError(f"invalid error code: {self.code!r}")
        if self.category not in CATEGORIES:
            raise ValueError(f"invalid error category: {self.category!r}")
        if self.severity not in SEVERITIES:
            raise ValueError(f"invalid severity: {self.severity!r}")
        if self.execution_state not in EXECUTION_STATES:
            raise ValueError(f"invalid execution_state: {self.execution_state!r}")
        # Hard safety invariants: never let a caller mark these retryable.
        if self.execution_state == "outcome_unknown" or self.category == "cancelled":
            object.__setattr__(self, "retryable", False)
        if not self.message_key:
            object.__setattr__(self, "message_key", f"errors.{self.code}")
        if self.retry_after_ms is not None and self.retry_after_ms < 0:
            object.__setattr__(self, "retry_after_ms", None)
        from core.errors.redaction import safe_details
        object.__setattr__(self, "details", safe_details(self.details))

    def with_trace(self, trace) -> "ErrorInfo":
        """Fill correlation ids from a TraceContext; never overwrite real ids."""
        for name in ("trace_id", "span_id", "parent_span_id", "request_id",
                     "turn_id", "logical_call_id", "attempt_id", "task_id"):
            if getattr(self, name) is None:
                value = getattr(trace, name, None)
                if value is not None:
                    object.__setattr__(self, name, value)
        return self

    def to_internal_dict(self) -> dict[str, Any]:
        return {
            "error_id": self.error_id, "code": self.code,
            "category": self.category, "severity": self.severity,
            "source": self.source, "operation": self.operation,
            "message_key": self.message_key, "safe_message": self.safe_message,
            "retryable": self.retryable, "retry_after_ms": self.retry_after_ms,
            "execution_state": self.execution_state, "trace_id": self.trace_id,
            "span_id": self.span_id, "parent_span_id": self.parent_span_id,
            "request_id": self.request_id, "turn_id": self.turn_id,
            "logical_call_id": self.logical_call_id,
            "attempt_id": self.attempt_id, "task_id": self.task_id,
            "details": dict(self.details),
        }


# Backwards-friendly alias: the workorder calls this the standard error object.
StructuredError = ErrorInfo


class PresenceKitError(Exception):
    """Exception carrying a structured ErrorInfo across call boundaries."""

    def __init__(self, code: str, *, source: str, operation: str,
                 category: str | None = None, severity: str = "error",
                 safe_message: str = "", retryable: bool | None = None,
                 retry_after_ms: int | None = None,
                 execution_state: str = "failed",
                 details: dict[str, Any] | None = None,
                 trace=None) -> None:
        from core.errors.registry import get_spec
        spec = get_spec(code)
        if category is None:
            category = spec.category if spec else "internal"
        if retryable is None:
            retryable = spec.retryable_default if spec else False
        if not safe_message and spec is not None:
            safe_message = spec.safe_message
        info = ErrorInfo(
            code=code, category=category, severity=severity, source=source,
            operation=operation, safe_message=safe_message,
            retryable=bool(retryable), retry_after_ms=retry_after_ms,
            execution_state=execution_state, details=details or {},
        )
        if trace is not None:
            info.with_trace(trace)
        super().__init__(f"{code}: {info.safe_message}" if info.safe_message else code)
        self.info = info

    @property
    def code(self) -> str:
        return self.info.code

    @classmethod
    def from_info(cls, info: ErrorInfo) -> "PresenceKitError":
        err = cls.__new__(cls)
        Exception.__init__(
            err, f"{info.code}: {info.safe_message}" if info.safe_message else info.code)
        err.info = info
        return err
