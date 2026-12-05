"""Redaction and safe-details allowlist (E0-00).

Single entry point: reuses the existing log redactor
(``admin.log_filter.redact_log_text``) instead of growing a second,
divergent regex set.  Only the details *allowlist* and cookie handling are
local to this module, because log text redaction does not know field names.
"""
from __future__ import annotations

import re
from typing import Any

# Details keys that may cross into logs / API responses (workorder §2.1:
# details are a strict allowlist).  Anything else is dropped, not renamed.
ALLOWED_DETAIL_KEYS = frozenset({
    "http_status", "provider", "model", "timeout_kind", "transport_code", "errno",
    "exit_code", "attempt", "attempts", "duration_ms", "server_code",
    "tool_name", "stage", "reason_code", "content_type", "size_bytes",
    "phase", "config_key", "committed", "server_name", "operation",
})

_FORBIDDEN_KEY_PARTS = (
    "token", "secret", "password", "authorization", "cookie", "api_key",
    "apikey", "credential", "prompt", "stack", "path", "url", "header",
    "body", "content",
)
_COOKIE_RE = re.compile(r"(?i)(\bcookie\s*:\s*)[^\n;]+(?:;[^\n]*)?")
_BEARER_RE = re.compile(r"(?i)(\bbearer\s+)[A-Za-z0-9._\-]+")
_ABS_PATH_RE = re.compile(r"(?:[A-Za-z]:[\\/]|/(?:home|opt|tmp|etc|users|private|var)/)\S*")
_MAX_STR = 300


def redact_text(value: object) -> str:
    """Redact one string via the shared log redactor plus cookie/bearer/path."""
    text = str(value)
    try:
        from admin.log_filter import redact_log_text
        text = redact_log_text(text)
    except Exception:
        # Redaction must never fail the error path; fall through to local rules.
        pass
    text = _COOKIE_RE.sub(r"\1***", text)
    text = _BEARER_RE.sub(r"\1***", text)
    text = _ABS_PATH_RE.sub("<path>", text)
    return text[:_MAX_STR]


def redact_diagnostic(value: object, *, limit: int = 4000) -> str:
    """Redact a longer internal diagnostic text (e.g. a traceback).

    Same rules as redact_text but without the short-string cap; the whole
    text is bounded to *limit* characters instead.  For internal logs only —
    never for client/Agent output.
    """
    text = str(value)
    try:
        from admin.log_filter import redact_log_text
        text = redact_log_text(text)
    except Exception:
        pass
    text = _COOKIE_RE.sub(r"\1***", text)
    text = _BEARER_RE.sub(r"\1***", text)
    text = _ABS_PATH_RE.sub("<path>", text)
    # Traceback source lines can embed string literals holding secrets that
    # key=value patterns miss (e.g. f"token={secret}"); the shared redactor
    # already handles key=value forms, so also scrub long hex-ish tokens.
    text = re.sub(r"(?<![A-Za-z0-9])[A-Za-z0-9_\-]{24,}(?![A-Za-z0-9])",
                  lambda m: "***" if any(c.isdigit() for c in m.group(0)) else m.group(0), text)
    return text[:limit]


def safe_details(details: dict[str, Any] | None) -> dict[str, Any]:
    """Keep only allowlisted, redacted detail fields."""
    if not details:
        return {}
    out: dict[str, Any] = {}
    for key, value in details.items():
        lowered = str(key).lower()
        if any(part in lowered for part in _FORBIDDEN_KEY_PARTS):
            continue
        if lowered not in ALLOWED_DETAIL_KEYS:
            continue
        if isinstance(value, str):
            out[key] = redact_text(value)
        elif isinstance(value, (int, float, bool)) or value is None:
            out[key] = value
        else:
            out[key] = redact_text(value)
    return out
