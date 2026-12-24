"""Autonomy capability helpers and tool execution adapter."""
from __future__ import annotations
import asyncio
import json
import logging
from core.autonomy import intent_context, policy, store, talk_gate
from core.agent_runtime import intentions
from core.autonomy.models import Job, Run
from core.autonomy.outcome_tracker import _record_event
from core.tool_activity import display_chain
logger = logging.getLogger("core.autonomy.runner")
_tool_status_observer = None

def set_tool_status_observer(observer):
    """Bind the transient UI observer at the application composition root."""
    global _tool_status_observer
    _tool_status_observer = observer

class _RunnerFacade:
    def __getattr__(self, name):
        from core.autonomy import runner
        return getattr(runner, name)
_facade = _RunnerFacade()

def _self_context_message(context: dict) -> dict:
    return {
        "role": "system",
        "content": f"Self Capability control state: {json.dumps(context, ensure_ascii=False)}. You may use manage_self_capability only for these IDs, with this revision and a new action_id. Read read_self_action_history before claiming any prior capability change or failure.",
        "_layer": "autonomy_self_management",
    }


def _runtime_tools(uid: str, char_id: str, state: dict) -> tuple[list[dict], dict | None]:
    """Build a fresh autonomy tool surface; never reuse a stale capability grant."""
    if state["config"].get("max_tools") == 0:
        return [], None
    tools = policy.allowed_tools(uid, char_id, state)
    from core.self_management.service import agent_gateway_context
    from core.tool_dispatcher import _TOOL_REGISTRY
    from core.tool_runtime.policy import _is_tool_enabled
    context = agent_gateway_context(uid, char_id)
    gateway = _TOOL_REGISTRY.get("manage_self_capability")
    if context is not None and isinstance(gateway, dict) and _is_tool_enabled("manage_self_capability"):
        tools.append({"type": "function", "function": {"name": "manage_self_capability", "description": gateway["description"], "parameters": gateway["parameters"]}})
    else:
        context = None
    from core.self_management.policy import feature_enabled
    if feature_enabled():
        for name in ("list_self_capabilities", "read_self_action_history"):
            info = _TOOL_REGISTRY[name]
            if _is_tool_enabled(name):
                tools.append({"type": "function", "function": {
                    "name": name, "description": info["description"], "parameters": info["parameters"],
                }})
    return tools, context


def _self_change_audit(uid: str, char_id: str, action_id: str) -> dict | None:
    from core.self_management import store as self_store
    return next((row for row in reversed(self_store.read_audit(uid, char_id, limit=200)) if row.get("action_id") == action_id and row.get("source") == "autonomy_self_management"), None)


def _autonomy_still_enabled(uid: str, char_id: str, state: dict) -> bool:
    from core.autonomy.effective_state import autonomy_enabled
    return autonomy_enabled(uid, char_id, state)


def _camera_signal_closed(job: Job) -> bool:
    signals = [s for s in (job.opportunity or {}).get("signals") or [] if isinstance(s, dict)]
    if not any(s.get("source") == "video_call_camera" for s in signals):
        return False
    from core.video_call import camera_session
    return camera_session(job.uid, job.char_id) is None


def _user_became_active(uid: str) -> bool:
    from core.conversation_activity import user_active_recently
    return user_active_recently()


def _is_video_call_hangup(job: Job) -> bool:
    return any(isinstance(signal, dict) and signal.get("source") == "video_call_hangup"
               for signal in (job.opportunity or {}).get("signals") or [])


def _delivery_guard_kwargs(job: Job) -> dict:
    signals = (job.opportunity or {}).get("signals", [])
    def guard():
        from core.perception.phone_ambient import source_active
        from core.autonomy.effective_state import autonomy_talk_enabled
        if not autonomy_talk_enabled(job.uid, job.char_id, store.load(job.uid, job.char_id)):
            return "autonomy_talk_disabled"
        from core.autonomy.routine_guard import routines_current
        if not routines_current(job):
            return "routine_disabled"
        if not source_active(job.uid, job.char_id, signals):
            return "phone_ambient_revoked_or_stale"
        if _facade._camera_signal_closed(job):
            return "camera_signal_closed"
        return "user_active" if _facade._user_became_active_for_job(job) else ""
    return {"source_guard":guard}


def _user_became_active_for_job(job: Job) -> bool:
    from core.qzone_events import source_active
    from core.mail.gmail_poll import source_active as gmail_active
    signals = (job.opportunity or {}).get("signals", [])
    from core.perception.phone_ambient import source_active as phone_active
    if not phone_active(job.uid, job.char_id, signals):
        return True
    if not source_active(job.uid, job.char_id, signals) or not gmail_active(job.uid, job.char_id, signals):
        return True
    if not _facade._is_video_call_hangup(job):
        from core.video_call_presence import job_is_call_scoped, silence_window
        if job_is_call_scoped(job):
            # Same call-scoped quiet window the admission used, so a relaxed
            # admission is not cancelled the moment the loop starts.
            from core.conversation_activity import user_active_recently
            return user_active_recently(silence_window(job.uid, job.char_id))
        return _facade._user_became_active(job.uid)
    from core.conversation_activity import last_user_message_time
    hangup_at = max((float(signal.get("created_at") or 0) for signal in
                     (job.opportunity or {}).get("signals") or []
                     if isinstance(signal, dict) and signal.get("source") == "video_call_hangup"), default=0)
    return last_user_message_time() > hangup_at


def _is_write_tool(name: str) -> bool:
    from core.tool_dispatcher import _TOOL_REGISTRY, get_tool_effect, is_side_effect_tool
    info = _TOOL_REGISTRY.get(name, {})
    return (get_tool_effect(name) or ("write" if is_side_effect_tool(name) else "read")) != "read"


def _character_for(char_id: str):
    """Read the intended character without creating a new Pipeline or prompt audit."""
    try:
        from core.character_loader import load
        return load(char_id)
    except Exception:
        return None


def _append_intent_context(messages: list[dict], job: Job, state: dict, run: Run, now: float):
    if not intentions.enabled(state):
        return None
    try:
        intent_context.reconcile_agent_tasks(job.uid, job.char_id)
        facts = intent_context.facts_for(job, now)
        messages.append(intent_context.prompt_message(job.uid, job.char_id, facts, now=now))
        return intent_context.IntentContext(job.uid, job.char_id, run.id, facts, frozenset())
    except (intentions.IntentError, OSError):
        _record_event(run, "intent_context_unavailable", reason="intent_storage_error")
        return None


async def _execute_tool(name: str, args: dict, job: Job, session, cfg: dict, run: Run) -> tuple[str | None, str]:
    from core.mcp_contract import audit_context
    from core.self_management.service import autonomy_audit_context
    from core.tool_dispatcher import execute_structured
    if name == "observe_user_screen" and policy.screen_observation_suppressed():
        return "night_no_active_device", "denied"
    statuses: list[str] = []

    async def observe(kind: str, *, attempt: int = 1, ui_label: str = "工具") -> None:
        statuses.append(kind)
        observer = _tool_status_observer
        if observer is None:
            return
        from core.tool_ephemeral import DEFAULT_TTL_S, ToolEphemeralEvent, notify as notify_tool_event
        await notify_tool_event(
            observer,
            ToolEphemeralEvent(
                status_id=f"autonomy_{run.id}_{job.id}_{name}",
                kind=kind,
                tool_name=name,
                ui_label=ui_label,
                index=1,
                total=1,
                attempt=attempt,
                ttl_s=DEFAULT_TTL_S,
            ),
        )

    origin = "autonomy_self_management" if name == "manage_self_capability" else "autonomy_loop"
    try:
        with audit_context(f"autonomy:{run.id}:{job.id}"), autonomy_audit_context(run_id=run.id, job_id=job.id):
            tool_outcome = await asyncio.wait_for(
                execute_structured(
                    name, args, job.uid, job.uid, False, session,
                    origin=origin, char_id=job.char_id, tool_status_observer=observe,
                ),
                timeout=(125 if name == "observe_video_call_camera"
                         else float(cfg.get("tool_timeout_seconds") or 30)),
            )
    except asyncio.TimeoutError:
        from core.tool_runtime.outcome import failure_outcome
        from core.tool_audit import record
        status = "outcome_unknown" if name in intentions.FILE_ACTIONS else "tool_failed"
        failed = failure_outcome('timeout', '工具等待超时，未取得可确认的结果。', status=status)
        record(job.uid, job.char_id, tool=name, args=args, origin=origin, outcome=failed)
        return failed.result, "outcome_unknown" if name in intentions.FILE_ACTIONS else "failed"
    result, ask = tool_outcome.result, tool_outcome.confirmation_request
    if ask or tool_outcome.status == "confirmation_required":
        return "tool requires user confirmation and was not executed", "denied"
    if "outcome_unknown" in statuses or tool_outcome.status == "outcome_unknown":
        return result, "outcome_unknown"
    if name in intentions.FILE_ACTIONS and getattr(tool_outcome, "failure_code", "") == "timeout":
        return result, "outcome_unknown"
    if "failed" in statuses:
        return result, "failed"
    if "finished" not in statuses:
        return result, "denied"
    _record_event(run, "tool_executed", tool_name=name, origin=origin, mcp_audit_id=(f"autonomy:{run.id}:{job.id}" if name.startswith("mcp__") else ""))
    return result, "ok"
