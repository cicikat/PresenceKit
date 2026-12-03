"""Generic policy for registered tools.

Domain-specific decisions are declared by each tool spec.  This module only
interprets the shared registration contract and invocation scope.
"""
from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Any

from core import config_loader
from core.tool_runtime.state import _TOOL_REGISTRY

logger = logging.getLogger("core.tool_dispatcher")

_EXECUTE_ALLOWED_ORIGINS: frozenset[str] = frozenset({
    "user_live", "assistant_loop", "assistant_loop_relay", "autonomy_loop", "admin_console",
    "assistant_self_management", "autonomy_self_management",
})

# Compatibility views for older callers/tests. Their contents are derived from
# registry metadata rather than maintained as a second list of tool names.
_INTIFACE_TOOL_NAMES: frozenset[str] = frozenset(
    name for name, spec in _TOOL_REGISTRY.items() if spec.get("requires_intiface_opt_in")
)
_OWNER_ONLY_HARDWARE_TOOLS: frozenset[str] = frozenset(
    name for name, spec in _TOOL_REGISTRY.items() if spec.get("owner_only_hardware")
)
_SCOPED_MEMORY_READ_TOOLS: frozenset[str] = frozenset(
    name for name, spec in _TOOL_REGISTRY.items() if spec.get("scoped_memory_read")
)

_SIDE_EFFECT_TOOLS: frozenset[str] = frozenset({
    # Compatibility fallback for legacy tools which predate explicit effect metadata.
    "desktop_minimize", "desktop_open_url", "desktop_play_pause", "desktop_notify",
    "play_song", "toy_vibrate", "toy_stop", "toy_pattern", "write_toy_file",
    "add_reminder", "update_reminder", "cancel_reminder", "restore_reminder",
    "water_garden", "self_create", "self_update", "self_move", "self_delete",
    "self_restore", "write_track_note", "choose_next_track", "exit_yandere",
    "forget_episodic", "clear_midterm", "device_shutdown", "device_sleep",
})


def _require_memory_read_scope(user_id: str, char_id: str) -> None:
    """Reject a memory read before a wrapper can fall back to another bucket."""
    from core.memory.scope import MemoryScope
    from core.sandbox import safe_user_id

    MemoryScope.reality_scope(safe_user_id(user_id), char_id)


def get_tool_effect(tool_name: str) -> str:
    """Return an explicitly registered external effect, if this tool has one."""
    effect = _TOOL_REGISTRY.get(tool_name, {}).get("effect")
    return effect if effect in {"read", "write", "actuate", "emergency"} else ""


def is_side_effect_tool(tool_name: str) -> bool:
    """Return whether the tool changes state or sends an external action."""
    effect = get_tool_effect(tool_name)
    if effect:
        return effect != "read"
    from core.deployment_capabilities import tool_allowed
    allowed, reason = tool_allowed(tool_name)
    if not allowed:
        return reason
    spec = _TOOL_REGISTRY.get(tool_name, {})
    if spec.get("dangerous", False):
        return True
    return tool_name in _SIDE_EFFECT_TOOLS


def tool_fast_path_risk(tool_name: str) -> str:
    """Return the fast-path risk level for this tool."""
    return "high" if is_side_effect_tool(tool_name) else "low"


def _is_tool_enabled(tool_name: str) -> bool:
    """Resolve a tool's domain enablement hook and generic config setting."""
    spec = _TOOL_REGISTRY.get(tool_name, {})
    enabled_hook = spec.get("is_enabled")
    if callable(enabled_hook):
        try:
            if not enabled_hook():
                return False
        except Exception:
            logger.warning("[tool_dispatcher] tool enablement hook failed: tool=%s", tool_name, exc_info=True)
            return False

    if spec.get("requires_intiface_opt_in") and not intiface_opted_in():
        return False

    cfg = config_loader.get_config() or {}
    tools_cfg = cfg.get("tools", {}) if isinstance(cfg, dict) else {}
    if not isinstance(tools_cfg, dict):
        tools_cfg = {}
    if tool_name in tools_cfg:
        value = tools_cfg[tool_name]
        return bool(value.get("enabled", True)) if isinstance(value, dict) else bool(value)

    group = spec.get("config_group", tool_name)
    value = tools_cfg.get(group, {})
    return bool(value.get("enabled", True)) if isinstance(value, dict) else bool(value)


def intiface_opted_in() -> bool:
    """Return whether the dormant Intiface reserve line was explicitly opted in."""
    hardware = (config_loader.get_config() or {}).get("hardware", {})
    return bool(isinstance(hardware, dict) and hardware.get("intiface_opt_in") is True)


def mcp_domain_selector_allows(info: dict) -> bool:
    """Apply an optional per-server MCP domain selector as a narrowing-only gate."""
    if info.get("category") != "mcp":
        return True
    server_name = str(info.get("mcp_server") or "")
    cfg = config_loader.get_config() or {}
    mcp_cfg = cfg.get("mcp_servers", {}) or {}
    server_cfg = next(
        (
            item for item in (mcp_cfg.get("servers") or [])
            if isinstance(item, dict) and str(item.get("name") or "") == server_name
        ),
        None,
    )
    if server_cfg is None or server_cfg.get("domain_selector") is None:
        return True
    try:
        from core.mcp_client import normalize_domain_selector
        selector = normalize_domain_selector(server_cfg.get("domain_selector"))
    except (ImportError, ValueError) as exc:
        logger.warning(
            "[tool_dispatcher] MCP domain_selector 无效，保持兼容暴露: server=%s error=%s",
            server_name, exc,
        )
        return True
    if selector is None:
        return True
    domains = {
        domain for domain in (info.get("mcp_domains") or []) if isinstance(domain, str)
    }
    if not domains:
        return bool(selector["include_unclassified"])
    return bool(domains.intersection(selector["domains"]))


def _effective_tool_loop_enabled(global_enabled: bool) -> bool:
    """返回活跃角色卡覆盖后的 Path C 开关。

    presence_ext.tool_loop 只接受 ``on`` / ``off``。字段缺失、角色尚未加载、或卡内容
    非法时都回落全局值，避免一张损坏的角色卡阻断正常对话。
    """
    try:
        from core import pipeline_registry

        pipeline = pipeline_registry.get()
        character = pipeline.character_state.character if pipeline is not None else None
        override = (getattr(character, "presence_ext", None) or {}).get("tool_loop")
        if override == "on":
            return True
        if override == "off":
            return False
    except Exception:
        pass
    return global_enabled


def tool_loop_active(uid: str) -> bool:
    """Brief 28/109 · Path C 总闸：有效 tool-loop 开关、owner 真实私聊与 chat preset
    的 function_calling 模式三者同时成立才为真。

    群聊 / scheduler trigger / 梦境 / Stage 的调用点在到达这个判断之前就已经走了别的分支
    （群聊在 main.py 里提前 return），本函数只需要核对 uid 是否为 owner。
    main.py 与 admin/routers/chat.py 用同一个 helper 判断"是否跳过探针"和"是否走
    run_agentic_loop"，两处判断必须一致，故抽在这里而不是各自内联。
    """
    cfg = config_loader.get_config().get("tool_loop", {})
    if not _effective_tool_loop_enabled(bool(cfg.get("enabled", False))):
        return False
    owner_id = str(config_loader.get_config().get("scheduler", {}).get("owner_id") or "")
    if not owner_id or str(uid) != owner_id:
        return False
    from core.model_registry import get_model_client
    try:
        mc = get_model_client("chat")
    except Exception:
        return False
    return mc.tool_call_mode == "function_calling"


@dataclass(frozen=True)
class InvocationScope:
    user_id: str
    char_id: str
    origin: str
    is_group: bool


def _execution_outcome(status: str, message: str | None = None):
    from core.tool_runtime.outcome import _execution_outcome as build_outcome
    return build_outcome(status, message)


def _run_domain_check(field: str, tool_name: str, tool_args: dict, tool_info: dict,
                      scope: InvocationScope, trace):
    hook = tool_info.get(field)
    if not callable(hook):
        return None
    try:
        return hook(tool_name, tool_args, tool_info, scope, trace)
    except Exception:
        logger.warning("[tool_dispatcher] %s hook failed closed: tool=%s", field, tool_name, exc_info=True)
        return _execution_outcome("tool_failed", tool_info.get("admission_denial_message"))


def early_admission(tool_name, tool_args, tool_info, scope: InvocationScope, trace):
    """Run domain admission hooks and generic self-management read gates."""
    if tool_info.get("self_management_read"):
        from core.self_management.policy import feature_enabled
        if scope.is_group or scope.origin not in {"assistant_loop", "autonomy_loop"} or not feature_enabled():
            return _execution_outcome("tool_failed", "Self Capability history is unavailable in this context.")
    return _run_domain_check("admission_check", tool_name, tool_args, tool_info, scope, trace)


def execution_admission(tool_name, tool_args, tool_info, scope: InvocationScope, trace):
    """Apply generic origin, group, principal and feature gates from the spec."""
    if tool_info.get("autonomy_only") and (scope.is_group or scope.origin != "autonomy_loop"):
        return _execution_outcome("tool_failed", "intent_context_required")

    if tool_info.get("requires_intiface_opt_in") and not intiface_opted_in():
        message = tool_info.get("disabled_message") or "能力当前未启用。"
        trace("failed", message)
        return _execution_outcome("tool_failed", message)

    allowed_origins = tool_info.get("allowed_origins")
    if allowed_origins is not None and scope.origin not in allowed_origins:
        message = tool_info.get("admission_denial_message") or "当前会话无法调用此能力。"
        trace("failed", message)
        return _execution_outcome("tool_failed", message)
    if scope.is_group and tool_info.get("allow_in_group") is False:
        message = tool_info.get("admission_denial_message") or "这项能力不能在群聊中调用。"
        trace("failed", message)
        return _execution_outcome("tool_failed", message)

    principal_check = tool_info.get("principal_allowed")
    if callable(principal_check):
        try:
            if not principal_check(scope.user_id, scope.char_id, scope.origin == "autonomy_loop"):
                message = tool_info.get("admission_denial_message") or "当前会话无权调用此能力。"
                trace("failed", message)
                return _execution_outcome("tool_failed", message)
        except Exception:
            logger.warning("[tool_dispatcher] principal hook failed closed: tool=%s", tool_name, exc_info=True)
            return _execution_outcome("tool_failed", tool_info.get("admission_denial_message"))

    if tool_info.get("scoped_memory_read"):
        try:
            _require_memory_read_scope(scope.user_id, scope.char_id)
        except Exception:
            logger.info("[tool_dispatcher] scoped memory read rejected: tool=%s", tool_name)
            return _execution_outcome("tool_failed", "当前会话无权读取这条记忆。")

    if tool_info.get("self_management"):
        if scope.origin not in {"assistant_self_management", "autonomy_self_management"}:
            trace("failed", "self-management origin rejected")
            return _execution_outcome("tool_failed", "这项自主管理能力不能在当前上下文中调用。")
    elif scope.origin in {"assistant_self_management", "autonomy_self_management"}:
        trace("failed", "self-management origin may not execute a business tool")
        return _execution_outcome("tool_failed", "该管理调用只能修改自身能力，不能执行普通工具。")
    elif not tool_info.get("self_management_read"):
        from core.self_management.policy import tool_allowed
        if not tool_allowed(scope.user_id, scope.char_id, tool_name):
            trace("failed", "self capability disabled")
            return _execution_outcome("tool_failed", "这项能力尚未对当前角色开放。")

    if not _is_tool_enabled(tool_name):
        from core.error_handler import get_tool_fail_response
        message = get_tool_fail_response()
        trace("failed", message)
        return _execution_outcome("tool_failed", message)
    return None


def parameter_principal_admission(tool_name, tool_args, tool_info, scope: InvocationScope, trace):
    """Reject caller-supplied identity fields when a spec forbids them."""
    reject = tool_info.get("reject_identity_args", False)
    if not reject:
        return None
    keys = {"user_id", "uid", "char_id", "owner", "realm"} if reject is True else set(reject)
    for key in keys:
        if key in tool_args:
            trace("failed", "grant_principal_mismatch")
            return _execution_outcome("tool_failed", "grant_principal_mismatch")
    return None


def permission_admission(tool_name, tool_args, tool_info, scope: InvocationScope, trace):
    """Run an optional domain-owned permission callback."""
    if tool_info.get("owner_only_hardware"):
        owner_id = str(config_loader.get_config().get("scheduler", {}).get("owner_id") or "")
        if scope.is_group or not owner_id or str(scope.user_id) != owner_id:
            message = "硬件控制只允许 owner 私聊触发"
            trace("failed", message)
            return _execution_outcome("tool_failed", message)
    return _run_domain_check("permission_check", tool_name, tool_args, tool_info, scope, trace)


def principal_allowed(tool_name, info, uid, char_id, *, autonomy=False):
    """Compatibility helper backed by the registered domain principal callback."""
    check = info.get("principal_allowed") if isinstance(info, dict) else None
    if not callable(check):
        check = _TOOL_REGISTRY.get(tool_name, {}).get("principal_allowed")
    if not callable(check):
        return True
    try:
        return bool(check(uid, char_id, autonomy))
    except Exception:
        logger.warning("[tool_dispatcher] principal hook failed closed: tool=%s", tool_name, exc_info=True)
        return False
