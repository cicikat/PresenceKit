"""
Dream session pipeline — fully isolated from core/pipeline.py.

Isolation contract (BY CONSTRUCTION):
- Never calls mood_state.update / detect_emotion / yandere check
- Never calls capture_turn / summarize_to_midterm / reflect_to_episodic
- Never writes author_note_extra
- Never calls notify_owner_turn
- Never calls any scheduler / gating / proposer
- Only reads the frozen context_snapshot; never calls fetch_context / retrieve /
  user_identity.load / mood_state.get during a dream turn
- Only writes to current_dream.jsonl via dream_log
- body_state is dream-local: tracker runs after LLM, result stored for next turn;
  ★ never writes reality mood_state (invariant)
"""

import asyncio
import json
import logging
import re
import time
from dataclasses import replace
from typing import Any

from core.data_paths import DEFAULT_CHAR_ID

logger = logging.getLogger(__name__)

HARD_EXIT_KEYWORD = "/stop"

# ── Soft retention gate thresholds (adjustable module constants) ──────────────
# Immersion proxy: minimum valid dream turns in current session
RETAIN_MIN_TURNS = 3
# Emotional intensity thresholds
RETAIN_TENSION_MIN: float = 0.55   # yexuan emotional_tension (0–1)
RETAIN_HEAT_MIN: float = 55.0      # body_state.heat (0–100)

# ── scenario_control block parser (v0.6) ──────────────────────────────────────

_SCENARIO_CONTROL_RE = re.compile(
    r"<scenario_control>\s*(.*?)\s*</scenario_control>",
    re.DOTALL,
)
_VALID_PROGRESS_SIGNALS: frozenset[str] = frozenset({"not_close", "approaching", "satisfied"})
_NATURAL_PROGRESS_SIGNALS = {
    "未接近": "not_close",
    "正在接近": "approaching",
    "已经满足": "satisfied",
}
_SCENARIO_CONTROL_V2 = 2


from core.dream.dream_scenario_control import (
    _bucket_for_scenario, _scenario_bucket_rank, _parse_scenario_control,
    _extract_scenario_control, _dedupe_control_items, _normalize_scenario_control,
    _adjudicate_scenario_progress,
)
from core.dream.dream_lifecycle import (
    force_exit_dream, _force_exit_rpg_dream, enter_dream, _do_close_dream,
    _generate_summary_bg, _should_retain, _generate_retention_line, _ensure_dream_id,
    _looks_like_exit_request, _load_preset_text, _load_presets_text,
)

def _state_char_id(state: dict, handler: str, uid: str = "", dream_id: str = "") -> str:
    """Read char_id from dream_state dict. WARN + fallback on missing (legacy sessions)."""
    char_id = state.get("char_id")
    if char_id:
        return str(char_id)
    logger.warning(
        "[dream_pipeline] legacy dream_state missing char_id — "
        "uid=%s dream_id=%s handler=%s fallback=%s",
        uid, dream_id, handler, DEFAULT_CHAR_ID,
    )
    return DEFAULT_CHAR_ID


async def dream_turn(
    uid: str,
    user_msg: str,
) -> dict[str, Any]:
    """
    Process one dream conversation turn.

    Returns:
      {
        "reply":         str,
        "exit_accepted": bool,
        "force_exited":  bool,
        "error":         str,
      }
    """
    from core.dream.dream_state import read_state, write_state, DreamStatus

    state = read_state(uid)
    status = state.get("status")
    if state.get("dream_mode") == "rpg":
        return {
            "reply": "",
            "exit_accepted": False,
            "force_exited": False,
            "error": "RPG_ENDPOINT_REQUIRED",
        }
    if status not in (
        DreamStatus.DREAM_ACTIVE.value,
        DreamStatus.DREAM_EXIT_REQUESTED.value,
        DreamStatus.DREAM_CLOSING.value,
    ):
        return {
            "reply": "",
            "exit_accepted": False,
            "force_exited": False,
            "error": "not_in_dream",
        }

    # ── Hard exit pre-LLM intercept ───────────────────────────────────────────
    if user_msg.strip().lower() == HARD_EXIT_KEYWORD:
        close_result = await force_exit_dream(uid)
        return {
            "reply": "（梦境已关闭）",
            "exit_accepted": False,
            "force_exited": True,
            "dream_id": close_result.get("dream_id"),
            "already_closed": bool(close_result.get("already_closed")),
        }

    dream_id = state.get("dream_id") or _ensure_dream_id(uid, state)
    char_id = _state_char_id(state, "dream_turn", uid, dream_id)

    from core.dream.dream_state import get_local_state
    local_state = get_local_state(state)
    context_snapshot = state.get("context_snapshot", {})

    from core.dream.dream_log import append_turn, read_current
    dream_history = read_current(uid, char_id=char_id)
    _dream_turn_index = sum(1 for t in dream_history if t.get("role") == "assistant")

    # Load settings (lorebook + boundary_level + reality_context_full_turns)
    from core.dream.dream_settings import load as _load_settings
    settings = _load_settings(uid, char_id=char_id)
    _reality_context_full_turns = int(settings.get("reality_context_full_turns", 3))
    # The setting is only a next-session preference.  An active Scenario uses
    # the value frozen by enter_dream; legacy state without the field is strict.
    scenario_injection_mode = state.get(
        "scenario_injection_mode", settings.get("scenario_injection_mode", "strict_stage")
    )
    if scenario_injection_mode not in {"strict_stage", "full_script"}:
        scenario_injection_mode = "strict_stage"

    # Dream-local lorebook matching — pure function, separate from reality lorebook (C4)
    lore_entries: list[str] = []
    if settings.get("enable_dream_lorebook", True):
        try:
            from core.dream.world_loader import load_dream_lore_entries, match_dream_lore
            _dream_lore = load_dream_lore_entries(state.get("frozen_world", "reality_derived"))
            if _dream_lore:
                lore_entries = match_dream_lore(_dream_lore, user_msg, dream_history)
        except Exception as e:
            logger.debug(f"[dream_pipeline] dream lorebook match skipped: {e}")

    jailbreak_presets = settings.get("jailbreak_presets") or [settings.get("jailbreak_preset", "default")]
    jailbreak_text, jailbreak_preset_status = _load_presets_text(jailbreak_presets)

    from core.pipeline_registry import get as _get_pipeline2
    _pl2 = _get_pipeline2()
    if _pl2 is None:
        return {
            "reply": "",
            "exit_accepted": False,
            "force_exited": False,
            "error": "pipeline_not_initialized",
        }
    character = _pl2.character_state.character
    if (_pl2.character_state.current_character_id() if _pl2 else char_id) != char_id:
        from core.character_loader import load as load_character
        character = load_character(char_id)

    # ── Body state: build D5/D7 projection for THIS turn's prompt ────────────
    from core.dream.body_state import BodyState
    from core.dream.body_projection import project_body_for_yexuan, BoundaryLevel

    current_body = BodyState.from_dict(local_state.get("body_state"))
    current_yexuan_tension = float(local_state.get("emotional_tension") or 0.0)
    boundary_level = settings.get("boundary_level", BoundaryLevel.body_perceptible.value)

    lucid_mode = settings.get("lucid_mode", "lucid_shared")

    if boundary_level == BoundaryLevel.threshold_break.value:
        from core.dream.body_state import apply_threshold_break as _apply_tb
        current_body = _apply_tb(current_body)

    projection = project_body_for_yexuan(current_body, boundary_level, current_yexuan_tension)

    # If user is requesting a soft exit, append a redundant local-turn hint.
    # The authoritative contract also lives in dream_prompt's D8 layer so the
    # model sees it even when this message is transformed by a provider.
    is_exit_request = _looks_like_exit_request(user_msg)
    user_msg_for_llm = user_msg
    if is_exit_request:
        user_msg_for_llm = (
            f"{user_msg}\n\n"
            "[系统提示：若接受用户离开，请按 Dream prompt 中的严格 dream_control JSON 协议输出；"
            "若不接受则输出 stay 控制块。不要用自然语言替代控制块。]"
        )

    from core.dream.dream_prompt import build_dream_prompt
    _dream_capture_data: dict = {}
    scenario_prompt_core: dict[str, Any] | None = None
    scenario_recovery_injected = False
    scenario_reconcile_request: dict[str, Any] | None = None
    if state.get("scenario_core"):
        scenario_prompt_core = {
            **state["scenario_core"],
            "_arc_mode": settings.get("scenario_arc_mode", "linear"),
            "_tension_bucket": _bucket_for_scenario(current_yexuan_tension),
        }
        scenario_recovery_injected = bool(
            state.get("dream_mode") == "scenario"
            and state["scenario_core"].get("recovery_pending")
        )

    def _dream_capture_hook(data: dict) -> None:
        _dream_capture_data.update(data)

    messages = build_dream_prompt(
        character=character,
        user_id=uid,
        user_message=user_msg_for_llm,
        context_snapshot=context_snapshot,
        dream_history=dream_history,
        local_state=local_state,
        lore_entries=lore_entries,
        jailbreak_text=jailbreak_text,
        jailbreak_preset_name=",".join(jailbreak_presets),
        jailbreak_preset_status=jailbreak_preset_status,
        body_projection_text=projection["d5_text"],
        yexuan_tension=current_yexuan_tension,
        world_id=state.get("frozen_world", "reality_derived"),
        lucid_mode=lucid_mode,
        dream_mode=state.get("dream_mode", "sandbox"),
        scenario_core=scenario_prompt_core,
        mirror_core=state.get("mirror_core"),
        _capture_hook=_dream_capture_hook,
        dream_turn=_dream_turn_index,
        reality_context_full_turns=_reality_context_full_turns,
        scenario_injection_mode=scenario_injection_mode,
    )

    # Call LLM — zero reality side-effects
    from core import llm_client
    reply = await llm_client.chat(messages, call_category="chat", char_id=char_id)

    # ── Dream prompt capture (admin panel observer) ───────────────────────────
    if _dream_capture_data:
        try:
            from core.observe.dream_capture import capture_dream as _cap_dream
            _dream_capture_data["user_message"] = user_msg
            _dream_capture_data["dream_id"] = dream_id
            _cap_dream(uid, _dream_capture_data)
            from core.observe.dream_capture import update_dream_llm_output as _upd_dream
            _upd_dream(uid, reply)
        except Exception as _dc_exc:
            logger.debug("[dream_pipeline] dream capture failed: %s", _dc_exc)

    # Strip machine control blocks BEFORE anything else sees the reply.
    # Neither visible prose nor legacy marker text can close a Dream.
    from core.dream.exit_contract import (
        CONTROL_ABSENT,
        CONTROL_INVALID,
        CONTROL_DECLINED,
        DREAM_CONTROL_ACCEPT,
        CONTROL_MISSING,
        EXIT_REASON_CONTROL_INVALID,
        EXIT_REASON_CONTROL_MISSING,
        parse_dream_control,
        public_control_observation,
    )
    exit_control = parse_dream_control(reply)
    reply = exit_control.visible_reply

    # ── v0.6: strip scenario_control block BEFORE anything else sees the reply ─
    # parsed_control is None when block is absent or invalid (fail-soft).
    # visible reply (control block removed) is used for dream log + return value.
    parsed_control: dict | None = None
    scenario_control_status = "missing"
    if state.get("dream_mode") == "scenario":
        reply, parsed_control, scenario_control_status = _parse_scenario_control(reply)

    # Detect soft exit acceptance only from the structured control contract.
    exit_accepted = is_exit_request and exit_control.decision == DREAM_CONTROL_ACCEPT
    if is_exit_request and exit_control.status in {CONTROL_ABSENT, CONTROL_INVALID}:
        state = read_state(uid)
        observation_status = CONTROL_MISSING if exit_control.status == CONTROL_ABSENT else CONTROL_INVALID
        observation_reason = (
            EXIT_REASON_CONTROL_MISSING
            if exit_control.status == CONTROL_ABSENT
            else EXIT_REASON_CONTROL_INVALID
        )
        state["last_exit_observation"] = public_control_observation(
            status=observation_status,
            reason=observation_reason,
            dream_id=dream_id,
            ts=time.time(),
        )
        write_state(uid, state)
        logger.warning(
            "[dream_pipeline] exit control %s uid=%s dream_id=%s",
            observation_status, uid, dream_id,
        )

    # ── Body tracker: update body_state + yexuan_tension AFTER reply ─────────
    # Runs post-LLM so the character never sees raw numbers (by construction).
    from core.dream.body_tracker import analyze_turn as _analyze_body
    new_body = _analyze_body(user_msg, reply, current_body)
    new_projection = project_body_for_yexuan(new_body, boundary_level, current_yexuan_tension)

    # ── Write to dream log (never to any reality store) ──────────────────────
    append_turn(uid, dream_id, "user", user_msg, char_id=char_id)
    append_turn(uid, dream_id, "assistant", reply, char_id=char_id)

    # ── Persist updated dream-local state ────────────────────────────────────
    from core.dream.dream_state import patch_local_state
    state = read_state(uid)
    _prev_flow_state = state
    state = patch_local_state(
        state,
        emotional_tension=new_projection["yexuan_tension"],
        body_state=new_body.to_dict(),
    )
    from core.dream.dream_flow import generate_flow_entries, apply_flow_entries
    state = apply_flow_entries(state, generate_flow_entries(_prev_flow_state, state))
    # Scenario progression update (stage turns + deterministic Brief 166 decision)
    if state.get("dream_mode") == "scenario" and state.get("scenario_core"):
        from core.dream.scenario_core import ScenarioCore
        from core.dream.scenario_loader import get_next_stage, get_stage, load_script

        sc = ScenarioCore.from_dict(state["scenario_core"])
        _scenario_stage_before = sc.current_stage_id
        # _did_advance: True when stage transition or completion fires this turn.
        # The transitioning turn belongs to the OLD stage, so the NEW stage must
        # start at stage_turns=0 — we skip increment_stage_turns() on transition turns.
        _did_advance = False
        decision: dict[str, Any]
        current_stage = None
        next_stage = None
        try:
            script = load_script(sc.script_id)
            current_stage = get_stage(script, sc.current_stage_id)
            next_stage = get_next_stage(script, sc.current_stage_id)
            normalized = _normalize_scenario_control(
                parsed_control,
                current_stage,
                parse_status=scenario_control_status,
            )
            decision = _adjudicate_scenario_progress(
                normalized,
                current_stage=current_stage,
                next_stage=next_stage,
                ending_state=sc.ending_state,
                scenario_arc_mode=str(settings.get("scenario_arc_mode", "linear")),
                current_bucket=_bucket_for_scenario(current_yexuan_tension),
            )
        except Exception as _tr_exc:
            logger.warning("[dream_pipeline] scenario progress adjudication failed: %s", _tr_exc)
            normalized = _normalize_scenario_control(
                parsed_control,
                None,
                parse_status="invalid" if scenario_control_status == "valid" else scenario_control_status,
            )
            decision = {
                "advance_to": None,
                "disposition": "control_invalid",
                "blocked_reason": "stage_lookup_failed",
            }

        # A recovery cue is a one-shot input.  Consume the prior cue before
        # applying this turn's new observation; a newly blocked event below
        # may set it again for the following turn.
        if scenario_recovery_injected:
            sc = replace(sc, recovery_pending=False)

        if normalized["status"] == "valid":
            sc = sc.with_progress_signal(
                normalized["progress_signal"],
                normalized["matched_exit_signs"],
                normalized["blocked_events"],
            )
            # A model-reported satisfied without a current-stage hit is not a
            # compatibility streak either; it must never become a latent gate.
            if decision["disposition"] == "satisfied_without_valid_exit_sign":
                sc = replace(sc, satisfied_streak=0)
        else:
            sc = replace(
                sc,
                last_progress_signal=None,
                last_matched_exit_signs=[],
                last_blocked_events=[],
                satisfied_streak=0,
            )

        observation = {
            "last_control_status": normalized.get("status"),
            "last_control_version": normalized.get("control_version"),
            "last_valid_exit_sign_count": int(normalized.get("valid_exit_sign_count", 0)),
            "last_unknown_exit_sign_count": int(normalized.get("unknown_exit_sign_count", 0)),
            "last_unknown_blocked_event_count": int(normalized.get("unknown_blocked_event_count", 0)),
            "advance_disposition": decision["disposition"],
            "advance_blocked_reason": decision.get("blocked_reason"),
            "advance_blocked_current_bucket": decision.get("blocked_current_bucket"),
            "advance_blocked_target_bucket": decision.get("blocked_target_bucket"),
        }
        observation["last_matched_exit_ids"] = list(normalized.get("matched_exit_ids") or [])
        observation["last_blocked_ids"] = list(normalized.get("blocked_ids") or [])
        if decision["disposition"] in {"advanced", "completed"}:
            next_stall_turns = 0
        elif decision["disposition"] == "approaching":
            next_stall_turns = max(0, sc.stall_turns - 1)
        else:
            next_stall_turns = sc.stall_turns + 1
        observation["stall_turns"] = next_stall_turns
        observation["recovery_pending"] = bool(
            normalized["status"] == "valid" and normalized.get("blocked_events")
        )
        if decision.get("advance_to"):
            prior_signal = sc.last_progress_signal
            sc = sc.advance_to_stage(decision["advance_to"])
            # Keep the just-adjudicated observation visible after the stage
            # reset; recovery/stage-local state is still cleared by the method.
            sc = replace(
                sc,
                last_progress_signal=prior_signal,
                **observation,
            )
            _did_advance = True
            logger.info(
                "[dream_pipeline] stage advance uid=%s %s→%s",
                uid, sc.script_id, decision["advance_to"],
            )
        elif decision["disposition"] == "completed" and sc.ending_state != "completed":
            sc = replace(sc.mark_completed(), **observation)
            _did_advance = True
            logger.info("[dream_pipeline] scenario completed uid=%s script=%s", uid, sc.script_id)
        else:
            sc = replace(sc, **observation)
        if not _did_advance:
            sc = sc.increment_stage_turns()
        state["scenario_core"] = sc.to_dict()
        try:
            from core.dream.scenario_progress_audit import record as _record_scenario_progress

            _record_scenario_progress(
                dream_id,
                char_id=char_id,
                turn_index=_dream_turn_index,
                current_stage_id=sc.current_stage_id,
                control_status=normalized.get("status"),
                control_version=normalized.get("control_version"),
                matched_exit_ids=normalized.get("matched_exit_ids"),
                blocked_ids=normalized.get("blocked_ids"),
                valid_exit_sign_count=normalized.get("valid_exit_sign_count", 0),
                unknown_exit_sign_count=normalized.get("unknown_exit_sign_count", 0),
                unknown_blocked_event_count=normalized.get("unknown_blocked_event_count", 0),
                disposition=decision.get("disposition", "control_invalid"),
                detail_reason=decision.get("blocked_reason") or "",
                from_stage_id=_scenario_stage_before if decision.get("advance_to") else "",
                to_stage_id=decision.get("advance_to") or "",
                stall_turns=sc.stall_turns,
                recovery_pending=sc.recovery_pending,
            )
        except Exception as _audit_exc:
            logger.warning("[dream_pipeline] scenario progress audit failed: %s", _audit_exc)
        if not _did_advance and next_stage is not None and not exit_accepted:
            try:
                from core.dream.scenario_reconciler import stall_threshold

                trigger = ""
                if normalized.get("status") == "missing":
                    trigger = "control_missing"
                elif normalized.get("status") == "invalid":
                    trigger = "control_invalid"
                elif sc.stall_turns >= stall_threshold():
                    trigger = "stalled"
                elif (
                    scenario_injection_mode == "full_script"
                    and normalized.get("status") == "valid"
                    and not normalized.get("matched_exit_ids")
                ):
                    trigger = "full_script_sync"
                if trigger:
                    dialogue = [
                        {
                            "role": item.get("role"),
                            "text": str(item.get("content") or item.get("text") or "")[:900],
                        }
                        for item in dream_history[-5:]
                        if isinstance(item, dict)
                    ]
                    dialogue.extend([
                        {"role": "user", "text": user_msg[:900]},
                        {"role": "assistant", "text": reply[:900]},
                    ])
                    scenario_reconcile_request = {
                        "uid": uid,
                        "dream_id": dream_id,
                        "char_id": char_id,
                        "turn_index": _dream_turn_index,
                        "assistant_turn_id": f"{dream_id}:assistant:{_dream_turn_index + 1}",
                        "state_version": 0,
                        "from_stage_id": _scenario_stage_before,
                        "current_stage": current_stage if isinstance(current_stage, dict) else {},
                        "next_stage": next_stage if isinstance(next_stage, dict) else {},
                        "completion_signals": [
                            str(normalized.get("progress_signal") or ""),
                            *[str(item) for item in (normalized.get("matched_exit_ids") or [])[:8]],
                        ],
                        "dialogue": dialogue[-7:],
                        "trigger": trigger,
                    }
            except Exception:
                logger.debug("[dream_pipeline] scenario reconciler request build failed", exc_info=True)
    assistant_turn_id = f"{dream_id}:assistant:{_dream_turn_index + 1}"
    if state.get("dream_mode") == "scenario":
        state["last_assistant_turn_id"] = assistant_turn_id
    write_state(uid, state)
    if scenario_reconcile_request is not None:
        scenario_reconcile_request["state_version"] = int(state.get("state_version") or 0)

    # Transition to DREAM_CLOSING if soft exit was accepted
    if exit_accepted:
        state = read_state(uid)
        state["status"] = DreamStatus.DREAM_CLOSING.value
        write_state(uid, state)
        close_result = await _do_close_dream(uid, dream_id, exit_type="soft")
        # char_id is stored in dream_state; _do_close_dream reads it from there
    else:
        close_result = {"already_closed": False, "closed_now": False}

    from core.narrative_parser import parse_narrative_segments as _parse_segs
    _parsed = _parse_segs(reply)

    return {
        "reply": reply,
        "exit_accepted": exit_accepted,
        "force_exited": False,
        "dream_id": dream_id,
        "already_closed": bool(close_result.get("already_closed")),
        "continuation_eligible": bool(exit_accepted and close_result.get("closed_now")),
        "segments": _parsed["segments"],
        "segmented_content": _parsed["content"],
        "scenario_reconcile_request": scenario_reconcile_request,
    }
