"""Scheduled autonomy cycle, kept separate from runner job execution."""
from __future__ import annotations
import asyncio
import logging
import time
from datetime import datetime
from core.autonomy import policy, store
from core.autonomy.models import ActionMode, Disposition, Run, Signal, evaluation_status_for
logger = logging.getLogger("core.autonomy.runner")
class _RunnerFacade:
    def __getattr__(self, name):
        from core.autonomy import runner
        return getattr(runner, name)
_facade = _RunnerFacade()


def _interval_due(uid: str, char_id: str, state: dict, now: float) -> int | None:
    """Return the current interval only when due. Never defer event-driven sources."""
    interval = state["config"].get("interval", {})
    if not interval.get("enabled"):
        return None
    seconds = max(60, int(interval.get("seconds") or 60))
    previous = store.source_last_evaluated(state, "interval")
    elapsed = now - previous
    if elapsed < seconds:
        return None
    idle_seconds = max(seconds, min(4 * seconds, 24 * 3600))
    if not previous or elapsed >= idle_seconds:
        return seconds
    from core.autonomy.runtime_ports import runtime_ports
    from core.conversation_activity import last_user_message_time

    # Use the actual delivery audience (a writable desktop fallback alone
    # is not a live receiver). Missing observation cannot prove inactivity.
    reader = runtime_ports().delivery_channel_reader
    if reader is None:
        return seconds
    try:
        online = reader() > 0
    except Exception:
        logger.debug("Channel activity unavailable, keeping configured interval", exc_info=True)
        return seconds
    if last_user_message_time() > previous or online:
        return seconds
    facts = _facade._user_activity_facts(uid, char_id, now=now)
    return seconds if (facts["last_user_message_at"] or 0) > previous else None


async def tick(uid: str, char_id: str, *, last_mentioned_reader=None, overflow_signal_reader=None) -> None:
    """Collect all due signals, merge one opportunity, then consume at most one job."""
    from core.qq_service import get_service
    service = get_service()
    external = getattr(service, "external", None)
    if external:
        external.schedule(uid, char_id)
    social = getattr(service, "social", None)
    if social and social.character == char_id:
        social.schedule(uid)
    state = store.load(uid, char_id)
    cfg = state["config"]
    from core.autonomy.effective_state import autonomy_enabled, autonomy_min_interval
    enabled = autonomy_enabled(uid, char_id, state)
    if not enabled:
        # Reopen is a one-shot observation. If autonomy was disabled after HTTP
        # admission but before this tick, consume it as a terminal suppression
        # instead of letting it surprise the user after a future re-enable.
        for signal in store.discard_pending_signals_by_source(
            uid, char_id, {"desktop_wake", "qzone", "gmail_new_mail", "gmail_pending_reminder", "phone_ambient"}
        ):
            store.record_signal_outcome(
                uid,
                char_id,
                signal,
                disposition=Disposition.SUPPRESSED_PROACTIVE_OFF.value,
                event_status="signal_suppressed_autonomy_disabled",
            )
        return
    effective_minimum = autonomy_min_interval(uid, char_id, state)
    now = time.time()
    due_signals: list[Signal] = []
    dedupe_parts: list[str] = []

    # Scheduler and sensor producers persist facts here instead of opening an
    # assistant turn.  Drain once per tick so every currently pending source is
    # merged into the same durable opportunity.
    from core.mail.gmail_poll import source_active as gmail_active
    for signal in store.drain_pending_signals(uid, char_id):
        if signal.source == "phone_ambient":
            from core.perception.phone_ambient import source_active as phone_active
            if not phone_active(uid, char_id, [signal.to_dict()]):
                store.record_signal_outcome(uid, char_id, signal,
                    disposition=Disposition.EXPIRED.value, event_status="phone_ambient_revoked_or_stale")
                continue
        if signal.source in {"gmail_new_mail", "gmail_pending_reminder"} and not gmail_active(uid, char_id, [signal.to_dict()]):
            store.record_signal_outcome(uid, char_id, signal,
                disposition=Disposition.EXPIRED.value, event_status="gmail_source_disabled")
            continue
        if signal.source == "qzone":
            from core.qzone_events import source_active
            if not source_active(uid, char_id, [signal.to_dict()]):
                store.record_signal_outcome(uid, char_id, signal,
                    disposition=Disposition.EXPIRED.value, event_status="qzone_source_revoked")
                continue
        if signal.source == "video_call_camera":
            from core.video_call import camera_session
            if camera_session(uid, char_id) is None:
                store.record_signal_outcome(
                    uid, char_id, signal,
                    disposition=Disposition.EXPIRED.value,
                    event_status="camera_session_closed",
                )
                continue
        if signal.expiry > 0 and signal.expiry <= now:
            store.record_signal_outcome(
                uid,
                char_id,
                signal,
                disposition=Disposition.EXPIRED.value,
                event_status="signal_expired",
            )
            continue
        from core.autonomy.routine_guard import routine_signal_current

        if signal.source == 'ime':
            from core.ime_awareness import effective_state
            if not effective_state(uid, char_id)['effective']:
                store.record_signal_outcome(uid, char_id, signal,
                    disposition=Disposition.SUPPRESSED_PROACTIVE_OFF.value,
                    event_status='ime_disabled_before_consumption')
                continue
        if not routine_signal_current(signal):
            store.record_signal_outcome(uid, char_id, signal,
                disposition=Disposition.SUPPRESSED_PROACTIVE_OFF.value, event_status="routine_disabled")
            continue
        due_signals.append(signal)
        dedupe_parts.append(f"queued:{signal.signal_id}")

    # Sensor, memory and session adapters are read-only.  They contribute
    # bounded facts to the same opportunity as configured interval/schedule
    # sources; no adapter can send a turn by itself.
    try:
        from core.autonomy.signal_adapters import (
            adapt_heart_rate,
            adapt_memory_reactivation,
            adapt_topic_followup,
        )
        from core.hds_local import latest_change

        external: list[Signal] = []
        heart_rate = adapt_heart_rate(latest_change(uid, now=now, char_id=char_id), now=now)
        if heart_rate is not None:
            external.append(heart_rate)
        try:
            topic = (last_mentioned_reader(uid, now=datetime.fromtimestamp(now), char_id=char_id, dry_run=True)
                     if last_mentioned_reader is not None else None)
            topic_signal = adapt_topic_followup(topic, now=now)
            if topic_signal is not None:
                external.append(topic_signal)
        except Exception:
            pass
        try:
            from core.memory.episodic_memory import _load_memories
            memories = [item for item in _load_memories(uid, char_id=char_id) if isinstance(item, dict)]
            memories.sort(key=lambda item: float(item.get("strength") or 0.0), reverse=True)
            for memory in memories:
                memory_signal = adapt_memory_reactivation(memory, now=now)
                if memory_signal is not None:
                    external.append(memory_signal)
                    break
        except Exception:
            pass
        for signal in external:
            due_signals.append(signal)
            memory_key = str(signal.memory_query or "")
            dedupe_parts.append(
                f"signal:{signal.source}:{signal.reason}:{memory_key}:{int(now // (15 * 60))}"
            )
    except Exception:
        # Optional signal sources are fail-open for the scheduler; configured
        # autonomy interval/schedule/overflow evaluation remains available.
        pass
    seconds = _interval_due(uid, char_id, state, now)
    if seconds is not None:
        due_signals.append(Signal(
            source="interval",
            evidence=[{"fact": "configured_interval_elapsed", "elapsed_seconds": max(0, int(now - store.source_last_evaluated(state, "interval"))), "threshold_seconds": seconds}],
            reason="A configured autonomy evaluation interval elapsed.",
            expiry=now + min(seconds, 20 * 60),
            priority=0.2,
            memory_query=None,
            action_mode=ActionMode.REFLECT.value,
        ))
        dedupe_parts.append(f"interval:{int(now // seconds)}")
    schedule = cfg.get("schedule", {})
    if _facade._schedule_due(schedule, now, store.source_last_evaluated(state, "schedule")):
        due_signals.append(Signal(
            source="schedule",
            evidence=[{"fact": "configured_schedule_due", "configured_time": str(schedule.get("time") or ""), "observed_at": datetime.fromtimestamp(now).astimezone().isoformat(timespec="seconds")}],
            reason="A configured autonomy evaluation time is due.",
            expiry=now + 10 * 60,
            priority=0.4,
            memory_query=None,
            action_mode=ActionMode.REFLECT.value,
        ))
        dedupe_parts.append(f"schedule:{time.strftime('%Y%m%d%H%M', time.localtime(now))}")
    overflow = cfg.get("overflow", {})
    if overflow.get("enabled"):
        signals = overflow_signal_reader(uid, char_id=char_id) if overflow_signal_reader is not None else None
        if signals is None:
            score = 0.0
        else:
            score = signals.bucket_score()
        threshold = float(overflow.get("threshold") or 1.6)
        if score >= threshold:
            due_signals.append(Signal(
                source="overflow",
                evidence=[{
                    "fact": "overflow_threshold_reached",
                    "score": round(score, 4),
                    "threshold": threshold,
                    "components": {
                        "time_gap": signals.time_gap_score,
                        "episodic": signals.episodic_score,
                        "hidden_need": signals.hidden_need_score,
                        "hidden_need_raw": signals.hidden_need_raw,
                        "hidden_need_gated": signals.hidden_need_gated,
                        "hidden_need_confidence": signals.hidden_need_confidence,
                        "garden": signals.garden_score,
                        "mood": signals.mood_score,
                    },
                    "top_signal": signals.top_signal,
                }],
                reason="Several bounded autonomy reasons accumulated above the configured threshold.",
                expiry=now + max(5 * 60, min(effective_minimum or 15 * 60, 20 * 60)),
                priority=min(1.0, score / max(threshold, 0.01)),
                memory_query=({"topic": signals.top_signal_detail} if signals.top_signal == "episodic" and signals.top_signal_detail else None),
                action_mode=ActionMode.REFLECT.value,
            ))
            dedupe_parts.append(f"overflow:{int(now // max(60, effective_minimum or 900))}")
        from core.gaming.registry import propose
        propose(uid, char_id, state)
    if due_signals:
        expiry = min((signal.expiry for signal in due_signals if signal.expiry > now), default=now + 20 * 60)
        try:
            store.enqueue_opportunity(
                uid,
                char_id,
                due_signals,
                dedupe_key="|".join(sorted(dedupe_parts)) or f"signals:{int(now // (15 * 60))}",
                ttl_seconds=max(60, min(int(expiry - now), 3600)),
            )
        except ValueError:
            # Every candidate may have expired between collection and enqueue.
            pass
    job = store.claim_due(uid, char_id)
    if job is None: return
    run = await _facade.run_job(job)
    dream_blocked = run.disposition in {
        Disposition.BLOCKED_DREAM.value,
        Disposition.BLOCKED_DREAM_UNCERTAIN.value,
    }
    signal_sources = {
        str(signal.get("source") or "")
        for signal in (job.opportunity or {}).get("signals") or []
        if isinstance(signal, dict)
    }
    if dream_blocked and "desktop_wake" in signal_sources:
        store.finish_dream_blocked_with_signal_split(job, run)
    else:
        store.finish(job, run, retry=dream_blocked)

def social_idle_cycle(uid, char_id, attention, present, *, available, limit=5):
    """One isolated idle opportunity. The presenter returns actually displayed handles."""
    from core.autonomy.signal_adapters import social_choices
    from core.autonomy.context_builder import social_choice_context
    if not available or attention.box.character != char_id:
        return []
    choices = social_choices(attention, limit=limit)
    if not choices:
        return []
    shown = set(present(social_choice_context(choices)) or ())
    return [row["handle"] for row in choices if row["handle"] in shown
            and attention.decide(row["handle"], "shown")]


def social_initiative_cycle(char_id, initiative, decide, *, available):
    """Isolated simulation. At most one decision, no send and no owner talk budget."""
    if not available or initiative.box.character != char_id:
        return None
    return initiative.cycle(decide)
