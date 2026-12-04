from __future__ import annotations
import uuid
from typing import Any
from fastapi import APIRouter, Depends, HTTPException
from admin.auth import require_scopes
from admin.character_dependencies import require_character_reader
from core.config_loader import get_config
from admin.routers.settings_mcp_models import McpServerDraft, McpSettingsUpdate, McpServerUpdate, McpConsoleInvoke
from admin.routers.settings_mcp_exposure import _current_mcp_exposure_names, _mcp_reload_result, _server_view
from admin.routers.settings_mcp_shared import (
    _validate_draft, _read_config, _write_config, _NAME_RE, _fill_import_tool_policy_defaults,
    _prune_tool_policy, _ensure_local_policy_before_write, _runtime_tool_snapshot,
    _validate_local_policy_before_write, _normalize_tool_timeouts, _normalize_tool_presets,
)
router = APIRouter()
@router.post("/settings/mcp/console/invoke", summary="受控调用已连接 MCP 的 allowlisted 工具")
async def invoke_mcp_console(body: McpConsoleInvoke, _auth=Depends(require_scopes("admin"))):
    registered_name, info = _resolve_console_tool(body.server, body.tool)
    _validate_console_arguments(body.arguments, info.get("parameters"))
    audit_id = uuid.uuid4().hex
    tool_outcome = await _run_console_tool(
        registered_name=registered_name,
        arguments=body.arguments,
        audit_id=audit_id,
    )
    return {"status": "completed", "audit_id": audit_id, "result": tool_outcome.result or ""}

@router.post("/settings/mcp/test", summary="测试 MCP URL 并列出工具（不写配置）")
async def test_mcp_server(body: McpServerDraft, _auth=Depends(require_scopes("admin"))):
    from core.mcp_client import test_server_config

    server_cfg = _validate_draft(body)
    try:
        tools = await test_server_config(server_cfg)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"MCP 连接测试失败: {exc}") from exc
    return {"ok": True, "tools": tools}

def _resolve_console_tool(server_name: str, tool_name: str) -> tuple[str, dict]:
    """Resolve only a connected, currently allowed dynamic MCP registry entry."""
    from core import mcp_client
    from core.tool_dispatcher import _TOOL_REGISTRY

    if not _NAME_RE.fullmatch(server_name) or not tool_name:
        raise HTTPException(status_code=422, detail="非法 MCP server 或工具名")
    mcp_cfg = get_config().get("mcp_servers", {}) or {}
    if not bool(mcp_cfg.get("enabled", False)):
        raise HTTPException(status_code=409, detail="MCP 总开关未启用")
    server_cfg = next(
        (item for item in mcp_cfg.get("servers", []) if isinstance(item, dict) and item.get("name") == server_name),
        None,
    )
    if server_cfg is None or not bool(server_cfg.get("enabled", True)):
        raise HTTPException(status_code=409, detail="MCP server 未启用")
    if not bool(mcp_client.server_runtime(server_name).get("connected", False)):
        raise HTTPException(status_code=409, detail="MCP server 当前未连接")

    allow_tools = server_cfg.get("allow_tools") or []
    strict_policy = bool(mcp_cfg.get("require_local_policy", False))
    if (strict_policy and tool_name not in allow_tools) or (
        not strict_policy and allow_tools and tool_name not in allow_tools
    ):
        raise HTTPException(status_code=403, detail="工具不在当前 allowlist 中")
    if bool(mcp_cfg.get("require_local_policy", False)) and not isinstance(
        (server_cfg.get("tool_policy") or {}).get(tool_name), dict,
    ):
        raise HTTPException(status_code=409, detail="工具仍待本地 policy 确认")

    registered_name = f"mcp__{server_name}__{tool_name}"
    info = _TOOL_REGISTRY.get(registered_name)
    if (
        not isinstance(info, dict)
        or info.get("category") != "mcp"
        or info.get("mcp_server") != server_name
        or info.get("mcp_tool") != tool_name
    ):
        raise HTTPException(status_code=409, detail="工具未注册为可调用的 MCP 工具")
    return registered_name, info

def _validate_console_arguments(arguments: dict[str, Any], schema: object) -> None:
    try:
        import json
        import jsonschema

        if len(json.dumps(arguments, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > 64 * 1024:
            raise HTTPException(status_code=422, detail="参数 JSON 不能超过 64 KiB")
        validator = jsonschema.Draft202012Validator(schema if isinstance(schema, dict) else {})
        error = next(iter(validator.iter_errors(arguments)), None)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=422, detail="工具 schema 无效，无法校验参数") from exc
    if error is not None:
        path = ".".join(str(part) for part in error.absolute_path) or "根对象"
        raise HTTPException(
            status_code=422,
            detail=f"参数不符合工具 schema（{path}，规则：{error.validator}）",
        )

def _console_actor() -> tuple[str, str]:
    from core.prompt_asset_selection import active_character

    owner_id = str(get_config().get("scheduler", {}).get("owner_id") or "").strip()
    if not owner_id:
        raise HTTPException(status_code=409, detail="未配置 owner，无法建立受控工具调用上下文")
    return owner_id, active_character()

async def _run_console_tool(
    *, registered_name: str, arguments: dict[str, Any], audit_id: str,
):
    from core.mcp_client import audit_context
    from core.tool_dispatcher import execute_structured

    owner_id, char_id = _console_actor()
    with audit_context(audit_id):
        return await execute_structured(
            registered_name,
            arguments,
            owner_id,
            owner_id,
            False,
            None,
            origin="admin_console",
            char_id=char_id,
        )
