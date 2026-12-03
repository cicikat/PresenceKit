"""Schedule row schema, legacy migration, and content redaction helpers."""
from __future__ import annotations
import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any
from core.agent_runtime.scheduler_contracts import (
    SCHEMA, MAX_HISTORY, MAX_CONTENT_CHARS, MIN_RECURRENCE_SECONDS,
    STATUS_SCHEDULED, STATUS_IN_FLIGHT, STATUS_CANCELLED, STATUS_COMPLETED, ScheduleError,
)
from core.sensitive_redaction import RedactionError, redact_for_export

def _empty_store() -> dict[str, Any]:
    return {"schema": SCHEMA, "schedules": []}


def _migrate_row(raw: dict[str, Any]) -> dict[str, Any]:
    canceled = bool(raw.get("canceled"))
    status = str(raw.get("status") or "")
    if status not in {STATUS_SCHEDULED, STATUS_IN_FLIGHT, STATUS_CANCELLED, STATUS_COMPLETED}:
        if canceled:
            status = STATUS_CANCELLED
        elif raw.get("completed"):
            status = STATUS_COMPLETED
        else:
            status = STATUS_SCHEDULED
    if canceled and status == STATUS_CANCELLED and raw.get("in_flight_occurrence"):
        status = STATUS_IN_FLIGHT
    recurrence = raw.get("recurrence_seconds")
    repeat = raw.get("repeat")
    if not isinstance(repeat, dict):
        seconds = int(recurrence) if isinstance(recurrence, int) and not isinstance(recurrence, bool) else None
        repeat = {"kind": "interval", "seconds": seconds} if seconds else {"kind": "none", "seconds": None}
    history = raw.get("history")
    if not isinstance(history, list):
        history = []
    return {
        "schedule_id": str(raw.get("schedule_id") or uuid.uuid4().hex),
        "task_id": str(raw.get("task_id") or ""),
        "content": str(raw.get("content") or ""),
        "target": str(raw.get("target") or "user"),
        "reply_cache": raw.get("reply_cache") if isinstance(raw.get("reply_cache"), dict) else {},
        "due_at": float(raw.get("due_at") or 0),
        "repeat": {
            "kind": "interval" if repeat.get("kind") == "interval" and repeat.get("seconds") else "none",
            "seconds": int(repeat["seconds"]) if repeat.get("kind") == "interval" and repeat.get("seconds") else None,
        },
        # A cancel during send keeps in_flight until finish_delivery; do not
        # collapse that row to cancelled on reload or sent cannot be recorded.
        "status": (
            STATUS_CANCELLED
            if canceled and status not in {STATUS_COMPLETED, STATUS_IN_FLIGHT}
            else status
        ),
        "revision": int(raw.get("revision") or 1),
        "canceled": canceled or status == STATUS_CANCELLED,
        "in_flight_revision": raw.get("in_flight_revision"),
        "in_flight_due_at": raw.get("in_flight_due_at"),
        "in_flight_occurrence": raw.get("in_flight_occurrence"),
        "delivered_count": int(raw.get("delivered_count") or 0),
        "delivery_attempts": int(raw.get("delivery_attempts") or 0),
        "created_at": float(raw.get("created_at") or 0),
        "updated_at": float(raw.get("updated_at") or 0),
        "history": history[-MAX_HISTORY:],
        "legacy_id": str(raw["legacy_id"]) if raw.get("legacy_id") else "",
    }


def _load_store(path: Path) -> dict[str, Any]:
    if not path.exists():
        return _empty_store()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return _empty_store()
    if isinstance(raw, list):
        return {"schema": SCHEMA, "schedules": [_migrate_row(item) for item in raw if isinstance(item, dict)]}
    if not isinstance(raw, dict):
        return _empty_store()
    rows = raw.get("schedules")
    if not isinstance(rows, list):
        return _empty_store()
    return {"schema": SCHEMA, "schedules": [_migrate_row(item) for item in rows if isinstance(item, dict)]}


def _redact_content(content: str) -> str:
    try:
        return redact_for_export(content)
    except RedactionError as exc:
        raise ScheduleError("sensitive_redaction_failed") from exc


def _due_text(due_at: float) -> str:
    return datetime.fromtimestamp(float(due_at)).strftime("%Y-%m-%d %H:%M")


def _normalize_repeat(recurrence_seconds: int | None) -> dict[str, Any]:
    if recurrence_seconds is None:
        return {"kind": "none", "seconds": None}
    if not isinstance(recurrence_seconds, int) or isinstance(recurrence_seconds, bool) or recurrence_seconds < MIN_RECURRENCE_SECONDS:
        raise ScheduleError("path_not_found", extra={"reason": "invalid_recurrence"})
    return {"kind": "interval", "seconds": recurrence_seconds}


def _validate_content(content: str) -> str:
    if not isinstance(content, str) or not content.strip():
        raise ScheduleError("path_not_found", extra={"reason": "invalid_content"})
    text = content.strip()
    if len(text) > MAX_CONTENT_CHARS:
        raise ScheduleError("quota_exhausted", extra={"limit": MAX_CONTENT_CHARS})
    _redact_content(text)
    return text
