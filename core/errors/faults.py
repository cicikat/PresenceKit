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


def classify_cache_error(exc: BaseException, *, is_miss: bool = False) -> ErrorInfo | None:
    """A cache miss is a normal result (None), not an error."""
    if is_miss:
        return None
    return _info("cache.unavailable", source="storage", operation="cache",
                 state="not_started", retryable=True)
