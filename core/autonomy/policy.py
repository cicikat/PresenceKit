from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import time
from typing import Any

from core.gaming.catalog import ACTIVITIES
from core.autonomy.models import Disposition
from core.proactive.state import TriggerState, get_state, snapshot

DECISION_SOURCE_ALLOWLIST = "autonomy_allowlist"
DECISION_SOURCE_INHERITANCE = "global_permission_inheritance"


def tool_is_eligible(name: str, policy: dict, *, registry: dict, effect: str) -> bool:
    return (name in registry and not registry[name].get("live_owner_only")
            and policy.get("enabled", True) is not False)


def tool_eligibility(name: str, policy: dict, *, registry: dict, effect: str) -> tuple[bool, str]:
    if registry.get(name, {}).get("live_owner_only"):
        return False, "owner_live_turn_required"
    allowed = tool_is_eligible(name, policy, registry=registry, effect=effect)
    return allowed, "eligible" if allowed else "explicitly_disabled"


@dataclass(frozen=True)
class AutonomyToolDecision:
    """Single explainable autonomy tool decision for schema, admin, and audit."""

    name: str
    allowed: bool
    decision_source: str
    origin: str
    global_enabled: bool
    deployment_allowed: bool
    deployment_reason: str
    self_capability: bool
    mcp_policy: str
    autonomy_policy: str
    danger: bool
    confirmation: bool
    registered: bool
    mcp_server_connected: bool | None
    mcp_policy_allowed: bool
    self_capability_granted: bool | None
    agent_selected_state: Any
    autonomy_allowlist: bool
    mcp_explicit: bool
    effect: str
    eligible: bool
    eligibility_reason: str
    denial_reason: str

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "allowed": self.allowed,
            "decision_source": self.decision_source,
            "source": self.origin,
            "global_enabled": self.global_enabled,
            "deployment": self.deployment_allowed,
            "deployment_allowed": self.deployment_allowed,
            "deployment_reason": self.deployment_reason,
            "self_capability": self.self_capability,
            "self_capability_effective": self.self_capability,
            "mcp_policy": self.mcp_policy,
            "autonomy_policy": self.autonomy_policy,
            "danger": self.danger,
            "confirmation": self.confirmation,
            "registered": self.registered,
            "mcp_server_connected": self.mcp_server_connected,
            "mcp_policy_allowed": self.mcp_policy_allowed,
            "self_capability_granted": self.self_capability_granted,
            "agent_selected_state": self.agent_selected_state,
            "autonomy_allowlist": self.autonomy_allowlist,
            "mcp_explicit": self.mcp_explicit,
            "effect": self.effect,
            "dangerous": self.danger,
            "require_confirm": self.confirmation,
            "eligible": self.eligible,
            "eligibility_reason": self.eligibility_reason,
            "final_schema": self.allowed,
            "execution_allowed": self.allowed,
            "enabled": self.allowed,
            "denial_reason": self.denial_reason,
        }


def admission(uid: str, char_id: str, state: dict, *, allow_observed_activity: bool = False,
              allow_camera_silence: bool = False, allow_post_call: bool = False,
              call_scoped: bool = False, game_session: tuple[str, str] | None = None) -> str | None:
    """``call_scoped`` (camera job during a live call, feature on) swaps three global
    rules for call-scoped ones; see core/video_call_presence.py.  The per-source
    ``latest`` below applies to every camera job, scoped or not."""
    cfg = state["config"]
    if not cfg.get("enabled", False):
        return Disposition.SUPPRESSED_PROACTIVE_OFF.value
    from core.autonomy.effective_state import autonomy_enabled, autonomy_min_interval
    if not autonomy_enabled(uid, char_id, state):
        return Disposition.SUPPRESSED_PROACTIVE_OFF.value
    from core.autonomy.store import circuit_open
    if circuit_open(state):
        return Disposition.CIRCUIT_OPEN.value
    from core.character_loader import is_proactive_disabled
    if is_proactive_disabled():
        return Disposition.SUPPRESSED_PROACTIVE_OFF.value
    from core.dream.dream_state import DreamGuardStatus, get_reality_guard_status
    try:
        guard = get_reality_guard_status(uid)
    except Exception:
        return Disposition.BLOCKED_DREAM_UNCERTAIN.value
    if guard == DreamGuardStatus.BLOCK_UNCERTAIN:
        return Disposition.BLOCKED_DREAM_UNCERTAIN.value
    if guard != DreamGuardStatus.ALLOW:
        return Disposition.BLOCKED_DREAM.value
    trigger_state = get_state(uid)
    silence = 120
    if call_scoped:
        from core.video_call_presence import silence_window
        silence = silence_window(uid, char_id)
    camera_silent = allow_camera_silence and trigger_state == TriggerState.CHATTING and (
        time.time() - float(snapshot(uid).get("last_owner_turn_ts") or 0) >= silence
    )
    if trigger_state != TriggerState.QUIET and not (
        (allow_observed_activity and trigger_state == TriggerState.RESTLESS) or camera_silent or allow_post_call
    ):
        return Disposition.BLOCKED_USER_ACTIVE.value
    from core.conversation_gate import conversation_lock
    if conversation_lock(uid).locked():
        return Disposition.BLOCKED_USER_ACTIVE.value
    # A queued owner message and a held conversation lock are different phases
    # of the normal turn.  Do not start an autonomy run in the gap between them.
    try:
        from core.message_queue import active_sessions, queue_size
        if str(uid) in active_sessions() or queue_size(str(uid)) > 0:
            return Disposition.BLOCKED_USER_ACTIVE.value
    except Exception:
        # Queue observation is advisory; the stronger conversation lock above
        # remains the hard boundary if an optional implementation is unavailable.
        pass
    # Activity sessions own their own user-facing lifecycle. Autonomy must not
    # interleave tools into an active game/reading session.
    try:
        from core.activity.store import find_active_session
        from core.activity.types import ALLOWED_ACTIVITY_TYPES
        allowed_kind, allowed_sid = game_session if game_session is not None else (None, None)
        if game_session is not None and (
            allowed_kind not in ACTIVITIES or allowed_kind not in ALLOWED_ACTIVITY_TYPES or not allowed_sid
        ):
            return Disposition.BLOCKED_USER_ACTIVE.value
        for kind in ALLOWED_ACTIVITY_TYPES:
            active = find_active_session(char_id, str(uid), kind)
            if kind == allowed_kind:
                if not active or active.session_id != allowed_sid:
                    return Disposition.BLOCKED_USER_ACTIVE.value
            elif active:
                return Disposition.BLOCKED_USER_ACTIVE.value
        from core.coplay.session import is_active as coplay_active
        if coplay_active(uid, char_id=char_id):
            return Disposition.BLOCKED_USER_ACTIVE.value
    except Exception:
        return Disposition.BLOCKED_USER_ACTIVE.value
    from core.autonomy.store import roll_daily
    roll_daily(state)
    daily = state.get("daily", {})
    budget = int(cfg.get("daily_evaluation_budget") or 0)
    evaluations = int(daily.get("evaluations") or 0)
    talks = int(daily.get("talks") or 0)
    # Budget must not permanently mute a day that never got a real talk_sent.
    # Admission-only retries no longer burn evaluations, but this兜底 still
    # protects older state and any remaining counter leak.
    if budget > 0 and evaluations >= budget and talks > 0:
        return Disposition.SUPPRESSED_DAILY_BUDGET.value
    if allow_camera_silence:
        # A camera job is judged against the camera source's own clock.  Taking the
        # max over every source let the 60 s interval / topic_followup ticks keep
        # the window shut, so camera signals were always "duplicate".
        latest = float((state.get("sources", {}).get("video_call_camera") or {}).get("last_evaluated_at") or 0)
    else:
        latest = max(
            (float((value or {}).get("last_evaluated_at") or 0) for value in state.get("sources", {}).values()),
            default=0.0,
        )
    effective_minimum = autonomy_min_interval(uid, char_id, state)
    if call_scoped:
        from core.video_call_presence import settings as presence_settings
        effective_minimum = min(effective_minimum, presence_settings()["min_gap_seconds"])
    if not allow_post_call and latest and time.time() - latest < effective_minimum:
        return Disposition.DUPLICATE.value
    return None


def screen_observation_suppressed() -> bool:
    """Local midnight to 08:00 requires a fresh, consenting active device."""
    from core.perception.screen_observation import active_device
    return datetime.now().hour < 8 and active_device() is None


def allowed_tools(uid: str, char_id: str, state: dict) -> list[dict]:
    from core.tool_dispatcher import get_tools_schema
    schemas = {((s.get("function") or s).get("name")): s for s in get_tools_schema(char_id=char_id, uid=uid, autonomy=True)}
    return [
        schemas[decision.name]
        for decision in decide_autonomy_tools(uid, char_id, state)
        if decision.allowed and decision.name in schemas
    ]


def decide_autonomy_tools(uid: str, char_id: str, state: dict) -> list[AutonomyToolDecision]:
    """Return the single explainable autonomy tool decision matrix."""
    from core.config_loader import get_config
    from core.deployment_capabilities import tool_allowed as deployment_tool_allowed
    from core.self_management import registry as capability_registry, store as capability_store
    from core.self_management.policy import effective as capability_effective
    from core.tool_dispatcher import _TOOL_REGISTRY, get_tool_effect, get_tools_schema, is_side_effect_tool
    from core.tool_runtime.policy import tool_enabled_for_character

    schemas = {((item.get("function") or item).get("name")) for item in get_tools_schema(char_id=char_id, uid=uid, autonomy=True)}
    configured = state.get("config", {}).get("tools", {})
    capability_state = capability_store.load(uid, char_id)
    mcp_config = get_config().get("mcp_servers", {}) or {}
    server_config = {
        str(item.get("name") or ""): item
        for item in (mcp_config.get("servers") or [])
        if isinstance(item, dict)
    }
    rows: list[AutonomyToolDecision] = []
    for name, info in _TOOL_REGISTRY.items():
        if info.get("self_management"):
            continue
        configured_policy = configured.get(name) if isinstance(configured.get(name), dict) else {}
        if info.get("autonomy_opt_in") and configured_policy.get("enabled") is not True:
            configured_policy = {**configured_policy, "enabled": False}
        if info.get("autonomy_only") and not state.get("config", {}).get("character_intents_enabled", False):
            configured_policy = {**configured_policy, "enabled": False}
        if info.get("category") == "qzone":
            from core.qzone_service import autonomy_tool_allowed
            qzone_allowed = autonomy_tool_allowed(name, uid, char_id)
            configured_policy = {**configured_policy, "enabled": qzone_allowed and configured_policy.get("enabled", True)}
        if name == "observe_user_screen" and name not in configured:
            from core.perception.screen_observation import enabled as screen_enabled
            configured_policy = {"enabled": screen_enabled()}
        if name == "observe_video_call_camera" and name not in configured:
            from core.video_call import camera_session
            configured_policy = {"enabled": camera_session(uid, char_id) is not None}
        if name in {'read_life_records', 'search_documents', 'read_document', 'reread_image'} and name not in configured:
            from core.life_records import settings as life_settings
            life_cfg = life_settings()
            configured_policy = {'enabled': name != 'read_life_records' or bool(life_cfg['enabled'] and life_cfg['character_readable'])}
        effect = get_tool_effect(name) or ("write" if is_side_effect_tool(name) else "read")
        eligible, eligibility_reason = tool_eligibility(name, configured_policy, registry=_TOOL_REGISTRY, effect=effect)
        is_mcp = info.get("category") == "mcp"
        connected = True
        registered = True
        mcp_policy_ok = True
        mcp_policy_reason = "not_mcp"
        if is_mcp:
            from core.mcp_contract import server_runtime
            server = str(info.get("mcp_server") or "")
            runtime = server_runtime(server)
            connected = bool(runtime.get("connected"))
            registered = name in set(runtime.get("registered_tools") or [])
            server_cfg = server_config.get(server) or {}
            if bool(mcp_config.get("require_local_policy")):
                mcp_tool = str(info.get("mcp_tool") or "")
                local = (server_cfg.get("tool_policy") or {}).get(mcp_tool)
                mcp_policy_ok = mcp_tool in set(server_cfg.get("allow_tools") or []) and isinstance(local, dict)
                mcp_policy_reason = "local_policy_ok" if mcp_policy_ok else "mcp_local_policy_denied"
            else:
                mcp_policy_reason = "local_policy_not_required"
        capability_id = capability_registry.capability_for_tool(name)
        self_capability, agent_selected_state = capability_effective(capability_id, uid, char_id) if capability_id else (False, None)
        grant = (capability_state.get("grants") or {}).get(capability_id) if capability_id else None
        explicitly_enabled = bool(configured_policy.get("enabled", True))
        global_enabled = bool(tool_enabled_for_character(name, char_id))
        deployment_ok, deployment_reason = deployment_tool_allowed(name)
        night_inactive = name == "observe_user_screen" and screen_observation_suppressed()
        allowlist_ok = bool(
            explicitly_enabled
            and eligible
            and global_enabled
            and deployment_ok
            and self_capability
            and connected
            and registered
            and mcp_policy_ok
        )
        in_schema = name in schemas
        allowed = bool(allowlist_ok and in_schema and not night_inactive)
        decision_source = DECISION_SOURCE_ALLOWLIST if name in configured else DECISION_SOURCE_INHERITANCE
        autonomy_policy = "explicit_override" if name in configured else "global_permission_inheritance"
        denial = ""
        if not global_enabled:
            denial = "globally_disabled"
        elif not deployment_ok:
            denial = deployment_reason or "deployment_disabled"
        elif not self_capability:
            denial = "self_capability_disabled"
        elif not explicitly_enabled:
            denial = "autonomy_allowlist_disabled"
        elif not eligible:
            denial = eligibility_reason
        elif not connected:
            denial = "mcp_server_disconnected"
        elif not registered:
            denial = "mcp_tool_not_registered"
        elif not mcp_policy_ok:
            denial = mcp_policy_reason
        elif name not in schemas:
            denial = "schema_unavailable"
        elif night_inactive:
            denial = "night_no_active_device"
        rows.append(AutonomyToolDecision(
            name=name,
            allowed=allowed,
            decision_source=decision_source,
            origin="mcp" if is_mcp else "builtin",
            global_enabled=global_enabled,
            deployment_allowed=bool(deployment_ok),
            deployment_reason="" if deployment_ok else str(deployment_reason or "deployment_disabled"),
            self_capability=bool(self_capability),
            mcp_policy=mcp_policy_reason,
            autonomy_policy=autonomy_policy,
            danger=False,
            confirmation=False,
            registered=registered,
            mcp_server_connected=connected if is_mcp else None,
            mcp_policy_allowed=mcp_policy_ok,
            self_capability_granted=bool((grant or {}).get("allowed")) if grant is not None else None,
            agent_selected_state=agent_selected_state,
            autonomy_allowlist=explicitly_enabled,
            mcp_explicit=bool(configured_policy.get("mcp_explicit")),
            effect=effect,
            eligible=eligible,
            eligibility_reason=eligibility_reason,
            denial_reason=denial,
        ))
    return rows


def tool_decisions(uid: str, char_id: str, state: dict) -> list[dict]:
    """Compatibility projection of ``decide_autonomy_tools()``."""
    return [decision.as_dict() for decision in decide_autonomy_tools(uid, char_id, state)]


def decision_for(uid: str, char_id: str, state: dict, name: str) -> AutonomyToolDecision | None:
    return next((row for row in decide_autonomy_tools(uid, char_id, state) if row.name == name), None)
