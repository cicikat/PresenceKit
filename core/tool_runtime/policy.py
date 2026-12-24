"""Generic policy for registered tools.

Domain-specific decisions are declared by each tool spec.  This module only
interprets the shared registration contract and invocation scope.
"""
from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass
import logging
from typing import Any

from core import config_loader
from core.tool_runtime.contracts import ToolExecutionOutcome
from core.tool_runtime.state import _TOOL_REGISTRY

logger = logging.getLogger("core.tool_dispatcher")

# A turn may narrow subsequent calls after receiving restricted evidence.
turn_restriction = ContextVar("tool_turn_restriction", default=None)

_EXECUTE_ALLOWED_ORIGINS: frozenset[str] = frozenset({
    "user_live", "assistant_loop", "assistant_loop_relay", "autonomy_loop", "admin_console",
    "assistant_self_management", "autonomy_self_management", "self_wakeup",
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
    spec = _TOOL_REGISTRY.get(tool_name, {})
    if spec.get("dangerous", False):
        return True
    return False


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


def tool_enabled_for_character(tool_name: str, char_id: str | None) -> bool:
    """Keep tool/group switches as hard gates, then resolve the bound role's feature."""
    if not _is_tool_enabled(tool_name):
        return False
    check = _TOOL_REGISTRY.get(tool_name, {}).get("enabled_for_character")
    if check is None:
        return True
    try:
        return bool(check(char_id))
    except Exception:
        logger.warning("Character tool gate failed: tool=%s", tool_name, exc_info=True)
        return False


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
        from core.mcp_contract import normalize_domain_selector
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
    """Return the Path C setting after an active character-card override."""
    from core.tool_runtime.runtime_ports import loaded_tool_loop_override

    override = loaded_tool_loop_override()
    if override == "on":
        return True
    if override == "off":
        return False
    return global_enabled


def tool_loop_active(uid: str) -> bool:
    """Require the effective Path C setting, owner DM and function-calling preset."""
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


def _permission_denied(message: str | None) -> ToolExecutionOutcome:
    """Structured permission denial (Batch 04 · B2).

    The original denial message stays as the result text (callers and the
    model read it verbatim); only the structured failure code is added, so
    permission stops are distinguishable from generic tool failures.
    """
    return ToolExecutionOutcome(
        status="tool_failed",
        result=message,
        failure_code="permission_denied",
        failure_reason="权限不足，本次未执行。",
    )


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
                return _permission_denied(message)
        except Exception:
            logger.warning("[tool_dispatcher] principal hook failed closed: tool=%s", tool_name, exc_info=True)
            return _permission_denied(tool_info.get("admission_denial_message"))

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

    if not tool_enabled_for_character(tool_name, scope.char_id):
        from core.tool_runtime.outcome import failure_outcome
        message = "该工具当前已关闭，未执行。"
        trace("failed", message)
        return failure_outcome("tool_disabled", message, status="tool_failed")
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
            return _permission_denied(message)
    denial = _run_domain_check("permission_check", tool_name, tool_args, tool_info, scope, trace)
    if denial is None or denial.status != "tool_failed" or denial.confirmation_request is not None:
        return denial
    # A domain permission denial keeps its original message; only the
    # structured code is upgraded so callers can tell a permission stop
    # apart from a generic execution failure (Batch 04 · B2).
    return ToolExecutionOutcome(
        status=denial.status,
        result=denial.result,
        missing_parameters=denial.missing_parameters,
        failure_code="permission_denied",
        failure_reason=denial.failure_reason or "权限不足，本次未执行。",
        suggestions=denial.suggestions,
    )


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
