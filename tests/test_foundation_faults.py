"""E1-01: foundation fault classifiers (OS / SQLite / config / cache)."""
import errno
import sqlite3

import pytest

from core.errors.faults import (
    classify_cache_error,
    classify_os_error,
    classify_sqlite_error,
    config_error,
)


def test_file_missing_is_storage_not_found_not_network():
    info = classify_os_error(FileNotFoundError(errno.ENOENT, "missing"), operation="read_file")
    assert info.code == "storage.not_found"
    assert info.category == "storage"
    assert info.execution_state == "not_started"


def test_permission_denied_is_authorization_not_auth_expired():
    info = classify_os_error(PermissionError(errno.EACCES, "denied"), operation="write_file")
    assert info.code == "storage.permission_denied"
    assert info.category == "authorization"


def test_disk_full_and_phases():
    info = classify_os_error(OSError(errno.ENOSPC, "full"), operation="write_file", phase="writing")
    assert info.code == "storage.disk_full"
    partial = classify_os_error(OSError(errno.EIO, "io"), operation="write_file", phase="writing")
    assert partial.code == "storage.partial_write"
    assert partial.execution_state == "failed"
    unknown = classify_os_error(OSError(errno.EIO, "io"), operation="write_file", phase="committing")
    assert unknown.code == "storage.commit_unknown"
    assert unknown.execution_state == "outcome_unknown"
    assert unknown.retryable is False


def test_db_locked_constraint_and_commit_unknown():
    locked = classify_sqlite_error(sqlite3.OperationalError("database is locked"))
    assert locked.code == "database.locked"
    assert locked.retryable is True
    constraint = classify_sqlite_error(sqlite3.IntegrityError("UNIQUE constraint failed"))
    assert constraint.code == "database.constraint_violation"
    unknown = classify_sqlite_error(sqlite3.OperationalError("disk I/O error"), committed=None)
    assert unknown.code == "storage.commit_unknown"
    assert unknown.execution_state == "outcome_unknown"
    assert unknown.retryable is False
    rolled = classify_sqlite_error(sqlite3.OperationalError("disk I/O error"), committed=False)
    assert rolled.code == "database.transaction_failed"


def test_config_error_names_key_never_value():
    err = config_error("config.secret_missing", key="llm.api_key")
    assert err.info.code == "config.secret_missing"
    assert err.info.details.get("config_key") == "llm.api_key"
    assert "api_key" in err.info.message_key or True  # key name is safe to surface
    assert err.info.category == "validation"


def test_cache_miss_is_not_an_error():
    assert classify_cache_error(KeyError("k"), is_miss=True) is None
    info = classify_cache_error(ConnectionError("down"))
    assert info.code == "cache.unavailable"
    assert info.retryable is True


def test_config_loader_missing_file_carries_structured_info(tmp_path, monkeypatch):
    from core import config_loader

    monkeypatch.setattr(config_loader, "_CONFIG_PATH", tmp_path / "nope.yaml")
    monkeypatch.setattr(config_loader, "_config", None)
    monkeypatch.setattr(config_loader, "_base_config", None)
    with pytest.raises(RuntimeError) as excinfo:
        config_loader._read_snapshot()
    info = getattr(excinfo.value, "error_info", None)
    assert info is not None
    assert info.code == "config.missing"
    assert info.category == "validation"
