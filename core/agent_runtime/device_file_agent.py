"""Owner-scoped device file work sessions and single-delivery leases."""
from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
import time
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError
from typing_extensions import Annotated

from core import config_loader
from core.agent_runtime import task_manager as tasks, work_sessions as sessions
from core.agent_runtime.computer_use import owner_scope, principal
from core.agent_runtime.models import TaskPrincipal
from core.safe_write import safe_write_json
from core.sandbox import get_paths

from core.agent_runtime.device_file_agent_protocol import (
    VERSION, CAPABILITY, EPOCH, MAX_BYTES, TASK_SECONDS, ACTION_SECONDS, MAX_ACTIONS,
    MAX_FILES, MAX_REPAIRS, MAX_PLAN_CALLS, Id, Hash, WRITES, ATOMIC_READS, READ_INTENTS, INTENTS,
    Strict, Grant, Poll, Ref, Action, Result, Device, Delivery, Run,
)
from core.agent_runtime.device_file_agent_access import enabled as _enabled, allowed as _allowed

_devices: dict[str, Device] = {}
_runs: dict[str, Run] = {}
_completed: dict[str, Run] = {}  # Bounded, expiring evidence; never persisted.
_workers: set[asyncio.Task] = set()


class _PollingBindings:
    """Expose this facade's live patch points to the polling implementation."""
    def __getattr__(self, name: str):
        try:
            return globals()[name]
        except KeyError as exc:
            raise AttributeError(name) from exc


_polling_bindings = _PollingBindings()


def enabled() -> bool:
    return _enabled()

def allowed(uid, char_id) -> bool:
    return _allowed(uid, char_id, enabled_check=enabled, scope_check=owner_scope)

def devices(actor) -> list[Device]:
    now = time.monotonic()
    for device_id, device in list(_devices.items()):
        if device.expires <= now:
            _devices.pop(device_id)
    return [device for device in _devices.values() if device.actor == actor]


def _path(actor, task_id):
    return get_paths().agent_runtime_agent_task_payload(actor.uid, task_id, char_id=actor.char_id)


def _save(run: Run) -> None:
    if not safe_write_json(_path(run.actor, run.task_id), run.receipt):
        raise RuntimeError("device_file_receipt_write_failed")


def _progress(run: Run, stage: str, **metadata) -> None:
    # All callers supply fixed field names and bounded, content-free metadata.
    progress = run.receipt.setdefault("progress", {"actions_completed": 0, "plan_attempts": 0})
    terminal = {"failed", "outcome_unknown", "cancelled"}
    if stage in terminal and progress.get("stage") not in terminal:
        progress["failure_stage"] = progress.get("stage", "starting")
    progress.update(stage=stage, updated_at=time.time(), **metadata)
    _save(run)


def _load(actor, task_id):
    try:
        record = json.loads(_path(actor, task_id).read_text(encoding="utf-8"))
        return record if record.get("schema_version") == VERSION else {}
    except (OSError, ValueError):
        return {}


def _current(run: Run) -> bool:
    return allowed(run.actor.uid, run.actor.char_id) and any(
        device.identity == run.device.identity and device.device_id == run.device.device_id
        and device.epoch == run.device.epoch and device.grants.get(run.grant.workspace_id) == run.grant
        for device in devices(run.actor)
    )


def poll(identity: str, body: Poll) -> dict:
    from core.agent_runtime import device_file_agent_polling as polling
    return polling.poll(_polling_bindings, identity, body)



def _write_summary(result: Result) -> dict:
    from core.agent_runtime import device_file_agent_polling as polling
    return polling.write_summary(_polling_bindings, result)



def accept(identity: str, result: Result) -> bool:
    from core.agent_runtime import device_file_agent_polling as polling
    return polling.accept(_polling_bindings, identity, result)



def status(actor, task_id: str, *, cancel=False) -> dict:
    receipt = tasks.get_task(actor, task_id)
    if receipt["capability"] != CAPABILITY:
        return {"code": "task_not_found"}
    run = _runs.get(task_id)
    if cancel:
        receipt = tasks.request_cancel(actor, task_id)
        if run:
            run.wake.set()
    local = _load(actor, task_id)
    return {
        "task_id": task_id, "status": "paused" if run and run.paused else receipt["status"],
        "code": "target_needs_clarification" if run and run.paused and run.finished.is_set()
        else receipt.get("error_code", ""),
        "changes": local.get("changes", []), "checks": local.get("checks", []),
        "receipt_pending": local.get("pending_write", False),
        "progress": local.get("progress", {}),
        "operation_intent": local.get("operation_intent", "edit"),
        "completion_reason": local.get("completion_reason", ""),
        "evidence_summary": local.get("evidence_summary", {}),
        "session_id": local.get("session_id", ""),
        "browser_task_id": local.get("browser_task_id", ""),
        "browser_session_id": local.get("browser_session_id", ""),
    }


def control(actor, task_id: str, action: str, instruction: str) -> dict:
    run = _runs.get(task_id)
    if not run or run.actor != actor:
        return {"code": "task_not_running"}
    if action == "steer":
        if not instruction.strip() or len(instruction) > 1200 or len(run.instructions) >= 4:
            return {"code": "invalid_steering"}
        run.instructions.append(instruction)
    elif action in {"pause", "resume"}:
        run.paused = action == "pause"
        if action == "resume":
            run.finished.clear()
    else:
        return {"code": "invalid_task_control"}
    if run.delivery and not run.delivery.sent and action in {"pause", "steer"}:
        run.delivery.future.set_result(Result(ref=run.delivery.ref, code="invalid_action"))
    run.wake.set()
    return status(actor, task_id)


async def _checkpoint(run: Run) -> bool:
    while run.paused and not tasks.get_task(run.actor, run.task_id).get("cancel_requested"):
        run.wake.clear()
        remaining = run.expires - time.monotonic()
        if remaining <= 0:
            return False
        try:
            await asyncio.wait_for(run.wake.wait(), timeout=min(remaining, 2))
        except asyncio.TimeoutError:
            if not allowed(run.actor.uid, run.actor.char_id):
                return False
    return time.monotonic() < run.expires


def snapshot() -> dict:
    actor = principal()
    ready = bool(actor and allowed(actor.uid, actor.char_id))
    recent = [] if actor is None else [
        {**{key: row.get(key) for key in ("task_id", "status", "error_code", "updated_at")},
         **{key: _load(actor, row["task_id"]).get(key) for key in
            ("progress", "operation_intent", "completion_reason", "evidence_summary")}}
        for row in tasks.list_tasks(actor, limit=20) if row["capability"] == CAPABILITY
    ]
    return {"enabled": enabled(), "devices_online": len(devices(actor)) if ready else 0, "tasks": recent}


def list_workspaces(actor) -> dict:
    listing = {"devices": [
        {"device_id": device.device_id, "operations": sorted(device.operations),
         "grants": [grant.model_dump() for grant in device.grants.values()]}
        for device in devices(actor)
    ]}
    if active := next((run for run in _runs.values() if run.actor == actor), None):
        listing["active_task"] = status(actor, active.task_id)
    else:
        recent = tasks.list_tasks(actor, capability=CAPABILITY, limit=1)
        if recent:
            listing["recent_task"] = status(actor, recent[0]["task_id"])
    return listing


def start(actor, device_id: str, workspace_id: str, goal: str, *, atomic_action: Action | None = None,
          operation_intent: str = "edit", interactive: bool = False) -> dict:
    if not allowed(actor.uid, actor.char_id):
        return {"code": "device_file_denied"}
    if operation_intent not in INTENTS:
        return {"code": "unsupported_operation_intent"}
    # Source editing reuses the existing file planner while a preview retains its
    # original inspect-only task. Only the same authorized workspace may coexist.
    browser_parent = next((run for run in _runs.values() if run.actor == actor and run.interactive), None)
    if active := next((run for run in _runs.values() if run.actor == actor and (
        interactive or not run.interactive or run.device.device_id != device_id
        or run.grant.workspace_id != workspace_id
    )), None):
        return {**status(actor, active.task_id), "code": "task_already_running"}
    device = next((item for item in devices(actor) if item.device_id == device_id), None)
    if device is None:
        return {"code": "device_offline"}
    grant = device.grants.get(workspace_id)
    if grant is None:
        return {"code": "grant_changed"}
    if atomic_action and atomic_action.op not in device.operations:
        return {"code": "unsupported_operation"}
    if not goal.strip() or len(goal) > 2000:
        return {"code": "invalid_goal"}
    receipt, _ = tasks.create_task(actor, capability=CAPABILITY, source="path_c",
                                   idempotency_key=secrets.token_hex(16), ttl_seconds=TASK_SECONDS + 60)
    task_id = receipt["task_id"]
    run = Run(actor, device, grant, task_id, time.monotonic() + TASK_SECONDS, receipt={
        "schema_version": VERSION, "identity": device.identity, "changes": [], "checks": [],
        "acknowledged": [], "pending": None, "created_at": time.time(),
        "retention_until": time.time() + 30 * 86400, "task_id": task_id,
        "operation_intent": operation_intent, "completion_reason": "",
        "evidence_summary": {"reads": 0, "searches": 0, "inspections": 0, "writes": 0, "verified_files": 0},
        "progress": {"stage": "queued", "actions_completed": 0, "plan_attempts": 0},
    })
    if browser_parent is not None:
        run.receipt["browser_task_id"] = browser_parent.task_id
        run.receipt["browser_session_id"] = browser_parent.receipt.get("session_id", "")
    _save(run)
    run.interactive = interactive
    _runs[task_id] = run
    worker = asyncio.create_task(_worker(run, goal, atomic_action=atomic_action))
    _workers.add(worker)
    worker.add_done_callback(_workers.discard)
    return {"task_id": task_id, "status": "queued", "operation_intent": operation_intent}


async def atomic_read(actor, device_id: str, workspace_id: str, action: Action) -> dict:
    """One model-independent device operation; excerpts live only for this caller."""
    if action.op not in ATOMIC_READS:
        return {"code": "unsupported_operation"}
    intent = {"list_dir": "inspect", "stat": "inspect", "find_name": "search",
              "search_text": "search", "read_page": "read"}[action.op]
    started = start(actor, device_id, workspace_id, "Atomic device inspection", atomic_action=action,
                    operation_intent=intent)
    if started.get("status") != "queued" or started.get("code"):
        return started
    run = _runs[started["task_id"]]
    await run.finished.wait()
    result = status(actor, run.task_id)
    if result["status"] == "succeeded" and _current(run):
        result["evidence"] = run.evidence
        result["completion_reason"] = "device_evidence_received"
    return result


async def check_progress(actor, task_id: str, *, wait_seconds: float = 6) -> dict:
    current = status(actor, task_id)
    for key, cached in list(_completed.items()):
        if cached.expires <= time.monotonic() or not _current(cached):
            _completed.pop(key, None)
    run = _runs.get(task_id) or _completed.get(task_id)
    if run and run.actor == actor and current["status"] in {"queued", "running"}:
        try:
            await asyncio.wait_for(run.finished.wait(), timeout=wait_seconds)
        except asyncio.TimeoutError:
            pass
    result = status(actor, task_id)
    if run and run.actor == actor and result["status"] == "succeeded" and run.evidence and _current(run):
        result["evidence"] = run.evidence
    return result


def _lease_ref(run: Run, lease, seq: int) -> Ref:
    return Ref(server_epoch=EPOCH, device_id=run.device.device_id, device_epoch=run.device.epoch,
               task_id=run.task_id, workspace_id=run.grant.workspace_id, revision=run.grant.revision,
               nonce=secrets.token_hex(16), seq=seq,
               lease=hashlib.sha256(lease.lease_token.encode()).hexdigest())


async def _exchange(run: Run, lease, action: Action, seq: int) -> Result:
    future = asyncio.get_running_loop().create_future()
    expires = min(run.expires, time.monotonic() + ACTION_SECONDS)
    run.delivery = Delivery(_lease_ref(run, lease, seq), action, future, expires)
    try:
        if action.op not in WRITES:
            while not future.done():
                if tasks.get_task(run.actor, run.task_id).get("cancel_requested"):
                    return Result(ref=run.delivery.ref, code="invalid_action")
                if not _current(run):
                    return Result(ref=run.delivery.ref, code="grant_changed")
                remaining = expires - time.monotonic()
                if remaining <= 0:
                    raise asyncio.TimeoutError
                await asyncio.wait({future}, timeout=min(remaining, .1))
            return future.result()
        return await asyncio.wait_for(future, timeout=max(0.01, expires - time.monotonic()))
    finally:
        run.delivery = None














async def _worker(run: Run, goal: str, *, atomic_action: Action | None = None) -> None:
    from core.agent_runtime import device_file_agent_execution as execution
    import sys
    await execution.run_worker(sys.modules[__name__], run, goal, atomic_action=atomic_action)


async def shutdown() -> None:
    workers = tuple(_workers)
    for worker in workers:
        worker.cancel()
    if workers:
        await asyncio.gather(*workers, return_exceptions=True)
