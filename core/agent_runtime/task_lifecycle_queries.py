"""Task lifecycle operations: queries, recovery, and observation."""
from __future__ import annotations
import json, secrets, time, uuid
from collections import Counter
from typing import Any, Iterable
from core.agent_runtime import task_store, task_persistence
from core.agent_runtime.models import RetryPolicy, TaskLease, TaskPrincipal, TaskRecord, TaskStatus
from core.agent_runtime.task_manager import TaskManagerError
from core.agent_runtime.task_lifecycle_common import *
from core.agent_runtime.task_lifecycle_admission import _find
from core.agent_runtime.task_lifecycle_common import _now, _validate_principal, _validate_name, _validate_code, _digest, _normalize_causation, _request_digest, _normalize_result_metadata, _receipt, _clear_lease, _terminalize, _NAME_RE, _CODE_RE, _TASK_ID_RE, _DIGEST_RE, _CAUSATION_KINDS, _RESULT_KEYS
def get_task(
    principal: TaskPrincipal, task_id: str, *, now: float | None = None
) -> dict[str, Any]:
    principal = _validate_principal(principal)
    timestamp = _now(now)
    with task_store.scope_lock(principal.uid, principal.char_id):
        state, records, changed = task_persistence.load_records(principal, timestamp)
        task = _find(records, task_id)
        if changed:
            task_persistence.save_records(principal, state, records, now=timestamp)
        return _receipt(task)
def list_tasks(
    principal: TaskPrincipal,
    *,
    status: str | None = None,
    capability: str | None = None,
    limit: int = 100,
    now: float | None = None,
) -> list[dict[str, Any]]:
    principal = _validate_principal(principal)
    if status is not None and status not in {item.value for item in TaskStatus}:
        raise TaskManagerError("invalid_task_status")
    if capability is not None:
        capability = _validate_name(capability, "capability")
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 200:
        raise TaskManagerError("invalid_limit")
    timestamp = _now(now)
    with task_store.scope_lock(principal.uid, principal.char_id):
        state, records, changed = task_persistence.load_records(principal, timestamp)
        if changed:
            task_persistence.save_records(principal, state, records, now=timestamp)
        selected = [
            task
            for task in records
            if (status is None or task.status == status)
            and (capability is None or task.capability == capability)
        ]
    selected.sort(key=lambda task: (task.created_at, task.task_id), reverse=True)
    return [_receipt(task) for task in selected[:limit]]
def recover_scope(
    principal: TaskPrincipal, *, now: float | None = None
) -> dict[str, int]:
    principal = _validate_principal(principal)
    timestamp = _now(now)
    with task_store.scope_lock(principal.uid, principal.char_id):
        state, records, changed = task_persistence.load_records(principal, timestamp)
        if changed:
            task_persistence.save_records(principal, state, records, now=timestamp)
    counts = Counter(task.status for task in records)
    return {"changed": int(changed), "total": len(records), **dict(counts)}
def recover_all_tasks(
    *, max_scopes: int = 1000, now: float | None = None
) -> dict[str, int]:
    timestamp = _now(now)
    result = {
        "scopes": 0,
        "changed_scopes": 0,
        "unreadable_scopes": 0,
        "truncated": 0,
    }
    paths = task_store.iter_scope_paths()
    if len(paths) > max_scopes:
        paths = paths[:max_scopes]
        result["truncated"] = 1
    for path in paths:
        scope = task_store.scope_from_path(path)
        if scope is None:
            continue
        uid, char_id = scope
        result["scopes"] += 1
        try:
            recovered = recover_scope(TaskPrincipal.reality(uid, char_id), now=timestamp)
            result["changed_scopes"] += int(bool(recovered["changed"]))
        except TaskManagerError:
            result["unreadable_scopes"] += 1
    return result
def observability_snapshot(
    *,
    uid: str | None = None,
    char_id: str | None = None,
    task_id: str | None = None,
    status: str | None = None,
    capability: str | None = None,
    limit: int = 50,
    now: float | None = None,
) -> dict[str, Any]:
    if uid is not None:
        try:
            uid = safe_user_id(uid)
        except ValueError as exc:
            raise TaskManagerError("invalid_task_scope") from exc
    if char_id is not None:
        try:
            char_id = safe_character_id(char_id)
        except ValueError as exc:
            raise TaskManagerError("invalid_task_scope") from exc
    if task_id is not None and not _TASK_ID_RE.fullmatch(task_id):
        raise TaskManagerError("invalid_task_id")
    if status is not None and status not in {item.value for item in TaskStatus}:
        raise TaskManagerError("invalid_task_status")
    if capability is not None:
        capability = _validate_name(capability, "capability")
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 200:
        raise TaskManagerError("invalid_limit")
    timestamp = _now(now)
    entries: list[dict[str, Any]] = []
    counts: Counter[str] = Counter()
    unreadable = 0
    scope_paths = task_store.iter_scope_paths()
    scopes_truncated = len(scope_paths) > MAX_OBSERVABILITY_SCOPES
    for path in scope_paths[:MAX_OBSERVABILITY_SCOPES]:
        scope = task_store.scope_from_path(path)
        if scope is None:
            continue
        scope_uid, scope_char = scope
        if uid is not None and scope_uid != uid:
            continue
        if char_id is not None and scope_char != char_id:
            continue
        principal = TaskPrincipal.reality(scope_uid, scope_char)
        try:
            with task_store.scope_lock(principal.uid, principal.char_id):
                state, records, changed = task_persistence.load_records(principal, timestamp)
                if changed:
                    task_persistence.save_records(principal, state, records, now=timestamp)
                rows = [_receipt(task) for task in records]
        except TaskManagerError:
            unreadable += 1
            continue
        for row in rows:
            counts[row["status"]] += 1
            if task_id is not None and row["task_id"] != task_id:
                continue
            if status is not None and row["status"] != status:
                continue
            if capability is not None and row["capability"] != capability:
                continue
            entries.append({
                **row,
                "scope": {
                    "uid_digest": _digest(scope_uid)[:16],
                    "char_id": scope_char,
                    "realm": "reality",
                },
            })
    entries.sort(key=lambda row: (row["created_at"], row["task_id"]), reverse=True)
    return {
        "schema_version": "agent-runtime-task-observability.v1",
        "entries": entries[:limit],
        "count": min(len(entries), limit),
        "total_matching": len(entries),
        "status_counts": dict(sorted(counts.items())),
        "unreadable_scope_count": unreadable,
        "scopes_truncated": scopes_truncated,
        "truncated": scopes_truncated or len(entries) > limit,
    }
