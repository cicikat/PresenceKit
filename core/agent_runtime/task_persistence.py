"""Task record serialization, validation, recovery and atomic persistence."""
from __future__ import annotations
from typing import Any
from core.agent_runtime.models import TaskRecord, TaskPrincipal, TaskStatus, RetryPolicy

_TASK_ID_RE = __import__("re").compile(r"^[0-9a-f]{32}$")
_DIGEST_RE = __import__("re").compile(r"^[0-9a-f]{64}$")
_NAME_RE = __import__("re").compile(r"^[a-z][a-z0-9_.:-]{0,127}$")
TERMINAL_RETENTION_SECONDS = 30 * 24 * 60 * 60
MAX_TASKS_PER_SCOPE = 1000

def load_records(principal: TaskPrincipal, now: float):
    from core.agent_runtime import task_manager, task_store
    return _load_records_impl(principal, now, task_store, task_manager.TaskManagerError, _recover_records)

def save_records(principal: TaskPrincipal, state: dict[str, Any], records: list[TaskRecord], *, now: float | None = None) -> None:
    from core.agent_runtime import task_manager, task_store
    return _save_records_impl(principal, state, records, now=now, task_store=task_store, TaskManagerError=task_manager.TaskManagerError, now_fn=task_manager._now)

def _clear_lease(task: TaskRecord) -> None:
    task.current_attempt_id = ""
    task.lease_owner_instance = ""
    task.lease_token = ""
    task.lease_until = 0.0

def _terminalize(task: TaskRecord, status: str, now: float, *, error_code: str = "", recovery_reason: str = "") -> None:
    task.status = status
    task.updated_at = now
    task.finished_at = now
    task.next_attempt_at = 0.0
    task.error_code = error_code
    task.recovery_reason = recovery_reason
    task.agent_checkpoint = {}
    _clear_lease(task)

def _recover_records(tasks: list[TaskRecord], now: float) -> bool:
    from core.agent_runtime import task_store
    changed = False
    instance = task_store.process_instance_id()
    for task in tasks:
        if task.terminal:
            continue
        if task.status in {TaskStatus.CREATED.value, TaskStatus.QUEUED.value, TaskStatus.WAITING_CONFIRM.value, TaskStatus.PAUSED.value} and task.expires_at <= now:
            _terminalize(task, TaskStatus.EXPIRED.value, now, error_code="task_ttl_expired")
            changed = True
            continue
        if task.status != TaskStatus.RUNNING.value:
            continue
        if not task.lease_owner_instance or task.lease_owner_instance != instance:
            _terminalize(
                task,
                TaskStatus.OUTCOME_UNKNOWN.value,
                now,
                error_code="worker_process_lost",
                recovery_reason="process_restart",
            )
            changed = True
        elif task.expires_at <= now:
            _terminalize(
                task,
                TaskStatus.OUTCOME_UNKNOWN.value,
                now,
                error_code="task_expired_while_running",
                recovery_reason="ttl_elapsed",
            )
            changed = True
        elif task.lease_until <= now:
            if (
                task.retry_policy == RetryPolicy.SAFE.value
                and task.attempt_count < task.max_attempts
                and not task.cancel_requested_at
            ):
                task.status = TaskStatus.QUEUED.value
                task.updated_at = now
                task.next_attempt_at = now
                task.error_code = "lease_expired_retry"
                task.recovery_reason = "lease_lost"
                _clear_lease(task)
            else:
                _terminalize(
                    task,
                    TaskStatus.OUTCOME_UNKNOWN.value,
                    now,
                    error_code="lease_lost",
                    recovery_reason="lease_lost",
                )
            changed = True
    return changed


def _load_records_impl(
    principal: TaskPrincipal, now: float, task_store, TaskManagerError, recover_records
) -> tuple[dict[str, Any], list[TaskRecord], bool]:
    try:
        state = task_store.load_unlocked(principal.uid, principal.char_id)
    except task_store.TaskStoreError as exc:
        raise TaskManagerError(exc.code) from exc
    try:
        records = [TaskRecord.from_dict(raw) for raw in state["tasks"]]
    except (TypeError, ValueError, KeyError) as exc:
        raise TaskManagerError("task_store_record_invalid") from exc
    for task in records:
        if (
            task.schema_version != "agent-runtime-task.v1"
            or task.realm != "reality"
            or task.uid != principal.uid
            or task.char_id != principal.char_id
            or not isinstance(task.task_id, str)
            or not _TASK_ID_RE.fullmatch(task.task_id)
            or task.status not in {item.value for item in TaskStatus}
            or not isinstance(task.capability, str)
            or not _NAME_RE.fullmatch(task.capability)
            or not isinstance(task.source, str)
            or not _NAME_RE.fullmatch(task.source)
            or not isinstance(task.idempotency_digest, str)
            or not _DIGEST_RE.fullmatch(task.idempotency_digest)
            or not isinstance(task.request_digest, str)
            or not _DIGEST_RE.fullmatch(task.request_digest)
            or not isinstance(task.request_fingerprint, str)
            or not _DIGEST_RE.fullmatch(task.request_fingerprint)
            or not isinstance(task.request_summary, dict)
            or not isinstance(task.confirmation_required, bool)
            or not isinstance(task.confirmation_granted_at, (int, float))
        ):
            raise TaskManagerError("task_store_record_invalid")
    changed = recover_records(records, now)
    return state, records, changed

def _save_records_impl(
    principal: TaskPrincipal,
    state: dict[str, Any],
    records: list[TaskRecord],
    *,
    now: float | None, task_store, TaskManagerError, now_fn,
) -> None:
    active = [task for task in records if not task.terminal]
    terminal = sorted(
        (task for task in records if task.terminal),
        key=lambda task: (task.finished_at, task.created_at, task.task_id),
        reverse=True,
    )
    timestamp = now_fn(now)
    recent = [
        task for task in terminal
        if not task.finished_at or timestamp - task.finished_at <= TERMINAL_RETENTION_SECONDS
    ]
    keep = active + recent[: max(0, MAX_TASKS_PER_SCOPE - len(active))]
    state["tasks"] = [task.to_dict() for task in keep]
    try:
        task_store.save_unlocked(principal.uid, principal.char_id, state)
    except task_store.TaskStoreError as exc:
        raise TaskManagerError(exc.code) from exc
