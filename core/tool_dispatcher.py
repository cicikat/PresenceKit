"""Stable outward tool API; the runtime never imports this facade.

Registry aliases retain identity. Private domain helpers are imported from their
owners; the few compatibility exports below have repository production callers.
"""

from core.control_markers import parse_tail_brace
from core.tool_runtime.registry import (
    _TOOL_REGISTRY, get_loop_direct_tool_names, get_loop_context,
    get_loop_context_messages,
)
from core.tool_runtime import execution as _execution, policy as _policy, outcome as _outcome
from core.tool_runtime.exposure import (
    get_tools_schema, format_mcp_opaque_params_note,
    get_probe_prompt, get_tool_loop_relay_prompt,
)
from core.tools.hardware_tools import intiface_opted_in
from core.tool_runtime.policy import (
    get_tool_effect, is_side_effect_tool, tool_fast_path_risk,
    tool_loop_active,
)
from core.tool_runtime.outcome import ToolExecutionOutcome
from core.tools.devices_definitions import resolve_action_target

async def execute_structured(
    tool_name: str,
    tool_args: dict,
    user_id: str,
    target_id: str,
    is_group: bool,
    session_state,
    *,
    origin: str,
    char_id: str,
    bypass_read_log: bool = False,
    tool_status_observer=None,
    allowed_tool_names: frozenset[str] | None = None,
    pin_reference_hashes: frozenset[str] = frozenset(),
) -> ToolExecutionOutcome:
    from core.input_provenance import assert_production_allowed
    assert_production_allowed()
    from core.tool_activity import execute_visible
    try:
        outcome = await execute_visible(
            _execution._execute_structured_impl,
            tool_name, tool_args, user_id, target_id, is_group, session_state,
            origin=origin,
            char_id=char_id,
            bypass_read_log=bypass_read_log,
            tool_status_observer=tool_status_observer,
            allowed_tool_names=allowed_tool_names,
            pin_reference_hashes=pin_reference_hashes,
        )
    except Exception as error:
        _outcome.log_execution_error(tool_name, origin, error)
        outcome = _outcome.failure_outcome('timeout' if isinstance(error, TimeoutError) else 'tool_failed',
                                           f'{type(error).__name__}：工具执行未取得可确认的结果。', status='tool_failed')
    if origin in _policy._EXECUTE_ALLOWED_ORIGINS:
        from core.tool_audit import record as record_tool_audit
        from core.tool_activity import _RESERVED_ARG_KEYS
        # Reserved display keys (purpose/summary) are not tool arguments:
        # keep them out of the audit receipt and its arguments fingerprint.
        audit_args = ({key: value for key, value in tool_args.items()
                       if key not in _RESERVED_ARG_KEYS}
                      if isinstance(tool_args, dict) else tool_args)
        record_tool_audit(user_id, char_id, tool=tool_name,
                          args={} if _outcome.private_receipt(tool_name) else audit_args,
                          origin=origin, outcome=outcome,
                          effect=_TOOL_REGISTRY.get(tool_name, {}).get("effect", ""))
    return outcome
