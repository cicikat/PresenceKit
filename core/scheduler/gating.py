"""
调度器 gating 决策层。

发言 proposal 的统一决策层：状态、active-window、DND、defer、冷却与 winner。
"""

from __future__ import annotations

import time
import inspect
import logging
import threading
from dataclasses import dataclass, replace
from typing import Optional

from core.safe_write import rotate_jsonl_if_needed, safe_append_jsonl
from core.sandbox import get_paths
from core.scheduler.execution import ExecuteFn, is_live_mode
from core.scheduler.state_machine import TriggerState, get_state as get_current_state

logger = logging.getLogger(__name__)

_PROPOSER_ERROR_LOG_INTERVAL_SECONDS = 5 * 60
_proposer_error_last_logged: dict[str, float] = {}
_proposer_error_log_lock = threading.Lock()


MIGRATED_TRIGGERS: frozenset[str] = frozenset({
    "hr_critical",
    "birthday_midnight",
    "birthday_eve",
    "birthday_afternoon",
    "birthday_night",
    "period_reminder",
    "morning_greeting",
    "night_reminder",
    "good_night",
    "midday",
    "daily_journal",
    "random_message",
    "hr_high",
    "sensor_aware",
    "sleep_end",
    "weather_alert",
    "topic_followup",
    "timenode",
    "festival",
    "holiday_boost",
    "spontaneous_recall",
    "garden_bloom",
    "garden_harvest_expired",
    "garden_handle_gift",
    "garden_handle_self",
    "garden_vase_wilted",
    "reminders",
    "overflow",
    "presence_nag",
    "dream_exit",
    "coplay_commentary",
})

MAINTENANCE_ONLY_TRIGGERS: frozenset[str] = frozenset({
    "coplay_watch",
    "gmail_poll",
    "episodic_decay",
    "episodic_sweep",
    "inner_diary_write",
    "dlq_monitor",
    "log_maintenance",
    "garden_water",
    "garden_daily",
    "hidden_state_decay",
    "hidden_state_consolidate",
    "storyline_weekly",
    "event_log_salvage",
    "memory_janitor",
    "memory_consolidation",
    "private_exchange",
    "spend_monitor",
    # Candidate-edge discovery is a silent maintenance worker.  It may write
    # bounded proposal state, but it never enters the speech/autonomy outlet.
    "event_edge_proposer",
})

RETIRED_TRIGGER_EXECUTORS: frozenset[str] = frozenset({
    "scheduler_pipeline_send",
    "manual_direct_trigger",
})

ACTIVE_TRIGGERS: frozenset[str] = frozenset({
    "letter_writer",  # SMTP delivery has no autonomy signal consumer.
    "desktop_wake",
    "phone_ambient",
    "dream_postcards",
    "heart_rate",
    "interval",
    "memory_reactivation",
    "overflow_autonomy",
    "restart",
    "schedule",
    "topic_reactivation",
})

TRIGGER_MIGRATION_STATUS: dict[str, str] = {
    **{name: "migrated" for name in MIGRATED_TRIGGERS},
    **{name: "maintenance-only" for name in MAINTENANCE_ONLY_TRIGGERS},
    **{name: "retired" for name in RETIRED_TRIGGER_EXECUTORS},
    **{name: "active" for name in ACTIVE_TRIGGERS},
}

# Producer-local labels kept for compatibility. They are aliases, not
# additional lifecycle owners; resolving them here prevents an old producer
# name from falling through to an unregistered/direct path. Migrated speech
# names stay in this table for cooldown/audit, but their legacy gather
# `_check_*` shells have been removed.
TRIGGER_ALIASES: dict[str, str] = {
    "morning": "morning_greeting",
    "night": "night_reminder",
    "weather": "weather_alert",
    "birthday": "birthday_midnight",
    "watch_hr_critical": "hr_critical",
    "watch_hr_high": "hr_high",
    "watch_sleep_end": "sleep_end",
    "weather_alert_light": "weather_alert",
    "weather_alert_heavy": "weather_alert",
}


def trigger_migration_status(name: str) -> str:
    key = str(name or "")
    canonical = TRIGGER_ALIASES.get(key, key)
    return TRIGGER_MIGRATION_STATUS.get(canonical, "unregistered")


def canonical_trigger_name(name: str) -> str:
    """Normalize a compatibility producer label to its lifecycle owner."""
    key = str(name or "")
    return TRIGGER_ALIASES.get(key, key)


@dataclass(frozen=True)
class TriggerProposal:
    trigger_name: str
    urgency: float
    topic_source: str
    requires_state: list
    bypass_state_machine: bool = False
    # Narrow opt-in for externally timed turns. This lane may bypass ordinary
    # conversation/ledger delays, but deliberately remains subject to DND.
    time_sensitive_external_turn: bool = False
    execute: Optional[ExecuteFn] = None
    char_id: str | None = None
    weekly_delivery_due: bool = False
    metadata: dict | None = None


def _shadow_cfg() -> dict:
    from core.config_loader import get_config
    return get_config().get("scheduler", {}).get("gating_shadow", {})


def is_trigger_ready(trigger_name: str, *, char_id: str | None = None) -> bool:
    from core.scheduler.loop import _is_ready

    return _is_ready(trigger_name, char_id=char_id)


def _proposal_cooldown_ready(proposal: TriggerProposal) -> bool:
    if proposal.weekly_delivery_due:
        return True
    if proposal.char_id is None:
        return is_trigger_ready(proposal.trigger_name)
    if "char_id" in inspect.signature(is_trigger_ready).parameters:
        return is_trigger_ready(proposal.trigger_name, char_id=proposal.char_id)
    return is_trigger_ready(proposal.trigger_name)


def collect_and_decide(uid: str, proposals: list[TriggerProposal]) -> Optional[TriggerProposal]:
    picked, _, _ = _decide(uid, proposals)
    return picked


def write_shadow_tick(uid: str) -> Optional[TriggerProposal]:
    cfg = _shadow_cfg()
    if not cfg.get("enabled", True):
        return None
    ctx = _build_context(uid)
    proposals = _collect_native_proposals(ctx)
    picked, reason, candidates = _decide(uid, proposals)
    if picked is not None and trigger_migration_status(picked.trigger_name) == "migrated":
        metadata = picked.metadata if isinstance(picked.metadata, dict) else {}
        char_id = str(picked.char_id or ctx.get("char_id") or "")
        if char_id and not metadata.get("observation_only"):
            try:
                from core.autonomy.signal_adapters import emit_scheduler_proposal_signal

                emit_scheduler_proposal_signal(uid, char_id, picked)
            except Exception as exc:
                logger.warning("[gating] scheduler winner signal enqueue failed: %s", exc)
    state = get_current_state(uid)
    log_path = get_paths().gating_shadow_log()
    safe_append_jsonl(
        log_path,
        {
            "ts": time.time(),
            "uid": uid,
            "state": _state_value(state),
            "candidates": candidates,
            "would_pick": picked.trigger_name if picked else None,
            "reason": reason,
        },
    )
    max_bytes = int(cfg.get("max_size_mb", 5) * 1024 * 1024)
    keep_n = int(cfg.get("keep", 3))
    rotate_jsonl_if_needed(log_path, max_bytes=max_bytes, keep_n=keep_n)
    return picked


async def run_shadow_tick(uid: str) -> Optional[TriggerProposal]:
    import asyncio
    picked = await asyncio.to_thread(write_shadow_tick, uid)
    # Migrated proposals are observability-only.  Their factual producers feed
    # the autonomy queue; executing the historical prompt callback here would
    # recreate a second path to a user-visible turn.
    if (
        picked is not None
        and picked.execute is not None
        and trigger_migration_status(picked.trigger_name) != "migrated"
    ):
        await picked.execute(dry_run=not is_live_mode())
    return picked


async def decide_and_execute_event(
    uid: str,
    proposals: list[TriggerProposal],
    *,
    dry_run: bool,
) -> tuple[Optional[TriggerProposal], str, object | None]:
    """Run an event-driven proposal through the same policy decision as tick proposals."""
    picked, reason, _ = _decide(uid, proposals)
    if picked is None or picked.execute is None:
        return picked, reason, None
    if trigger_migration_status(picked.trigger_name) == "migrated":
        metadata = picked.metadata if isinstance(picked.metadata, dict) else {}
        if metadata.get("observation_only"):
            return picked, "observation_only", None
        from core.autonomy.signal_adapters import emit_scheduler_proposal_signal
        from core.scheduler.loop import _active_char_id_or_none
        char_id = picked.char_id or _active_char_id_or_none()
        if char_id:
            emit_scheduler_proposal_signal(uid, char_id, picked)
        return picked, "queued_autonomy_signal", None
    result = await picked.execute(dry_run=dry_run)
    return picked, reason, result


def _build_context(uid: str) -> dict:
    from core.scheduler.loop import _active_char_id_or_none

    return {
        "uid": uid,
        "now_ts": time.time(),
        "char_id": _active_char_id_or_none(),
    }


def _log_proposer_failure(entry_name: str, ctx: dict, exc: Exception) -> None:
    """Log proposer failures with bounded frequency while preserving traceback context."""
    now = time.time()
    should_log = False
    with _proposer_error_log_lock:
        last = _proposer_error_last_logged.get(entry_name)
        if last is None or now - last >= _PROPOSER_ERROR_LOG_INTERVAL_SECONDS:
            _proposer_error_last_logged[entry_name] = now
            should_log = True
        if len(_proposer_error_last_logged) > 128:
            oldest = min(_proposer_error_last_logged, key=_proposer_error_last_logged.get)
            _proposer_error_last_logged.pop(oldest, None)
    if not should_log:
        return

    message = " ".join(str(exc).split())[:200]
    logger.warning(
        "[gating] proposer failed: name=%s exception=%s message=%s tick_ts=%s",
        entry_name,
        type(exc).__name__,
        message,
        ctx.get("now_ts", now),
        exc_info=True,
    )


def _collect_native_proposals(ctx: dict) -> list[TriggerProposal]:
    from core.scheduler.proposer_registry import iter_proposers

    proposals: list[TriggerProposal] = []
    for entry in iter_proposers():
        try:
            item = entry.fn(ctx)
            if item is None:
                continue
            if not isinstance(item, TriggerProposal):
                raise TypeError(
                    f"proposer returned {type(item).__name__}, expected TriggerProposal"
                )
            if item.char_id is None and ctx.get("char_id"):
                item = replace(item, char_id=str(ctx["char_id"]))
        except Exception as exc:
            _log_proposer_failure(entry.name, ctx, exc)
            continue
        proposals.append(item)
    return proposals


def _desk_busy_signal(now: Optional[float] = None) -> dict:
    """键鼠在场信号 -> 「在场但在忙」判定（工单 E3）。

    复用 presence_model.derive_presence_state 的归因，不在 gating 内另造一套：
      - PRESENT_IDLE 且 physical=present：刚聊过（2~30 分钟前）且此刻仍在键鼠操作
        -> 视为 user_active（别插话，defer 类触发器走既有 defer 队列，到龄会 force_send）
      - FOCUSED_SILENT（聊天沉默 >=30 分钟且在操作）：不拦截，长静默后的主动开口仍合适
      - 键鼠无数据 / 快照过期（桌面未开、macOS/Linux 无采集）：busy=False，
        完全按聊天信号判定（fail-closed：不因缺数据而额外放行或拦截）
    返回 dict 供候选审计落盘（gating_shadow_log）。
    """
    from core.memory import realtime_state

    current = time.time() if now is None else float(now)
    presence = realtime_state.get_presence(current)
    result: dict = {"presence": presence, "attribution": None, "busy": False}
    if presence == realtime_state.PRESENCE_UNKNOWN:
        return result
    snap = realtime_state.get()
    if snap is None:
        return result
    try:
        from core.conversation_activity import last_user_message_time
        from core.scheduler.presence_model import (
            Attribution, PhysicalPresence, derive_presence_state,
        )

        last_chat = last_user_message_time()
        state = derive_presence_state(
            idle_seconds=int(snap.get("input", {}).get("idle_seconds", 0)),
            continuous_at_desk_seconds=realtime_state.get_continuous_at_desk_seconds(),
            # 本进程尚无聊天记录 -> 视为长静默（FOCUSED_SILENT，不拦截）
            last_chat_at=last_chat if last_chat > 0 else current - 86400,
            last_proactive_at=None,
            now=current,
        )
        result["attribution"] = state.attribution.value
        result["busy"] = (
            state.physical == PhysicalPresence.PRESENT
            and state.attribution == Attribution.PRESENT_IDLE
        )
    except Exception as exc:
        logger.warning("[gating] desk presence derive failed: %s", exc)
    return result


def _decide(uid: str, proposals: list[TriggerProposal]) -> tuple[Optional[TriggerProposal], str, list[dict]]:
    # Deferred imports to avoid circular dependency (gating ↔ loop / dnd).
    from core.conversation_activity import user_active_recently
    from core.scheduler.triggers.dnd import is_dnd
    from core.autonomy.effective_state import daily_review_current

    proposals = [p for p in proposals if p.trigger_name != "daily_journal"
                 or daily_review_current((p.metadata or {}).get("review_epoch", 0))]
    state = get_current_state(uid)
    chat_active = user_active_recently()
    desk = _desk_busy_signal()
    user_active = chat_active or bool(desk["busy"])
    user_active_reason = "chat" if chat_active else ("desk_busy" if desk["busy"] else None)
    desk_audit = {**desk, "user_active_reason": user_active_reason}
    dnd_active = is_dnd(uid)

    # ── proactive=off 闸门（Brief 29 · 3.3）：活跃角色卡关闭主动发言时，拒绝全部
    # 发言类 proposal。维护型扫描（episodic_decay/inner_diary_write/garden 浇水等）
    # 不经过 gating._decide，不受影响。
    from core.character_loader import is_proactive_disabled
    if proposals and is_proactive_disabled():
        candidates = [
            _serialize_candidate(
                p, state, uid=uid, user_active=user_active, dnd_active=dnd_active,
                desk_audit=desk_audit,
            )
            for p in proposals
        ]
        return None, "proactive_off", candidates

    # ── Defer queue: handle expired items before building candidates ─────────
    # scan_expired() removes stale entries and returns names that should be
    # force-sent (bypassing active_window) or dropped (already cleaned up).
    from core.scheduler.defer_queue import enqueue_defer, release_defer, scan_expired
    force_send_names, _dropped_names = scan_expired(uid)

    candidates = [
        _serialize_candidate(
            p, state,
            uid=uid,
            user_active=user_active,
            dnd_active=dnd_active,
            force_send_names=force_send_names,
            desk_audit=desk_audit,
        )
        for p in proposals
    ]
    if not proposals:
        return None, "no_candidates", candidates

    state_allowed = [
        p for p in proposals
        if p.bypass_state_machine
        # A timely external turn may interleave with an owner conversation, but
        # does not generally bypass other scheduler states such as RESTLESS.
        or (p.time_sensitive_external_turn and _state_value(state) == TriggerState.CHATTING.value)
        or _state_value(state) in {_state_value(s) for s in p.requires_state}
    ]
    if not state_allowed:
        _record_dream_exit_gate(uid, proposals, lifecycle="blocked", reason_code="not_quiet")
        return None, "state_filtered", candidates

    # ── Active-window filter (R2-B / R2-D) ───────────────────────────────────
    # Consult POLICY_TABLE.active_window_behavior before picking a winner.
    # exempt       → always allow
    # defer        → skip this tick when user active; enqueue in defer_queue for
    #                age tracking.  When max_defer_age_secs expires with
    #                on_defer_expire="force_send", the trigger is added to
    #                force_send_names and bypasses active_window on that tick.
    # drop         → skip this tick when user active
    # unknown      → defer by default (conservative)
    if user_active:
        aw_allowed = [
            p for p in state_allowed
            if _policy_active_window_behavior(p.trigger_name) == "exempt"
            or p.time_sensitive_external_turn
            or p.trigger_name in force_send_names
        ]
        if not aw_allowed:
            # Enqueue defer-behavior proposals for age tracking.
            # drop-behavior proposals are NOT enqueued (they're intentionally
            # discarded; only defer triggers need expiry semantics).
            for p in state_allowed:
                if _policy_active_window_behavior(p.trigger_name) == "defer":
                    enqueue_defer(uid, p.trigger_name)
            _record_dream_exit_gate(uid, state_allowed, lifecycle="blocked", reason_code="not_quiet")
            return None, "active_window_filtered", candidates
        _record_dream_exit_gate(
            uid,
            [p for p in state_allowed if p not in aw_allowed],
            lifecycle="blocked",
            reason_code="not_quiet",
        )
        state_allowed = aw_allowed

    # ── DND filter (R2-B) ────────────────────────────────────────────────────
    # When the owner has set DND, only emergency-priority triggers pass.
    if dnd_active:
        dnd_allowed = [p for p in state_allowed if _policy_is_emergency(p.trigger_name)]
        if not dnd_allowed:
            _record_dream_exit_gate(uid, state_allowed, lifecycle="blocked", reason_code="dnd")
            return None, "dnd_filtered", candidates
        _record_dream_exit_gate(
            uid,
            [p for p in state_allowed if p not in dnd_allowed],
            lifecycle="blocked",
            reason_code="dnd",
        )
        state_allowed = dnd_allowed

    cooldown_allowed = [p for p in state_allowed if _proposal_cooldown_ready(p)]
    if not cooldown_allowed:
        return None, "cooldown_filtered", candidates

    # ── ProactiveLedger filter (B) ────────────────────────────────────────────
    # Single source of truth for "can this trigger speak right now": global
    # cross-trigger gap (A2 next_allowed_ts, one-time jitter sample) + daily
    # send budget (scheduler.max_daily_proactive). gating stays the decision
    # authority; the ledger is only queried here, never picks a winner itself.
    from core.scheduler.proactive_ledger import can_send as _ledger_can_send
    ledger_allowed = []
    ledger_reasons: dict[str, str] = {}
    for p in cooldown_allowed:
        priority = "emergency" if (p.time_sensitive_external_turn or p.weekly_delivery_due or _policy_ledger_exempt(p.trigger_name)) else "normal"
        allowed, reason = _ledger_can_send(p.trigger_name, priority=priority, uid=uid)
        if allowed:
            ledger_allowed.append(p)
        else:
            ledger_reasons[p.trigger_name] = reason
    if not ledger_allowed:
        dream_exit = [p for p in cooldown_allowed if p.trigger_name == "dream_exit"]
        dream_reason = ledger_reasons.get("dream_exit")
        if dream_exit:
            _record_dream_exit_gate(
                uid,
                dream_exit,
                lifecycle="blocked",
                reason_code=("budget" if dream_reason in {"daily_budget_exceeded", "unanswered_cap"} else "global_gap"),
            )
        if set(ledger_reasons.values()) == {"unanswered_cap"}:
            return None, "suppressed_unanswered_cap", candidates
        # Preserve the pre-existing "global_gap_filtered" reason string for the
        # gap case (observability/verification tooling greps for it); budget
        # exhaustion gets its own distinguishable reason.
        if set(ledger_reasons.values()) == {"daily_budget_exceeded"}:
            return None, "daily_budget_filtered", candidates
        return None, "global_gap_filtered", candidates
    cooldown_allowed = ledger_allowed

    picked = max(cooldown_allowed, key=lambda p: p.urgency)
    dream_exit = next((p for p in cooldown_allowed if p.trigger_name == "dream_exit"), None)
    if dream_exit is not None and picked is not dream_exit:
        _record_dream_exit_gate(
            uid,
            [dream_exit],
            lifecycle="blocked",
            reason_code="higher_priority_winner",
        )
    # Release from defer queue: trigger was sent (or will be sent this tick).
    release_defer(uid, picked.trigger_name)
    return picked, "picked_highest_urgency", candidates


def _record_dream_exit_gate(
    uid: str,
    proposals: list[TriggerProposal],
    *,
    lifecycle: str,
    reason_code: str = "",
) -> None:
    """Persist only the bounded admission outcome for a Dream-exit proposal."""
    dream_proposals = [item for item in proposals if item.trigger_name == "dream_exit"]
    if not dream_proposals:
        return
    try:
        from core.dream.exit_observability import record
    except Exception:
        return
    for proposal in dream_proposals:
        metadata = proposal.metadata or {}
        dream_id = str(metadata.get("dream_id") or "").strip()
        char_id = str(proposal.char_id or "")
        if not dream_id or not char_id:
            continue
        try:
            record(
                uid,
                dream_id,
                char_id=char_id,
                lifecycle=lifecycle,
                reason_code=reason_code,
            )
        except Exception as exc:
            logger.warning("[gating] dream_exit lifecycle record failed: %s", exc)


def _policy_active_window_behavior(trigger_name: str) -> str:
    """Return active_window_behavior from POLICY_TABLE, defaulting to 'defer' for unknowns."""
    from core.scheduler.policy import POLICY_TABLE
    policy = POLICY_TABLE.get(trigger_name)
    return policy.active_window_behavior if policy else "defer"


def _policy_is_emergency(trigger_name: str) -> bool:
    """Return True iff POLICY_TABLE marks trigger as emergency priority (also bypasses DND)."""
    from core.scheduler.policy import POLICY_TABLE
    policy = POLICY_TABLE.get(trigger_name)
    return policy is not None and policy.priority == "emergency"


def _policy_ledger_exempt(trigger_name: str) -> bool:
    """Return True iff the trigger is exempt from ProactiveLedger's global gap + daily budget.

    Deliberately decoupled from `_policy_is_emergency()`: emergency also bypasses DND, but
    a trigger can need "must not be crowded out by other proactive sends" without also
    needing to interrupt Do-Not-Disturb (e.g. birthday series, Brief 95 补遗审计).
    """
    from core.scheduler.policy import POLICY_TABLE
    policy = POLICY_TABLE.get(trigger_name)
    return policy is not None and (policy.priority == "emergency" or policy.ledger_exempt)


def _serialize_candidate(
    proposal: TriggerProposal,
    state: TriggerState | str,
    *,
    uid: str = "",
    user_active: bool = False,
    dnd_active: bool = False,
    force_send_names: frozenset[str] | None = None,
    desk_audit: dict | None = None,
) -> dict:
    required = [_state_value(s) for s in proposal.requires_state]
    state_allowed = (
        proposal.bypass_state_machine
        or (proposal.time_sensitive_external_turn and _state_value(state) == TriggerState.CHATTING.value)
        or _state_value(state) in set(required)
    )
    cooldown_ready = _proposal_cooldown_ready(proposal)
    aw_behavior = _policy_active_window_behavior(proposal.trigger_name)
    _force_send = proposal.trigger_name in (force_send_names or frozenset())
    aw_blocked = user_active and aw_behavior != "exempt" and not proposal.time_sensitive_external_turn and not _force_send
    dnd_blocked = dnd_active and not _policy_is_emergency(proposal.trigger_name)
    # Defer queue observability: include current deferred age if tracked.
    deferred_age_secs = None
    if uid:
        try:
            from core.scheduler.defer_queue import get_queue_snapshot as _dq_snap
            snap = {e["trigger_name"]: e for e in _dq_snap(uid)}
            entry = snap.get(proposal.trigger_name)
            if entry:
                deferred_age_secs = round(entry["age_secs"], 1)
        except Exception:
            pass
    return {
        "trigger_name": proposal.trigger_name,
        "char_id": proposal.char_id,
        "urgency": proposal.urgency,
        "topic_source": proposal.topic_source,
        "requires_state": required,
        "bypass_state_machine": proposal.bypass_state_machine,
        "time_sensitive_external_turn": proposal.time_sensitive_external_turn,
        "state_allowed": state_allowed,
        "cooldown_ready": cooldown_ready,
        "aw_behavior": aw_behavior,
        "aw_blocked": aw_blocked,
        "dnd_blocked": dnd_blocked,
        "force_send": _force_send,
        "deferred_age_secs": deferred_age_secs,
        # 工单 E3：键鼠在场信号对 user_active 的贡献（无数据时 presence=unknown、busy=False）
        "desk_presence": (desk_audit or {}).get("presence"),
        "desk_attribution": (desk_audit or {}).get("attribution"),
        "user_active_reason": (desk_audit or {}).get("user_active_reason"),
    }


def _state_value(state: TriggerState | str) -> str:
    if isinstance(state, TriggerState):
        return state.value
    return str(state)
