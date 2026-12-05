"""Safe serializer (E0-00).

The public envelope is an allowlist projection of ErrorInfo: only the fields
in workorder §2.2 ever leave the process.  Internal diagnostics (exception
type, redacted message, redacted traceback) are a separate function and must
never be used as an API response body.
"""
from __future__ import annotations

import traceback
from typing import Any

from core.errors.model import ErrorInfo
from core.errors.redaction import redact_text, safe_details

_PUBLIC_FIELDS = (
    "error_id", "code", "category", "severity", "message_key",
    "retryable", "retry_after_ms", "execution_state", "trace_id",
)


def to_public_dict(info: ErrorInfo) -> dict[str, Any]:
    body: dict[str, Any] = {name: getattr(info, name) for name in _PUBLIC_FIELDS}
    body["message"] = redact_text(info.safe_message) if info.safe_message else ""
    details = safe_details(info.details)
    if details:
        body["details"] = details
    return body


def to_public_envelope(info: ErrorInfo) -> dict[str, Any]:
    return {"error": to_public_dict(info)}


def to_internal_diagnostic(info: ErrorInfo, exc: BaseException | None = None) -> dict[str, Any]:
    """Internal-only diagnostic record (logs / admin).  Redacted, bounded."""
    diag = info.to_internal_dict()
    if exc is not None:
        diag["exception_type"] = type(exc).__name__
        diag["exception_message"] = redact_text(exc)
        tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        diag["traceback"] = redact_text(tb)[:2000]
    return diag
