"""Compatibility facade for the Reality task manager.

Public operations are resolved from task_lifecycle on demand. Keeping resolution
dynamic preserves callers that monkeypatch this facade's clock or store module.
"""
from __future__ import annotations
import time
from core.agent_runtime import task_store
from core.agent_runtime.models import CausationRef, RetryPolicy, TaskLease, TaskPrincipal, TaskRecord, TaskStatus

class TaskManagerError(RuntimeError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code

def _now(value: float | None) -> float:
    return time.time() if value is None else float(value)

_EXPORTS = {
    "_now": "_now",
    "_validate_principal": "_validate_principal",
    "_validate_name": "_validate_name",
    "_validate_code": "_validate_code",
    "_digest": "_digest",
    "_NAME_RE": "_NAME_RE",
    "_CODE_RE": "_CODE_RE",
    "_TASK_ID_RE": "_TASK_ID_RE",
    "_DIGEST_RE": "_DIGEST_RE",
    "_CAUSATION_KINDS": "_CAUSATION_KINDS",
    "_RESULT_KEYS": "_RESULT_KEYS",
    "_normalize_causation": "_normalize_causation",
    "_request_digest": "_request_digest",
    "_normalize_result_metadata": "_normalize_result_metadata",
    "_receipt": "_receipt",
    "_clear_lease": "_clear_lease",
    "_terminalize": "_terminalize",
    "_recover_records": "_recover_records",
    "_load_records": "_load_records",
    "_save_records": "_save_records",
    "create_task": "create_task",
    "_find": "_find",
    "enqueue_task": "enqueue_task",
    "claim_next": "claim_next",
    "_require_lease": "_require_lease",
    "renew_lease": "renew_lease",
    "complete_task": "complete_task",
    "checkpoint_task": "checkpoint_task",
    "fail_task": "fail_task",
    "acknowledge_cancel": "acknowledge_cancel",
    "reconcile_outcome_unknown": "reconcile_outcome_unknown",
    "request_cancel": "request_cancel",
    "request_pause": "request_pause",
    "resume_task": "resume_task",
    "confirm_task": "confirm_task",
    "mark_waiting_confirmation": "mark_waiting_confirmation",
    "acknowledge_pause": "acknowledge_pause",
    "read_agent_checkpoint": "read_agent_checkpoint",
    "unknown_task": "unknown_task",
    "get_task": "get_task",
    "list_tasks": "list_tasks",
    "recover_scope": "recover_scope",
    "recover_all_tasks": "recover_all_tasks",
    "observability_snapshot": "observability_snapshot",
    "DEFAULT_LEASE_SECONDS": "DEFAULT_LEASE_SECONDS",
    "MIN_TTL_SECONDS": "MIN_TTL_SECONDS",
    "MAX_TTL_SECONDS": "MAX_TTL_SECONDS",
    "MAX_LEASE_SECONDS": "MAX_LEASE_SECONDS",
    "MAX_TASKS_PER_SCOPE": "MAX_TASKS_PER_SCOPE",
    "MAX_OBSERVABILITY_SCOPES": "MAX_OBSERVABILITY_SCOPES",
    "TERMINAL_RETENTION_SECONDS": "TERMINAL_RETENTION_SECONDS",
}

def __getattr__(name: str):
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(name)
    if name in {"_load_records", "_save_records"}:
        from core.agent_runtime import task_persistence
        return task_persistence.load_records if name == "_load_records" else task_persistence.save_records
    if name == "_recover_records":
        from core.agent_runtime import task_persistence
        return task_persistence._recover_records
    from core.agent_runtime import task_lifecycle
    return getattr(task_lifecycle, target)

def __dir__():
    return sorted(set(globals()) | set(_EXPORTS))

__all__ = [
    "TaskManagerError", "CausationRef", "RetryPolicy", "TaskLease", "TaskPrincipal",
    "TaskRecord", "TaskStatus", "task_store", *_EXPORTS,
]
