"""Task projections live inside the same atomic scope snapshot as task receipts."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import time
from contextvars import ContextVar
from functools import wraps
from uuid import uuid4

from core.agent_runtime import task_store
from core.agent_runtime.models import TaskPrincipal

logger = logging.getLogger(__name__)
_enabled = ContextVar("chat_task_transport", default=False)
_NAMES = {"start_sandbox_task": "云端任务", "device_file_task_start": "桌面文件任务",
          "start_agent_task": "工作区任务"}
_STATUS = {"created": "queued", "outcome_unknown": "unknown", "expired": "failed",
           "canceled": "cancelled", "paused": "waiting_user", "waiting_confirm": "waiting_user"}
_FINAL = {"succeeded", "failed", "cancelled"}


def negotiated(handler):
    """Legacy clients cannot receive task replies. Negotiate per transport request."""
    @wraps(handler)
    async def wrapped(*args, **kwargs):
        flag = kwargs.pop("x_presence_tasks", None)
        token = _enabled.set(flag == "1")
        try:
            return await handler(*args, **kwargs)
        finally:
            _enabled.reset(token)
    return wrapped


def eligible(event):
    return (_enabled.get() and event.get("tool_name") in _NAMES
            and event.get("origin") == "chat" and bool(event.get("request_id")))


def dispatch(principal, capability):
    from core.tool_activity import current_call
    event = current_call()
    if (not event or not eligible(event) or event.get("char_id") != principal.char_id
            or event.get("task_id")):
        return None
    name = event["tool_name"]
    expected = {"start_sandbox_task": {"sandbox_exec"}, "device_file_task_start": {"device_file_agent"},
                "start_agent_task": {"agent.coding", "agent.inspect"}}
    return event if capability in expected[name] else None


def dispatch_key(event):
    # Never trust the model's call or request ID as the idempotency boundary.
    return "chat-task:" + hashlib.sha256(
        (event["request_id"] + ":" + event["tool_name"]).encode()).hexdigest()


def register(state, task, event):
    state.setdefault("chat_tasks", {})[task.task_id] = {
        "task_id": task.task_id, "status": "queued", "revision": 1,
        "created_at": task.created_at, "updated_at": task.created_at,
        "request_id": event["request_id"], "turn_id": "",
        "summary": _NAMES[event["tool_name"]], "dispatch_digest": task.idempotency_digest,
    }


def _completion(principal, task, row):
    status = row["status"]
    title = row["summary"]
    ids = []
    content = f"{title}没能完成。" if status == "failed" else f"{title}已取消。"
    if status == "succeeded":
        counters = task.result_metadata.get("counters") or {}
        # A work-session ref (agent-task:...), local path or digest is not a chat file.
        # The resolver rechecks scope, visibility and session at each read.
        ids = list(dict.fromkeys(aid for aid in task.result_metadata.get("artifact_ids", [])
                                if re.fullmatch("[a-fA-F0-9]{32}", aid)))
        content = f"{title}已经完成。"
        if task.capability == "sandbox_exec":
            from core.agent_runtime import sandbox_store
            record = sandbox_store.load_record(principal.uid, principal.char_id, task.task_id) or {}
            result = record.get("result") or {}
            ids = list(dict.fromkeys(ids + [
                item["artifact_id"] for item in result.get("artifacts", [])
                if isinstance(item, dict) and isinstance(item.get("artifact_id"), str)
                and re.fullmatch("[a-fA-F0-9]{32}", item["artifact_id"])
            ]))
            summary = sandbox_store.redact_text(result.get("summary"), limit=600)
            from core.control_markers import strip_control_markers
            content = strip_control_markers(summary).strip() or content
        elif task.capability == "device_file_agent":
            if counters.get("writes"):
                content = f"桌面文件已经保存并核对过了，共写入 {counters['writes']} 次。"
            else:
                content = "桌面文件已经检查完了。"
        elif task.capability.startswith("agent."):
            content = f"工作区任务完成了，生成 {counters.get('artifacts', 0)} 份产物，执行了 {counters.get('checks', 0)} 项检查。"
    return {"msg_id": uuid4().hex, "turn_id": uuid4().hex, "ts": row["updated_at"],
            "content": content, "artifact_ids": ids, "delivered_at": None}


def notify_changed(char_id):
    """Invalidate only; material and credentials never travel on the broadcast socket."""
    async def notify():
        try:
            from channels.desktop_ws import is_connected, _send_json
            if is_connected():
                await _send_json({"type": "chat_tasks_changed", "char_id": char_id, "domain": "reality"})
        except Exception:
            logger.debug("Task invalidation deferred to reconnect")
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    loop.create_task(notify())


def set_waiting(principal, task_id, waiting):
    with task_store.scope_lock(principal.uid, principal.char_id):
        state = task_store.load_unlocked(principal.uid, principal.char_id)
        row = state.get("chat_tasks", {}).get(task_id)
        if row and row["status"] in {"running", "waiting_user"}:
            row.update(status="waiting_user" if waiting else "running", updated_at=time.time(),
                       revision=row["revision"] + 1)
            task_store.save_unlocked(principal.uid, principal.char_id, state)
            notify_changed(principal.char_id)


def project_changes(principal, state, records):
    """The durable outbox and terminal receipt commit together, never on GET."""
    rows = state.get("chat_tasks")
    if not rows:
        return False
    changed = False
    for task in records:
        row = rows.get(task.task_id)
        if not row:
            continue
        status = _STATUS.get(task.status, task.status)
        if task.status == "expired" and task.attempt_count:
            # Paused after dispatch: the lease alone says nothing about side effects.
            status = "unknown"
        if status == "running" and row["status"] == "waiting_user":
            continue
        if status == row["status"] or row["status"] in _FINAL:
            continue
        changed = True
        row.update(status=status, updated_at=task.updated_at, revision=row["revision"] + 1)
        if status in _FINAL:
            row["reply"] = _completion(principal, task, row)
    # Never prune an undelivered terminal reply with the execution lease.
    for key, row in list(rows.items()):
        stamp = (row.get("reply") or {}).get("delivered_at")
        if stamp and stamp < time.time() - 30 * 86400:
            del rows[key]
    return changed


def owns_reply(principal, task_id):
    with task_store.scope_lock(principal.uid, principal.char_id):
        return task_id in task_store.load_unlocked(principal.uid, principal.char_id).get("chat_tasks", {})


def bind_turn(scope, turn_id):
    for uid, char_id, task_id in scope.get("tasks", []):
        with task_store.scope_lock(uid, char_id):
            state = task_store.load_unlocked(uid, char_id)
            row = state.get("chat_tasks", {}).get(task_id)
            if row and not row["turn_id"]:
                row.update(turn_id=turn_id, revision=row["revision"] + 1)
                task_store.save_unlocked(uid, char_id, state)
                from core.agent_runtime.chat_task_replies import watch
                watch(uid, char_id, task_id, row)
                notify_changed(char_id)


def _visible(row, hidden):
    return row["turn_id"] not in hidden and (row.get("reply") or {}).get("turn_id") not in hidden


def list_cards(grant):
    from core.agent_runtime import task_manager
    from core.conversation_recovery import hidden_ids
    from core.tools import chat_artifacts
    uid, char_id = grant.owner_id, grant.char_id
    if not task_store.state_path(uid, char_id).exists():
        return []
    principal = TaskPrincipal.reality(uid, char_id)
    with task_store.scope_lock(uid, char_id):
        state = task_store.load_unlocked(uid, char_id)
    if not state.get("chat_tasks"):
        return []
    if any(r["status"] not in _FINAL for r in state["chat_tasks"].values()):
        if task_manager.recover_scope(principal)["changed"]:
            with task_store.scope_lock(uid, char_id):
                state = task_store.load_unlocked(uid, char_id)
    hidden = hidden_ids(grant.memory_scope)
    cards = []
    for row in state.get("chat_tasks", {}).values():
        if not _visible(row, hidden):
            continue
        from core.agent_runtime.chat_task_replies import pending
        if pending(uid, char_id, row['task_id']):
            row.pop('reply', None)
            row['status'] = 'running'
        row.pop("dispatch_digest", None)
        reply = row.get("reply")
        if reply:
            reply["artifacts"] = []
            for aid in reply.pop("artifact_ids", []):
                try:
                    record = chat_artifacts.get_artifact_record(aid, uid=uid, char_id=char_id)
                    if record and not record.get("private_draft") and not record.get("source_host"):
                        reply["artifacts"].append(chat_artifacts.public_payload(record))
                except (ValueError, OSError, TypeError):
                    logger.warning("Unavailable task attachment")
        cards.append(row)
    return cards


def acknowledge(grant, body):
    from core.conversation_recovery import hidden_ids
    if set(body) != {"task_id", "msg_id"} or not all(type(v) is str and v for v in body.values()):
        return False
    uid, char_id = grant.owner_id, grant.char_id
    hidden = hidden_ids(grant.memory_scope)
    with task_store.scope_lock(uid, char_id):
        state = task_store.load_unlocked(uid, char_id)
        row = state.get("chat_tasks", {}).get(body["task_id"])
        if not row or not _visible(row, hidden):
            return False
        reply = row.get("reply")
        if not reply or reply["msg_id"] != body["msg_id"]:
            return False
        if not reply.get("delivered_at"):
            reply["delivered_at"] = time.time()
            row["revision"] += 1
            task_store.save_unlocked(uid, char_id, state)
        return True
