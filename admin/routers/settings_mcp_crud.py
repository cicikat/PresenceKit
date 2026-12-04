from __future__ import annotations
from fastapi import APIRouter, Depends, HTTPException
from admin.auth import require_scopes
from admin.character_dependencies import require_character_reader
from core.config_loader import get_config
from admin.routers.settings_mcp_models import McpServerDraft, McpSettingsUpdate, McpServerUpdate, McpConsoleInvoke
from admin.routers.settings_mcp_exposure import _current_mcp_exposure_names, _mcp_reload_result, _server_view
from admin.routers.settings_mcp_shared import (
    _validate_draft, _read_config, _write_config, _NAME_RE, _fill_import_tool_policy_defaults,
    _prune_tool_policy, _ensure_local_policy_before_write, _runtime_tool_snapshot, _fill_missing_tool_policy_defaults,
    _validate_local_policy_before_write, _normalize_tool_timeouts, _normalize_tool_presets,
)
router = APIRouter()
async def get_mcp_settings(_auth=Depends(require_scopes("admin")),
    *, read_character=Depends(require_character_reader),
):
    cfg = get_config().get("mcp_servers", {}) or {}
    servers = [item for item in (cfg.get("servers") or []) if isinstance(item, dict)]
    session_exposed_names = _current_mcp_exposure_names(read_character=read_character)
    return {
        "enabled": bool(cfg.get("enabled", False)),
        "require_local_policy": bool(cfg.get("require_local_policy", False)),
        "servers": [
            _server_view(
                item,
                require_local_policy=bool(cfg.get("require_local_policy", False)),
                session_exposed_names=session_exposed_names,
            )
            for item in servers
        ],
        "warning": "外部 MCP 的工具描述与结果均为不可信输入；不要把密钥写进角色卡、prompt 或文档。",
    }

async def update_mcp_settings(body: McpSettingsUpdate, _auth=Depends(require_scopes("admin")),
    *, read_character=Depends(require_character_reader),
):
    # Brief 115 根治：sync_mcp_servers() 现在只把信号丢进各 server 专属常驻 task 的
    # 队列，真正的 AsyncExitStack.aclose()/重连都在那个专属 task 自己的上下文里执行，
    # 不再从这次 HTTP 请求的 task 里跨 task 直接碰 stack，热同步可以安全恢复。
    if body.enabled is None:
        raise HTTPException(status_code=422, detail="至少提供 enabled")
    full_cfg = _read_config()
    full_cfg.setdefault("mcp_servers", {})["enabled"] = body.enabled
    _write_config(full_cfg)
    from core import config_loader, mcp_client
    config_loader.reload_config()
    await mcp_client.sync_mcp_servers(wait=False)
    result = await get_mcp_settings(_auth, read_character=read_character)
    result["message"] = "MCP 总开关已更新并热同步"
    return result

async def import_mcp_server(body: McpServerDraft, _auth=Depends(require_scopes("admin")),
    *, read_character=Depends(require_character_reader),
):
    from core import config_loader, mcp_client

    server_cfg = _validate_draft(body)
    full_cfg = _read_config()
    mcp_cfg = full_cfg.setdefault("mcp_servers", {})
    existing = next(
        (
            item
            for item in (mcp_cfg.get("servers") or [])
            if item.get("name") == server_cfg["name"]
        ),
        None,
    )
    # The import form does not edit trusted local tool policy. Retain an
    # existing strict policy when re-importing the same server.
    if isinstance(existing, dict):
        if not server_cfg["allow_tools"] and isinstance(
            existing.get("allow_tools"), list
        ):
            server_cfg["allow_tools"] = list(existing["allow_tools"])
        if isinstance(existing.get("tool_policy"), dict):
            server_cfg["tool_policy"] = dict(existing["tool_policy"])
        for key in ("metadata_mapping", "metadata_overrides", "domain_selector"):
            if key not in server_cfg and key in existing:
                server_cfg[key] = existing[key]
    if bool(mcp_cfg.get("require_local_policy", False)):
        try:
            mcp_client.validate_local_tool_policy(server_cfg, required=True)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    try:
        tools = await mcp_client.test_server_config(dict(server_cfg))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"MCP 连接测试失败，未写入配置: {exc}") from exc
    discovered_names = {item["name"] for item in tools}
    unknown = sorted(set(server_cfg["allow_tools"]) - discovered_names)
    if unknown:
        raise HTTPException(status_code=422, detail=f"allow_tools 含未发现工具: {unknown}")

    _fill_import_tool_policy_defaults(server_cfg, tools)
    _prune_tool_policy(server_cfg)
    await _ensure_local_policy_before_write(server_cfg, mcp_cfg, mcp_client)

    servers = [item for item in (mcp_cfg.get("servers") or []) if item.get("name") != server_cfg["name"]]
    servers.append(server_cfg)
    mcp_cfg["servers"] = servers
    _write_config(full_cfg)
    config_loader.reload_config()
    # Brief 115 根治：热重载已恢复，走 reload_server_from_config 的信号队列，由该
    # server 专属常驻 task 自己 aclose()/重连，不跨 task。测试探测（test_server_config）
    # 用的是独立、当次即开即关的 stack，本来就不受这条根因影响。
    reload_ok = await mcp_client.reload_server_from_config(server_cfg["name"])
    payload = _mcp_reload_result(
        server_cfg["name"],
        reload_ok,
        success_message="MCP server 已导入并连接",
        connection_failed_message="MCP server 已导入并热重载，但未能连接",
        restart_message="配置已保存，但 MCP 热重载失败，需要重启服务",
    )
    payload.update({
        "tools": tools,
        "server": _server_view(
            server_cfg,
            require_local_policy=bool(mcp_cfg.get("require_local_policy", False)),
            session_exposed_names=_current_mcp_exposure_names(read_character=read_character),
        ),
    })
    return payload

async def update_mcp_server(name: str, body: McpServerUpdate, _auth=Depends(require_scopes("admin")),
    *, read_character=Depends(require_character_reader),
):
    if not _NAME_RE.fullmatch(name):
        raise HTTPException(status_code=422, detail="非法 server name")
    if not body.model_fields_set:
        raise HTTPException(status_code=422, detail="没有可更新字段")
    full_cfg = _read_config()
    mcp_cfg = full_cfg.setdefault("mcp_servers", {})
    servers = mcp_cfg.setdefault("servers", [])
    server = next((item for item in servers if item.get("name") == name), None)
    if server is None:
        raise HTTPException(status_code=404, detail="MCP server 不存在")
    from core import config_loader, mcp_client

    if body.bulk_authorize is not None:
        other_fields = (
            body.enabled, body.allow_tools, body.tool_policy, body.headers,
            body.tool_timeout_s, body.tool_timeouts_s, body.use_proxy,
            body.tool_presets, body.active_tool_preset, body.metadata_mapping,
            body.metadata_overrides, body.domain_selector,
        )
        if any(value is not None for value in other_fields):
            raise HTTPException(status_code=422, detail="批量授权不能与其他设置同时提交")
        snapshot = _runtime_tool_snapshot(name, mcp_client)
        tool_names = list(dict.fromkeys(str(tool["name"]).strip() for tool in snapshot))
        server["allow_tools"] = tool_names
        if body.bulk_authorize == "default":
            _fill_missing_tool_policy_defaults(server, snapshot)
        else:
            server["tool_policy"] = {
                tool_name: {
                    "effect": "unrestricted",
                    "idempotent": True,
                    "require_confirm": False,
                }
                for tool_name in tool_names
            }
        _prune_tool_policy(server)
        _validate_local_policy_before_write(server, mcp_cfg, mcp_client)
        _write_config(full_cfg)
        config_loader.reload_config()
        reload_ok = await mcp_client.reload_server_from_config(name)
        payload = _mcp_reload_result(
            name,
            reload_ok,
            success_message="MCP 批量授权已完成",
            connection_failed_message="配置已保存并热重载，但未能连接",
            restart_message="配置已保存，但 MCP 热重载失败，需要重启服务",
        )
        payload.update({
            "action": body.bulk_authorize,
            "processed_count": len(tool_names),
            "allow_tools": list(server.get("allow_tools") or []),
            "tool_policy": dict(server.get("tool_policy") or {}),
            "server": _server_view(
                server,
                require_local_policy=bool(mcp_cfg.get("require_local_policy", False)),
                session_exposed_names=_current_mcp_exposure_names(read_character=read_character),
            ),
        })
        return payload
    if body.enabled is not None:
        server["enabled"] = body.enabled
    if body.allow_tools is not None:
        server["allow_tools"] = list(dict.fromkeys(body.allow_tools))
        # A manual checkbox edit is deliberately a custom selection, not a silent
        # mutation of whichever named preset happened to be active.
        server.pop("active_tool_preset", None)
    if body.tool_policy is not None:
        server["tool_policy"] = {
            tool_name: policy.model_dump(exclude_none=True)
            for tool_name, policy in body.tool_policy.items()
        }
    if body.tool_timeouts_s is not None:
        server["tool_timeouts_s"] = _normalize_tool_timeouts(body.tool_timeouts_s)
    if body.tool_presets is not None:
        server["tool_presets"] = _normalize_tool_presets(body.tool_presets)
        current = str(server.get("active_tool_preset") or "")
        if current and current not in {item["name"] for item in server["tool_presets"]}:
            server.pop("active_tool_preset", None)
    if body.active_tool_preset is not None:
        selected = body.active_tool_preset.strip()
        if not selected:
            server.pop("active_tool_preset", None)
        else:
            presets = _normalize_tool_presets(server.get("tool_presets"))
            preset = next((item for item in presets if item["name"] == selected), None)
            if preset is None:
                raise HTTPException(status_code=422, detail=f"工具预设不存在: {selected}")
            server["active_tool_preset"] = selected
            server["allow_tools"] = list(preset["tools"])
    if body.headers is not None:
        if not all(key.strip() and value for key, value in body.headers.items()):
            raise HTTPException(status_code=422, detail="headers 的键和值都必须是非空字符串")
        server["headers"] = dict(body.headers)
    if body.tool_timeout_s is not None:
        server["tool_timeout_s"] = max(1, min(660, float(body.tool_timeout_s)))
    if body.use_proxy is not None:
        server["use_proxy"] = bool(body.use_proxy)
    try:
        if "metadata_mapping" in body.model_fields_set:
            if body.metadata_mapping is None:
                server.pop("metadata_mapping", None)
            else:
                server["metadata_mapping"] = mcp_client.normalize_metadata_mapping(
                    body.metadata_mapping.model_dump(exclude_none=True)
                )
        if "metadata_overrides" in body.model_fields_set:
            if body.metadata_overrides is None:
                server.pop("metadata_overrides", None)
            else:
                normalized_overrides = mcp_client.normalize_metadata_overrides({
                    tool_name: entry.model_dump(exclude_none=True)
                    for tool_name, entry in body.metadata_overrides.items()
                })
                if normalized_overrides:
                    server["metadata_overrides"] = normalized_overrides
                else:
                    server.pop("metadata_overrides", None)
        if "domain_selector" in body.model_fields_set:
            if body.domain_selector is None:
                server.pop("domain_selector", None)
            else:
                server["domain_selector"] = mcp_client.normalize_domain_selector(
                    body.domain_selector.model_dump(exclude_none=True)
                )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    _prune_tool_policy(server)
    if bool(mcp_cfg.get("require_local_policy", False)) and bool(server.get("enabled", True)):
        runtime = mcp_client.server_runtime(name)
        runtime_tools = runtime.get("tools") if bool(runtime.get("connected", False)) else []
        if isinstance(runtime_tools, list):
            _fill_missing_tool_policy_defaults(server, runtime_tools)
            _prune_tool_policy(server)
    await _ensure_local_policy_before_write(server, mcp_cfg, mcp_client)
    _write_config(full_cfg)
    config_loader.reload_config()
    # Brief 115 根治：同上，走信号队列热重载，由 server 专属常驻 task 自己关闭/重连。
    reload_ok = await mcp_client.reload_server_from_config(name)
    payload = _mcp_reload_result(
        name,
        reload_ok,
        success_message="MCP server 配置已更新并热重载",
        connection_failed_message="配置已保存并热重载，但未能连接",
        restart_message="配置已保存，但 MCP 热重载失败，需要重启服务",
    )
    payload["server"] = _server_view(
        server,
        require_local_policy=bool(mcp_cfg.get("require_local_policy", False)),
        session_exposed_names=_current_mcp_exposure_names(read_character=read_character),
    )
    return payload

async def reconnect_mcp_server(name: str, _auth=Depends(require_scopes("admin")),
    *, read_character=Depends(require_character_reader),
):
    if not _NAME_RE.fullmatch(name):
        raise HTTPException(status_code=422, detail="非法 server name")
    full_cfg = _read_config()
    mcp_cfg = full_cfg.get("mcp_servers") or {}
    server = next(
        (item for item in (mcp_cfg.get("servers") or []) if isinstance(item, dict) and item.get("name") == name),
        None,
    )
    if server is None:
        raise HTTPException(status_code=404, detail="MCP server 不存在")
    from core import mcp_client

    reload_ok = await mcp_client.reload_server_from_config(name)
    payload = _mcp_reload_result(
        name,
        reload_ok,
        success_message="MCP server 已重新连接",
        connection_failed_message="已尝试重新连接，但未能连上",
        restart_message="重新连接失败，需要重启服务",
    )
    payload["server"] = _server_view(
        server,
        require_local_policy=bool(mcp_cfg.get("require_local_policy", False)),
        session_exposed_names=_current_mcp_exposure_names(read_character=read_character),
    )
    return payload

async def delete_mcp_server(name: str, _auth=Depends(require_scopes("admin"))):
    if not _NAME_RE.fullmatch(name):
        raise HTTPException(status_code=422, detail="非法 server name")
    full_cfg = _read_config()
    mcp_cfg = full_cfg.setdefault("mcp_servers", {})
    servers = mcp_cfg.setdefault("servers", [])
    remaining = [item for item in servers if not isinstance(item, dict) or item.get("name") != name]
    if len(remaining) == len(servers):
        raise HTTPException(status_code=404, detail="MCP server 不存在")
    mcp_cfg["servers"] = remaining
    _write_config(full_cfg)

    from core import config_loader, mcp_client

    config_loader.reload_config()
    # sync 会向已被删除的 server owner 发 shutdown，摘除动态工具并关闭连接。
    await mcp_client.sync_mcp_servers()
    return {"message": "MCP server 已删除并断开", "deleted": name}
