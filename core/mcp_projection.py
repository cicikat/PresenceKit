"""MCP 只读状态投影（桌面 v5 Phase 2.2）。

把现有 MCP 配置（``config.mcp_servers``）与运行态（``core.mcp_client.server_runtime``）
投影成桌面端可消费的脱敏摘要。字段白名单冻结为
``name / display_name / category / connected / tool_count``：
绝不输出 server URL、headers、token、原始命令或管理员配置。

连接状态取不到（未连接 / 总开关关闭）时如实 ``connected: false``、
``tool_count: 0``，不编造。
"""

from __future__ import annotations

from typing import Any

# 响应字段白名单（契约冻结，测试断言敏感字段不出现）。
MCP_CAPABILITY_FIELDS = ("name", "display_name", "category", "connected", "tool_count")


def _category_for(server_cfg: dict, runtime_tools: list) -> str:
    explicit = str(server_cfg.get("category") or "").strip()
    if explicit:
        return explicit
    for tool in runtime_tools:
        if not isinstance(tool, dict):
            continue
        for key in ("final_domains", "remote_domains"):
            domains = tool.get(key)
            if isinstance(domains, list):
                for domain in domains:
                    if isinstance(domain, str) and domain.strip():
                        return domain.strip()
    return "general"


def list_mcp_capabilities() -> list[dict[str, Any]]:
    """返回当前已配置且启用的 MCP server 脱敏摘要列表（配置顺序）。"""
    from core.config_loader import get_config
    from core.mcp_client import server_runtime

    cfg = get_config().get("mcp_servers", {}) or {}
    servers = cfg.get("servers") or []
    out: list[dict[str, Any]] = []
    for server_cfg in servers:
        if not isinstance(server_cfg, dict):
            continue
        name = str(server_cfg.get("name") or "").strip()
        if not name or not bool(server_cfg.get("enabled", True)):
            continue
        runtime = server_runtime(name)
        connected = bool(runtime.get("connected", False))
        tools = runtime.get("tools") if connected else []
        if not isinstance(tools, list):
            tools = []
        out.append({
            "name": name,
            "display_name": str(server_cfg.get("display_name") or name),
            "category": _category_for(server_cfg, tools),
            "connected": connected,
            "tool_count": len(tools) if connected else 0,
        })
    return out
