"""Task lifecycle operations: admission and lease claiming."""
from __future__ import annotations
import json, secrets, time, uuid
from collections import Counter
from typing import Any, Iterable
from core.agent_runtime import task_store, task_persistence
from core.agent_runtime.models import RetryPolicy, TaskLease, TaskPrincipal, TaskRecord, TaskStatus
from core.agent_runtime.task_manager import TaskManagerError
from core.agent_runtime.task_lifecycle_common import *
from core.agent_runtime.task_lifecycle_common import _now, _validate_principal, _validate_name, _validate_code, _digest, _normalize_causation, _request_digest, _normalize_result_metadata, _receipt, _clear_lease, _terminalize, _NAME_RE, _CODE_RE, _TASK_ID_RE, _DIGEST_RE, _CAUSATION_KINDS, _RESULT_KEYS
def create_task(
    principal: TaskPrincipal,
    *,
    capability: str,
    source: str,
    idempotency_key: str,
    ttl_seconds: int,
    causation_ref: CausationRef | None = None,
    retry_policy: str = RetryPolicy.NEVER.value,
    max_attempts: int = 1,
    enqueue: bool = True,
    now: float | None = None,
    request_context: dict[str, Any] | None = None,
    request_fingerprint: str | None = None,
    request_summary: dict[str, Any] | None = None,
    confirmation_required: bool = False,
) -> tuple[dict[str, Any], bool]:
    principal = _validate_principal(principal)
    capability = _validate_name(capability, "capability")
    source = _validate_name(source, "source")
    if not isinstance(idempotency_key, str) or not idempotency_key or len(idempotency_key) > 256:
        raise TaskManagerError("invalid_idempotency_key")
    if (
        not isinstance(ttl_seconds, int)
        or isinstance(ttl_seconds, bool)
        or not MIN_TTL_SECONDS <= ttl_seconds <= MAX_TTL_SECONDS
    ):
        raise TaskManagerError("invalid_task_ttl")
    if retry_policy not in {item.value for item in RetryPolicy}:
        raise TaskManagerError("invalid_retry_policy")
    if (
        not isinstance(max_attempts, int)
        or isinstance(max_attempts, bool)
        or not 1 <= max_attempts <= 10
    ):
        raise TaskManagerError("invalid_max_attempts")
    if retry_policy == RetryPolicy.NEVER.value and max_attempts != 1:
        raise TaskManagerError("unsafe_retry_configuration")
    if request_fingerprint is not None and not _DIGEST_RE.fullmatch(str(request_fingerprint)):
        raise TaskManagerError("invalid_request_fingerprint")
    if not isinstance(confirmation_required, bool):
        raise TaskManagerError("invalid_confirmation_required")
    if request_summary is not None and (not isinstance(request_summary, dict) or len(request_summary) > 32):
        raise TaskManagerError("invalid_request_summary")
    safe_summary = dict(request_summary or {})
    if any(len(str(k)) > 64 for k in safe_summary):
        raise TaskManagerError("invalid_request_summary")
    timestamp = _now(now)
    causal = _normalize_causation(causation_ref)
    idem_digest = _digest(idempotency_key)
    request_digest = _request_digest(
        capability=capability,
        source=source,
        ttl_seconds=ttl_seconds,
        causation_ref=causal,
        retry_policy=retry_policy,
        max_attempts=max_attempts,
        request_context=request_context,
    )
    with task_store.scope_lock(principal.uid, principal.char_id):
        state, records, changed = task_persistence.load_records(principal, timestamp)
        for task in records:
            if task.idempotency_digest != idem_digest:
                continue
            if task.request_digest != request_digest:
                if changed:
                    task_persistence.save_records(principal, state, records, now=timestamp)
                raise TaskManagerError("idempotency_conflict")
            if changed:
                task_persistence.save_records(principal, state, records, now=timestamp)
            return _receipt(task), False
        task = TaskRecord(
            task_id=uuid.uuid4().hex,
            uid=principal.uid,
            char_id=principal.char_id,
            capability=capability,
            source=source,
            status=TaskStatus.QUEUED.value if enqueue else TaskStatus.CREATED.value,
            created_at=timestamp,
            updated_at=timestamp,
            ttl_seconds=ttl_seconds,
            expires_at=timestamp + ttl_seconds,
            idempotency_digest=idem_digest,
            request_digest=request_digest,
            request_fingerprint=str(request_fingerprint or request_digest),
            request_summary=safe_summary,
            confirmation_required=confirmation_required,
            causation_ref=causal,
            retry_policy=retry_policy,
            max_attempts=max_attempts,
            queued_at=timestamp if enqueue else 0.0,
        )
        records.append(task)
        task_persistence.save_records(principal, state, records, now=timestamp)
        return _receipt(task), True
def _find(records: Iterable[TaskRecord], task_id: str) -> TaskRecord:
    if not _TASK_ID_RE.fullmatch(str(task_id or "")):
        raise TaskManagerError("invalid_task_id")
    task = next((item for item in records if item.task_id == task_id), None)
    if task is None:
        raise TaskManagerError("task_not_found")
    return task
def enqueue_task(
    principal: TaskPrincipal, task_id: str, *, now: float | None = None
) -> dict[str, Any]:
    principal = _validate_principal(principal)
    timestamp = _now(now)
    with task_store.scope_lock(principal.uid, principal.char_id):
        state, records, changed = task_persistence.load_records(principal, timestamp)
        task = _find(records, task_id)
        if task.status == TaskStatus.CREATED.value:
            task.status = TaskStatus.QUEUED.value
            task.queued_at = timestamp
            task.updated_at = timestamp
            changed = True
        elif task.status not in {TaskStatus.QUEUED.value, TaskStatus.RUNNING.value}:
            if changed:
                task_persistence.save_records(principal, state, records, now=timestamp)
            raise TaskManagerError("task_terminal")
        if changed:
            task_persistence.save_records(principal, state, records, now=timestamp)
        return _receipt(task)
def claim_next(
    principal: TaskPrincipal,
    *,
    task_id: str | None = None,
    capabilities: set[str] | frozenset[str] | None = None,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
    now: float | None = None,
    resume_agent: bool = False,
) -> TaskLease | None:
    principal = _validate_principal(principal)
    if (
        not isinstance(lease_seconds, int)
        or isinstance(lease_seconds, bool)
        or not 1 <= lease_seconds <= MAX_LEASE_SECONDS
    ):
        raise TaskManagerError("invalid_lease_seconds")
    allowed = (
        None
        if capabilities is None
        else {_validate_name(item, "capability") for item in capabilities}
    )
    if task_id is not None and not _TASK_ID_RE.fullmatch(str(task_id)):
        raise TaskManagerError("invalid_task_id")
    timestamp = _now(now)
    with task_store.scope_lock(principal.uid, principal.char_id):
        state, records, changed = task_persistence.load_records(principal, timestamp)
        candidates = [
            task
            for task in records
            if (task.status == TaskStatus.QUEUED.value if not resume_agent else
                task_id is not None and task.status == TaskStatus.PAUSED.value
                and task.capability == "agent_session" and bool(task.agent_checkpoint))
            and not task.cancel_requested_at
            and task.next_attempt_at <= timestamp
            and (task_id is None or task.task_id == task_id)
            and (allowed is None or task.capability in allowed)
        ]
        if not candidates:
            if changed:
                task_persistence.save_records(principal, state, records, now=timestamp)
            return None
        task = min(candidates, key=lambda item: (item.queued_at, item.created_at, item.task_id))
        task.status = TaskStatus.RUNNING.value
        task.attempt_count += 1
        task.current_attempt_id = uuid.uuid4().hex
        task.lease_token = secrets.token_urlsafe(32)
        task.lease_owner_instance = task_store.process_instance_id()
        if resume_agent:
            task.expires_at = timestamp + lease_seconds + 10
            task.agent_checkpoint = {}
        task.lease_until = min(task.expires_at, timestamp + lease_seconds)
        task.started_at = task.started_at or timestamp
        task.updated_at = timestamp
        task.error_code = ""
        task.recovery_reason = ""
        task_persistence.save_records(principal, state, records, now=timestamp)
        return TaskLease(
            task_id=task.task_id,
            attempt_id=task.current_attempt_id,
            lease_token=task.lease_token,
            lease_until=task.lease_until,
            receipt=_receipt(task),
        )
