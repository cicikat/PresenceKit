"""Schedule CRUD operations, delegated from the stable capability facade."""
from __future__ import annotations
import uuid
from typing import Any
from core.agent_runtime import task_manager
from core.agent_runtime.models import CausationRef, TaskPrincipal
from core.agent_runtime.scheduler_contracts import (
    ACTIVE_STATUSES, DEFAULT_TTL_SECONDS, MAX_SCHEDULES, RESTORABLE_STATUSES,
    STATUS_CANCELLED, STATUS_COMPLETED, STATUS_IN_FLIGHT, STATUS_SCHEDULED,
    ScheduleError,
)


def _facade_helper(name: str):
    from core.agent_runtime import scheduler_capability
    return getattr(scheduler_capability, name)


def _forward(name: str):
    def call(*args, **kwargs):
        return _facade_helper(name)(*args, **kwargs)

    call.__name__ = name
    return call


for _helper_name in (
    "_require_principal", "_validate_content", "_validate_target",
    "_normalize_repeat", "_now", "_path", "_lock_for", "_load_store",
    "_character_projection", "_push_history", "_save_store", "_new_task",
    "_cancel_task_quiet", "_ensure_runnable_task", "_find", "_require_revision",
):
    globals()[_helper_name] = _forward(_helper_name)


def create_schedule(
    principal: TaskPrincipal,
    *,
    content: str,
    due_at: float,
    target: str = "user",
    recurrence_seconds: int | None = None,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
    idempotency_key: str | None = None,
    causation_ref: CausationRef | None = None,
    legacy_id: str | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    principal = _require_principal(principal)
    text = _validate_content(content)
    target = _validate_target(target)
    repeat = _normalize_repeat(recurrence_seconds)
    timestamp = _now(now)
    due = float(due_at)
    if due <= 0:
        raise ScheduleError("path_not_found", extra={"reason": "invalid_due"})
    if ttl_seconds < 1:
        ttl_seconds = DEFAULT_TTL_SECONDS
    ttl_seconds = min(int(ttl_seconds), task_manager.MAX_TTL_SECONDS)
    idem = idempotency_key or uuid.uuid4().hex
    causation = causation_ref or CausationRef("tool_request", f"reminder:create:{principal.uid}:{principal.char_id}:{idem}")
    path = _path(principal)
    with _lock_for(principal.uid, principal.char_id):
        store = _load_store(path)
        rows = store["schedules"]
        if legacy_id:
            existing_legacy = next((item for item in rows if item.get("legacy_id") == legacy_id), None)
            if existing_legacy:
                return {**_character_projection(existing_legacy), "created": False}
        try:
            task_id, created = _new_task(
                principal, idempotency_key=idem, ttl_seconds=ttl_seconds,
                causation_ref=causation, now=timestamp,
            )
        except task_manager.TaskManagerError as exc:
            raise ScheduleError("quota_exhausted", extra={"reason": exc.code}) from exc
        existing = next((item for item in rows if item.get("task_id") == task_id), None)
        if existing:
            return {**_character_projection(existing), "created": False}
        live = [item for item in rows if item.get("status") in ACTIVE_STATUSES]
        if len(live) >= MAX_SCHEDULES:
            _cancel_task_quiet(principal, task_id)
            raise ScheduleError("quota_exhausted", extra={"limit": MAX_SCHEDULES})
        row = {
            "schedule_id": uuid.uuid4().hex,
            "task_id": task_id,
            "content": text,
            "target": target,
            "due_at": due,
            "repeat": repeat,
            "status": STATUS_SCHEDULED,
            "revision": 1,
            "canceled": False,
            "in_flight_revision": None,
            "in_flight_due_at": None,
            "in_flight_occurrence": None,
            "delivered_count": 0,
            "delivery_attempts": 0,
            "created_at": timestamp,
            "updated_at": timestamp,
            "history": [],
            "legacy_id": str(legacy_id or ""),
        }
        _push_history(row, action="create", now=timestamp)
        rows.append(row)
        try:
            _save_store(path, store)
        except ScheduleError:
            _cancel_task_quiet(principal, task_id)
            raise
        return {**_character_projection(row), "created": created}


def get_schedule(principal: TaskPrincipal, schedule_id: str) -> dict[str, Any]:
    principal = _require_principal(principal)
    with _lock_for(principal.uid, principal.char_id):
        row = _find(_load_store(_path(principal))["schedules"], schedule_id)
        return _character_projection(row)


def list_schedules(
    principal: TaskPrincipal,
    *,
    include_cancelled: bool = False,
    include_completed: bool = False,
) -> list[dict[str, Any]]:
    principal = _require_principal(principal)
    with _lock_for(principal.uid, principal.char_id):
        rows = _load_store(_path(principal))["schedules"]
    out: list[dict[str, Any]] = []
    for row in rows:
        status = row.get("status")
        if status in ACTIVE_STATUSES:
            out.append(_character_projection(row))
        elif include_cancelled and status == STATUS_CANCELLED:
            out.append(_character_projection(row))
        elif include_completed and status == STATUS_COMPLETED:
            out.append(_character_projection(row))
    out.sort(key=lambda item: (item.get("due_at") or 0, item.get("schedule_id") or ""))
    return out


def prompt_reminders(principal: TaskPrincipal) -> list[dict[str, Any]]:
    """Scoped projection for layer 5.2. Newly added scheduled items are visible."""
    items = []
    for row in list_schedules(principal):
        items.append({
            "content": row["content"],
            "target": row["target"],
            "remind_at": row["remind_at"],
            "schedule_id": row["schedule_id"],
            "status": row["status"],
            "revision": row["revision"],
        })
    return items


def update_schedule(
    principal: TaskPrincipal,
    schedule_id: str,
    *,
    expected_revision: int,
    content: str | None = None,
    target: str | None = None,
    due_at: float | None = None,
    recurrence_seconds: int | None | object = ...,
    causation_ref: CausationRef | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    principal = _require_principal(principal)
    timestamp = _now(now)
    causation = causation_ref or CausationRef(
        "tool_request", f"reminder:update:{principal.uid}:{principal.char_id}:{schedule_id}",
    )
    path = _path(principal)
    with _lock_for(principal.uid, principal.char_id):
        store = _load_store(path)
        row = _find(store["schedules"], schedule_id)
        if row.get("status") == STATUS_COMPLETED:
            raise ScheduleError("path_not_found", extra={"reason": "completed"})
        if row.get("status") == STATUS_CANCELLED:
            raise ScheduleError("path_not_found", extra={"reason": "cancelled"})
        _require_revision(row, expected_revision)
        if target is not None:
            row["target"] = _validate_target(target)
        if content is not None:
            row["content"] = _validate_content(content)
        if due_at is not None:
            due = float(due_at)
            if due <= 0:
                raise ScheduleError("path_not_found", extra={"reason": "invalid_due"})
            row["due_at"] = due
        if recurrence_seconds is not ...:
            row["repeat"] = _normalize_repeat(recurrence_seconds)  # type: ignore[arg-type]
        row["revision"] = int(row["revision"]) + 1
        row["updated_at"] = timestamp
        if row.get("status") != STATUS_IN_FLIGHT:
            row["status"] = STATUS_SCHEDULED
            _ensure_runnable_task(principal, row, causation_ref=causation, now=timestamp)
        _push_history(row, action="update", now=timestamp)
        _save_store(path, store)
        return _character_projection(row)


def cancel_schedule(
    principal: TaskPrincipal,
    schedule_id: str,
    *,
    expected_revision: int | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    principal = _require_principal(principal)
    timestamp = _now(now)
    path = _path(principal)
    with _lock_for(principal.uid, principal.char_id):
        store = _load_store(path)
        row = _find(store["schedules"], schedule_id)
        if expected_revision is not None:
            _require_revision(row, expected_revision)
        if row.get("status") == STATUS_COMPLETED:
            raise ScheduleError("path_not_found", extra={"reason": "completed"})
        if row.get("status") == STATUS_CANCELLED:
            return _character_projection(row)
        in_flight = row.get("status") == STATUS_IN_FLIGHT
        row["canceled"] = True
        row["status"] = STATUS_IN_FLIGHT if in_flight else STATUS_CANCELLED
        row["revision"] = int(row["revision"]) + 1
        row["updated_at"] = timestamp
        _push_history(row, action="cancel", now=timestamp)
        _save_store(path, store)
        if not in_flight:
            _cancel_task_quiet(principal, str(row.get("task_id") or ""))
        return _character_projection(row)


def restore_schedule(
    principal: TaskPrincipal,
    schedule_id: str,
    *,
    revision: int,
    causation_ref: CausationRef | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    """Restore a cancelled reminder onto a new runnable lifecycle. Completed leases stay dead."""
    principal = _require_principal(principal)
    timestamp = _now(now)
    causation = causation_ref or CausationRef(
        "tool_request", f"reminder:restore:{principal.uid}:{principal.char_id}:{schedule_id}:{revision}",
    )
    path = _path(principal)
    with _lock_for(principal.uid, principal.char_id):
        store = _load_store(path)
        row = _find(store["schedules"], schedule_id)
        if row.get("status") == STATUS_COMPLETED:
            raise ScheduleError("path_not_found", extra={"reason": "completed_lease"})
        if row.get("status") not in RESTORABLE_STATUSES:
            raise ScheduleError("path_not_found", extra={"reason": "not_restorable"})
        snapshot = None
        for item in reversed(list(row.get("history") or [])):
            if int(item.get("revision") or 0) == int(revision):
                snapshot = item
                break
        if snapshot is None and int(row.get("revision") or 0) == int(revision):
            snapshot = row
        if snapshot is None:
            raise ScheduleError("path_not_found", extra={"reason": "revision_missing"})
        live = [item for item in store["schedules"] if item.get("status") in ACTIVE_STATUSES]
        if len(live) >= MAX_SCHEDULES:
            raise ScheduleError("quota_exhausted", extra={"limit": MAX_SCHEDULES})
        old_task = str(row.get("task_id") or "")
        try:
            task_id, _created = _new_task(
                principal,
                idempotency_key=f"reminder-restore:{schedule_id}:{int(revision)}:{int(timestamp * 1000)}",
                ttl_seconds=DEFAULT_TTL_SECONDS,
                causation_ref=causation,
                now=timestamp,
            )
        except task_manager.TaskManagerError as exc:
            raise ScheduleError("quota_exhausted", extra={"reason": exc.code}) from exc
        row["content"] = _validate_content(str(snapshot.get("content") or row.get("content") or ""))
        row["target"] = _validate_target(str(snapshot.get("target") or row.get("target") or "user"))
        row["due_at"] = float(snapshot.get("due_at") or row.get("due_at") or timestamp)
        repeat = snapshot.get("repeat") if isinstance(snapshot.get("repeat"), dict) else row.get("repeat")
        seconds = repeat.get("seconds") if isinstance(repeat, dict) else None
        row["repeat"] = _normalize_repeat(int(seconds) if isinstance(seconds, int) else None)
        row["task_id"] = task_id
        row["canceled"] = False
        row["status"] = STATUS_SCHEDULED
        row["in_flight_revision"] = None
        row["in_flight_due_at"] = None
        row["in_flight_occurrence"] = None
        row["delivery_attempts"] = 0
        row["revision"] = int(row["revision"]) + 1
        row["updated_at"] = timestamp
        _push_history(row, action="restore", now=timestamp)
        try:
            _save_store(path, store)
        except ScheduleError:
            _cancel_task_quiet(principal, task_id)
            raise
        _cancel_task_quiet(principal, old_task)
        return _character_projection(row)
