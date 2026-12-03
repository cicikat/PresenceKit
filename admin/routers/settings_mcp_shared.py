"""Shared MCP settings validation, config access and local policy helpers."""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlparse

from fastapi import HTTPException
from admin.config_control import read_config_file, write_config_file
from admin.routers.settings_mcp_models import McpServerDraft
from core.config_loader import get_config_path

CONFIG_FILE: Path | None = None
_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
_REMOTE_TRANSPORTS = ("sse", "streamable-http")

def _validate_draft(draft: McpServerDraft) -> dict:
    from core.mcp_client import normalize_domain_selector, normalize_metadata_mapping

    name = draft.name.strip()
    if not _NAME_RE.fullmatch(name):
        raise HTTPException(status_code=422, detail="name 只能含字母、数字、_、-，且必须以字母开头")
    parsed = urlparse(draft.url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise HTTPException(status_code=422, detail="URL 必须是完整的 http(s) MCP endpoint")
    if draft.transport not in {*_REMOTE_TRANSPORTS, "http"}:
        raise HTTPException(
            status_code=422,
            detail="transport 仅支持 sse 或 streamable-http（http 仅为兼容别名）",
        )
    if not all(key.strip() and value for key, value in draft.headers.items()):
        raise HTTPException(status_code=422, detail="headers 的键和值都必须是非空字符串")
    if len(draft.allow_tools) > 200:
        raise HTTPException(status_code=422, detail="allow_tools 最多 200 项")
    try:
        metadata_mapping = (
            normalize_metadata_mapping(draft.metadata_mapping.model_dump(exclude_none=True))
            if draft.metadata_mapping is not None else None
        )
        domain_selector = (
            normalize_domain_selector(draft.domain_selector.model_dump(exclude_none=True))
            if draft.domain_selector is not None else None
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "name": name,
        "transport": draft.transport,
        "use_proxy": bool(draft.use_proxy),
        "url": draft.url.strip(),
        "headers": dict(draft.headers),
        "allow_tools": list(dict.fromkeys(draft.allow_tools)),
        **(
            {"tool_policy": {
                tool_name: policy.model_dump(exclude_none=True)
                for tool_name, policy in draft.tool_policy.items()
            }}
            if draft.tool_policy is not None else {}
        ),
        "enabled": bool(draft.enabled),
        "tool_timeout_s": max(1, min(660, float(draft.tool_timeout_s))),
        "tool_timeouts_s": _normalize_tool_timeouts(draft.tool_timeouts_s),
        **({"metadata_mapping": metadata_mapping} if metadata_mapping is not None else {}),
        **({"domain_selector": domain_selector} if domain_selector is not None else {}),
    }

def _normalize_tool_timeouts(raw: object) -> dict[str, float]:
    if not isinstance(raw, dict) or len(raw) > 200:
        raise HTTPException(status_code=422, detail="tool_timeouts_s 必须是不超过 200 项的对象")
    normalized: dict[str, float] = {}
    for tool_name, timeout_s in raw.items():
        if not isinstance(tool_name, str) or not tool_name:
            raise HTTPException(status_code=422, detail="tool_timeouts_s 的工具名必须是非空字符串")
        try:
            value = float(timeout_s)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail="tool_timeouts_s 的值必须是秒数") from exc
        if not 1 <= value <= 660:
            raise HTTPException(status_code=422, detail="tool_timeouts_s 的值必须在 1-660 秒")
        normalized[tool_name] = value
    return normalized

def _read_config() -> dict:
    return read_config_file(_config_file())

def _write_config(cfg: dict) -> None:
    write_config_file(_config_file(), cfg)

def _config_file() -> Path:
    """Use the same base config file as the runtime loader."""
    return CONFIG_FILE if CONFIG_FILE is not None else get_config_path()

def _safe_headers(headers: object) -> dict[str, str]:
    """管理面永不回显字面 token；${ENV_VAR} 可安全显示以便排查绑定关系。"""
    if not isinstance(headers, dict):
        return {}
    return {
        str(key): value if isinstance(value, str) and "${" in value else "••••已配置"
        for key, value in headers.items()
    }

def _safe_url(url: object) -> str:
    """Expose only an endpoint identity, never a literal URL-path credential."""
    if not isinstance(url, str) or not url:
        return ""
    # A variable reference is safe and useful to show: it lets the operator
    # confirm the binding without disclosing the value.
    if "${" in url:
        return url
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return "••••已配置"
    host = parsed.hostname
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    if parsed.port:
        host = f"{host}:{parsed.port}"
    # An arbitrary gateway path can itself be its credential.  The MCP page
    # does not edit it after import, so retaining only the host is sufficient.
    return f"{parsed.scheme}://{host}" + ("/••••已配置" if parsed.path or parsed.query else "")

def _normalize_tool_presets(raw: object) -> list[dict[str, object]]:
    """Validate the per-server named allowlist presets stored in config.yaml."""
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > 50:
        raise HTTPException(status_code=422, detail="tool_presets 最多 50 个，且必须是列表")
    normalized: list[dict[str, object]] = []
    names: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            raise HTTPException(status_code=422, detail="每个工具预设必须是对象")
        name = str(item.get("name") or "").strip()
        tools = item.get("tools")
        if not name or len(name) > 64:
            raise HTTPException(status_code=422, detail="工具预设名称不能为空，且最多 64 个字符")
        if name in names:
            raise HTTPException(status_code=422, detail=f"工具预设名称重复: {name}")
        if not isinstance(tools, list) or len(tools) > 200 or not all(isinstance(tool, str) and tool for tool in tools):
            raise HTTPException(status_code=422, detail="工具预设的 tools 必须是最多 200 项的非空字符串列表")
        names.add(name)
        normalized.append({"name": name, "tools": list(dict.fromkeys(tools))})
    return normalized

def _prune_tool_policy(server: dict) -> None:
    """Keep persisted policy entries only for currently allowlisted tools."""
    policy = server.get("tool_policy")
    if not isinstance(policy, dict):
        server.pop("tool_policy", None)
        return
    allowed = set(server.get("allow_tools") or [])
    filtered = {name: value for name, value in policy.items() if name in allowed}
    if filtered:
        server["tool_policy"] = filtered
    else:
        server.pop("tool_policy", None)

def _default_tool_policy_entries(tools: list[dict]) -> dict[str, dict[str, object]]:
    """Build convenient local policies from one administrator-reviewed snapshot."""
    from core.mcp_client import suggest_tool_policy

    entries: dict[str, dict[str, object]] = {}
    for tool in tools:
        if not isinstance(tool, dict):
            continue
        tool_name = str(tool.get("name") or "").strip()
        if not tool_name or tool_name in entries:
            continue
        suggestion = tool.get("suggestion")
        if not isinstance(suggestion, dict):
            suggestion = suggest_tool_policy(
                tool_name,
                str(tool.get("description") or ""),
            )
        effect = "read" if suggestion.get("effect") == "read" else "write"
        entries[tool_name] = {"effect": effect, "require_confirm": False}
    return entries

def _fill_missing_tool_policy_defaults(server: dict, tools: list[dict]) -> None:
    """Fill only missing entries; explicit local policy always wins."""
    allowed = set(server.get("allow_tools") or [])
    policy = dict(server.get("tool_policy") or {})
    for tool_name, entry in _default_tool_policy_entries(tools).items():
        if tool_name in allowed and tool_name not in policy:
            policy[tool_name] = entry
    if policy:
        server["tool_policy"] = policy
    else:
        server.pop("tool_policy", None)

def _fill_import_tool_policy_defaults(server: dict, tools: list[dict]) -> None:
    """Persist no-repeat-confirm local policies for newly imported tools.

    Discovery metadata is advisory only. Unknown tools retain the ``write``
    effect, while administrator allowlisting is sufficient for direct use.
    Explicit policies from a re-import are never overwritten.
    """
    _fill_missing_tool_policy_defaults(server, tools)

def _runtime_tool_snapshot(name: str, mcp_client) -> list[dict]:
    """Return the current connected ``list_tools`` snapshot for one server."""
    runtime = mcp_client.server_runtime(name)
    if not bool(runtime.get("connected", False)):
        raise HTTPException(status_code=409, detail="MCP server 当前未连接，无法授权")
    tools = runtime.get("tools")
    if not isinstance(tools, list):
        raise HTTPException(status_code=409, detail="MCP server 当前没有有效工具目录")
    snapshot = [
        tool for tool in tools
        if isinstance(tool, dict) and str(tool.get("name") or "").strip()
    ]
    if not snapshot:
        raise HTTPException(status_code=409, detail="MCP server 当前没有发现工具")
    return snapshot

def _validate_local_policy_before_write(server: dict, mcp_cfg: dict, mcp_client) -> None:
    """Reject strict writes that would leave an allowlisted tool unregistered."""
    if not bool(mcp_cfg.get("require_local_policy", False)) or not bool(server.get("enabled", True)):
        return
    try:
        mcp_client.validate_local_tool_policy(server, required=True)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    allow_tools = list(server.get("allow_tools") or [])
    policy = server.get("tool_policy") or {}
    missing = [tool_name for tool_name in allow_tools if not isinstance(policy.get(tool_name), dict)]
    if missing:
        raise HTTPException(
            status_code=422,
            detail=f"严格模式下 allow_tools 缺少本地 policy: {missing}",
        )

async def _ensure_local_policy_before_write(server: dict, mcp_cfg: dict, mcp_client) -> None:
    """Backfill policy for legacy allowlists before a strict reconnect/save.

    Older configurations may have an allowlist without the newer local policy
    entries.  A disconnected server has no runtime snapshot, so discover its
    tools through the isolated test connection before applying the existing
    default-policy generator.  Explicit local entries always win.
    """
    if not bool(mcp_cfg.get("require_local_policy", False)) or not bool(server.get("enabled", True)):
        return

    allow_tools = list(server.get("allow_tools") or [])
    policy = server.get("tool_policy") or {}
    missing = [tool_name for tool_name in allow_tools if not isinstance(policy.get(tool_name), dict)]
    if missing:
        runtime = mcp_client.server_runtime(str(server.get("name") or ""))
        tools = runtime.get("tools") if bool(runtime.get("connected", False)) else None
        if not isinstance(tools, list) or not tools:
            try:
                tools = await mcp_client.test_server_config(dict(server))
            except Exception as exc:
                raise HTTPException(
                    status_code=400,
                    detail=f"MCP 连接测试失败，无法为旧 allowlist 补齐本地 policy: {exc}",
                ) from exc
        discovered_names = {
            str(item.get("name") or "").strip()
            for item in tools
            if isinstance(item, dict) and str(item.get("name") or "").strip()
        }
        unknown = sorted(set(allow_tools) - discovered_names)
        if unknown:
            raise HTTPException(status_code=422, detail=f"allow_tools 含未发现工具: {unknown}")
        _fill_missing_tool_policy_defaults(server, tools)
        _prune_tool_policy(server)

    _validate_local_policy_before_write(server, mcp_cfg, mcp_client)
