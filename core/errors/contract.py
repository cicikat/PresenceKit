"""Three-repo error contract parser (E0-01).

Canonical reference implementation for parsing an error *payload* (what a
client receives) into ErrorInfo semantics.  Desktop and Mobile mirror this
exact behaviour against the shared fixtures
(``tests/fixtures/error_contract_v1.json``); any semantic change here must
update the fixtures and all three implementations together.

Accepted shapes:
1. New envelope: ``{"error": {"code": ..., "category": ..., ...}}``
2. Legacy object detail: ``{"detail": {"code": ..., "message": ...}}``
3. Legacy string detail: ``{"detail": "..."}``
4. Status-only / transport-only failures (no usable body).

Rules: unknown fields are ignored; HTTP status alone never decides the
business semantics when a stable code is present; the ``Retry-After``
header overrides body ``retry_after_ms``; ``outcome_unknown`` is never
retryable.
"""
from __future__ import annotations

from typing import Any

from core.errors.model import ErrorInfo
from core.errors.normalize import HttpStatusError, normalize_error
from core.errors.redaction import redact_text
from core.errors.registry import get_spec

# Legacy bare codes (pre-contract) -> canonical codes.
LEGACY_CODE_MAP = {
    "invalid_token": "auth.authentication_failed",
    "insufficient_scope": "auth.insufficient_scope",
    "node_busy": "resource.node_busy",
    "session_model_budget": "resource.session_model_budget",
    "auth_rate_limited": "auth.rate_limited",
    "dependency_unavailable": "dependency.unavailable",
    "upstream_unavailable": "dependency.unavailable",
    "request_conflict": "request.conflict",
    "execution_outcome_unknown": "execution.outcome_unknown",
    "too many failed auth attempts": "auth.rate_limited",
}

_TRANSPORT = {
    "timeout": ("network.timeout", "not_started"),
    "connection_refused": ("network.connection_refused", "not_started"),
    "connection_failed": ("network.connection_failed", "not_started"),
    "dns_failed": ("network.dns_failed", "not_started"),
    "tls_failed": ("network.tls_failed", "not_started"),
    "malformed_response": ("protocol.invalid_response", "failed"),
}


def _from_code(code: str, *, source: str, operation: str, message: str = "",
               retryable: bool | None = None, retry_after_ms: int | None = None,
               execution_state: str = "failed", trace_id: str | None = None,
               error_id: str | None = None) -> ErrorInfo:
    canonical = LEGACY_CODE_MAP.get(code, code)
    spec = get_spec(canonical)
    if spec is None:
        # Unknown dotted code: keep the code for diagnosis, classify internal.
        canonical = canonical if "." in canonical else "internal.unexpected"
        spec = get_spec(canonical)
    info = ErrorInfo(
        code=canonical,
        category=spec.category if spec else "internal",
        severity=spec.severity if spec else "error",
        source=source, operation=operation,
        safe_message=redact_text(message) if message else (spec.safe_message if spec else ""),
        retryable=(spec.retryable_default if spec else False) if retryable is None else retryable,
        retry_after_ms=retry_after_ms, execution_state=execution_state,
        trace_id=trace_id,
    )
    if error_id:
        object.__setattr__(info, "error_id", error_id)
    if canonical == "execution.outcome_unknown" or info.code.endswith("outcome_unknown"):
        object.__setattr__(info, "execution_state", "outcome_unknown")
        object.__setattr__(info, "retryable", False)
    return info


def _retry_after_from_headers(headers: dict | None) -> int | None:
    for key, value in (headers or {}).items():
        if str(key).lower() == "retry-after":
            try:
                return max(0, int(float(str(value).strip())) * 1000)
            except ValueError:
                return None
    return None


def parse_error_payload(body: Any, *, http_status: int | None = None,
                        headers: dict | None = None,
                        transport_error: str | None = None,
                        source: str = "backend_api", operation: str = "request") -> ErrorInfo:
    header_retry = _retry_after_from_headers(headers)

    if transport_error:
        code, state = _TRANSPORT.get(transport_error, ("network.connection_failed", "not_started"))
        return _from_code(code, source=source, operation=operation, execution_state=state)

    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        env = body["error"]
        code = str(env.get("code") or "internal.unexpected")
        info = _from_code(
            code, source=source, operation=operation,
            message=str(env.get("message") or ""),
            retryable=env.get("retryable") if isinstance(env.get("retryable"), bool) else None,
            retry_after_ms=env.get("retry_after_ms") if isinstance(env.get("retry_after_ms"), int) else None,
            execution_state=str(env.get("execution_state") or "failed"),
            trace_id=env.get("trace_id") if isinstance(env.get("trace_id"), str) else None,
            error_id=env.get("error_id") if isinstance(env.get("error_id"), str) else None,
        )
        if isinstance(env.get("category"), str) and env["category"]:
            object.__setattr__(info, "category", env["category"])
        if header_retry is not None:
            object.__setattr__(info, "retry_after_ms", header_retry)
        return info

    detail = body.get("detail") if isinstance(body, dict) else None
    if isinstance(detail, dict):
        code = str(detail.get("code") or "")
        if code:
            info = _from_code(
                code, source=source, operation=operation,
                message=str(detail.get("message") or ""),
                retryable=detail.get("retryable") if isinstance(detail.get("retryable"), bool) else None,
                retry_after_ms=detail.get("retry_after_ms") if isinstance(detail.get("retry_after_ms"), int) else None,
            )
            if header_retry is not None:
                object.__setattr__(info, "retry_after_ms", header_retry)
            return info
        detail = str(detail.get("message") or "") or None
    if isinstance(detail, str) and detail:
        if detail in LEGACY_CODE_MAP:
            info = _from_code(detail, source=source, operation=operation)
            if header_retry is not None:
                object.__setattr__(info, "retry_after_ms", header_retry)
            return info
        if http_status is not None:
            info = normalize_error(HttpStatusError(http_status), source=source,
                                   operation=operation)
            object.__setattr__(info, "safe_message", redact_text(detail))
            if header_retry is not None:
                object.__setattr__(info, "retry_after_ms", header_retry)
            return info
        return _from_code("internal.unexpected", source=source, operation=operation,
                          message=detail)

    if http_status is not None:
        info = normalize_error(HttpStatusError(http_status), source=source,
                               operation=operation)
        if header_retry is not None:
            object.__setattr__(info, "retry_after_ms", header_retry)
        return info
    return _from_code("internal.unexpected", source=source, operation=operation)
