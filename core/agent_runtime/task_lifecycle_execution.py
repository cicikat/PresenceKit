"""Task lifecycle operations: lease-owned execution transitions."""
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
def _require_lease(task: TaskRecord, lease: TaskLease, now: float) -> None:
    if task.status != TaskStatus.RUNNING.value:
        if task.recovery_reason in {"lease_lost", "process_restart", "ttl_elapsed"}:
            raise TaskManagerError("lease_lost")
        raise TaskManagerError("task_not_running")
    if (
        lease.task_id != task.task_id
        or not secrets.compare_digest(lease.attempt_id, task.current_attempt_id)
        or not secrets.compare_digest(lease.lease_token, task.lease_token)
        or task.lease_owner_instance != task_store.process_instance_id()
        or task.lease_until <= now
    ):
        raise TaskManagerError("lease_lost")
def renew_lease(
    principal: TaskPrincipal,
    lease: TaskLease,
    *,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
    now: float | None = None,
) -> TaskLease:
    principal = _validate_principal(principal)
    if (
        not isinstance(lease_seconds, int)
        or isinstance(lease_seconds, bool)
        or not 1 <= lease_seconds <= MAX_LEASE_SECONDS
    ):
        raise TaskManagerError("invalid_lease_seconds")
    timestamp = _now(now)
    with task_store.scope_lock(principal.uid, principal.char_id):
        state, records, changed = task_persistence.load_records(principal, timestamp)
        task = _find(records, lease.task_id)
        if changed:
            task_persistence.save_records(principal, state, records, now=timestamp)
        _require_lease(task, lease, timestamp)
        if task.cancel_requested_at:
            raise TaskManagerError("cancel_requested")
        task.lease_until = min(task.expires_at, timestamp + lease_seconds)
        task.updated_at = timestamp
        task_persistence.save_records(principal, state, records, now=timestamp)
        return TaskLease(
            task.task_id,
            task.current_attempt_id,
            task.lease_token,
            task.lease_until,
            _receipt(task),
        )
def complete_task(
    principal: TaskPrincipal,
    lease: TaskLease,
    *,
    result_metadata: dict[str, Any] | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    principal = _validate_principal(principal)
    metadata = _normalize_result_metadata(result_metadata)
    timestamp = _now(now)
    with task_store.scope_lock(principal.uid, principal.char_id):
        state, records, changed = task_persistence.load_records(principal, timestamp)
        task = _find(records, lease.task_id)
        if changed:
            task_persistence.save_records(principal, state, records, now=timestamp)
        _require_lease(task, lease, timestamp)
        if task.cancel_requested_at:
            raise TaskManagerError("cancel_requested")
        if task.pause_requested_at:
            task.status = TaskStatus.PAUSED.value
            task.updated_at = timestamp
            _clear_lease(task)
            task_persistence.save_records(principal, state, records, now=timestamp)
            return _receipt(task)
        task.result_metadata = metadata
        _terminalize(task, TaskStatus.SUCCEEDED.value, timestamp)
        task_persistence.save_records(principal, state, records, now=timestamp)
        return _receipt(task)
def checkpoint_task(
    principal: TaskPrincipal,
    lease: TaskLease,
    *,
    result_metadata: dict[str, Any],
) -> dict[str, Any]:
    """Publish bounded progress from the current lease holder."""
    principal = _validate_principal(principal)
    metadata = _normalize_result_metadata(result_metadata)
    timestamp = _now(None)
    with task_store.scope_lock(principal.uid, principal.char_id):
        state, records, changed = task_persistence.load_records(principal, timestamp)
        task = _find(records, lease.task_id)
        if changed:
            task_persistence.save_records(principal, state, records, now=timestamp)
        _require_lease(task, lease, timestamp)
        if task.cancel_requested_at:
            raise TaskManagerError("cancel_requested")
        task.result_metadata = metadata
        task.updated_at = timestamp
        task_persistence.save_records(principal, state, records, now=timestamp)
        return _receipt(task)
def fail_task(
    principal: TaskPrincipal,
    lease: TaskLease,
    *,
    error_code: str,
    retry: bool = False,
    retry_delay_seconds: int = 0,
    result_metadata: dict[str, Any] | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    principal = _validate_principal(principal)
    code = _validate_code(error_code, "error_code")
    metadata = _normalize_result_metadata(result_metadata)
    if (
        not isinstance(retry_delay_seconds, int)
        or isinstance(retry_delay_seconds, bool)
        or not 0 <= retry_delay_seconds <= 24 * 60 * 60
    ):
        raise TaskManagerError("invalid_retry_delay")
    timestamp = _now(now)
    with task_store.scope_lock(principal.uid, principal.char_id):
        state, records, changed = task_persistence.load_records(principal, timestamp)
        task = _find(records, lease.task_id)
        if changed:
            task_persistence.save_records(principal, state, records, now=timestamp)
        _require_lease(task, lease, timestamp)
        if task.pause_requested_at:
            task.status = TaskStatus.PAUSED.value
            task.updated_at = timestamp
            _clear_lease(task)
            task_persistence.save_records(principal, state, records, now=timestamp)
            return _receipt(task)
        task.result_metadata = metadata
        can_retry = (
            retry
            and task.retry_policy == RetryPolicy.SAFE.value
            and task.attempt_count < task.max_attempts
            and not task.cancel_requested_at
            and timestamp + retry_delay_seconds < task.expires_at
        )
        if can_retry:
            task.status = TaskStatus.QUEUED.value
            task.updated_at = timestamp
            task.next_attempt_at = timestamp + retry_delay_seconds
            task.error_code = code
            _clear_lease(task)
        else:
            terminal_code = (
                "retry_not_permitted"
                if retry and task.retry_policy != RetryPolicy.SAFE.value
                else code
            )
            _terminalize(task, TaskStatus.FAILED.value, timestamp, error_code=terminal_code)
        task_persistence.save_records(principal, state, records, now=timestamp)
        return _receipt(task)
def acknowledge_cancel(
    principal: TaskPrincipal,
    lease: TaskLease,
    *,
    now: float | None = None,
) -> dict[str, Any]:
    """Let a running worker checkpoint and honor an existing cancel request."""
    principal = _validate_principal(principal)
    timestamp = _now(now)
    with task_store.scope_lock(principal.uid, principal.char_id):
        state, records, changed = task_persistence.load_records(principal, timestamp)
        task = _find(records, lease.task_id)
        if changed:
            task_persistence.save_records(principal, state, records, now=timestamp)
        _require_lease(task, lease, timestamp)
        if not task.cancel_requested_at:
            raise TaskManagerError("cancel_not_requested")
        _terminalize(task, TaskStatus.CANCELED.value, timestamp, error_code="task_canceled")
        task_persistence.save_records(principal, state, records, now=timestamp)
        return _receipt(task)
def acknowledge_pause(
    principal: TaskPrincipal, lease: TaskLease, *, now: float | None = None,
    agent_checkpoint: dict[str, Any] | None = None,
    result_metadata: dict[str, Any] | None = None,
    retention_seconds: int = 0,
) -> dict[str, Any]:
    principal = _validate_principal(principal)
    timestamp = _now(now)
    with task_store.scope_lock(principal.uid, principal.char_id):
        state, records, changed = task_persistence.load_records(principal, timestamp)
        task = _find(records, lease.task_id)
        if changed:
            task_persistence.save_records(principal, state, records, now=timestamp)
        _require_lease(task, lease, timestamp)
        if not task.pause_requested_at:
            raise TaskManagerError("pause_not_requested")
        if agent_checkpoint is not None:
            if task.cancel_requested_at:
                raise TaskManagerError("task_cancel_requested")
            if (task.capability != "agent_session" or not 1 <= retention_seconds <= MAX_TTL_SECONDS
                    or len(json.dumps(agent_checkpoint, ensure_ascii=False).encode("utf-8")) > 65536):
                raise TaskManagerError("invalid_agent_checkpoint")
            task.agent_checkpoint = agent_checkpoint
            task.expires_at = timestamp + retention_seconds
            task.result_metadata = _normalize_result_metadata(result_metadata)
        task.status = TaskStatus.PAUSED.value
        task.updated_at = timestamp
        task.pause_requested_at = 0.0
        _clear_lease(task)
        task_persistence.save_records(principal, state, records, now=timestamp)
        return _receipt(task)
def unknown_task(
    principal: TaskPrincipal,
    lease: TaskLease,
    *,
    error_code: str = "outcome_unknown",
    recovery_reason: str = "result_unknown",
    now: float | None = None,
) -> dict[str, Any]:
    principal = _validate_principal(principal)
    code = _validate_code(error_code, "error_code")
    timestamp = _now(now)
    with task_store.scope_lock(principal.uid, principal.char_id):
        state, records, changed = task_persistence.load_records(principal, timestamp)
        task = _find(records, lease.task_id)
        if changed:
            task_persistence.save_records(principal, state, records, now=timestamp)
        _require_lease(task, lease, timestamp)
        _terminalize(task, TaskStatus.OUTCOME_UNKNOWN.value, timestamp, error_code=code, recovery_reason=recovery_reason)
        task_persistence.save_records(principal, state, records, now=timestamp)
        return _receipt(task)
