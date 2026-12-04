"""Persistence for sandbox task records and their redacted audit trails.

Records live under the managed sandbox task root from DataPaths.  Everything
stored here is redacted first: audit entries keep tool names, exit codes,
durations and truncated snippets only — never raw secrets, host paths from
the main process, or full private text.  The sandbox chain has no write path
into memory stores; this module is its only persistence surface.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from core.data_paths import safe_character_id, safe_user_id
from core.safe_write import safe_write_json
from core.sandbox import get_paths

MAX_AUDIT_ENTRIES = 200
MAX_AUDIT_SNIPPET_CHARS = 400


def redact_text(text: Any, *, limit: int = MAX_AUDIT_SNIPPET_CHARS) -> str:
    """Redact one text snippet for audit/result storage; fail-closed."""
    raw = str(text or "")
    try:
        from core.sensitive_redaction import redact_for_export, redact_registered_secrets

        cleaned = redact_registered_secrets(redact_for_export(raw))
    except Exception:
        cleaned = "[redacted]"
    return cleaned[:limit]


def task_record_path(uid: str, char_id: str, task_id: str) -> Path:
    return get_paths().agent_runtime_sandbox_task_payload(uid, task_id, char_id=char_id)


def save_record(record: dict[str, Any]) -> bool:
    path = task_record_path(str(record["uid"]), str(record["char_id"]), str(record["task_id"]))
    return bool(safe_write_json(path, record))


def load_record(uid: str, char_id: str, task_id: str) -> dict[str, Any] | None:
    path = task_record_path(uid, char_id, task_id)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return raw if isinstance(raw, dict) else None


def append_audit(record: dict[str, Any], entry: dict[str, Any]) -> dict[str, Any]:
    """Append one redacted audit entry to a record dict (bounded, in place)."""
    audit = record.setdefault("audit", [])
    safe_entry = {
        "at": float(entry.get("at") or time.time()),
        "step": int(entry.get("step") or 0),
        "tool": str(entry.get("tool") or "")[:64],
        "ok": bool(entry.get("ok")),
        "exit_code": entry.get("exit_code"),
        "duration_s": round(float(entry.get("duration_s") or 0.0), 3),
        "snippet": redact_text(entry.get("snippet") or ""),
    }
    audit.append(safe_entry)
    if len(audit) > MAX_AUDIT_ENTRIES:
        del audit[: len(audit) - MAX_AUDIT_ENTRIES]
    record["updated_at"] = time.time()
    return record


def iter_scope_records(uid: str, char_id: str) -> list[dict[str, Any]]:
    root = get_paths().agent_runtime_sandbox_tasks_root()
    scope_dir = root / safe_character_id(char_id) / safe_user_id(uid)
    records: list[dict[str, Any]] = []
    if not scope_dir.is_dir():
        return records
    for path in sorted(scope_dir.glob("*.json")):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(raw, dict):
            records.append(raw)
    return records


def iter_all_records(limit: int = 500) -> list[dict[str, Any]]:
    root = get_paths().agent_runtime_sandbox_tasks_root()
    records: list[dict[str, Any]] = []
    if not root.is_dir():
        return records
    for path in sorted(root.glob("*/*/*.json")):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(raw, dict):
            records.append(raw)
        if len(records) >= limit:
            break
    return records
