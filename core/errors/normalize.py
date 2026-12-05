"""Error normalizer (E0-00).

Converts raw exceptions (HTTP status carriers, httpx/requests-style
transport errors, asyncio/OS errors, SDK errors) into ``ErrorInfo``.
Unknown exceptions become ``internal.unexpected`` — the normalizer never
guesses "network" for something it cannot identify.  It converts; it never
silently recovers, retries, or swallows.

Transport detection is duck-typed (class names / attributes) so this module
does not hard-depend on httpx/requests/openai being importable.
"""
from __future__ import annotations

import asyncio
import json
import socket
import ssl
from typing import Any

from core.errors.model import ErrorInfo, PresenceKitError
from core.errors.registry import get_spec
from core.errors.trace import current_trace

_DOMAIN_BY_SOURCE = (
    ("llm", "llm"), ("sandbox", "sandbox"), ("mcp", "mcp"),
    ("memory", "memory"), ("tool", "tool"), ("storage", "storage"),
    ("auth", "auth"),
)


def _domain_for(source: str) -> str | None:
    lowered = (source or "").lower()
    for needle, domain in _DOMAIN_BY_SOURCE:
        if needle in lowered:
            return domain
    return None


class HttpStatusError(Exception):
    """Minimal HTTP-status carrier used by callers/tests without an SDK."""

    def __init__(self, status_code: int, *, code_hint: str | None = None,
                 headers: dict | None = None, retry_after_ms_hint: int | None = None):
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code
        self.code_hint = code_hint
        self.headers = headers or {}
        self.retry_after_ms_hint = retry_after_ms_hint


def _http_status(exc: BaseException) -> int | None:
    for attr in ("status_code", "status"):
        value = getattr(exc, attr, None)
        if isinstance(value, int):
            return value
    response = getattr(exc, "response", None)
    if response is not None:
        value = getattr(response, "status_code", getattr(response, "status", None))
        if isinstance(value, int):
            return value
    return None


def _headers(exc: BaseException) -> dict:
    headers = getattr(exc, "headers", None)
    if headers is None:
        response = getattr(exc, "response", None)
        headers = getattr(response, "headers", None) if response is not None else None
    try:
        return {str(k).lower(): v for k, v in dict(headers or {}).items()}
    except Exception:
        return {}


def _retry_after_ms(exc: BaseException, info_hint: int | None) -> int | None:
    raw = _headers(exc).get("retry-after")
    if raw is not None:
        try:  # Retry-After in seconds is the authoritative form we support.
            return max(0, int(float(str(raw).strip())) * 1000)
        except ValueError:
            pass
    hint = info_hint if info_hint is not None else getattr(exc, "retry_after_ms_hint", None)
    return int(hint) if isinstance(hint, (int, float)) else None


def _code_hint(exc: BaseException, explicit: str | None) -> str:
    if explicit:
        return explicit
    for attr in ("code_hint", "code", "error_code"):
        value = getattr(exc, attr, None)
        if isinstance(value, str) and value:
            return value
    return ""


def _make(code: str, *, source, operation, retryable=None, execution_state="failed",
          retry_after_ms=None, details=None, safe_message=None) -> ErrorInfo:
    spec = get_spec(code)
    info = ErrorInfo(
        code=code,
        category=spec.category if spec else "internal",
        severity=spec.severity if spec else "error",
        source=source, operation=operation,
        safe_message=safe_message or (spec.safe_message if spec else ""),
        retryable=(spec.retryable_default if spec else False) if retryable is None else retryable,
        retry_after_ms=retry_after_ms, execution_state=execution_state,
        details=details or {},
    )
    trace = current_trace()
    if trace is not None:
        info.with_trace(trace)
    return info


def _http_info(status, *, source, operation, hint, exc, execution_state, retryable_override):
    domain = _domain_for(source)
    details = {"http_status": status}
    retry_after = _retry_after_ms(exc, None)
    lowered_hint = hint.lower()
    if status == 401:
        code = {"llm": "llm.authentication_failed",
                "sandbox": "sandbox.authentication_failed"}.get(domain or "", "auth.authentication_failed")
        retryable = False
    elif status == 403:
        code = "auth.insufficient_scope"
        retryable = False
    elif status == 429:
        # 429 is three different faults; the stable code hint decides, never
        # the status alone (workorder E0-00/E0-01).
        if "node_busy" in lowered_hint:
            code, retryable = "resource.node_busy", True
        elif "budget" in lowered_hint:
            code, retryable = "resource.session_model_budget", False
        elif "auth" in lowered_hint:
            code, retryable = "auth.rate_limited", True
        elif domain == "llm":
            code, retryable = "llm.rate_limited", True
        else:
            code, retryable = "dependency.rate_limited", True
    elif status in (400, 422):
        code, retryable = "validation.invalid_request", False
    elif status == 404:
        code, retryable = "resource.not_found", False
    elif status == 409:
        code, retryable = "validation.invalid_request", False
        details["reason_code"] = "conflict"
    elif status >= 500:
        code = "llm.provider_unavailable" if domain == "llm" else "dependency.unavailable"
        retryable = True
    else:
        code, retryable = "dependency.unavailable", False
    if retryable_override is not None:
        retryable = retryable_override
    return _make(code, source=source, operation=operation, retryable=retryable,
                 execution_state=execution_state, retry_after_ms=retry_after,
                 details=details)


def normalize_error(exc: BaseException, *, source: str, operation: str,
                    code_hint: str | None = None,
                    retryable_override: bool | None = None,
                    execution_state: str = "failed",
                    details: dict[str, Any] | None = None,
                    exc_hint: str | None = None) -> ErrorInfo:
    """Normalize *exc* into ErrorInfo.  Never raises for ordinary exceptions."""
    merged_details = dict(details or {})
    if isinstance(exc, PresenceKitError):
        info = exc.info
        if execution_state != "failed":
            info = ErrorInfo(**{**info.to_internal_dict(), "execution_state": execution_state,
                                "error_id": info.error_id})
        trace = current_trace()
        if trace is not None:
            info.with_trace(trace)
        return info
    if isinstance(exc, (asyncio.CancelledError, KeyboardInterrupt)):
        return _make("internal.cancelled", source=source, operation=operation,
                     retryable=False, execution_state="not_applicable",
                     details=merged_details)
    hint = _code_hint(exc, code_hint)
    status = _http_status(exc)
    if status is not None:
        info = _http_info(status, source=source, operation=operation, hint=hint,
                          exc=exc, execution_state=execution_state,
                          retryable_override=retryable_override)
        if merged_details:
            from core.errors.redaction import safe_details
            info.details.update(safe_details(merged_details))
        return info

    name = type(exc).__name__
    text = str(exc).lower()
    domain = _domain_for(source)

    if isinstance(exc, ssl.SSLError) or "ssl" in name.lower() or "certificate" in text:
        code = "network.tls_failed"
    elif isinstance(exc, socket.gaierror) or exc_hint == "dns" or "name or service not known" in text or "nodename nor servname" in text:
        code = "network.dns_failed"
    elif isinstance(exc, ConnectionRefusedError) or "connection refused" in text:
        code = "network.connection_refused"
    elif isinstance(exc, (asyncio.TimeoutError, TimeoutError)) or "timeout" in name.lower():
        code = "llm.timeout" if domain == "llm" else "network.timeout"
        merged_details.setdefault("timeout_kind", "connect" if "connect" in name.lower() else "generic")
    elif isinstance(exc, ConnectionError) or "connecterror" in name.lower() or "connecttimeout" in name.lower():
        code = "network.connection_failed"
    elif "transporterror" in name.lower() or "remoteprotocol" in name.lower():
        code = "network.connection_failed"
    elif isinstance(exc, json.JSONDecodeError) or "jsondecode" in name.lower() or "malformed" in text:
        code = "llm.invalid_response" if domain == "llm" else "protocol.invalid_response"
    elif isinstance(exc, PermissionError):
        code = "storage.permission_denied"
    elif isinstance(exc, FileNotFoundError):
        code = "storage.read_failed"
    elif isinstance(exc, OSError):
        code = "storage.read_failed" if exc.errno in (2,) else "internal.unexpected"
        if exc.errno is not None:
            merged_details.setdefault("errno", exc.errno)
    else:
        code = "internal.unexpected"
    retryable = retryable_override
    return _make(code, source=source, operation=operation, retryable=retryable,
                 execution_state=execution_state, details=merged_details)
