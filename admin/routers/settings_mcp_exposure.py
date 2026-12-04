"""Runtime MCP exposure and safe server-view projections for admin settings."""
from __future__ import annotations
from core.data_paths import DEFAULT_CHAR_ID
from admin.routers.settings_mcp_shared import _normalize_tool_presets, _safe_headers, _safe_url

def _safe_parameter_summary(schema: object) -> dict:
    """Return bounded argument hints without exposing the remote JSON Schema."""
    if not isinstance(schema, dict):
        return {"properties": [], "required": []}
    raw_properties = schema.get("properties")
    properties: list[dict[str, str]] = []
    if isinstance(raw_properties, dict):
        for name, definition in list(raw_properties.items())[:32]:
            safe_name = str(name)[:64]
            raw_type = definition.get("type") if isinstance(definition, dict) else None
            if isinstance(raw_type, list):
                safe_type = "|".join(str(item)[:16] for item in raw_type[:4])
            elif isinstance(raw_type, str):
                safe_type = raw_type[:32]
            else:
                safe_type = "unknown"
            properties.append({"name": safe_name, "type": safe_type})
    required = [
        str(name)[:64] for name in (schema.get("required") or [])[:32]
        if isinstance(name, str)
    ] if isinstance(schema.get("required"), list) else []
    return {"properties": properties, "required": required}

def _current_mcp_exposure_names(
    *, read_character,
) -> set[str]:
    """Resolve the active Path C schema once for the admin three-state view."""
    from core.config_loader import get_config
    from core.prompt_asset_selection import active_character
    from core.tool_dispatcher import get_tools_schema, tool_loop_active

    cfg = get_config() or {}
    owner_id = str(cfg.get("scheduler", {}).get("owner_id") or "")
    if not owner_id or not tool_loop_active(owner_id):
        return set()
    try:

        pipeline = read_character()
        character = getattr(pipeline, "character", None) if pipeline is not None else None
        char_id = str(getattr(pipeline, "active_character_id", None) or DEFAULT_CHAR_ID)
        from core.tool_exposure import resolve as resolve_exposure
        exposure = resolve_exposure("path_c", char_id=char_id)
        categories = list(exposure.categories)
        if "mcp" not in categories:
            return set()
        excluded = set(exposure.exclude_tools)
        if exposure.tools is not None:
            excluded.update(
                str(name)
                for name in get_tools_schema(categories=categories, char_id=char_id, uid=owner_id)
                if str((name.get("function") or name).get("name") or "") not in exposure.tools
            )
        return {
            str((schema.get("function") or schema).get("name") or "")
            for schema in get_tools_schema(
                categories=list(categories), char_id=char_id, uid=owner_id,
            )
            if str((schema.get("function") or schema).get("name") or "") not in excluded
        }
    except Exception:
        return set()

def _safe_metadata_config(server_cfg: dict) -> tuple[dict | None, dict[str, dict], dict | None]:
    from core.mcp_client import (
        normalize_domain_selector,
        normalize_metadata_mapping,
        normalize_metadata_overrides,
    )

    try:
        mapping = normalize_metadata_mapping(server_cfg.get("metadata_mapping"))
    except ValueError:
        mapping = None
    try:
        overrides = normalize_metadata_overrides(server_cfg.get("metadata_overrides"))
    except ValueError:
        overrides = {}
    try:
        selector = normalize_domain_selector(server_cfg.get("domain_selector"))
    except ValueError:
        selector = None
    return mapping, overrides, selector

def _mcp_reload_result(
    name: str,
    reload_ok,
    *,
    success_message: str,
    connection_failed_message: str,
    restart_message: str,
) -> dict:
    """Hot-reload ran in-process. Connection failure is not a process restart."""
    from core import mcp_client

    runtime = mcp_client.server_runtime(name)
    error = str(runtime.get("last_init_error") or "").strip()
    if reload_ok is None:
        status, message = "restart_required", restart_message
    elif reload_ok is False:
        status = "connection_failed"
        message = connection_failed_message + (f"：{error}" if error else "")
    else:
        status, message = "reloaded", success_message
    return {
        "reload_status": status,
        "message": message,
        "last_init_error": error,
    }

def _server_view(
    server_cfg: dict,
    *,
    require_local_policy: bool = False,
    session_exposed_names: set[str] | None = None,
) -> dict:
    from core.mcp_client import is_local_mcp_url, server_runtime, suggest_tool_policy
    from core.tool_dispatcher import _TOOL_REGISTRY

    name = str(server_cfg.get("name") or "")
    runtime = server_runtime(name)
    allowed = set(server_cfg.get("allow_tools") or [])
    policy = dict(server_cfg.get("tool_policy") or {})
    metadata_mapping, metadata_overrides, domain_selector = _safe_metadata_config(server_cfg)
    session_exposed_names = session_exposed_names or set()
    tool_states: list[dict] = []
    for tool in runtime.get("tools", []):
        tool_name = str(tool.get("name") or "")
        if not tool_name:
            continue
        suggestion = tool.get("suggestion") or suggest_tool_policy(
            tool_name, str(tool.get("description") or ""),
        )
        allowlisted = tool_name in allowed if require_local_policy else not allowed or tool_name in allowed
        confirmed = isinstance(policy.get(tool_name), dict)
        if not allowlisted:
            policy_status = "not_allowlisted"
        elif confirmed:
            policy_status = "confirmed"
        elif require_local_policy:
            policy_status = "pending_confirmation"
        else:
            policy_status = "legacy_allowed"
        registry_info = _TOOL_REGISTRY.get(f"mcp__{name}__{tool_name}") or {}
        registered_name = f"mcp__{name}__{tool_name}"
        registered = registry_info.get("category") == "mcp" and registry_info.get("mcp_server") == name
        authorized = bool(allowlisted and (confirmed or not require_local_policy))
        tool_states.append({
            "name": tool_name,
            "discovered": True,
            "authorized": authorized,
            "session_exposed": registered and registered_name in session_exposed_names,
            "allowlisted": allowlisted,
            "policy_status": policy_status,
            "suggestion": suggestion,
            "policy": policy.get(tool_name),
            "registered": registered,
            "parameter_summary": _safe_parameter_summary(registry_info.get("parameters")),
            "effect": registry_info.get("effect") or "",
            "require_confirm": bool(registry_info.get("require_confirm", False)),
            "ui_label": str(registry_info.get("ui_label") or "外部工具"),
            "remote_domains": list(tool.get("remote_domains") or []),
            "remote_interaction": str(tool.get("remote_interaction") or "unknown"),
            "metadata_source": str(tool.get("metadata_source") or "none"),
            "metadata_status": str(tool.get("metadata_status") or "absent"),
            "metadata_schema_version": tool.get("metadata_schema_version"),
            "final_domains": list(tool.get("final_domains") or []),
            "metadata_override": metadata_overrides.get(tool_name),
        })
    return {
        "name": name,
        "transport": server_cfg.get("transport", "stdio"),
        "url": _safe_url(server_cfg.get("url")),
        "use_proxy": bool(server_cfg.get("use_proxy", False)),
        "is_local_url": is_local_mcp_url(str(server_cfg.get("url") or "")),
        "headers": _safe_headers(server_cfg.get("headers")),
        "enabled": bool(server_cfg.get("enabled", True)),
        "tool_timeout_s": float(server_cfg.get("tool_timeout_s", 30)),
        "tool_timeouts_s": dict(server_cfg.get("tool_timeouts_s") or {}),
        "allow_tools": list(server_cfg.get("allow_tools") or []),
        "tool_policy": policy,
        "metadata_mapping": metadata_mapping,
        "metadata_overrides": metadata_overrides,
        "domain_selector": domain_selector,
        "require_local_policy": bool(require_local_policy),
        "tool_states": tool_states,
        "tool_presets": _normalize_tool_presets(server_cfg.get("tool_presets")),
        "active_tool_preset": str(server_cfg.get("active_tool_preset") or ""),
        "runtime": runtime,
    }
