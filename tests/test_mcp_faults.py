"""E1-02: MCP fault classification by stage."""
import asyncio

import pytest

from core.errors.faults import classify_mcp_error


def test_connect_failure_is_server_unavailable_not_tool_failure():
    info = classify_mcp_error(ConnectionError("refused"), stage="connect", server_name="srv")
    assert info.code == "mcp.server_unavailable"
    assert info.execution_state == "not_started"
    assert info.retryable is True
    assert info.details.get("server_name") == "srv"


def test_handshake_and_tool_missing_are_distinct():
    hs = classify_mcp_error(RuntimeError("initialize failed"), stage="handshake")
    assert hs.code == "mcp.handshake_failed"
    missing = classify_mcp_error(RuntimeError("unknown tool: nope"), stage="invoke", tool_name="nope")
    assert missing.code == "mcp.tool_not_found"
    denied = classify_mcp_error(RuntimeError("permission denied"), stage="invoke")
    assert denied.code == "mcp.permission_denied"


def test_invoke_timeout_and_outcome_unknown_never_replayable():
    timeout = classify_mcp_error(TimeoutError("slow"), stage="invoke")
    assert timeout.code == "mcp.invoke_timeout"
    assert timeout.execution_state == "outcome_unknown"
    unknown = classify_mcp_error(RuntimeError("lost"), stage="invoke", outcome_unknown=True)
    assert unknown.code == "mcp.outcome_unknown"
    assert unknown.retryable is False


def test_malformed_result_is_protocol_not_instruction():
    info = classify_mcp_error(ValueError("garbage"), stage="invoke")
    assert info.code == "mcp.invalid_result"
    assert info.category == "protocol"


def test_unconnected_server_call_carries_code():
    from core import mcp_client

    async def _call():
        await mcp_client._call_tool("no-such-server", "some_tool", {}, timeout_s=1.0)

    with pytest.raises(RuntimeError) as excinfo:
        asyncio.run(_call())
    info = getattr(excinfo.value, "error_info", None)
    assert info is not None
    assert info.code == "mcp.server_unavailable"
    runtime = mcp_client.server_runtime("no-such-server")
    assert runtime["last_call_error_code"] == "mcp.server_unavailable"
