"""Per-close checkpoints in the existing, text-free exit ledger. No send path."""
from __future__ import annotations

import asyncio
import logging
import time

from core.dream import exit_observability as obs
from core.dream.dream_state import read_state_checked, DREAM_COOLDOWN_SECONDS
from core.dream.session_control import validated_dream_id

logger = logging.getLogger(__name__)
_running: set[tuple[str, str, str]] = set()
_startup_tasks: set[asyncio.Task] = set()


def plan(mode: str) -> dict:
    names = ["summary"]
    if mode in {"mirror", "sandbox"}:
        names += ["afterglow", "impression"]
    if mode == "sandbox":
        names += ["invariants", "postcard"]
    return dict.fromkeys(names, "pending")


def _latest(uid, char_id, did):
    state, ok = read_state_checked(uid)
    return bool(ok and state.get("char_id") == char_id and state.get("last_dream_id") == did
                and state["status"] in {"REALITY_CHAT", "REALITY_AFTERGLOW"}
                and time.time() - float(state.get("last_exited_at") or 0) < DREAM_COOLDOWN_SECONDS)


async def run(uid, did, exit_type, *, char_id, dream_mode, world_id, exit_metadata):
    key = uid, char_id, did
    if key in _running:
        return
    _running.add(key)
    try:
        row = obs.get_record(did, char_id=char_id, delivery_kind=obs.DELIVERY_SCHEDULED_GREETING)
        tracked = exit_metadata is not None
        if tracked and (not row or row["uid"] != uid or not row.get("closeout")):
            logger.warning("Dream closeout receipt missing; no side effects: %s", did)
            return
        steps = row["closeout"] if tracked else plan(dream_mode)
        for step in plan(dream_mode):
            if steps.get(step) not in {"pending", "failed"}:
                continue
            if step == "afterglow" and steps["summary"] == "skipped":
                steps[step] = "skipped"
                if tracked:
                    obs.checkpoint(uid, did, char_id, steps)
                continue
            if step == "afterglow" and steps["summary"] != "done":
                continue
            if tracked and step == "afterglow" and not _latest(uid, char_id, did):
                steps[step] = "superseded"
                obs.checkpoint(uid, did, char_id, steps)
                continue
            replayable = step in {"summary", "postcard"}
            # Effects without a durable idempotency key are at most once. If a
            # process dies during them, leave an explicit non-replayable receipt.
            if tracked and not replayable:
                steps[step] = "outcome_unknown"
                if not obs.checkpoint(uid, did, char_id, steps):
                    return
            try:
                result = await _invoke(step, uid, did, exit_type, char_id, dream_mode, world_id, exit_metadata)
                if result is False:
                    steps[step] = "failed" if replayable else "outcome_unknown"
                else:
                    steps[step] = "skipped" if result == "skipped" else "done"
            except Exception as exc:
                logger.warning("Dream closeout %s failed: %s", step, type(exc).__name__)
                steps[step] = "failed" if replayable else "outcome_unknown"
            if tracked and not obs.checkpoint(uid, did, char_id, steps):
                return
    finally:
        _running.discard(key)


async def _invoke(step, uid, did, exit_type, char_id, mode, world_id, metadata):
    if step == "summary":
        from core.dream.dream_summary import generate_summary
        return await generate_summary(uid, did, exit_type, char_id=char_id, exit_metadata=metadata)
    if step == "afterglow":
        from core.dream.dream_exit_afterglow import wire_afterglow_from_summary
        return wire_afterglow_from_summary(uid, did, exit_type, char_id=char_id, mode=mode)
    if step == "impression":
        from core.dream.distill_impression import distill_impression
        extra = {"world_id": world_id} if metadata else {}
        return await distill_impression(uid, did, exit_type, char_id=char_id, mode=mode, **extra)
    if step == "invariants":
        from core.dream.invariants import observe
        return await observe(uid, did, world_id=world_id, char_id=char_id)
    if step == "postcard":
        from core.dream.postcard import generate_postcard
        return await generate_postcard(uid, did, exit_type, char_id=char_id,
                                       completion=(metadata or {}).get("completion"), exit_metadata=metadata)
    raise ValueError("invalid closeout stage")


def start_recovery_task() -> asyncio.Task | None:
    """Own the one-shot startup pass until it completes; never schedule a retry."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        logger.warning("Dream closeout recovery has no running loop")
        return None
    for task in _startup_tasks:
        if not task.done():
            return task
    task = loop.create_task(recover_pending(), name="dream-closeout-recovery")
    _startup_tasks.add(task)
    task.add_done_callback(_startup_tasks.discard)
    return task


async def recover_pending():
    try:
        return await _recover()
    except Exception as exc:
        logger.warning("Dream closeout recovery unavailable: %s", type(exc).__name__)
        return False


async def _recover():
    """Resume only the latest, recent close of this instance's owner, never old archives."""
    from core.config_loader import get_config
    uid = str(get_config().get("scheduler", {}).get("owner_id") or "")
    if not uid:
        return False
    state, ok = read_state_checked(uid)
    job = state.get("last_closeout") or {}
    did, char_id = state.get("last_dream_id"), state.get("char_id")
    if not (ok and did and char_id and job.get("dream_id") == did and job.get("char_id") == char_id
            and _latest(uid, char_id, did) and state.get("last_archive_ok")):
        return False
    validated_dream_id(did)
    row = obs.get_record(did, char_id=char_id, delivery_kind=obs.DELIVERY_SCHEDULED_GREETING)
    if not row or row["uid"] != uid or not any(s in {"pending", "failed"} for s in row["closeout"].values()):
        return False
    await run(uid, did, state["last_exit_type"], char_id=char_id, dream_mode=state["last_dream_mode"],
              world_id=job["world_id"], exit_metadata=job["metadata"])
    return True
