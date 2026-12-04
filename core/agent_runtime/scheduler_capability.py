"""Reality-only durable scheduling capability (Brief 235 / work order 256 E).

The schedule store is the reminder authority. Task Manager owns leases and
runnable lifecycle; a completed lease is never revived. Recurrence starts a
new task. Character tools see schedule_id, never delete by text match.
"""
from __future__ import annotations
from core.data_paths import safe_character_id

import json
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from core.agent_runtime import task_manager
from core.agent_runtime.models import CausationRef, TaskPrincipal, TERMINAL_STATUSES
from core.data_paths import safe_user_id
from core.safe_write import safe_write_json
from core.sandbox import get_paths
from core.sensitive_redaction import (
    REDACTION_VERSION,
    RedactionError,
    observability_snapshot as redaction_observability,
    redact_for_export,
)
from core.agent_runtime.scheduler_contracts import (
    SCHEMA, OBSERVABILITY_CAPABILITY, MAX_HISTORY, MAX_SCHEDULES,
    MAX_CONTENT_CHARS, MIN_RECURRENCE_SECONDS, DEFAULT_TTL_SECONDS,
    STATUS_SCHEDULED, STATUS_IN_FLIGHT, STATUS_CANCELLED, STATUS_COMPLETED,
    ACTIVE_STATUSES, RESTORABLE_STATUSES, ScheduleError,
)


_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def _now(value: float | None) -> float:
    return time.time() if value is None else float(value)


def _lock_for(uid: str, char_id: str) -> threading.RLock:
    key = f"{uid}:{char_id}"
    with _LOCKS_GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _LOCKS[key] = lock
        return lock


def _require_principal(principal: TaskPrincipal) -> TaskPrincipal:
    if not isinstance(principal, TaskPrincipal) or principal.realm != "reality":
        raise ScheduleError("realm_forbidden")
    try:
        safe_user_id(principal.uid)
        safe_character_id(principal.char_id)
    except ValueError as exc:
        raise ScheduleError("grant_principal_mismatch") from exc
    return principal


def _path(principal: TaskPrincipal) -> Path:
    _require_principal(principal)
    path = get_paths().agent_runtime_schedule_state(principal.uid, char_id=principal.char_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _save_store(path: Path, store: dict[str, Any]) -> None:
    if not safe_write_json(path, store, keep_bak=False):
        raise ScheduleError("quota_exhausted", extra={"reason": "persist_failed"})




def _validate_target(target: str) -> str:
    if target not in {"user", "self"}:
        raise ScheduleError("invalid_target")
    return target


def _history_entry(row: dict[str, Any], *, action: str, now: float) -> dict[str, Any]:
    return {
        "revision": int(row.get("revision") or 0),
        "action": action,
        "at": now,
        "content": row.get("content"),
        "target": row.get("target", "user"),
        "due_at": row.get("due_at"),
        "repeat": dict(row.get("repeat") or {}),
        "status": row.get("status"),
        "task_id": row.get("task_id") or "",
    }


def _push_history(row: dict[str, Any], *, action: str, now: float) -> None:
    history = list(row.get("history") or [])
    history.append(_history_entry(row, action=action, now=now))
    row["history"] = history[-MAX_HISTORY:]


def _find(rows: list[dict[str, Any]], schedule_id: str) -> dict[str, Any]:
    row = next((item for item in rows if item.get("schedule_id") == schedule_id), None)
    if row is None:
        raise ScheduleError("path_not_found")
    return row


def _require_revision(row: dict[str, Any], expected_revision: int) -> None:
    if int(row.get("revision") or 0) != int(expected_revision):
        raise ScheduleError("revision_conflict", extra={"revision": int(row.get("revision") or 0)})


def _cancel_task_quiet(principal: TaskPrincipal, task_id: str) -> None:
    if not task_id:
        return
    try:
        task_manager.request_cancel(principal, task_id, reason_code="schedule_canceled")
    except task_manager.TaskManagerError:
        return


def _task_is_runnable(principal: TaskPrincipal, task_id: str) -> bool:
    if not task_id:
        return False
    try:
        receipt = task_manager.get_task(principal, task_id)
    except task_manager.TaskManagerError:
        return False
    return str(receipt.get("status") or "") not in TERMINAL_STATUSES


def _new_task(
    principal: TaskPrincipal,
    *,
    idempotency_key: str,
    ttl_seconds: int,
    causation_ref: CausationRef | None,
    now: float,
) -> tuple[str, bool]:
    receipt, created = task_manager.create_task(
        principal,
        capability="scheduler",
        source="user_schedule",
        idempotency_key=idempotency_key,
        ttl_seconds=ttl_seconds,
        causation_ref=causation_ref,
        now=now,
        request_summary={"kind": "reminder"},
    )
    return str(receipt["task_id"]), created


def _ensure_runnable_task(
    principal: TaskPrincipal,
    row: dict[str, Any],
    *,
    causation_ref: CausationRef | None,
    now: float,
) -> None:
    if row.get("status") not in ACTIVE_STATUSES:
        return
    if _task_is_runnable(principal, str(row.get("task_id") or "")):
        return
    task_id, _created = _new_task(
        principal,
        idempotency_key=f"reminder-life:{row['schedule_id']}:{int(row['revision'])}:{int(now * 1000)}",
        ttl_seconds=DEFAULT_TTL_SECONDS,
        causation_ref=causation_ref,
        now=now,
    )
    row["task_id"] = task_id


def _complete_current_task(principal: TaskPrincipal, row: dict[str, Any], *, now: float, outcome: str) -> None:
    task_id = str(row.get("task_id") or "")
    if not task_id:
        return
    try:
        lease = task_manager.claim_next(principal, task_id=task_id, now=now)
        if lease:
            task_manager.complete_task(
                principal, lease, result_metadata={"outcome_code": outcome}, now=now,
            )
            return
        receipt = task_manager.get_task(principal, task_id, now=now)
        if str(receipt.get("status") or "") not in TERMINAL_STATUSES:
            _cancel_task_quiet(principal, task_id)
    except task_manager.TaskManagerError:
        return



def due_schedules(principal: TaskPrincipal, *, now: float | None = None) -> list[dict[str, Any]]:
    """Internal delivery candidates: scheduled-due plus in-flight crash recovery."""
    principal = _require_principal(principal)
    timestamp = _now(now)
    with _lock_for(principal.uid, principal.char_id):
        rows = _load_store(_path(principal))["schedules"]
    due: list[dict[str, Any]] = []
    for row in rows:
        status = row.get("status")
        if status == STATUS_IN_FLIGHT:
            due.append(dict(row))
            continue
        if status != STATUS_SCHEDULED or row.get("canceled"):
            continue
        if float(row.get("due_at") or 0) <= timestamp:
            due.append(dict(row))
    return due


def begin_delivery(
    principal: TaskPrincipal,
    schedule_id: str,
    *,
    expected_revision: int,
    occurrence: str,
    now: float | None = None,
) -> dict[str, Any] | None:
    """Mark in-flight after rechecking revision/cancel. None means stale or cancelled."""
    principal = _require_principal(principal)
    timestamp = _now(now)
    causation = CausationRef("signal", occurrence)
    path = _path(principal)
    with _lock_for(principal.uid, principal.char_id):
        store = _load_store(path)
        try:
            row = _find(store["schedules"], schedule_id)
        except ScheduleError:
            return None
        if row.get("status") == STATUS_COMPLETED:
            return None
        if row.get("status") == STATUS_CANCELLED and row.get("in_flight_occurrence") != occurrence:
            return None
        if row.get("status") == STATUS_IN_FLIGHT:
            if str(row.get("in_flight_occurrence") or "") not in {"", occurrence}:
                return None
            if int(row.get("in_flight_revision") or 0) not in {0, int(expected_revision)}:
                return None
            _ensure_runnable_task(principal, row, causation_ref=causation, now=timestamp)
            _save_store(path, store)
            return dict(row)
        if row.get("status") != STATUS_SCHEDULED or row.get("canceled"):
            return None
        if int(row.get("revision") or 0) != int(expected_revision):
            return None
        if float(row.get("due_at") or 0) > timestamp:
            return None
        _ensure_runnable_task(principal, row, causation_ref=causation, now=timestamp)
        row["status"] = STATUS_IN_FLIGHT
        row["in_flight_revision"] = int(expected_revision)
        row["in_flight_due_at"] = float(row["due_at"])
        row["in_flight_occurrence"] = occurrence
        row["updated_at"] = timestamp
        _save_store(path, store)
        return dict(row)


def cache_delivery_reply(principal: TaskPrincipal, schedule_id: str, *, occurrence: str, reply: str) -> bool:
    """CAS recheck before send; retain generation across failed delivery retries."""
    with _lock_for(principal.uid, principal.char_id):
        path = _path(principal)
        store = _load_store(path)
        row = _find(store["schedules"], schedule_id)
        if (row.get("canceled") or row.get("status") != STATUS_IN_FLIGHT
                or row.get("in_flight_occurrence") != occurrence
                or row.get("revision") != row.get("in_flight_revision")):
            return False
        row["reply_cache"] = {
            "revision": row["revision"], "due_at": row["due_at"],
            "reply": _redact_content(reply[:10000]),
        }
        _save_store(path, store)
        return True


def finish_delivery(
    principal: TaskPrincipal,
    schedule_id: str,
    *,
    sent: bool,
    occurrence: str,
    now: float | None = None,
) -> bool:
    """Complete the in-flight occurrence. Recurrence spawns a new task; unsent reverts."""
    principal = _require_principal(principal)
    timestamp = _now(now)
    path = _path(principal)
    with _lock_for(principal.uid, principal.char_id):
        store = _load_store(path)
        try:
            row = _find(store["schedules"], schedule_id)
        except ScheduleError:
            return False
        if row.get("status") != STATUS_IN_FLIGHT:
            return False
        if str(row.get("in_flight_occurrence") or "") not in {"", occurrence}:
            return False
        if not sent:
            cancelled = bool(row.get("canceled"))
            row["status"] = STATUS_CANCELLED if cancelled else STATUS_SCHEDULED
            row["in_flight_revision"] = None
            row["in_flight_due_at"] = None
            row["in_flight_occurrence"] = None
            row["delivery_attempts"] = int(row.get("delivery_attempts") or 0) + 1
            row["updated_at"] = timestamp
            _save_store(path, store)
            return True
        in_flight_due = float(row.get("in_flight_due_at") or row.get("due_at") or timestamp)
        row["reply_cache"] = {}
        in_flight_revision = int(row.get("in_flight_revision") or row.get("revision") or 0)
        updated_during_send = int(row.get("revision") or 0) != in_flight_revision
        cancelled = bool(row.get("canceled"))
        repeat = row.get("repeat") or {}
        interval = int(repeat["seconds"]) if repeat.get("kind") == "interval" and repeat.get("seconds") else None
        old_task = str(row.get("task_id") or "")
        row["delivered_count"] = int(row.get("delivered_count") or 0) + 1
        row["in_flight_revision"] = None
        row["in_flight_due_at"] = None
        row["in_flight_occurrence"] = None
        row["updated_at"] = timestamp
        if cancelled:
            row["status"] = STATUS_CANCELLED
            row["canceled"] = True
            _push_history(row, action="delivered_then_cancelled", now=timestamp)
            _save_store(path, store)
            _complete_current_task(principal, {**row, "task_id": old_task}, now=timestamp, outcome="delivered")
            return True
        if updated_during_send:
            row["status"] = STATUS_SCHEDULED
            _ensure_runnable_task(
                principal, row,
                causation_ref=CausationRef("signal", occurrence),
                now=timestamp,
            )
            _push_history(row, action="delivered_stale_revision", now=timestamp)
            _save_store(path, store)
            if old_task and old_task != row.get("task_id"):
                _complete_current_task(principal, {**row, "task_id": old_task}, now=timestamp, outcome="delivered")
            return True
        if interval:
            next_due = in_flight_due + interval
            if next_due <= timestamp:
                next_due = timestamp + interval
            try:
                new_task, _created = _new_task(
                    principal,
                    idempotency_key=f"reminder-next:{schedule_id}:{int(next_due)}",
                    ttl_seconds=DEFAULT_TTL_SECONDS,
                    causation_ref=CausationRef("signal", f"reminder-next:{schedule_id}:{int(next_due)}"),
                    now=timestamp,
                )
            except task_manager.TaskManagerError:
                row["status"] = STATUS_SCHEDULED
                row["due_at"] = next_due
                _save_store(path, store)
                return True
            row["due_at"] = next_due
            row["task_id"] = new_task
            row["status"] = STATUS_SCHEDULED
            row["delivery_attempts"] = 0
            row["revision"] = int(row["revision"]) + 1
            _push_history(row, action="recurrence", now=timestamp)
            try:
                _save_store(path, store)
            except ScheduleError:
                _cancel_task_quiet(principal, new_task)
                raise
            _complete_current_task(principal, {**row, "task_id": old_task}, now=timestamp, outcome="delivered")
            return True
        row["status"] = STATUS_COMPLETED
        row["canceled"] = False
        _push_history(row, action="completed", now=timestamp)
        _save_store(path, store)
        _complete_current_task(principal, {**row, "task_id": old_task}, now=timestamp, outcome="delivered")
        return True


def mark_delivered(principal: TaskPrincipal, schedule_id: str, *, now: float | None = None) -> bool:
    """Compatibility wrapper: treat as a successful in-flight finish when already claimed."""
    timestamp = _now(now)
    with _lock_for(principal.uid, principal.char_id):
        rows = _load_store(_path(principal))["schedules"]
        row = next((item for item in rows if item.get("schedule_id") == schedule_id), None)
        if row is None:
            return False
        occurrence = str(row.get("in_flight_occurrence") or f"schedule:{schedule_id}:{int(float(row.get('due_at') or 0))}")
        revision = int(row.get("in_flight_revision") or row.get("revision") or 0)
    if row.get("status") != STATUS_IN_FLIGHT:
        claimed = begin_delivery(
            principal, schedule_id, expected_revision=revision, occurrence=occurrence, now=timestamp,
        )
        if claimed is None:
            return False
    return finish_delivery(principal, schedule_id, sent=True, occurrence=occurrence, now=timestamp)


def iter_schedule_scopes(*, uid: str | None = None) -> list[tuple[str, str]]:
    """Enumerate Reality schedule files as (uid, char_id)."""
    root = get_paths().agent_runtime_schedules_root()
    if not root.exists():
        return []
    scopes: list[tuple[str, str]] = []
    try:
        paths = sorted(path for path in root.glob("*/*.json") if path.is_file())
    except OSError:
        return []
    for path in paths:
        owner = path.parent.name
        char_id = path.stem
        if uid is not None and owner != uid:
            continue
        try:
            safe_user_id(owner)
            safe_character_id(char_id)
        except ValueError:
            continue
        scopes.append((owner, char_id))
    return scopes


def import_index(principal: TaskPrincipal) -> tuple[set[str], set[tuple[str, float]]]:
    """Internal migration index: leftover ids and (content, due_at) keys."""
    principal = _require_principal(principal)
    with _lock_for(principal.uid, principal.char_id):
        rows = _load_store(_path(principal))["schedules"]
    legacy_ids = {str(row.get("legacy_id") or "") for row in rows if row.get("legacy_id")}
    keys = {(str(row.get("content") or ""), float(row.get("due_at") or 0)) for row in rows}
    return legacy_ids, keys


def due_across_owner(uid: str, *, now: float | None = None) -> list[dict[str, Any]]:
    """All due rows for one owner, every character that has a schedule file."""
    timestamp = _now(now)
    items: list[dict[str, Any]] = []
    for owner, char_id in iter_schedule_scopes(uid=uid):
        principal = TaskPrincipal.reality(owner, char_id)
        for row in due_schedules(principal, now=timestamp):
            items.append({**row, "uid": owner, "char_id": char_id})
    return items


def observability_snapshot(uid: str | None = None, char_id: str | None = None) -> dict[str, Any]:
    """Metadata-only projection. No reminder bodies, secrets, or absolute paths."""
    from core.reminder_migration import observability_projection

    legacy = observability_projection()
    if not uid or not char_id:
        return {
            "capability": OBSERVABILITY_CAPABILITY,
            "configured": True,
            "effective": True,
            "note": "pass uid and char_id for a scoped bucket; no reminder bodies",
            "legacy_reminder": legacy.get("legacy_reminder") or {},
            "redaction": {"version": REDACTION_VERSION, "counts": redaction_observability()["counts"]},
        }
    principal = _require_principal(TaskPrincipal.reality(uid, char_id))
    path = _path(principal)
    with _lock_for(principal.uid, principal.char_id):
        rows = _load_store(path)["schedules"]
    counts = {
        "scheduled": 0,
        "in_flight": 0,
        "cancelled": 0,
        "completed": 0,
        "total": len(rows),
    }
    items = []
    for row in rows:
        status = str(row.get("status") or "")
        if status in counts:
            counts[status] += 1
        items.append(_obs_item(row))
    payload = {
        "capability": OBSERVABILITY_CAPABILITY,
        "configured": True,
        "effective": True,
        "counts": counts,
        "items": items[:200],
        "legacy_reminder": legacy.get("legacy_reminder") or {},
        "redaction": {
            "version": REDACTION_VERSION,
            "counts": redaction_observability()["counts"],
        },
        "note": "metadata only; no reminder bodies, secrets, or absolute paths",
    }
    blob = json.dumps(payload)
    if str(path) in blob or str(path.parent) in blob:
        raise RuntimeError("character-reminders observability leaked an absolute path")
    return payload

# Stable facade exports. Import only after all constants/helpers exist so that
# extracted modules can bind compatibility helpers without a partial module state.
from core.agent_runtime.scheduler_store import (
    _migrate_row, _load_store, _redact_content, _due_text,
    _normalize_repeat, _validate_content,
)
from core.agent_runtime.scheduler_projection import _character_projection, _obs_item
from core.agent_runtime import scheduler_crud as _crud
prompt_reminders = _crud.prompt_reminders
create_schedule = _crud.create_schedule
get_schedule = _crud.get_schedule
list_schedules = _crud.list_schedules
update_schedule = _crud.update_schedule
cancel_schedule = _crud.cancel_schedule
restore_schedule = _crud.restore_schedule
