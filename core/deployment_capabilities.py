"""Central deployment-mode and local-capability policy.

The backend may run on the user's machine or on a remote server.  This module
is the single policy seam for capabilities that are meaningful only on the
user's local OS.  Callers must use the logical capability names here instead
of scattering ``remote_server`` checks through tool implementations.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

LOCAL_MODE = "local"
REMOTE_SERVER_MODE = "remote_server"
KNOWN_MODES = frozenset({LOCAL_MODE, REMOTE_SERVER_MODE})

# Server-local capabilities are never allowed to operate against the server
# while the process is declared remote.  The tool schema and execute() both
# consult this set, so a hidden or hallucinated call is fail-closed as well.
REMOTE_BLOCKED_TOOLS = frozenset({
    "device_shutdown",
    "device_sleep",
    "exit_yandere",
    "workspace_list",
    "workspace_read",
    "workspace_create",
    "workspace_update",
    "workspace_delete",
    "workspace_undo",
    "process_run",
    "start_agent_task",
    "get_agent_task",
    "cancel_agent_task",
})

REMOTE_CLIENT_ACTIONS = frozenset({
    "desktop_minimize",
    "desktop_open_url",
    "desktop_play_pause",
    "desktop_notify",
    "play_song",
    "toy_invite",
    "dream_invite",
})


@dataclass(frozen=True)
class CapabilityDecision:
    logical_name: str
    status: str
    reason: str
    last_ack_at: float | None = None


def deployment_mode(config: dict[str, Any] | None = None) -> str:
    """Return the configured mode, defaulting safely to local for compatibility.

    Only the local config controls this value.  No request, prompt, or model
    output is accepted as an override.
    """
    if config is None:
        from core.config_loader import get_config

        config = get_config()
    block = config.get("deployment") if isinstance(config, dict) else None
    value = block.get("mode") if isinstance(block, dict) else None
    return value if value in KNOWN_MODES else LOCAL_MODE


def is_remote_server(config: dict[str, Any] | None = None) -> bool:
    return deployment_mode(config) == REMOTE_SERVER_MODE


def tool_allowed(tool_name: str, config: dict[str, Any] | None = None) -> tuple[bool, str | None]:
    if is_remote_server(config) and tool_name in REMOTE_BLOCKED_TOOLS:
        return False, "disabled_remote_server_local_capability"
    return True, None


def capability_projection(*, desktop_ws_online: bool = False, last_ack_at: float | None = None) -> list[CapabilityDecision]:
    """Return a redacted, logical capability projection for observability."""
    remote = is_remote_server()
    decisions: list[CapabilityDecision] = []
    workspace_enabled = False
    try:
        from core.agent_runtime.workspace import capability_snapshot
        workspace_enabled = bool(capability_snapshot().get("enabled"))
    except Exception:
        pass
    decisions.append(CapabilityDecision(
        logical_name="workspace",
        status="disabled" if remote or not workspace_enabled else "enabled",
        reason=("server-local operation is disabled in remote_server mode" if remote
                else ("workspace capability is disabled" if not workspace_enabled else "explicit workspace roots")),
    ))
    try:
        from core.agent_runtime.process_runner import capability_snapshot as process_snapshot
        process_enabled = bool(process_snapshot().get("enabled"))
    except Exception:
        process_enabled = False
    decisions.append(CapabilityDecision(
        logical_name="process_runner",
        status="disabled" if remote or not process_enabled else "enabled",
        reason=("server-local operation is disabled in remote_server mode" if remote
                else ("process runner capability is disabled" if not process_enabled else "workspace-scoped allowlisted process")),
    ))
    for name in sorted(REMOTE_BLOCKED_TOOLS):
        decisions.append(CapabilityDecision(
            logical_name=name,
            status="disabled" if remote else "enabled",
            reason=("server-local operation is disabled in remote_server mode"
                    if remote else "local deployment"),
        ))
    for name in ("fs_list", "fs_read"):
        decisions.append(CapabilityDecision(
            logical_name=name,
            status="enabled",
            reason=("backend read remains available; local external paths stay denied"
                    if remote else "backend and local external read"),
        ))
    for name in (
        "self_list", "self_read", "self_create", "self_update",
        "self_move", "self_delete", "self_restore",
        "self_db_tables", "self_db_create_table", "self_db_insert", "self_db_query",
        "self_db_update", "self_db_delete", "self_db_drop_table",
        "self_tool_define", "self_tool_list", "self_tool_run",
    ):
        decisions.append(CapabilityDecision(
            logical_name=name,
            status="enabled",
            reason=("server-local self bucket remains available"
                    if remote else "character self file space"),
        ))
    spaces_enabled = True
    try:
        from core.config_loader import get_config

        spaces_cfg = (get_config() or {}).get("studio_spaces") or {}
        spaces_enabled = bool(spaces_cfg.get("enabled", True))
    except Exception:
        pass
    for name in (
        "space_list", "space_create", "space_get", "space_add_item", "space_update",
        "space_delete", "space_update_item", "space_edit_item", "space_append_item",
        "space_delete_item", "space_move_item", "space_write_file", "space_read_file",
    ):
        decisions.append(CapabilityDecision(
            logical_name=name,
            status="enabled" if spaces_enabled else "disabled",
            reason=("studio creation space tools" if spaces_enabled
                    else "disabled by the studio_spaces feature flag"),
        ))
    for name in sorted(REMOTE_CLIENT_ACTIONS):
        decisions.append(CapabilityDecision(
            logical_name=name,
            status="online_required" if remote and not desktop_ws_online else "enabled",
            reason=("desktop WebSocket ack required in remote_server mode"
                    if remote else "desktop client action"),
            last_ack_at=last_ack_at,
        ))
    try:
        from core.tool_dispatcher import intiface_opted_in

        intiface_open = bool(intiface_opted_in())
    except Exception:
        intiface_open = False
    decisions.append(CapabilityDecision(
        logical_name="intiface_buttplug",
        status="frozen",
        reason=("frozen by Brief 171; existing opt-in is closed"
                if not intiface_open
                else "frozen by Brief 171; existing opt-in requires separate review"),
    ))
    from core.agent_runtime.computer_use import enabled as computer_use_enabled
    decisions.append(CapabilityDecision(
        logical_name="computer_use",
        status="online_required" if computer_use_enabled() else "disabled",
        reason="requires a locally authorized Windows desktop client",
    ))
    return decisions


def desktop_action_delivery(*, online: bool, acked: bool, error: str | None = None) -> CapabilityDecision:
    if acked:
        return CapabilityDecision("desktop_action_delivery", "enabled", "ack_ok")
    return CapabilityDecision(
        "desktop_action_delivery",
        "online_required" if not online else "disabled",
        "client_offline" if not online else (error or "ack_failed"),
    )
