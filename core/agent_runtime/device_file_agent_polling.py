"""Device poll delivery and receipt acknowledgement coordination."""
from __future__ import annotations

import time


def poll(api, identity, body):
    return _poll_impl(api, identity, body)


def write_summary(api, result):
    return _write_summary_impl(result)


def accept(api, identity, result):
    return _accept_impl(api, identity, result)


def _poll_impl(api, identity: str, body: Poll) -> dict:
    actor = api.principal()
    reply = {"protocol": api.VERSION, "server_epoch": api.EPOCH, "online": False}
    if actor is None or not api.allowed(actor.uid, actor.char_id):
        return reply
    api.devices(actor)
    previous = api._devices.get(body.device_id)
    if previous and previous.identity != identity:
        return reply
    if body.state != "enabled":
        api._devices.pop(body.device_id, None)
        return reply
    if previous is None and len(api._devices) >= 16:
        return reply
    grants = {grant.workspace_id: grant for grant in body.grants}
    if len(grants) != len(body.grants):
        return reply
    device = api.Device(
        identity, body.device_id, body.device_epoch, actor, time.monotonic() + 8,
        grants, frozenset(body.operations),
    )
    api._devices[body.device_id] = device
    reply["online"] = True
    reply["browser_tasks"] = [
        run.task_id for run in api._runs.values()
        if run.interactive and run.device.device_id == body.device_id and api._current(run)
        and not api.tasks.get_task(actor, run.task_id).get("cancel_requested")
    ]
    for run in api._runs.values():
        delivery = run.delivery
        if run.paused or not delivery or delivery.sent or delivery.expires <= time.monotonic():
            continue
        if run.device.device_id != body.device_id or not api._current(run):
            continue
        if api.tasks.get_task(actor, run.task_id).get("cancel_requested"):
            continue
        # Persist the delivery binding before exposing the command to the device.
        run.receipt["pending"] = delivery.ref.model_dump()
        run.receipt["pending_write"] = delivery.action.op in api.WRITES
        run.receipt["pending_browser"] = delivery.action.op == "browser"
        api._save(run)
        delivery.sent = True
        reply["command"] = {
            "ref": delivery.ref.model_dump(), "action": delivery.action.model_dump(),
            "operation_intent": run.receipt["operation_intent"],
            "ttl_ms": max(0, int((delivery.expires - time.monotonic()) * 1000)),
        }
        break
    return reply


def _write_summary_impl(result: Result) -> dict:
    body = result.body
    if result.code != "ok" or body.get("saved") is not True:
        return {}
    digest = body.get("sha256")
    version = body.get("version_id")
    if not (isinstance(digest, str) and len(digest) == 64 and
            isinstance(version, str) and len(version) == 32 and
            all(c in "0123456789abcdef" for c in digest + version)):
        return {}
    return {"saved": True, "sha256": digest, "version_id": version, "seq": result.ref.seq}


def _accept_impl(api, identity: str, result: Result) -> bool:
    actor = api.principal()
    if actor is None:
        return False
    ref = result.ref
    record = api._load(actor, ref.task_id)
    if record.get("identity") != identity:
        return False
    if ref.model_dump() in record.get("acknowledged", []):
        return True
    if record.get("pending") != ref.model_dump():
        return False
    run = api._runs.get(ref.task_id)
    delivery = run.delivery if run else None
    write = record.get("pending_write") is True
    if not write and (not delivery or delivery.future.done() or not api._current(run)
                      or api.tasks.get_task(actor, ref.task_id).get("cancel_requested")):
        return False
    summary = api._write_summary(result) if write else {}
    if write and result.code == "ok" and not summary:
        return False
    if summary:
        record["changes"].append(summary)
    if write and result.code == "outcome_unknown":
        return False
    record["acknowledged"].append(ref.model_dump())
    record["pending"] = None
    record["pending_write"] = False
    record["pending_browser"] = False
    if not api.safe_write_json(api._path(actor, ref.task_id), record):
        return False
    if run:
        run.receipt = record
    elif write:
        # A receipt resolves the filesystem outcome, but cannot finish the interrupted plan.
        try:
            api.tasks.reconcile_outcome_unknown(
                actor, ref.task_id, succeeded=False, error_code="device_file_plan_interrupted",
                result_metadata={"counters": {"writes": len(record["changes"])}}
            )
            if record.get("session_id"):
                api.sessions.reconcile_unknown_work_session(
                    actor, record["session_id"], artifact_id="", artifact_version=0,
                    succeeded=False, error_code="device_file_plan_interrupted",
                )
        except (api.tasks.TaskManagerError, api.sessions.WorkSessionError):
            pass
    if delivery and not delivery.future.done():
        delivery.future.set_result(result)
    return True
