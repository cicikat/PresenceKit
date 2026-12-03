"""Shared validation, receipt projection, and task-state helpers."""
from __future__ import annotations
from core.data_paths import safe_character_id, safe_user_id
import hashlib, json, math, re
from typing import Any
from core.agent_runtime.models import CausationRef, TaskRecord, TaskPrincipal, TaskStatus
from core.agent_runtime.task_manager import TaskManagerError
DEFAULT_LEASE_SECONDS = 90
MIN_TTL_SECONDS = 1
MAX_TTL_SECONDS = 365 * 24 * 60 * 60
MAX_LEASE_SECONDS = 15 * 60
MAX_TASKS_PER_SCOPE = 1000
MAX_OBSERVABILITY_SCOPES = 1000
TERMINAL_RETENTION_SECONDS = 30 * 24 * 60 * 60
_NAME_RE = re.compile(r"^[a-z][a-z0-9_.:-]{0,127}$")
_CODE_RE = re.compile(r"^[a-z0-9][a-z0-9_.:-]{0,127}$")
_TASK_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")
_CAUSATION_KINDS = frozenset({
    "reality_turn",
    "signal",
    "admin_action",
    "parent_task",
    "tool_request",
})
_RESULT_KEYS = frozenset({"outcome_code", "artifact_ids", "counters", "truncated"})



def _now(value: float | None) -> float:
    # Resolve the facade clock at call time so monkeypatch(task_manager._now)
    # continues to affect lifecycle operations after this split.
    from core.agent_runtime import task_manager
    return task_manager._now(value)
def _validate_principal(principal: TaskPrincipal) -> TaskPrincipal:
    if not isinstance(principal, TaskPrincipal):
        raise TaskManagerError("invalid_task_principal")
    if principal.realm != "reality":
        raise TaskManagerError("realm_forbidden")
    try:
        safe_user_id(principal.uid)
        safe_character_id(principal.char_id)
    except ValueError as exc:
        raise TaskManagerError("invalid_task_scope") from exc
    return principal
def _validate_name(value: object, field: str) -> str:
    text = str(value or "")
    if not _NAME_RE.fullmatch(text):
        raise TaskManagerError(f"invalid_{field}")
    return text
def _validate_code(value: object, field: str) -> str:
    text = str(value or "")
    if not _CODE_RE.fullmatch(text):
        raise TaskManagerError(f"invalid_{field}")
    return text
def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()
def _normalize_causation(value: CausationRef | None) -> dict[str, str] | None:
    if value is None:
        return None
    if not isinstance(value, CausationRef) or value.kind not in _CAUSATION_KINDS:
        raise TaskManagerError("invalid_causation_ref")
    reference = str(value.reference or "")
    if not reference or len(reference) > 256:
        raise TaskManagerError("invalid_causation_ref")
    return {"kind": value.kind, "ref_digest": _digest(reference)[:24]}
def _request_digest(
    *,
    capability: str,
    source: str,
    ttl_seconds: int,
    causation_ref: dict[str, str] | None,
    retry_policy: str,
    max_attempts: int,
    request_context: dict[str, Any] | None = None,
) -> str:
    payload = {
        "capability": capability,
        "source": source,
        "ttl_seconds": ttl_seconds,
        "causation_ref": causation_ref,
        "retry_policy": retry_policy,
        "max_attempts": max_attempts,
        "request_context": request_context or {},
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return _digest(encoded)
def _normalize_result_metadata(value: dict[str, Any] | None) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict) or set(value) - _RESULT_KEYS:
        raise TaskManagerError("invalid_result_metadata")
    result: dict[str, Any] = {}
    if "outcome_code" in value:
        result["outcome_code"] = _validate_code(value["outcome_code"], "outcome_code")
    if "artifact_ids" in value:
        items = value["artifact_ids"]
        if not isinstance(items, list) or len(items) > 10:
            raise TaskManagerError("invalid_result_metadata")
        normalized = []
        for item in items:
            text = str(item or "")
            if not _CODE_RE.fullmatch(text):
                raise TaskManagerError("invalid_result_metadata")
            normalized.append(text)
        result["artifact_ids"] = normalized
    if "counters" in value:
        counters = value["counters"]
        if not isinstance(counters, dict) or len(counters) > 16:
            raise TaskManagerError("invalid_result_metadata")
        clean_counters: dict[str, int | float | bool] = {}
        for key, item in counters.items():
            if (
                not _CODE_RE.fullmatch(str(key))
                or not isinstance(item, (int, float, bool))
                or (isinstance(item, float) and not math.isfinite(item))
            ):
                raise TaskManagerError("invalid_result_metadata")
            clean_counters[str(key)] = item
        result["counters"] = clean_counters
    if "truncated" in value:
        if not isinstance(value["truncated"], bool):
            raise TaskManagerError("invalid_result_metadata")
        result["truncated"] = value["truncated"]
    return result
def _receipt(task: TaskRecord) -> dict[str, Any]:
    return {
        "schema_version": task.schema_version,
        "task_id": task.task_id,
        "realm": task.realm,
        "capability": task.capability,
        "source": task.source,
        "status": task.status,
        "created_at": task.created_at,
        "updated_at": task.updated_at,
        "queued_at": task.queued_at or None,
        "started_at": task.started_at or None,
        "finished_at": task.finished_at or None,
        "expires_at": task.expires_at,
        "attempt_count": task.attempt_count,
        "max_attempts": task.max_attempts,
        "retry_policy": task.retry_policy,
        "lease_until": task.lease_until or None,
        "cancel_requested": bool(task.cancel_requested_at),
        "pause_requested": bool(task.pause_requested_at),
        "confirmation_required": bool(task.confirmation_required),
        "confirmation_granted": bool(task.confirmation_granted_at),
        "request_fingerprint": task.request_fingerprint or None,
        "request_summary": dict(task.request_summary),
        "cancel_reason_code": task.cancel_reason_code or None,
        "error_code": task.error_code or None,
        "recovery_reason": task.recovery_reason or None,
        "causation_ref": dict(task.causation_ref) if task.causation_ref else None,
        "result_metadata": dict(task.result_metadata),
    }
def _clear_lease(task: TaskRecord) -> None:
    task.current_attempt_id = ""
    task.lease_owner_instance = ""
    task.lease_token = ""
    task.lease_until = 0.0
def _terminalize(
    task: TaskRecord,
    status: str,
    now: float,
    *,
    error_code: str = "",
    recovery_reason: str = "",
) -> None:
    task.status = status
    task.updated_at = now
    task.finished_at = now
    task.next_attempt_at = 0.0
    task.error_code = error_code
    task.recovery_reason = recovery_reason
    task.agent_checkpoint = {}
    _clear_lease(task)
