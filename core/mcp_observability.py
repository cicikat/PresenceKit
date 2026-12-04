"""MCP call audit context and redacted runtime snapshots."""
from __future__ import annotations
import logging
import time
from contextlib import contextmanager
from contextvars import ContextVar
logger = logging.getLogger(__name__)
_server_status = {}
_servers = {}
_MCP_AUDIT_ID: ContextVar[str] = ContextVar("mcp_audit_id", default="")


@contextmanager
def audit_context(audit_id: str):
    """Attach an admin-console audit id to MCP API-call ledger entries."""
    token = _MCP_AUDIT_ID.set(str(audit_id)[:128])
    try:
        yield
    finally:
        _MCP_AUDIT_ID.reset(token)


def _record_init(name: str, *, ok: bool, error: str = "", tools: list[dict] | None = None) -> None:
    state = _server_status.setdefault(name, {})
    state.update({
        "last_init_ts": time.time(),
        "last_init_ok": bool(ok),
        "last_init_error": str(error)[:300],
    })
    if tools is not None:
        state["tools"] = tools


def _record_call(name: str, tool_name: str, *, ok: bool, error: str = "") -> None:
    _server_status.setdefault(name, {}).update({
        "last_call_ts": time.time(),
        "last_call_ok": bool(ok),
        "last_call_tool": tool_name,
        "last_call_error": str(error)[:300],
    })


def server_runtime(name: str) -> dict:
    """返回不含配置密钥的单 server 运行状态，供 settings_mcp 只读展示。"""
    state = dict(_server_status.get(name, {}))
    handle = _servers.get(name)
    state["connected"] = handle is not None
    if handle is not None:
        state["tools"] = list(handle.tool_details)
        state["registered_tools"] = list(handle.tool_names)
        state["pending_confirmation_tools"] = list(handle.pending_tool_names)
    else:
        state.setdefault("tools", [])
        state["registered_tools"] = []
        state["pending_confirmation_tools"] = []
    return state
