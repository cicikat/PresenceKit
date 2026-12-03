"""Task lifecycle operations: owner controls and confirmation."""
from __future__ import annotations
import json, secrets, time, uuid
from collections import Counter
from typing import Any, Iterable
from core.agent_runtime import task_store, task_persistence
from core.agent_runtime.models import RetryPolicy, TaskLease, TaskPrincipal, TaskRecord, TaskStatus
from core.agent_runtime.task_manager import TaskManagerError
from core.agent_runtime.task_lifecycle_admission import _find
from core.agent_runtime.task_lifecycle_common import *
from core.agent_runtime.task_lifecycle_common import _now, _validate_principal, _validate_name, _validate_code, _digest, _normalize_causation, _request_digest, _normalize_result_metadata, _receipt, _clear_lease, _terminalize, _NAME_RE, _CODE_RE, _TASK_ID_RE, _DIGEST_RE, _CAUSATION_KINDS, _RESULT_KEYS
def reconcile_outcome_unknown(
    principal: TaskPrincipal,
    task_id: str,
    *,
    succeeded: bool,
    result_metadata: dict[str, Any] | None = None,
    error_code: str = "reconciled_failed",
    now: float | None = None,
) -> dict[str, Any]:
    """Resolve an unknown task only after a capability-owned durable receipt check."""
    principal = _validate_principal(principal)
    metadata = _normalize_result_metadata(result_metadata)
    timestamp = _now(now)
    with task_store.scope_lock(principal.uid, principal.char_id):
        state, records, changed = task_persistence.load_records(principal, timestamp)
        task = _find(records, task_id)
        if task.status != TaskStatus.OUTCOME_UNKNOWN.value:
            if changed: task_persistence.save_records(principal, state, records, now=timestamp)
            return _receipt(task)
        task.result_metadata = metadata
        _terminalize(task, TaskStatus.SUCCEEDED.value if succeeded else TaskStatus.FAILED.value,
                     timestamp, error_code="" if succeeded else _validate_code(error_code, "error_code"),
                     recovery_reason="durable_receipt_reconciled")
        task_persistence.save_records(principal, state, records, now=timestamp)
        return _receipt(task)
def request_cancel(
    principal: TaskPrincipal,
    task_id: str,
    *,
    reason_code: str = "user_requested",
    now: float | None = None,
) -> dict[str, Any]:
    principal = _validate_principal(principal)
    reason = _validate_code(reason_code, "cancel_reason")
    timestamp = _now(now)
    with task_store.scope_lock(principal.uid, principal.char_id):
        state, records, changed = task_persistence.load_records(principal, timestamp)
        task = _find(records, task_id)
        if task.terminal:
            if changed:
                task_persistence.save_records(principal, state, records, now=timestamp)
            return _receipt(task)
        task.cancel_requested_at = task.cancel_requested_at or timestamp
        task.cancel_reason_code = task.cancel_reason_code or reason
        task.updated_at = timestamp
        if task.status in {TaskStatus.CREATED.value, TaskStatus.QUEUED.value, TaskStatus.WAITING_CONFIRM.value, TaskStatus.PAUSED.value}:
            _terminalize(task, TaskStatus.CANCELED.value, timestamp, error_code="task_canceled")
        task_persistence.save_records(principal, state, records, now=timestamp)
        return _receipt(task)
def request_pause(
    principal: TaskPrincipal,
    task_id: str,
    *,
    now: float | None = None,
) -> dict[str, Any]:
    """Pause a queued task immediately or request a running worker checkpoint."""
    principal = _validate_principal(principal)
    timestamp = _now(now)
    with task_store.scope_lock(principal.uid, principal.char_id):
        state, records, changed = task_persistence.load_records(principal, timestamp)
        task = _find(records, task_id)
        if task.terminal:
            if changed:
                task_persistence.save_records(principal, state, records, now=timestamp)
            return _receipt(task)
        if task.status in {TaskStatus.CREATED.value, TaskStatus.QUEUED.value}:
            task.status = TaskStatus.PAUSED.value
            task.updated_at = timestamp
        elif task.status == TaskStatus.RUNNING.value:
            task.pause_requested_at = task.pause_requested_at or timestamp
            task.updated_at = timestamp
        elif task.status in {TaskStatus.PAUSED.value, TaskStatus.WAITING_CONFIRM.value}:
            pass
        else:
            raise TaskManagerError("task_not_pauseable")
        task_persistence.save_records(principal, state, records, now=timestamp)
        return _receipt(task)
def resume_task(
    principal: TaskPrincipal,
    task_id: str,
    *,
    now: float | None = None,
) -> dict[str, Any]:
    principal = _validate_principal(principal)
    timestamp = _now(now)
    with task_store.scope_lock(principal.uid, principal.char_id):
        state, records, changed = task_persistence.load_records(principal, timestamp)
        task = _find(records, task_id)
        if task.agent_checkpoint:
            raise TaskManagerError("agent_session_control_required")
        if task.status == TaskStatus.PAUSED.value:
            if task.expires_at <= timestamp:
                _terminalize(task, TaskStatus.EXPIRED.value, timestamp, error_code="task_ttl_expired")
            else:
                task.status = TaskStatus.QUEUED.value
                task.queued_at = timestamp
                task.updated_at = timestamp
                task.pause_requested_at = 0.0
        elif task.status != TaskStatus.QUEUED.value:
            if changed:
                task_persistence.save_records(principal, state, records, now=timestamp)
            raise TaskManagerError("task_not_resumable")
        task_persistence.save_records(principal, state, records, now=timestamp)
        return _receipt(task)
def confirm_task(
    principal: TaskPrincipal, task_id: str, *, now: float | None = None
) -> dict[str, Any]:
    """Grant the parked confirmation exactly once; never changes the request binding."""
    principal = _validate_principal(principal)
    timestamp = _now(now)
    with task_store.scope_lock(principal.uid, principal.char_id):
        state, records, changed = task_persistence.load_records(principal, timestamp)
        task = _find(records, task_id)
        if task.terminal:
            if changed:
                task_persistence.save_records(principal, state, records, now=timestamp)
            return _receipt(task)
        if task.confirmation_granted_at:
            return _receipt(task)
        if task.status != TaskStatus.WAITING_CONFIRM.value:
            raise TaskManagerError("task_not_waiting_confirmation")
        if task.expires_at <= timestamp:
            _terminalize(task, TaskStatus.EXPIRED.value, timestamp, error_code="task_ttl_expired")
        else:
            task.confirmation_granted_at = timestamp
            task.status = TaskStatus.QUEUED.value
            task.queued_at = timestamp
            task.updated_at = timestamp
        task_persistence.save_records(principal, state, records, now=timestamp)
        return _receipt(task)
def mark_waiting_confirmation(
    principal: TaskPrincipal, task_id: str, *, now: float | None = None
) -> dict[str, Any]:
    principal = _validate_principal(principal)
    timestamp = _now(now)
    with task_store.scope_lock(principal.uid, principal.char_id):
        state, records, changed = task_persistence.load_records(principal, timestamp)
        task = _find(records, task_id)
        if task.status in {TaskStatus.CREATED.value, TaskStatus.QUEUED.value}:
            task.status = TaskStatus.WAITING_CONFIRM.value
            task.updated_at = timestamp
        elif task.status != TaskStatus.WAITING_CONFIRM.value:
            raise TaskManagerError("task_not_waiting_confirmation")
        task_persistence.save_records(principal, state, records, now=timestamp)
        return _receipt(task)
def read_agent_checkpoint(principal: TaskPrincipal, task_id: str) -> dict[str, Any]:
    principal = _validate_principal(principal)
    timestamp = time.time()
    with task_store.scope_lock(principal.uid, principal.char_id):
        state, records, changed = task_persistence.load_records(principal, timestamp)
        if changed:
            task_persistence.save_records(principal, state, records, now=timestamp)
        task = _find(records, task_id)
        return task.agent_checkpoint if task.status == TaskStatus.PAUSED.value else {}
