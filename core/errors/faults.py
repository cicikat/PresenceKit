"""Foundation fault classifiers (E1-01): OS / SQLite / config errors.

These map low-level exceptions onto the unified model without guessing:
an OS error is classified by errno, a SQLite error by its message family,
and a config problem by the *key name only* — never a secret value.
Write outcomes follow the execution-state rules: a failure before the
write starts is ``not_started``, mid-write is ``failed`` (partial), and a
failure while confirming an atomic replace/commit is ``outcome_unknown``
— never auto-replayed.
"""
from __future__ import annotations

import errno
import sqlite3

from .model import ErrorInfo, PresenceKitError


def _info(code: str, *, source: str, operation: str, state: str,
          retryable: bool, details: dict | None = None) -> ErrorInfo:
    return PresenceKitError(
        code, source=source, operation=operation, execution_state=state,
        retryable=retryable, details=details or {},
    ).info


def classify_os_error(exc: BaseException, *, operation: str = "",
                      phase: str = "before_write") -> ErrorInfo:
    """Map an OSError to a storage ErrorInfo by errno.

    ``phase`` is the caller's write phase: ``before_write`` / ``writing`` /
    ``committing`` (atomic replace or fsync confirmation in flight).
    """
    err_no = getattr(exc, "errno", None)
    if isinstance(exc, FileNotFoundError) or err_no == errno.ENOENT:
        code = "storage.not_found"
    elif isinstance(exc, PermissionError) or err_no in (errno.EACCES, errno.EPERM):
        code = "storage.permission_denied"
    elif err_no == errno.ENOSPC:
        code = "storage.disk_full"
    elif phase == "writing":
        code = "storage.partial_write"
    elif phase == "committing":
        code = "storage.commit_unknown"
    else:
        code = "storage.write_failed" if operation.startswith("write") else "storage.read_failed"
    state = {
        "before_write": "not_started",
        "writing": "failed",
        "committing": "outcome_unknown",
    }.get(phase, "failed")
    return _info(code, source="storage", operation=operation or "storage",
                 state=state, retryable=False,
                 details={"errno": err_no, "phase": phase})


def classify_sqlite_error(exc: BaseException, *, committed: bool | None = None) -> ErrorInfo:
    """Map a sqlite3 error; transaction state is stated, never assumed.

    ``committed=None`` means the commit state is unknown — an operational
    failure is then ``storage.commit_unknown`` and must not be treated as
    rolled back.
    """
    text = str(exc).lower()
    if isinstance(exc, sqlite3.IntegrityError) or "constraint" in text or "unique" in text:
        code, state = "database.constraint_violation", "failed"
    elif "locked" in text or "busy" in text:
        code, state = "database.locked", "not_started"
    elif committed is None and isinstance(exc, sqlite3.OperationalError):
        code, state = "storage.commit_unknown", "outcome_unknown"
    else:
        code, state = "database.transaction_failed", "failed"
    return _info(code, source="storage", operation="database", state=state,
                 retryable=(code == "database.locked"),
                 details={"committed": committed})


def config_error(code: str, *, key: str = "", message: str = "") -> PresenceKitError:
    """Build a config PresenceKitError naming the key, never its value."""
    safe_key = str(key)[:128]
    err = PresenceKitError(
        code, source="config_loader", operation="load_config",
        execution_state="not_started", retryable=False,
        details={"config_key": safe_key},
    )
    if message:
        err.info.safe_message = message
    return err


def classify_mcp_error(exc: BaseException, *, stage: str,
                       server_name: str = "", tool_name: str = "",
                       outcome_unknown: bool = False) -> ErrorInfo:
    """Classify an MCP failure by stage (E1-02).

    Stages: connect / handshake / tool_list / invoke. Connection failure,
    a missing tool and an execution failure are distinct codes; a lost
    result for a side-effecting call is outcome_unknown and never
    replayable. Server-returned text is never trusted as a system
    instruction — only the exception *type* and stage drive the code.
    """
    if outcome_unknown:
        code, state = "mcp.outcome_unknown", "outcome_unknown"
    elif isinstance(exc, TimeoutError) or exc.__class__.__name__ in ("TimeoutError", "TimeoutException"):
        code, state = "mcp.invoke_timeout", "not_started" if stage != "invoke" else "outcome_unknown"
    elif stage == "connect":
        code, state = "mcp.server_unavailable", "not_started"
    elif stage == "handshake":
        code, state = "mcp.handshake_failed", "not_started"
    elif stage == "tool_list":
        code, state = "mcp.server_unavailable", "not_started"
    elif "not found" in str(exc).lower() or "unknown tool" in str(exc).lower():
        code, state = "mcp.tool_not_found", "not_started"
    elif "permission" in str(exc).lower() or "denied" in str(exc).lower() or "forbidden" in str(exc).lower():
        code, state = "mcp.permission_denied", "not_started"
    else:
        code, state = "mcp.invalid_result" if stage == "invoke" else "mcp.server_unavailable", "failed"
    return _info(code, source="mcp_client", operation=f"mcp.{stage}",
                 state=state, retryable=(code == "mcp.server_unavailable"),
                 details={"server_name": server_name, "tool_name": tool_name,
                          "stage": stage})


def classify_recall_error(exc: BaseException, *, operation: str = "recall") -> ErrorInfo:
    """Classify a memory/recall failure (E1-03).

    A recall *failure* is never a no_match: no_match is a normal empty
    result produced by the caller when the query succeeds with zero hits.
    Diagnostics carry the operation only — never memory text or prompts.
    """
    name = exc.__class__.__name__.lower()
    text = str(exc).lower()
    if "embedding" in name or "embedding" in text:
        code = "memory.embedding_unavailable"
    elif isinstance(exc, TimeoutError) or "timeout" in name or "timed out" in text:
        code = "memory.recall_timeout"
    elif isinstance(exc, (ValueError, TypeError)):
        code = "memory.query_invalid"
    else:
        code = "memory.recall_failed"
    return _info(code, source="memory", operation=operation, state="failed",
                 retryable=(code in ("memory.embedding_unavailable", "memory.recall_timeout")))


def classify_media_error(exc: BaseException, *, operation: str = "media",
                         provider: str = "", model: str = "",
                         task_submitted: bool = False) -> ErrorInfo:
    """Classify a multimodal provider failure (E1-04).

    User-input problems, provider faults and local file/parse failures
    are distinct. A timeout *after* a generation task was submitted is
    media.task_outcome_unknown — the task may be billed/created, so it
    must never be blindly resubmitted. Provider raw bodies never enter
    the info; only type/status metadata does.
    """
    status = getattr(exc, "status_code", None) or getattr(
        getattr(exc, "response", None), "status_code", None)
    text = str(exc).lower()
    name = exc.__class__.__name__.lower()
    if isinstance(exc, TimeoutError) or "timeout" in name or "timed out" in text:
        if task_submitted:
            code, state = "media.task_outcome_unknown", "outcome_unknown"
        else:
            code, state = "network.timeout", "not_started"
    elif status == 401:
        code, state = "media.authentication_failed", "not_started"
    elif status == 403:
        code, state = "media.content_rejected" if "content" in text or "policy" in text else "media.authentication_failed", "not_started"
    elif status == 429:
        code, state = ("media.quota_exceeded" if "quota" in text or "credit" in text
                       else "llm.rate_limited"), "not_started"
    elif status is not None and 500 <= int(status) <= 599:
        code, state = "media.provider_unavailable", "not_started"
    elif isinstance(exc, (ValueError, TypeError)) and ("base64" in text or "json" in text or "parse" in text or "decode" in text):
        code, state = "media.parse_failed", "failed"
    elif isinstance(exc, (ValueError, TypeError)):
        code, state = "media.invalid_input", "not_started"
    else:
        code, state = "media.provider_unavailable", "failed"
    return _info(code, source="media_provider", operation=operation,
                 state=state, retryable=(code in ("media.provider_unavailable", "network.timeout", "llm.rate_limited")),
                 details={"provider": provider, "model": model,
                          "http_status": status, "attempt": 1})


def classify_cache_error(exc: BaseException, *, is_miss: bool = False) -> ErrorInfo | None:
    """A cache miss is a normal result (None), not an error."""
    if is_miss:
        return None
    return _info("cache.unavailable", source="storage", operation="cache",
                 state="not_started", retryable=True)
