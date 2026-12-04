from __future__ import annotations
import asyncio
import logging
import time
from typing import Any
from core.data_paths import DEFAULT_CHAR_ID
logger = logging.getLogger(__name__)

def _facade(name: str):
    from core.dream import dream_pipeline
    return getattr(dream_pipeline, name)

async def _do_close_dream(
    uid: str,
    dream_id: str,
    exit_type: str,
    *,
    exit_mechanism: str | None = None,
    exit_initiator: str | None = None,
    exit_reason: str | None = None,
) -> dict[str, Any]:
    """Archive log, schedule summary generation, transition to REALITY_AFTERGLOW."""
    from core.dream.dream_state import (
        read_state, write_state, DreamStatus, clear_local_state,
        configured_forced_impression_rounds,
    )
    from core.dream.dream_log import archive_current, read_current
    from core.dream.dream_hud import delete_hud_state
    from core.dream.exit_contract import (
        EXIT_INITIATOR_CHARACTER,
        EXIT_INITIATOR_USER,
        EXIT_MECHANISM_CHARACTER_ACCEPT,
        EXIT_MECHANISM_USER_HARD_EXIT,
        completion_for_exit,
    )

    # A close is a single-writer transition. Repeated EXIT/WAKE calls observe
    # the durable afterglow metadata and must not archive, summarize, or mutate
    # the original close contract a second time.
    state = read_state(uid)
    current_dream_id = str(state.get("dream_id") or "").strip()
    if (
        not dream_id
        or current_dream_id != str(dream_id)
        or state.get("status") not in {
            DreamStatus.DREAM_ACTIVE.value,
            DreamStatus.DREAM_EXIT_REQUESTED.value,
            DreamStatus.DREAM_CLOSING.value,
        }
    ):
        return {
            "ok": True,
            "exited": True,
            "already_closed": True,
            "closed_now": False,
            "dream_id": str(state.get("last_dream_id") or "") or None,
            "dream_mode": state.get("last_dream_mode"),
            "exit_mechanism": state.get("last_exit_mechanism"),
            "exit_initiator": state.get("last_exit_initiator"),
            "completion": state.get("last_completion"),
            "exit_reason": state.get("last_exit_reason"),
            "assistant_turns": state.get("last_exit_assistant_turns"),
            "archive_ok": state.get("last_archive_ok"),
            "exited_at": state.get("last_exited_at"),
        }

    # Read char_id and dream_mode from dream_state before clearing volatile fields.
    # char_id is NOT in clear_local_state's key list, so it survives into REALITY_AFTERGLOW.
    # dream_mode IS in clear_local_state's key list — must be captured here before clearing.
    char_id = _facade("_state_char_id")(state, "_do_close_dream", uid, dream_id)
    dream_mode = state.get("dream_mode", "sandbox")
    scenario_injection_mode = state.get("scenario_injection_mode", "strict_stage")
    world_id = str(state.get("frozen_world") or "unknown")

    from core.dream.dream_flow import append_status_shift
    state = append_status_shift(state, "closing")

    assistant_turns = 0
    if dream_id:
        current_turns = read_current(uid, char_id=char_id)
        assistant_turns = sum(1 for turn in current_turns if turn.get("role") == "assistant")

    if exit_mechanism is None:
        if exit_type == "soft":
            exit_mechanism = EXIT_MECHANISM_CHARACTER_ACCEPT
        else:
            exit_mechanism = EXIT_MECHANISM_USER_HARD_EXIT
    if exit_initiator is None:
        exit_initiator = (
            EXIT_INITIATOR_CHARACTER
            if exit_mechanism == EXIT_MECHANISM_CHARACTER_ACCEPT
            else EXIT_INITIATOR_USER
        )
    if exit_reason is None:
        exit_reason = (
            "character_accepted"
            if exit_mechanism == EXIT_MECHANISM_CHARACTER_ACCEPT
            else "user_hard_exit"
        )
    completion = completion_for_exit(exit_mechanism, assistant_turns)
    archive_ok = True
    if dream_id:
        archive_ok = archive_current(uid, dream_id, char_id=char_id)

    if not archive_ok:
        # Keep DREAM_CLOSING and the current transcript in place.  A failed
        # archive is not a completed close; the next hard-exit attempt may retry
        # the single archive operation and no summary/afterglow writer is started.
        state["last_archive_ok"] = False
        state["last_close_attempt"] = {
            "dream_id": dream_id,
            "exit_type": exit_type,
            "exit_mechanism": exit_mechanism,
            "exit_initiator": exit_initiator,
            "exit_reason": exit_reason,
            "archive_ok": False,
            "attempted_at": time.time(),
        }
        write_state(uid, state)
        logger.error("[dream_pipeline] close held in DREAM_CLOSING after archive failure uid=%s dream_id=%s", uid, dream_id)
        return {
            "ok": False,
            "exited": False,
            "already_closed": False,
            "closed_now": False,
            "dream_id": dream_id,
            "dream_mode": dream_mode,
            "exit_mechanism": exit_mechanism,
            "exit_initiator": exit_initiator,
            "completion": completion,
            "exit_reason": exit_reason,
            "assistant_turns": assistant_turns,
            "archive_ok": False,
            "exited_at": None,
            "error": "dream_archive_failed",
        }

    exit_metadata = {
        "exit_mechanism": exit_mechanism,
        "exit_initiator": exit_initiator,
        "completion": completion,
        "exit_reason": exit_reason,
        "assistant_turns": assistant_turns,
        "archive_ok": bool(archive_ok),
        "dream_mode": dream_mode,
    }

    if dream_id:
        asyncio.create_task(
            _facade("_generate_summary_bg")(
                uid,
                dream_id,
                exit_type,
                char_id=char_id,
                dream_mode=dream_mode,
                world_id=world_id,
                exit_metadata=exit_metadata,
            )
        )

    state = clear_local_state(state)  # clears body_state + emotional_tension + scene etc.
    state["status"] = DreamStatus.REALITY_AFTERGLOW.value
    # force_exit_dream() is documented idempotent ("safe to call from any state"),
    # so a redundant hard_exit can reach here with dream_id=="" after a prior close
    # already cleared state["dream_id"]. Blindly overwriting last_dream_id with ""
    # corrupts the value dream_exit's proposer depends on (empty last_dream_id makes
    # it return None forever — this was observed for real: two status_shift entries
    # 33s apart in flow_entries, then last_dream_id=="" stuck ever after). Never let
    # an empty incoming dream_id clobber a previously-recorded one.
    state["last_dream_id"] = dream_id
    state["last_exit_type"] = exit_type
    state["last_exit_mechanism"] = exit_mechanism
    state["last_exit_initiator"] = exit_initiator
    state["last_completion"] = completion
    state["last_exit_reason"] = exit_reason
    state["last_exit_assistant_turns"] = assistant_turns
    state["last_archive_ok"] = bool(archive_ok)
    state["last_dream_mode"] = dream_mode
    if dream_mode == "scenario":
        state["last_scenario_injection_mode"] = scenario_injection_mode
    state["last_exited_at"] = time.time()
    state["forced_impression_rounds_left"] = configured_forced_impression_rounds()
    write_state(uid, state)

    if dream_id:
        try:
            from core.dream.exit_observability import record as _record_exit_lifecycle

            _record_exit_lifecycle(
                uid,
                dream_id,
                char_id=char_id,
                lifecycle="waiting_afterglow",
                reason_code="afterglow_not_ready",
            )
        except Exception as exc:
            logger.warning("[dream_pipeline] exit lifecycle seed failed uid=%s dream_id=%s: %s", uid, dream_id, exc)

    delete_hud_state(uid)
    logger.info(f"[dream_pipeline] closed dream uid={uid} exit_type={exit_type} char_id={char_id}")
    return {
        "ok": True,
        "exited": True,
        "already_closed": False,
        "closed_now": True,
        "dream_id": dream_id,
        "dream_mode": dream_mode,
        "exit_mechanism": exit_mechanism,
        "exit_initiator": exit_initiator,
        "completion": completion,
        "exit_reason": exit_reason,
        "assistant_turns": assistant_turns,
        "archive_ok": bool(archive_ok),
        "exited_at": state.get("last_exited_at"),
    }

async def _generate_summary_bg(
    uid: str,
    dream_id: str,
    exit_type: str,
    *,
    char_id: str,
    dream_mode: str = "sandbox",
    world_id: str = "unknown",
    exit_metadata: dict[str, Any] | None = None,
) -> None:
    try:
        from core.dream.dream_summary import generate_summary
        await generate_summary(
            uid,
            dream_id,
            exit_type,
            char_id=char_id,
            exit_metadata=exit_metadata,
        )
    except Exception as e:
        logger.error(f"[dream_pipeline] summary failed uid={uid}: {e}")

    # Phase 6 / Brief 90 §3: Wire afterglow residue at Dream exit (Reality-side
    # integrator, fail-closed). Scenario mode: scripted-story space must never
    # write to User Hidden State. Mirror v0.2: gate open — mode="mirror" is
    # threaded through to AfterglowResidueInput; integrate_afterglow_and_save()
    # still only ever touches sensitivity.current / embodied_ease.
    if dream_mode != "scenario":
        try:
            from core.dream.dream_exit_afterglow import wire_afterglow_from_summary
            wire_afterglow_from_summary(uid, dream_id, exit_type, char_id=char_id, mode=dream_mode)
        except Exception as e:
            logger.warning(f"[dream_pipeline] afterglow wiring failed uid={uid}: {e}")
    else:
        logger.info(
            "[dream_pipeline] %s mode — afterglow wiring skipped uid=%s dream_id=%s",
            dream_mode, uid, dream_id,
        )

    # Distill impression after summary (failure is warning-only per C7)
    # Scenario mode: must not write impression_store (feeds Reality 6g layer).
    # Mirror v0.2 (Brief 90 §1): gate open — entries are stamped mode="mirror"
    # and impression_loader gates their Reality read-back (contract ①②).
    if dream_mode != "scenario":
        try:
            from core.dream.distill_impression import distill_impression
            await distill_impression(uid, dream_id, exit_type, char_id=char_id, mode=dream_mode)
        except Exception as e:
            logger.warning(f"[dream_pipeline] distill_impression failed uid={uid}: {e}")
    else:
        logger.info(
            "[dream_pipeline] %s mode — distill_impression skipped uid=%s dream_id=%s",
            dream_mode, uid, dream_id,
        )

    # Cross-world invariant observation + postcard generation stay sandbox-only:
    # neither is part of this brief's mirror write-back contract, and both are
    # independent, never-prompt-facing archive readers unrelated to impression_loader.
    if dream_mode == "sandbox":
        try:
            from core.dream.invariants import observe
            await observe(uid, dream_id, world_id=world_id, char_id=char_id)
        except Exception as e:
            logger.warning(f"[dream_pipeline] invariant observation failed uid={uid}: {e}")
        try:
            from core.dream.postcard import generate_postcard
            await generate_postcard(
                uid,
                dream_id,
                exit_type,
                char_id=char_id,
                completion=(exit_metadata or {}).get("completion"),
                exit_metadata=exit_metadata,
            )
        except Exception as e:
            logger.warning(f"[dream_pipeline] postcard generation failed uid={uid}: {e}")
