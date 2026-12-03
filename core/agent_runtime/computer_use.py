"""Single-owner Windows task transport and session-scoped vision grants."""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Callable
from uuid import uuid4

from core import config_loader, image_presets, pipeline_registry
from core.agent_runtime import task_manager
from core.agent_runtime.models import CausationRef, TaskLease, TaskPrincipal
from core.agent_runtime.computer_use_models import Device, Delivery, Run
from core.agent_runtime.computer_use_prompts import (
    waiting_user_prompt, role_prompt, role_receipt, TOOL_NAMES, SESSION_TOOL_NAMES, OWNER_TOOL_NAMES,
)
from core.agent_runtime.computer_use_vision import _vision_targets, _vision_projection
from core.agent_runtime.computer_use_projection import enabled, vision_timeouts
from core.agent_runtime.computer_use_planner import (
    _ACTION_GUIDE, _WINDOW_GUIDE, _plan, _plan_agent_worker, _planner_json,
)

CAPABILITY = "computer_use"
MAX_STEPS = 32
TASK_TTL = 180
SESSION_OUTPUT_TOKENS = 768
HEARTBEAT_TTL = 5.0
STEP_TTL = 22.0
CLOUD_STEP_TTL = 35.0
VISION_TIMEOUT_DEFAULTS = {"local": 18, "cloud": 25}
READ_ONLY_ACTIONS = frozenset({"observe", "wait", "verify_visual", "list_windows"})
INSTANCE = uuid4().hex
_loaded_role_reader: Callable[[], str | None] | None = None

def configure_runtime(*, loaded_role_reader: Callable[[], str | None] | None) -> None:
    """Bind the live CharacterSession identity before computer-use admission."""
    global _loaded_role_reader
    _loaded_role_reader = loaded_role_reader

_device: Device | None = None
_run: Run | None = None
_last: dict[str, Any] = {}
_retired: dict[str, float] = {}

def principal() -> TaskPrincipal | None:
    owner = str(config_loader.get_config().get("scheduler", {}).get("owner_id") or "")
    if not owner:
        return None
    if not callable(_loaded_role_reader):
        return None
    try:
        char = _loaded_role_reader()
    except Exception:
        return None
    if not isinstance(char, str) or not char:
        return None
    return TaskPrincipal.reality(owner, char)

def owner_scope(uid: str | None, char_id: str | None) -> bool:
    from core.dream.dream_state import DreamGuardStatus, get_reality_guard_status

    actor = principal()
    return bool(actor and actor.uid == str(uid) and actor.char_id == char_id
                and get_reality_guard_status(actor.uid) == DreamGuardStatus.ALLOW)

def _permitted(actor: TaskPrincipal) -> bool:
    from core.self_management.policy import tool_allowed

    tools = config_loader.get_config().get("tools", {})
    gate = tools.get("computer_use_start", True)
    gate = gate.get("enabled", True) if isinstance(gate, dict) else gate
    return (enabled() and owner_scope(actor.uid, actor.char_id) and bool(gate)
            and tool_allowed(actor.uid, actor.char_id, "computer_use_start"))

def _device_valid(device: Device, now: float) -> bool:
    return device.expires > now and device.heartbeat + HEARTBEAT_TTL > now and _permitted(device.principal)

def _close_device(reason: str) -> None:
    global _device
    if _device is not None:
        _retired[_device.session_id] = _device.expires
        _device = None
    if _run is not None:
        _finish(_run, "canceled", reason)

def _finish(run: Run, status: str, reason: str) -> None:
    global _run, _last
    if _run is not run:
        return
    delivery = run.delivery
    if status != "succeeded" and delivery is not None and delivery.dispatched:
        if delivery.step["action"]["kind"] not in READ_ONLY_ACTIONS and (
            not delivery.receipt.done() or delivery.receipt.cancelled()
            or delivery.receipt.result().get("reason") == "outcome_unknown"
        ):
            status = "outcome_unknown"
    _run = None
    _last = {"task_id": run.lease.task_id, "state": status, "last_error": None if status == "succeeded" else reason,
             "steps": run.steps, "actions": run.actions,
             "average_step_ms": round(run.total_ms / run.steps) if run.steps else 0,
             "last_vision": run.last_vision}
    if run.delivery is not None and not run.delivery.receipt.done():
        run.delivery.receipt.cancel()
    if run.worker is not None and run.worker is not asyncio.current_task():
        run.worker.cancel()

    actor = run.device.principal
    metadata = {"outcome_code": reason, "counters": {"steps": run.steps, "actions": run.actions}}
    try:
        if status == "succeeded":
            task_manager.complete_task(actor, run.lease, result_metadata=metadata)
        elif status == "outcome_unknown":
            task_manager.unknown_task(actor, run.lease, error_code=reason)
        elif status == "canceled":
            task_manager.request_cancel(actor, run.lease.task_id, reason_code=reason)
            task_manager.acknowledge_cancel(actor, run.lease)
        else:
            task_manager.fail_task(actor, run.lease, error_code=reason, result_metadata=metadata)
    except task_manager.TaskManagerError:
        # A manager cancellation/expiry can win the race. Its durable state is authoritative.
        if run.completed is not None:
            status, reason = "outcome_unknown", "child_lease_lost"
    if run.completed is not None and not run.completed.done():
        run.completed.set_result({
            "task_id": run.lease.task_id, "state": status, "reason": reason,
            "steps": run.steps, "actions": run.actions, "evidence": run.evidence,
            "acknowledged_actions": run.acknowledged_actions,
            "last_input": run.last_input, "verification_attempted": run.verification_attempted,
        })

def _refresh(now: float) -> None:
    if _device is not None and not _device_valid(_device, now):
        reason = "device_offline" if _device.heartbeat + HEARTBEAT_TTL <= now else "authorization_ended"
        _close_device(reason)
    if (_device is not None and _device.cloud_route
            and _device.cloud_route != image_presets.computer_use_route()):
        _close_device("cloud_vision_route_changed")
    if _run is not None:
        receipt = task_manager.get_task(_run.device.principal, _run.lease.task_id)
        if (receipt.get("cancel_requested") or receipt["status"] != "running"
                or (_run.parent_allowed is not None and not _run.parent_allowed())):
            _finish(_run, "canceled", "task_ended")
        elif _run.deadline <= now:
            _finish(_run, "failed", "task_timeout")
        elif _run.delivery is not None and _run.delivery.expires <= now:
            _finish(_run, "failed", "step_timeout")

def poll(identity: str, body) -> dict:
    global _device
    now = time.monotonic()
    _refresh(now)
    actor = principal()
    if body.server_epoch and body.server_epoch != INSTANCE:
        return {"accepted": False, "reason": "server_restarted", "server_epoch": INSTANCE}
    if _device is not None and _device.session_id == body.session_id:
        if _device.identity != identity or _device.device_id != body.device_id:
            return {"accepted": False, "reason": "identity_mismatch", "server_epoch": INSTANCE}
        if (body.state == "closed" or _device.scope != body.scope
                or _device.principal.char_id != body.char_id
                or _device.switch_authorization != body.switch_authorization
                or _device.cloud_vision != body.cloud_vision):
            if body.state == "closed" and body.stop_agent and body.server_epoch == INSTANCE:
                from core.agent_runtime import agent_sessions

                agent_sessions.stop_device(_device)
            _close_device("authorization_ended")
            return {"accepted": False, "reason": "authorization_ended", "server_epoch": INSTANCE}
        _device.heartbeat = now
        _device.state = body.state
        reported_expiry = now + body.remaining_ms / 1000
        _device.expires = reported_expiry if _device.switch_authorization else min(_device.expires, reported_expiry)
        if _run and _run.delivery and _run.delivery.dispatched and (
            body.state == "paused" or not body.focus_ready
        ):
            _run.delivery.vision_revoked = True
    else:
        for session_id, expires in tuple(_retired.items()):
            if expires <= now:
                _retired.pop(session_id, None)
        if (actor is None or not _permitted(actor) or actor.char_id != body.char_id
                or body.state != "ready" or body.remaining_ms <= 0 or body.server_epoch
                or body.session_id in _retired or len(_retired) >= 128 or _device is not None):
            return {"accepted": False, "reason": "session_unavailable", "server_epoch": INSTANCE}
        route = image_presets.computer_use_route() if body.cloud_vision else {}
        cloud_route = route if image_presets.computer_use_transport(route.get("config"))[0] == "cloud_proxy" else {}
        _device = Device(identity, body.device_id, body.session_id, actor,
                         body.scope, now + body.remaining_ms / 1000, now,
                         cloud_vision=body.cloud_vision, cloud_route=cloud_route,
                         switch_authorization=body.switch_authorization and body.scope == "desktop")

    _refresh(now)
    if _device is None:
        return {"accepted": False, "reason": "authorization_ended", "server_epoch": INSTANCE}
    _device.focus_ready = body.focus_ready
    _device.visual_verify = body.visual_verify
    response = {"accepted": True, "server_epoch": INSTANCE,
                "task_id": _run.lease.task_id if _run else None, "step": None,
                "visual_verify_supported": True}
    if _device.agent_task_id:
        from core.agent_runtime import agent_sessions

        response["agent_cue"] = agent_sessions.device_cue(_device)
    delivery = _run.delivery if _run else None
    if delivery and not delivery.dispatched and _device.state != "paused" and (
        body.focus_ready or (_device.switch_authorization and
                             delivery.step["action"]["kind"] in {"list_windows", "focus_window"})
    ):
        delivery.dispatched = True
        vision = None
        if _vision_targets(delivery.step["action"]) or delivery.step["action"]["kind"] == "verify_visual":
            vision, delivery.vision_error = _vision_projection(_device)
            delivery.cloud_dispatched = bool(vision and vision.get("mode") == "cloud_proxy")
            if vision and delivery.vision_error is None:
                mode = "cloud" if delivery.cloud_dispatched else "local"
                delivery.vision_timeout_ms = 1000 * vision_timeouts()[f"{mode}_vision_timeout_s"]
                response["vision_timeout_ms"] = delivery.vision_timeout_ms
        response.update(step=delivery.step, nonce=delivery.nonce,
                        expires_in_ms=max(1, int((delivery.expires - now) * 1000)),
                        vision=vision)
    return response

def _matching_delivery(identity: str, body) -> tuple[Run, Delivery] | None:
    run = _run
    if run is None or run.delivery is None:
        return None
    device, delivery = run.device, run.delivery
    if ((identity, body.device_id, body.session_id, body.task_id, body.seq, body.nonce)
            != (device.identity, device.device_id, device.session_id, run.lease.task_id, delivery.seq, delivery.nonce)
            or body.server_epoch != INSTANCE or not delivery.dispatched or delivery.receipt.done()):
        return None
    return run, delivery

def vision_active(run: Run, delivery: Delivery) -> bool:
    _refresh(time.monotonic())
    device = run.device
    return (_run is run and run.delivery is delivery and not delivery.receipt.done()
            and not delivery.vision_revoked and device.state != "paused" and device.focus_ready)

def vision_lease(identity: str, body) -> tuple[Run, Delivery, str] | None:
    _refresh(time.monotonic())
    match = _matching_delivery(identity, body)
    if match is None:
        return None
    run, delivery = match
    verifying = delivery.step["action"]["kind"] == "verify_visual"
    description = (run.visual_assertion if verifying and body.target_index == 0 and run.device.visual_verify else
                   _vision_targets(delivery.step["action"]).get(body.target_index))
    if (not delivery.cloud_dispatched or delivery.frame_size is None or description is None
            or body.frame_version != delivery.step["frame"]
            or body.target_index in delivery.vision_claims or not vision_active(run, delivery)):
        return None
    if verifying and (not run.last_input or run.last_input["revision"] != run.revision
                      or (run.last_input["task_id"] == run.lease.task_id
                          and body.frame_version < run.last_input["frame_version"])):
        return None
    return run, delivery, description

def record_vision(run: Run, status: str, elapsed_ms: int, size: tuple[int, int], **metadata) -> None:
    run.last_vision = {"status": status, "elapsed_ms": elapsed_ms, "width": size[0], "height": size[1], **metadata}
    if _last.get("task_id") == run.lease.task_id:
        _last["last_vision"] = run.last_vision

def accept(identity: str, body) -> bool:
    _refresh(time.monotonic())
    match = _matching_delivery(identity, body)
    if match is None:
        return False
    run, delivery = match
    observation = body.receipt.observation
    if observation and observation.version != delivery.seq:
        return False
    if body.receipt.windows is not None and delivery.step["action"]["kind"] != "list_windows":
        return False
    receipt = body.receipt.model_dump()
    if receipt["reason"] == "vision_not_configured" and delivery.vision_error:
        receipt["reason"] = delivery.vision_error
    action = delivery.step["action"]
    if (run.completed is not None and action["kind"] not in READ_ONLY_ACTIONS | {"focus_window"}
            and receipt["status"] in {"ok", "changed"} and observation):
        ack = {**_action_marker(action), "receipt": receipt["status"]}
        run.acknowledged_actions = [*run.acknowledged_actions[-71:], ack]
        run.last_input = {"task_id": run.lease.task_id, "action_seq": delivery.seq, "kind": action["kind"],
                          "frame_version": observation.version, "revision": run.revision}
    delivery.receipt.set_result(receipt)
    return True

def available(uid: str | None, char_id: str | None) -> bool:
    device = _device
    return bool(device and (device.principal.uid, device.principal.char_id) == (str(uid), char_id)
                and _device_valid(device, time.monotonic()))

def snapshot(config: dict | None = None) -> dict:
    _refresh(time.monotonic())
    from core.agent_runtime.computer_use_projection import snapshot as project_snapshot
    return project_snapshot(config, device=_device, run=_run, last=_last)

def bound_device(uid: str, char_id: str) -> Device | None:
    _refresh(time.monotonic())
    return _device if available(uid, char_id) else None

def stop_child(run: Run, *, at_checkpoint: bool = False, reason: str = "user_requested") -> None:
    if _run is not run:
        return
    if at_checkpoint and run.delivery and run.delivery.dispatched and not run.delivery.receipt.done():
        run.checkpoint_requested = True
        return
    _finish(run, "canceled", "checkpoint_reached" if at_checkpoint else reason)

def start(
    uid: str, char_id: str, goal: str, *, request_id: str = "",
    parent_task_id: str = "", device: Device | None = None, step_limit: int = MAX_STEPS,
    time_limit: float = TASK_TTL, reserve_plan: Callable[[], bool] | None = None,
    parent_allowed: Callable[[], bool] | None = None, worker_habits: str = "",
    prior_actions: list[dict] | None = None,
    observe_only: bool = False,
    visual_assertion: str = "", revision: int = 0, prior_input: dict | None = None,
) -> dict:
    global _run
    now = time.monotonic()
    _refresh(now)
    if not available(uid, char_id) or _device is None or (device is not None and device is not _device):
        return {"state": "unavailable", "reason": "no_desktop_authorization"}
    if _device.state == "paused":
        return {"state": "paused", "reason": "desktop_paused"}
    if _run is not None:
        return {"state": "busy", "task_id": _run.lease.task_id}
    goal = goal.strip()
    if not 1 <= len(goal) <= 1200:
        return {"state": "failed", "reason": "invalid_goal"}

    actor = _device.principal
    key = request_id or uuid4().hex
    task, created = task_manager.create_task(
        actor, capability=CAPABILITY, source="owner_chat", idempotency_key=key,
        ttl_seconds=TASK_TTL + 10,
        causation_ref=CausationRef("parent_task", parent_task_id) if parent_task_id else CausationRef("tool_request", key),
    )
    if not created:
        return {"state": task["status"], "task_id": task["task_id"]}
    lease = task_manager.claim_next(actor, task_id=task["task_id"], lease_seconds=TASK_TTL + 5)
    if lease is None:
        return {"state": "failed", "reason": "lease_unavailable"}
    run = Run(_device, lease, now + min(TASK_TTL, time_limit),
              step_limit=min(MAX_STEPS, step_limit), reserve_plan=reserve_plan, parent_allowed=parent_allowed,
              worker_habits=worker_habits, prior_actions=prior_actions or [],
              acknowledged_actions=list(prior_actions or []), observe_only=observe_only,
              visual_assertion=visual_assertion, revision=revision, last_input=prior_input)
    if parent_task_id:
        run.completed = asyncio.get_running_loop().create_future()
    _run = run
    run.worker = asyncio.create_task(_drive(run, goal))
    return {"state": "queued", "task_id": lease.task_id}

def start_child(actor: TaskPrincipal, goal: str, **options) -> tuple[dict, Run | None]:
    result = start(actor.uid, actor.char_id, goal, **options)
    return result, _run if result["state"] == "queued" else None

def task_status(uid: str, char_id: str, task_id: str, *, cancel: bool = False) -> dict:
    _refresh(time.monotonic())
    actor = TaskPrincipal.reality(uid, char_id)
    if principal() != actor:
        return {"state": "unavailable"}
    try:
        if not task_id and _run is not None and _run.device.principal == actor:
            task_id = _run.lease.task_id
        if task_id:
            receipt = task_manager.get_task(actor, task_id)
        elif cancel:
            receipt = None
        else:
            recent = task_manager.list_tasks(actor, capability=CAPABILITY, limit=1)
            if not recent:
                return {"state": "unavailable"}
            receipt = recent[0]
            task_id = receipt["task_id"]
        if cancel:
            from core.agent_runtime import agent_sessions

            parent = agent_sessions.cancel_from_desktop_tool(actor, receipt)
            if parent:
                return parent
    except task_manager.TaskManagerError:
        return {"state": "unavailable"}
    if receipt is None or receipt["capability"] != CAPABILITY:
        return {"state": "unavailable"}
    if cancel and _run is not None and _run.lease.task_id == task_id:
        _finish(_run, "canceled", "user_requested")
        receipt = task_manager.get_task(actor, task_id)
    return {"task_id": task_id, "state": receipt["status"],
            "reason": receipt.get("error_code") or None}

async def _drive(run: Run, goal: str) -> None:
    from core.agent_runtime.computer_use_contract import ActionModel

    action = {"kind": "list_windows" if run.device.switch_authorization else "observe"}
    observation = None
    windows = None
    prior_action = None
    changed = False
    try:
        for seq in range(1, run.step_limit + 1):
            while run.device.state == "paused":
                await asyncio.sleep(0.25)
                _refresh(time.monotonic())
                if _run is not run:
                    return
                action = {"kind": "observe" if observation else
                          "list_windows" if run.device.switch_authorization else "observe"}
            now = time.monotonic()
            _refresh(now)
            if _run is not run:
                return
            frame = observation.get("version") if observation else None
            step = {"device_id": run.device.device_id, "session_id": run.device.session_id,
                    "task_id": run.lease.task_id, "seq": seq, "frame": frame, "action": action}
            visual = _vision_targets(action) or action["kind"] == "verify_visual"
            cloud = bool(visual and _vision_projection(run.device)[0] == {"mode": "cloud_proxy"})
            ttl = CLOUD_STEP_TTL if cloud else STEP_TTL
            size = (observation["jpeg_width"], observation["jpeg_height"]) if frame else None
            delivery = Delivery(seq, uuid4().hex, step, min(now + ttl, run.deadline),
                                asyncio.get_running_loop().create_future(), frame_size=size)
            run.delivery = delivery
            if run.completed is not None:
                run.steps = seq
            while not delivery.receipt.done():
                await asyncio.wait((delivery.receipt,), timeout=0.25)
                _refresh(time.monotonic())
                if _run is not run:
                    return
            receipt = delivery.receipt.result()
            run.delivery = None
            run.steps = seq
            run.total_ms += round((time.monotonic() - now) * 1000)
            kind = action["kind"]
            if run.checkpoint_requested:
                reason = receipt.get("reason")
                _finish(run, "outcome_unknown" if reason == "outcome_unknown" else "canceled",
                        "checkpoint_reached" if reason != "outcome_unknown" else reason)
                return
            if receipt.get("reason") in {
                "paused", "element_changed", "observation_changed", "image_changed",
                "observation_expired", "session_resumed",
            }:
                observation = None
                action = {"kind": "list_windows" if run.device.switch_authorization else "observe"}
                continue
            expected_result = receipt.get("windows") if kind == "list_windows" else receipt["observation"]
            if receipt["status"] not in {"ok", "changed"} or expected_result is None:
                reason = receipt.get("reason") or "observation_unavailable"
                _finish(run, "outcome_unknown" if reason == "outcome_unknown" else "failed", reason)
                return
            if kind == "verify_visual":
                run.evidence = delivery.visual_evidence if not delivery.vision_revoked else None
                _finish(run, "succeeded" if run.evidence else "failed",
                        "verified" if run.evidence else "vision_unverified")
                return
            if kind not in READ_ONLY_ACTIONS | {"focus_window"}:
                run.actions += 1
                changed = receipt["status"] == "changed"
                prior_action = kind
            if kind == "list_windows":
                windows = [{"handle": item["id"]["handle"], "title": item["title"]} for item in receipt["windows"]]
            observation = receipt["observation"] or {"nodes": []}
            if windows is not None:
                observation["windows"] = windows
            if run.reserve_plan is not None and not run.reserve_plan():
                _finish(run, "failed", "session_model_budget")
                return
            if run.completed is None:
                planning = _plan(run.device.principal.char_id, goal, observation, prior_action, changed)
            else:
                planning = _plan_agent_worker(run, goal, observation, run.acknowledged_actions[-4:])
            proposal = await asyncio.wait_for(planning, timeout=30)
            _refresh(time.monotonic())
            if _run is not run:
                return
            if proposal.get("kind") == "done":
                evidence = proposal.get("evidence_id")
                node = next((node for node in observation["nodes"] if node["id"] == evidence), None)
                verified = type(evidence) is int and node is not None
                if run.completed is None:
                    verified = verified and run.actions > 0 and changed and set(proposal) == {"kind", "evidence_id"}
                else:
                    observed_text = proposal.get("observed_text")
                    verified = (verified and isinstance(observed_text, str) and bool(observed_text.strip())
                                and observed_text in {node["name"], node.get("value")})
                if verified and run.completed is not None:
                    run.evidence = {"node_id": evidence, "observed_text": observed_text,
                                    "acknowledged_actions": run.acknowledged_actions[-3:]}
                _finish(run, "succeeded" if verified else "failed",
                        "verified" if verified else "goal_unverified")
                return
            if proposal == {"kind": "unable"}:
                _finish(run, "failed", "goal_unverified")
                return
            if proposal == {"kind": "need_user_input"}:
                _finish(run, "failed", "worker_needs_input")
                return
            action = ActionModel.validate_python(proposal).model_dump(exclude_none=True, by_alias=True)
            if action["kind"] in {"list_windows", "focus_window"} and (
                not run.device.switch_authorization or
                (action["kind"] == "focus_window" and not any(
                    item["handle"] == action["handle"] for item in (windows or [])
                ))
            ):
                _finish(run, "failed", "window_unavailable")
                return
            if action["kind"] == "verify_visual":
                run.verification_attempted = bool(run.last_input)
                if not run.visual_assertion or not run.last_input:
                    _finish(run, "failed", "vision_evidence_requires_input")
                    return
                if not run.device.visual_verify or not run.device.cloud_route:
                    _finish(run, "failed", "visual_verification_unavailable")
                    return
                run.observe_only = True
            if run.observe_only and action["kind"] not in READ_ONLY_ACTIONS:
                _finish(run, "failed", "read_only_verification_required")
                return
            if action["kind"] in {"type_text", "hotkey", "press_key"} and any(
                _action_marker(action) == {key: value for key, value in ack.items() if key != "receipt"}
                for ack in run.prior_actions
            ):
                _finish(run, "failed", "confirmed_action_replay")
                return
        _finish(run, "failed", "step_limit")
    except asyncio.CancelledError:
        if _run is run:
            _finish(run, "canceled", "worker_canceled")
        raise
    except Exception:
        _finish(run, "failed", "planner_failed")

def _action_marker(action: dict) -> dict:
    marker = {key: action[key] for key in ("kind", "key", "keys") if key in action}
    if action["kind"] == "type_text":
        marker["utf8_bytes"] = len(action["text"].encode("utf-8"))
    return marker
