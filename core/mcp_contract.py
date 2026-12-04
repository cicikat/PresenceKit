"""Transport-free MCP policy data contract.

Policy consumers may normalize selectors and read connection/tool-name snapshots.
Only the composition root binds the reader; client/session internals stay private.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Callable

_MCP_METADATA_MAX_DOMAINS = 8
_MCP_METADATA_DOMAIN_MAX_CHARS = 48
_MCP_METADATA_DOMAINS_TOTAL_MAX_CHARS = 256


def _contains_control_chars(value: str) -> bool:
    return any(ord(char) < 32 or 127 <= ord(char) < 160 for char in value)


def normalize_mcp_domains(
    raw: object, *, field: str = "domains", allow_empty: bool = True,
) -> list[str]:
    """Validate authored domain configuration and return a bounded stable list."""
    if not isinstance(raw, list):
        raise ValueError(f"{field} 必须是字符串数组")
    if len(raw) > _MCP_METADATA_MAX_DOMAINS:
        raise ValueError(f"{field} 最多 {_MCP_METADATA_MAX_DOMAINS} 项")
    domains: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            raise ValueError(f"{field} 必须全部是字符串")
        domain = item.strip()
        if not domain:
            raise ValueError(f"{field} 不能包含空字符串")
        if len(domain) > _MCP_METADATA_DOMAIN_MAX_CHARS:
            raise ValueError(
                f"{field} 单项最多 {_MCP_METADATA_DOMAIN_MAX_CHARS} 字符"
            )
        if _contains_control_chars(domain):
            raise ValueError(f"{field} 不能包含控制字符")
        domains.append(domain)
    domains = sorted(set(domains))
    if not allow_empty and not domains:
        raise ValueError(f"{field} 不能为空")
    if sum(len(domain) for domain in domains) > _MCP_METADATA_DOMAINS_TOTAL_MAX_CHARS:
        raise ValueError(
            f"{field} 总长度最多 {_MCP_METADATA_DOMAINS_TOTAL_MAX_CHARS} 字符"
        )
    return domains


def normalize_domain_selector(raw: object) -> dict | None:
    """Validate a per-server selector that can only narrow MCP schema exposure."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("domain_selector 必须是对象")
    include_unclassified = raw.get("include_unclassified", True)
    if not isinstance(include_unclassified, bool):
        raise ValueError("domain_selector.include_unclassified 必须是 bool")
    return {
        "domains": normalize_mcp_domains(
            raw.get("domains"), field="domain_selector.domains", allow_empty=False,
        ),
        "include_unclassified": include_unclassified,
    }


_runtime_reader: Callable[[str], dict] | None = None


def configure_runtime_reader(reader: Callable[[str], dict] | None) -> None:
    global _runtime_reader
    _runtime_reader = reader


def server_runtime(name: str) -> dict:
    """Return only admission data; an unbound or failed reader stays offline."""
    try:
        runtime = _runtime_reader(name) if _runtime_reader else {}
        return {"connected": bool(runtime.get("connected")),
                "registered_tools": list(runtime.get("registered_tools") or [])}
    except Exception:
        return {"connected": False, "registered_tools": []}


_MCP_AUDIT_ID: ContextVar[str] = ContextVar("mcp_audit_id", default="")


@contextmanager
def audit_context(audit_id: str):
    """Attach an admin-console audit id to MCP API-call ledger entries."""
    token = _MCP_AUDIT_ID.set(str(audit_id)[:128])
    try:
        yield
    finally:
        _MCP_AUDIT_ID.reset(token)


