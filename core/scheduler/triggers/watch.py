import logging
import time
from datetime import datetime

from core.scheduler.loop import _owner_id, _cfg
from core.character_name_provider import get_char_name
from core.character_context import selected_character_id_or_none

logger = logging.getLogger(__name__)

HR_HIGH_THRESHOLD = 100
HR_CRITICAL_THRESHOLD = 120
HEART_RATE_PROPOSAL_TTL_SECONDS = 10 * 60
SLEEP_END_PROPOSAL_TTL_SECONDS = 10 * 60

# Event-arrival execution switch. Both modes still pass through gating/policy.
# "dry_run" disables immediate live sending; the normal scheduler tick may retry
# a still-valid cached Watch proposal through the same gating path.
WATCH_EXECUTE_MODE = "live"

_LAST_HEART_RATE_EVENT: dict | None = None
_LAST_SLEEP_END_EVENT: dict | None = None


def _remember_heart_rate(hr: int, hour: int) -> None:
    global _LAST_HEART_RATE_EVENT
    _LAST_HEART_RATE_EVENT = {
        "value": hr,
        "hour": hour,
        "received_at": time.time(),
    }


def get_last_heart_rate_event() -> dict | None:
    return dict(_LAST_HEART_RATE_EVENT) if _LAST_HEART_RATE_EVENT else None


def _remember_sleep_end(data: dict) -> None:
    global _LAST_SLEEP_END_EVENT
    _LAST_SLEEP_END_EVENT = {
        **data,
        "received_at": time.time(),
    }


def get_last_sleep_end_event() -> dict | None:
    return dict(_LAST_SLEEP_END_EVENT) if _LAST_SLEEP_END_EVENT else None


def propose(ctx: dict | None = None):
    ctx = dict(ctx or {})
    char_id = ctx.get("char_id") if "char_id" in ctx else selected_character_id_or_none()
    if not char_id:
        return None
    event = ctx.get("heart_rate_event") or get_last_heart_rate_event()
    if not event:
        return None
    now_ts = float(ctx.get("now_ts") or time.time())
    received_at = float(event.get("received_at") or 0)
    if now_ts - received_at > HEART_RATE_PROPOSAL_TTL_SECONDS:
        return None
    hr = int(event.get("value") or 0)
    hour = int(event.get("hour", datetime.now().hour))
    if hr <= HR_CRITICAL_THRESHOLD:
        return None

    from core.scheduler.gating import TriggerProposal
    from core.scheduler.state_machine import TriggerState
    from core.scheduler.urgency import UrgencyTier, urgency_in_tier

    ratio = (hr - HR_CRITICAL_THRESHOLD) / 40
    return TriggerProposal(
        trigger_name="hr_critical",
        urgency=urgency_in_tier(UrgencyTier.MUST_NOT_MISS, ratio),
        topic_source="mood_match",
        requires_state=[TriggerState.CHATTING, TriggerState.QUIET, TriggerState.RESTLESS],
        bypass_state_machine=True,
        char_id=char_id,
        execute=_make_heart_rate_execute("hr_critical", hr, hour, char_id),
    )


def propose_hr_high(ctx: dict | None = None):
    ctx = dict(ctx or {})
    char_id = ctx.get("char_id") if "char_id" in ctx else selected_character_id_or_none()
    if not char_id:
        return None
    event = ctx.get("heart_rate_event") or get_last_heart_rate_event()
    if not event:
        return None
    now_ts = float(ctx.get("now_ts") or time.time())
    received_at = float(event.get("received_at") or 0)
    if now_ts - received_at > HEART_RATE_PROPOSAL_TTL_SECONDS:
        return None
    hr = int(event.get("value") or 0)
    hour = int(event.get("hour", datetime.now().hour))
    if not (HR_HIGH_THRESHOLD < hr <= HR_CRITICAL_THRESHOLD):
        return None

    from core.scheduler.gating import TriggerProposal
    from core.scheduler.state_machine import TriggerState
    from core.scheduler.urgency import UrgencyTier, urgency_in_tier

    ratio = (hr - HR_HIGH_THRESHOLD) / (HR_CRITICAL_THRESHOLD - HR_HIGH_THRESHOLD)
    return TriggerProposal(
        trigger_name="hr_high",
        urgency=urgency_in_tier(UrgencyTier.REACTIVE, ratio),
        topic_source="mood_match",
        requires_state=[TriggerState.QUIET],
        bypass_state_machine=False,
        char_id=char_id,
        execute=_make_heart_rate_execute("hr_high", hr, hour, char_id),
    )


def propose_sleep_end(ctx: dict | None = None):
    ctx = dict(ctx or {})
    char_id = ctx.get("char_id") if "char_id" in ctx else selected_character_id_or_none()
    if not char_id:
        return None
    event = ctx.get("sleep_end_event") or get_last_sleep_end_event()
    if not event:
        return None
    now_ts = float(ctx.get("now_ts") or time.time())
    received_at = float(event.get("received_at") or 0)
    if now_ts - received_at > SLEEP_END_PROPOSAL_TTL_SECONDS:
        return None

    from core.scheduler.gating import TriggerProposal
    from core.scheduler.state_machine import TriggerState
    from core.scheduler.urgency import UrgencyTier, urgency_in_tier

    duration = float(event.get("duration_minutes") or 0)
    ratio = min(1.0, max(0.0, duration / (8 * 60)))
    return TriggerProposal(
        trigger_name="sleep_end",
        urgency=urgency_in_tier(UrgencyTier.REACTIVE, ratio),
        topic_source="mood_match",
        requires_state=[TriggerState.QUIET, TriggerState.RESTLESS],
        bypass_state_machine=False,
        char_id=char_id,
        execute=_make_sleep_end_execute(event, char_id),
    )


def _register_proposers() -> None:
    from core.scheduler.proposer_registry import register_proposer

    register_proposer("watch_hr_critical", propose, trigger_names={"hr_critical"})
    register_proposer("watch_hr_high", propose_hr_high, trigger_names={"hr_high"})
    register_proposer("watch_sleep_end", propose_sleep_end, trigger_names={"sleep_end"})


_register_proposers()


def _heart_rate_prompt(trigger_name: str, hr: int, hour: int, char_id: str) -> str:
    in_night = hour >= 22 or hour < 6
    if trigger_name == "hr_critical":
        if in_night:
            return f"（深夜，{get_char_name(char_id)}看到你的心率{hr}）"
        return f"（{get_char_name(char_id)}看到你的心率{hr}，皱了皱眉）"
    if in_night:
        return f"（深夜，{get_char_name(char_id)}注意到你的心率{hr}）"
    return f"（{get_char_name(char_id)}看到你的心率有点高，{hr}）"


def _make_heart_rate_execute(trigger_name: str, hr: int, hour: int, char_id: str):
    async def execute(*, dry_run: bool):
        from core.scheduler.execution import execute_prompt

        return await execute_prompt(
            trigger_name=trigger_name,
            prompt_factory=lambda: _heart_rate_prompt(trigger_name, hr, hour, char_id),
            dry_run=dry_run,
            char_id=char_id,
            would_mark=[trigger_name],
        )

    return execute


def _sleep_end_prompt(event: dict, char_id: str) -> str:
    prompt = str(event.get("prompt") or "").strip()
    if prompt:
        return prompt
    duration = float(event.get("duration_minutes", 0) or 0)
    hours = int(duration // 60)
    minutes = int(duration % 60)
    return f"（{get_char_name(char_id)}看到你醒了，睡了{hours}小时{minutes}分钟）"


def _make_sleep_end_execute(event: dict, char_id: str):
    async def execute(*, dry_run: bool):
        from core.scheduler.execution import execute_prompt

        return await execute_prompt(
            trigger_name="sleep_end",
            prompt_factory=lambda: _sleep_end_prompt(event, char_id),
            dry_run=dry_run,
            char_id=char_id,
            would_mark=["sleep_end", "morning_greeting"],
        )

    return execute


async def _execute_watch_event(proposal, *, dry_run: bool):
    """Compatibility helper: execute an event proposal only after unified gating."""
    if proposal is None:
        return None
    from core.scheduler.gating import decide_and_execute_event
    return await decide_and_execute_event(
        _owner_id(),
        [proposal],
        dry_run=dry_run,
    )


def _watch_live_mode() -> bool:
    if WATCH_EXECUTE_MODE == "live":
        return True
    if WATCH_EXECUTE_MODE != "dry_run":
        logger.warning(
            "[scheduler.watch] unknown WATCH_EXECUTE_MODE=%r, falling back to dry_run",
            WATCH_EXECUTE_MODE,
        )
    return False


async def on_watch_event(event_type: str, data: dict):
    """
    接收 Watch 事件并触发主动行为。

    event_type:
        "heart_rate"  — data = {"value": int}
        "sleep_end"   — data = {"duration_minutes": float, "sleep_start": str, ...}
    """
    cfg = _cfg()
    if not cfg.get("enabled", True):
        return
    if not _owner_id():
        return

    if event_type == "heart_rate":
        hr = int(data.get("value", 0))
        now_hour = datetime.now().hour
        _remember_heart_rate(hr, now_hour)

        trigger_name = ""
        proposal = None
        if hr > HR_CRITICAL_THRESHOLD:
            trigger_name = "hr_critical"
            proposal = propose({"heart_rate_event": get_last_heart_rate_event()})
        elif hr > HR_HIGH_THRESHOLD:
            trigger_name = "hr_high"
            proposal = propose_hr_high({"heart_rate_event": get_last_heart_rate_event()})
        if trigger_name and proposal is not None:
            _, reason, result = await _execute_watch_event(
                proposal,
                dry_run=not _watch_live_mode(),
            )
            logger.info(
                "[scheduler] Watch %s decision=%s sent=%s hr=%s",
                trigger_name,
                reason,
                bool(getattr(result, "sent", False)),
                hr,
            )

    elif event_type == "sleep_end":
        _remember_sleep_end(data)
        proposal = propose_sleep_end({"sleep_end_event": get_last_sleep_end_event()})
        _, reason, result = await _execute_watch_event(
            proposal,
            dry_run=not _watch_live_mode(),
        )
        logger.info(
            "[scheduler] sleep_end decision=%s sent=%s",
            reason,
            bool(getattr(result, "sent", False)),
        )
