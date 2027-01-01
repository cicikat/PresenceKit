"""Dream sessions API responsibilities; legacy names re-exported by dream.py."""
from admin.character_dependencies import require_character_reader
from functools import partial as _bind_character_reader

from admin.routers import dream_common

from core.dream import session_control

import logging

from fastapi import APIRouter, Body, Depends, HTTPException
from admin.auth import require_scopes
from admin.routers._common import resolve_requested_char_id
from core.dream.dream_state import VALID_DREAM_MODES

router = APIRouter()
logger = logging.getLogger("admin.routers.dream")

_requested_dream_id = session_control._requested_dream_id


_set_wake_observation = session_control._set_wake_observation


@router.post("/dream/enter", summary="进入梦境")
async def dream_enter(body: dict = {}, _auth=Depends(require_scopes("activity")),
    *, read_character=Depends(require_character_reader),
):
    uid = dream_common._owner_uid()
    entry_reason = (body.get("entry_reason") or "").strip()
    dream_mode = (body.get("dream_mode") or "sandbox").strip()
    script_id = (body.get("script_id") or "").strip() or None

    if dream_mode not in VALID_DREAM_MODES:
        raise HTTPException(
            status_code=422,
            detail=f"dream_mode={dream_mode!r} 非法，有效值：{sorted(VALID_DREAM_MODES)}",
        )

    from core.dream.dream_pipeline import enter_dream

    pl = read_character()
    if pl is None:
        raise HTTPException(status_code=503, detail="pipeline not initialized")
    char_id = resolve_requested_char_id(
        body.get("char_id"), fallback=_bind_character_reader(dream_common._active_dream_char_id, read_character=read_character),
    )

    preview = body.get("preview") is True
    if preview and ("improv" in body or "fork" in body):
        raise HTTPException(422, "开局预览不执行建模组或分支操作")
    if body.get("retry_opening") and not preview:
        from core.dream import initiative, dream_state
        state = dream_state.read_state(uid)
        if not state.get("opening_pending") or body.get("dream_id") != state.get("dream_id") or char_id != state.get("char_id"):
            raise HTTPException(409, "本场开场已结束")
        initiative.start(uid, state["dream_id"], session_control.bind_view(read_character))
        return {"ok": True}
    if "improv" in body:
        from core.dream import rpg_improv
        if (dream_mode != "rpg" or char_id != pl.active_character_id
                or body.keys() - {"dream_mode", "improv", "char_id"}):
            raise HTTPException(422, "请在当前角色下单独操作模组")
        try:
            return await rpg_improv.handle(uid, char_id, body["improv"])
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    if "rpg_party" in body and (dream_mode != "rpg" or not isinstance(body["rpg_party"], dict)):
        raise HTTPException(422, "人物卡仅适用于跑团，请检查建团资料")
    if "fork" in body and "cast" in body:
        raise HTTPException(409, "分叉沿用原场景")
    if "fork" in body:
        from core.dream import branching
        if dream_mode != "sandbox" or script_id or entry_reason or char_id != pl.active_character_id:
            raise HTTPException(status_code=409, detail="dream_branch_scope_mismatch")
        try:
            return branching.fork(uid, char_id, body["fork"], pl.character,
                                  graph_version=body.get("scenario_graph_version"))
        except session_control.DreamSessionError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    result = await enter_dream(
        uid, entry_reason=entry_reason, char_id=char_id,
        dream_mode=dream_mode, script_id=script_id, view_guard=session_control.bind_view(read_character),
        **({"session_choices": body["session_choices"]} if "session_choices" in body else {}),
        **({"preview": True} if preview else {}),
        **({"graph_version": body["scenario_graph_version"]} if "scenario_graph_version" in body else {}),
        **({"party": body["rpg_party"]} if "rpg_party" in body else {}),
        **({"cast": body["cast"]} if "cast" in body else {}),
    )
    if not result.get("ok"):
        raise HTTPException(status_code=409, detail=result.get("error", "cannot enter dream"))
    if result.get("dream_id") and not preview:
        from core.dream import initiative
        import asyncio
        initiative.start(uid, result["dream_id"], session_control.bind_view(read_character))
        await asyncio.sleep(0)
    return result


@router.post("/dream/chat", summary="梦境对话（独立 pipeline）")
async def dream_chat(body: dict, _auth=Depends(require_scopes("activity")),
    *, read_character=Depends(require_character_reader),
):
    """
    Dream turn endpoint — routes to dream_pipeline, never to reality pipeline.

    conversation_lock(uid) serializes the full turn.
    Does NOT call notify_owner_turn, scheduler, or gating.
    """
    message = (body.get("message") or "").strip()
    if "pace" in body and set(body) != {"dream_id", "pace"}:
        raise HTTPException(422, "invalid pace request")
    if not message and "choice" not in body and "pace" not in body:
        raise HTTPException(status_code=422, detail="message 不能为空")

    uid = dream_common._owner_uid()

    from core.dream.dream_state import DreamStatus, read_state_checked
    current_state, state_ok = read_state_checked(uid)
    if (
        state_ok
        and current_state.get("status") == DreamStatus.DREAM_ACTIVE.value
        and current_state.get("dream_mode") == "rpg"
    ):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "RPG_ENDPOINT_REQUIRED",
                "message": "RPG Dream input must use the RPG round endpoint.",
                "retryable": False,
            },
        )

    import time
    import uuid
    started = time.perf_counter()
    msg_id = body.get("msg_id", uuid.uuid4().hex)
    if not isinstance(msg_id, str) or not msg_id:
        raise HTTPException(422, "invalid message id")
    from core.conversation_gate import conversation_lock
    from core.dream.dream_pipeline import dream_turn, HARD_EXIT_KEYWORD

    if not state_ok:
        raise HTTPException(status_code=503, detail="dream_state_unavailable")
    try:
        from core.dream.handoff import check_revision
        session_control.check_request(current_state, body)
        previous = current_state.get("last_dream_delivery") or {}
        if previous.get("msg_id") == msg_id:
            session_control.check_active_character(current_state, read_character)
            if (previous["dream_id"] != body.get("dream_id") or previous["user"] != message
                    or previous["revision"] != body.get("expected_revision")):
                raise HTTPException(409, "dream_message_conflict")
            from core.narrative_parser import parse_narrative_segments
            parsed = parse_narrative_segments(previous["reply"])
            return {"msg_id": msg_id, "dream_id": previous["dream_id"], "reply": previous["reply"],
                    "segments": parsed["segments"], "segmented_content": parsed["content"]}
        check_revision(current_state, body)
        if message.lower() != HARD_EXIT_KEYWORD or "choice" in body:
            session_control.check_active_character(current_state, read_character)
    except session_control.DreamSessionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    ingress = session_control.DreamLease.bind(uid, current_state)
    view_guard = session_control.bind_view(read_character)
    hard = message.lower() == HARD_EXIT_KEYWORD and "choice" not in body
    if hard:
        result = await dream_turn(uid, message)
    else:
        async with conversation_lock(uid):
            if not ingress.current(view_guard):
                latest, ok = read_state_checked(uid)
                if (not ok or not current_state.get("opening_pending") or not view_guard()
                        or latest.get("dream_epoch") != ingress.epoch or latest.get("status") != "DREAM_ACTIVE"
                        or (latest.get("opening_message") or {}).get("msg_id") != current_state["opening_pending"]
                        or latest.get("dream_history_cursor") or "choice" in body or "pace" in body):
                    raise HTTPException(status_code=409, detail="dream_session_mismatch")
            # ingress.current has re-read the committed version while holding the turn lock.
            if "pace" in body:
                from core.dream.scenario_pace import change
                try:
                    return change(uid, current_state, body)
                except session_control.DreamSessionError as exc:
                    raise HTTPException(exc.status_code, detail=exc.detail) from None
            if "choice" in body:
                from core.dream import scene_cards
                try:
                    message = scene_cards.claim(uid, current_state, body, read_character().active_character_id)
                except session_control.DreamSessionError as exc:
                    raise HTTPException(exc.status_code, detail=exc.detail) from None
                if not message:
                    saved = {"saved": True} if body["choice"]["id"] == "save" else {}
                    return {"dream_id": ingress.dream_id, "reply": "", "scene_card": scene_cards.card(current_state), **saved}
            timings = {"queue_ms": round((time.perf_counter() - started) * 1000)}
            result = await dream_turn(uid, message, view_guard=view_guard, msg_id=msg_id, timings=timings,
                                      request_revision=body.get("expected_revision"))

    scenario_reconcile_request = result.pop("scenario_reconcile_request", None)

    if err := result.get("error"):
        raise HTTPException(status_code=409, detail=err)

    if hard:
        return result
    state, ok = read_state_checked(uid)
    outgoing = session_control.DreamLease.bind(uid, state)
    if (not ok or outgoing.char_id != ingress.char_id or outgoing.epoch != ingress.epoch
            or outgoing.dream_id != result.get("dream_id") or not outgoing.current(view_guard)):
        raise HTTPException(status_code=409, detail="dream_session_mismatch")

    if state.get("scene_ui"):
        from core.dream import scene_cards
        result["scene_card"] = scene_cards.card(state)
    reply = result.get("reply") or ""
    _char_id = outgoing.char_id
    if reply:
        result["msg_id"] = msg_id
    result["timings"] = timings

    if scenario_reconcile_request:
        try:
            from core.dream.scenario_reconciler import schedule as _schedule_scenario_reconcile

            if scenario_reconcile_request.get("trigger") == "director":
                scenario_reconcile_request["view_guard"] = view_guard
            _schedule_scenario_reconcile(scenario_reconcile_request)
        except Exception:
            logger.debug("[dream_chat] scenario reconciler schedule failed", exc_info=True)

    # Brief 170: enqueue Reality continuation only after the final Dream reply
    # has been handed to the visible channel.  The worker itself is durable,
    # gate-aware, and never runs Dream content through the Reality prompt.
    if reply and result.get("continuation_eligible") and result.get("dream_id"):
        try:
            from core.dream.reality_continuation import enqueue as _enqueue_continuation

            _enqueue_continuation(
                uid,
                str(result["dream_id"]),
                char_id=_char_id,
            )
        except Exception:
            logger.warning("[dream_chat] Reality continuation enqueue failed", exc_info=True)

    return result


@router.post("/dream/exit", summary="强退梦境（硬出口，不可被拒）")
async def dream_exit(_auth=Depends(require_scopes("activity")), body: dict | None = None):
    """
    Hard exit — unconditional, immediate, penetrates all state.
    Cannot be disabled by config or role behavior (invariant D).
    """
    uid = dream_common._owner_uid()

    from core.dream.dream_pipeline import force_exit_dream
    if body:
        from core.dream.dream_state import read_state_checked
        state, ok = read_state_checked(uid)
        if not ok:
            raise HTTPException(status_code=503, detail="dream_state_unavailable")
        try:
            session_control.check_request(state, body)
        except session_control.DreamSessionError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return await force_exit_dream(uid)


@router.post("/dream/wake", summary="软挽留闸门（满足门控时角色挽留一次；否则直接硬退）")
async def dream_wake(body: dict = Body(default={}), _auth=Depends(require_scopes("activity")),
                     *, read_character=Depends(require_character_reader)):
    """
    Soft retention gate called when user taps the WAKE button.

    - If status != DREAM_ACTIVE, OR retention already offered this dream, OR gate
      threshold not met → falls through to force_exit_dream immediately.
    - If gate passes → sets status=DREAM_EXIT_REQUESTED, generates one retention
      sentence, returns {"retained": True, "retention_text": "...", "dream_id": "..."}.
    - LLM failure in _generate_retention_line → falls back to immediate hard exit
      (fail-open: user is never blocked from leaving).

    Invariant D preserved: /dream/exit is untouched and always succeeds.
    """
    try:
        return await session_control.wake(dream_common._owner_uid(), body,
                                          read_character=read_character if callable(read_character) else None)
    except session_control.DreamSessionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.post("/dream/resume", summary="挽留后留下（status → DREAM_ACTIVE）")
async def dream_resume(body: dict = Body(default={}), _auth=Depends(require_scopes("activity")),
                       *, read_character=Depends(require_character_reader)):
    """
    Resume after a soft retention: set status back to DREAM_ACTIVE so
    dream_turn() can continue processing messages.

    Only acts when status == DREAM_EXIT_REQUESTED; any other status is a no-op
    (idempotent, safe to call spuriously).
    """
    try:
        return await session_control.resume(dream_common._owner_uid(), body, read_character=read_character)
    except session_control.DreamSessionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

@router.get("/dream/session/options")
async def session_options(_auth=Depends(require_scopes("activity"))):
    from core.dream import session_spec as spec
    return {"options": spec.OPTIONS, "flags": sorted(spec.FLAGS), "text": sorted(spec.TEXT),
            "next_turn": sorted(spec.LIVE)}


@router.patch("/dream/session")
async def revise_session(body: dict, _auth=Depends(require_scopes("activity")),
                         *, read_character=Depends(require_character_reader)):
    from core.conversation_gate import conversation_lock
    from core.dream import dream_state, session_spec
    uid = dream_common._owner_uid()
    changes = body.get("changes")
    try:
        session_spec.validate(changes)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    fixed = changes.keys() - session_spec.LIVE
    if fixed:
        raise HTTPException(422, f"下次开局生效 {sorted(fixed)}")
    async with conversation_lock(uid):
        state = dream_state.read_state(uid)
        if state.get("status") != "DREAM_ACTIVE" or body.get("dream_id") != state.get("dream_id"):
            raise HTTPException(409, "dream_session_mismatch")
        try:
            session_control.check_active_character(state, read_character)
            session_control.check_request(state, body)
        except session_control.DreamSessionError as exc:
            raise HTTPException(exc.status_code, exc.detail) from exc
        spec = session_spec.current(state)
        if body.get("revision", spec["revision"]) != spec["revision"]:
            raise HTTPException(409, "本场选项已更改，请重新读取")
        spec["revision"] += 1
        spec["effective"].update(changes)
        spec["choices"].update(changes)
        spec["sources"].update(dict.fromkeys(changes, "next_turn"))
        if "body_view" in changes:
            spec["effective"]["boundary_level"] = changes["body_view"]
        if changes.get("release_caps") is False and state.get("body_state"):
            from core.dream.body_state import BodyState
            old = BodyState.from_dict(state["body_state"])
            state["body_state"] = BodyState(old.heat, old.sensitivity, old.tension).clamp().to_dict()
        state["session_spec"] = spec
        if not dream_state.write_state_if_version(uid, state, expected_version=state.get("state_version", 0)):
            raise HTTPException(409, "dream_session_changed")
        return {"ok": True, "session_spec": spec}
