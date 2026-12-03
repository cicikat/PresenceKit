"""Character-facing and metadata-only schedule projections."""
from __future__ import annotations
from datetime import datetime
from typing import Any
from core.agent_runtime.scheduler_store import _redact_content


def _due_text(due_at: float) -> str:
    return datetime.fromtimestamp(float(due_at)).strftime("%Y-%m-%d %H:%M")


def _character_projection(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "ok": True,
        "schedule_id": row["schedule_id"],
        "revision": int(row["revision"]),
        "content": _redact_content(str(row.get("content") or "")),
        "target": row.get("target", "user"),
        "due_at": float(row["due_at"]),
        "remind_at": _due_text(row["due_at"]),
        "repeat": dict(row.get("repeat") or {"kind": "none", "seconds": None}),
        "status": row["status"],
        "delivered_count": int(row.get("delivered_count") or 0),
        "created_at": float(row.get("created_at") or 0),
        "updated_at": float(row.get("updated_at") or 0),
    }


def _obs_item(row: dict[str, Any]) -> dict[str, Any]:
    repeat = row.get("repeat") or {}
    return {
        "schedule_id": row.get("schedule_id"),
        "revision": int(row.get("revision") or 0),
        "status": row.get("status"),
        "due_at": float(row.get("due_at") or 0),
        "repeat_kind": repeat.get("kind") or "none",
        "delivered_count": int(row.get("delivered_count") or 0),
        "updated_at": float(row.get("updated_at") or 0),
        "has_task": bool(row.get("task_id")),
        "delivery_attempts": int(row.get("delivery_attempts") or 0),
        "has_generated_reply": bool(row.get("reply_cache")),
        "target": row.get("target", "user"),
    }
