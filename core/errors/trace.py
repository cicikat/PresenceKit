"""Lightweight trace context (E0-00).

Reuses the existing correlation ids (request_id / turn_id / logical_call_id /
attempt_id / task_id) — it does not invent a competing id system.  Adds only
trace_id / span_id / parent_span_id, propagated explicitly or via a
``contextvars`` context (which is async-task safe: each task copies the
context, so concurrent tasks do not cross-contaminate).  Compatible with the
W3C Trace Context ``traceparent`` header shape; no new dependency.
"""
from __future__ import annotations

import contextvars
import secrets
from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import Iterator


def _hex(n_bytes: int) -> str:
    return secrets.token_hex(n_bytes)


@dataclass(frozen=True)
class TraceContext:
    trace_id: str
    span_id: str
    parent_span_id: str | None = None
    request_id: str | None = None
    turn_id: str | None = None
    logical_call_id: str | None = None
    attempt_id: str | None = None
    task_id: str | None = None

    @classmethod
    def new(cls, **links) -> "TraceContext":
        return cls(trace_id=_hex(16), span_id=_hex(8), **links)

    def child(self) -> "TraceContext":
        return replace(self, span_id=_hex(8), parent_span_id=self.span_id)

    def to_headers(self) -> dict[str, str]:
        headers = {"traceparent": f"00-{self.trace_id}-{self.span_id}-01"}
        for name in ("request_id", "turn_id", "logical_call_id", "attempt_id", "task_id"):
            value = getattr(self, name)
            if value:
                headers[f"x-presence-{name.replace('_', '-')}"] = str(value)
        return headers

    def snapshot(self) -> dict[str, str | None]:
        """Serialize for queue/background hand-off (E2-00).

        Metadata only: ids, never message content or credentials.  A
        snapshot survives process/queue boundaries where contextvars
        cannot follow.
        """
        return {
            "trace_id": self.trace_id, "span_id": self.span_id,
            "parent_span_id": self.parent_span_id,
            "request_id": self.request_id, "turn_id": self.turn_id,
            "logical_call_id": self.logical_call_id,
            "attempt_id": self.attempt_id, "task_id": self.task_id,
        }

    @classmethod
    def restore(cls, snapshot: dict | None, **links) -> "TraceContext":
        """Rebuild from a snapshot; missing/garbled input yields a fresh
        trace instead of raising (trace loss must never block business)."""
        if not snapshot or not snapshot.get("trace_id"):
            return cls.new(**{k: v for k, v in links.items() if v is not None})
        merged = {k: snapshot.get(k) for k in (
            "request_id", "turn_id", "logical_call_id", "attempt_id", "task_id")}
        merged.update({k: v for k, v in links.items() if v is not None})
        return cls(
            trace_id=str(snapshot["trace_id"]), span_id=_hex(8),
            parent_span_id=snapshot.get("span_id"),
            **{k: v for k, v in merged.items() if v is not None},
        )

    @classmethod
    def from_headers(cls, headers: dict | None, **links) -> "TraceContext":
        headers = {str(k).lower(): v for k, v in (headers or {}).items()}
        traceparent = headers.get("traceparent", "")
        parts = str(traceparent).split("-")
        if len(parts) == 4 and len(parts[1]) == 32 and len(parts[2]) == 16:
            merged = {
                "request_id": headers.get("x-presence-request-id"),
                "turn_id": headers.get("x-presence-turn-id"),
                "logical_call_id": headers.get("x-presence-logical-call-id"),
                "attempt_id": headers.get("x-presence-attempt-id"),
                "task_id": headers.get("x-presence-task-id"),
            }
            merged.update({k: v for k, v in links.items() if v is not None})
            return cls(trace_id=parts[1], span_id=_hex(8),
                       parent_span_id=parts[2],
                       **{k: v for k, v in merged.items() if v is not None})
        return cls.new(**{k: v for k, v in links.items() if v is not None})


_current: contextvars.ContextVar[TraceContext | None] = contextvars.ContextVar(
    "presence_trace_context", default=None)


def current_trace() -> TraceContext | None:
    return _current.get()


@contextmanager
def use_trace(ctx: TraceContext) -> Iterator[TraceContext]:
    token = _current.set(ctx)
    try:
        yield ctx
    finally:
        _current.reset(token)


@contextmanager
def child_span() -> Iterator[TraceContext]:
    parent = _current.get()
    child = parent.child() if parent is not None else TraceContext.new()
    token = _current.set(child)
    try:
        yield child
    finally:
        _current.reset(token)
