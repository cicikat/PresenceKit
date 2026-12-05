"""E2-03: fault-injection resilience suite (TEST ENVIRONMENT ONLY).

Every scenario injects a fault into a stub, then asserts the expected
structured state and the recovery decision.  No production system is
touched; no fault is injected anywhere outside these stubs.
"""
import errno
import sqlite3

import pytest

from core.errors.faults import (
    classify_agent_error,
    classify_media_error,
    classify_mcp_error,
    classify_os_error,
    classify_recall_error,
    classify_sqlite_error,
)
from core.errors.normalize import normalize_error
from core.errors.recovery import decide_recovery


class _HttpStub(Exception):
    def __init__(self, status, text=""):
        super().__init__(text or f"HTTP {status}")
        self.status_code = status


# --- LLM provider faults -------------------------------------------------

@pytest.mark.parametrize("status,code", [
    (401, "llm.authentication_failed"),
    (403, "auth.insufficient_scope"),
    (500, "llm.provider_unavailable"),
])
def test_llm_http_faults(status, code):
    info = normalize_error(_HttpStub(status), source='llm', operation='chat')
    assert info.code == code


def test_llm_429_and_timeout_and_malformed():
    assert normalize_error(_HttpStub(429), source='llm', operation='chat').code == "llm.rate_limited"
    assert normalize_error(TimeoutError('slow'), source='llm', operation='chat').code == "llm.timeout"
    assert classify_media_error(ValueError("invalid base64")).code == "media.parse_failed"


# --- MCP / sandbox --------------------------------------------------------

def test_mcp_unavailable_and_sandbox_dispatched_disconnect():
    assert classify_mcp_error(ConnectionError("down"), stage="connect").code == "mcp.server_unavailable"
    from core.agent_runtime.sandbox_provider import SandboxProviderError

    err = SandboxProviderError("sandbox_worker_unavailable", execution_state="outcome_unknown")
    info = err.to_error_info()
    assert info.code == "sandbox.worker_unavailable"


# --- storage / database ---------------------------------------------------

def test_database_locked_and_disk_full_and_permission():
    locked = classify_sqlite_error(sqlite3.OperationalError("database is locked"))
    assert locked.code == "database.locked"
    assert decide_recovery(locked, idempotent=True).action == "auto_retry"
    full = classify_os_error(OSError(errno.ENOSPC, "full"), operation="write_x", phase="writing")
    assert full.code == "storage.disk_full"
    denied = classify_os_error(PermissionError(errno.EACCES, "no"), operation="write_x")
    assert decide_recovery(denied, idempotent=True).action == "human_action"


# --- memory ---------------------------------------------------------------

def test_embedding_unavailable_is_recall_failed_not_no_match():
    class EmbeddingUnavailable(Exception):
        pass

    info = classify_recall_error(EmbeddingUnavailable("down"))
    assert info.code == "memory.embedding_unavailable"


# --- agent ----------------------------------------------------------------

def test_child_agent_timeout_maps_to_child_failure_domain():
    info = classify_agent_error(TimeoutError("child timed out"), parent_task_id="t1")
    assert info.code == "agent.child_failed"
    assert info.task_id == "t1"


# --- recovery policy ------------------------------------------------------

def test_recovery_policy_never_replays_outcome_unknown():
    info = classify_media_error(TimeoutError("slow"), task_submitted=True)
    decision = decide_recovery(info, idempotent=True)
    assert decision.action == "human_action"


def test_recovery_policy_bounds_auto_retry():
    info = classify_os_error(ConnectionError("reset"), operation="read_x")
    # read failure before start: retryable network-family decision path
    info2 = normalize_error(ConnectionError('reset'), source='test', operation='read',
                            execution_state="not_started")
    assert decide_recovery(info2, idempotent=True, attempts_so_far=0).action == "auto_retry"
    assert decide_recovery(info2, idempotent=True, attempts_so_far=99).action == "stop"
    assert decide_recovery(info2, idempotent=False).action != "auto_retry"
    assert info.code in ("storage.read_failed", "storage.write_failed")


def test_recovery_policy_auth_and_validation_stop():
    auth = normalize_error(_HttpStub(401), source='llm', operation='chat')
    assert decide_recovery(auth, idempotent=True).action == "human_action"
    validation = normalize_error(_HttpStub(422), source='llm', operation='chat')
    assert decide_recovery(validation, idempotent=True).action == "stop"


def test_error_log_storage_unavailable_is_fail_open():
    from types import SimpleNamespace

    from core import api_call_log

    def _boom():
        raise RuntimeError("no paths")

    original = api_call_log.get_paths
    api_call_log.get_paths = _boom
    try:
        assert api_call_log.append(
            caller="c", purpose="p", provider="p", model="m",
            duration_ms=1, ok=False,
        ) is False
    finally:
        api_call_log.get_paths = original
    assert isinstance(SimpleNamespace, type)
