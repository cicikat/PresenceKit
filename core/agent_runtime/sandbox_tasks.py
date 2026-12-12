"""Main-process orchestration for cloud sandbox tasks (Phase 3).

The main brain only expresses intent: start / get / cancel.  Execution runs
in the background SandboxWorkerRunner; terminal states wake the main brain
through the autonomy signal queue (sandbox_task_completed) so the result is
reported in the character's own voice through the normal conversation gate,
Dream isolation and turn sink — never as raw sandbox output dumped into a
channel.

Fail-closed: when sandbox.enabled is false or no provider is configured,
starting a task returns a stable error code and no session is created.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from pathlib import Path
from typing import Any

from core.agent_runtime import sandbox_store, task_manager
from core.agent_runtime.models import CausationRef, RetryPolicy, TaskPrincipal
from core.agent_runtime.sandbox_contracts import (
    MAX_CONTEXT_BRIEF_CHARS,
    MAX_EXPECTED_OUTPUTS,
    MAX_GOAL_CHARS,
    SandboxTaskRequest,
    get_sandbox_config,
    quota_from_config,
    sandbox_config_snapshot,
    sandbox_enabled,
)
from core.agent_runtime.sandbox_provider import SandboxProvider, build_provider

logger = logging.getLogger(__name__)

CAPABILITY = "sandbox_exec"
_TERMINAL = frozenset({"completed", "failed", "cancelled", "timeout", "outcome_unknown"})

_running: dict[str, dict[str, Any]] = {}
# Parked waiting_input tasks: task_id -> {lease, request, provider, session_id}.
# The lease/request objects only exist in-process; the durable park state
# (session_id, frozen messages, question) lives in the sandbox_store record.
_waiting: dict[str, dict[str, Any]] = {}
_provider_override: SandboxProvider | None = None
_chat_turn_override = None


class SandboxTaskError(RuntimeError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def set_provider_override(provider: SandboxProvider | None) -> None:
    """Test/embedder seam: substitute the provider built from config."""
    global _provider_override
    _provider_override = provider


def set_chat_turn_override(chat_turn) -> None:
    """Test/embedder seam: substitute the runner's model callable."""
    global _chat_turn_override
    _chat_turn_override = chat_turn


def capability_snapshot(config: dict[str, Any] | None = None) -> dict[str, Any]:
    snap = sandbox_config_snapshot(config)
    return {
        "enabled": snap["enabled"],
        "configured": snap["configured"],
        "provider": snap["provider"],
        "running": len(_running),
    }


def _handles_note(injection: dict[str, Any] | None) -> str:
    if not injection:
        return ""
    from core import credential_vault

    return credential_vault.format_handles_note(list(injection.get("handles") or []))


def _scrub_artifact_bytes(
    artifact_bytes: dict[str, bytes], injection: dict[str, Any] | None
) -> dict[str, bytes]:
    """Byte-level scrub so a pulled artifact cannot carry an injected secret."""
    secrets = [str(v).encode("utf-8") for v in (injection or {}).get("secrets") or []]
    if not secrets:
        return artifact_bytes
    scrubbed: dict[str, bytes] = {}
    for path, data in artifact_bytes.items():
        for secret in secrets:
            if secret and secret in data:
                data = data.replace(secret, b"[REDACTED]")
        scrubbed[path] = data
    return scrubbed


def _provider(config: dict[str, Any] | None) -> SandboxProvider | None:
    if _provider_override is not None:
        return _provider_override
    return build_provider(config)


def _steps_used(record: dict[str, Any]) -> int:
    result = record.get("result") or {}
    if result.get("steps_used") is not None:
        return int(result.get("steps_used") or 0)
    if record.get("steps_used") is not None:
        return int(record.get("steps_used") or 0)
    waiting = record.get("waiting") or {}
    if waiting.get("steps_used") is not None:
        return int(waiting.get("steps_used") or 0)
    return len(record.get("audit") or [])


def _max_steps(record: dict[str, Any]) -> int:
    if record.get("max_steps"):
        return int(record["max_steps"])
    try:
        return int(quota_from_config(get_sandbox_config(None)).max_steps)
    except Exception:
        return 0


def _goal_preview(record: dict[str, Any], *, limit: int = 200) -> str:
    return sandbox_store.redact_text(record.get("goal_preview") or "", limit=limit)


def _audit_steps(
    record: dict[str, Any], *, offset: int = 0, limit: int | None = None
) -> list[dict[str, Any]]:
    """Paged, redacted audit timeline (snippets re-redacted on the way out)."""
    audit = record.get("audit") or []
    window = audit[offset:] if limit is None else audit[offset:offset + limit]
    steps: list[dict[str, Any]] = []
    for entry in window:
        if not isinstance(entry, dict):
            continue
        steps.append({
            "step": entry.get("step"),
            "at": entry.get("at"),
            "tool": entry.get("tool"),
            "ok": entry.get("ok"),
            "exit_code": entry.get("exit_code"),
            "duration_s": entry.get("duration_s"),
            "snippet": sandbox_store.redact_text(entry.get("snippet") or "", limit=400),
        })
    return steps


def _public_record(
    record: dict[str, Any], *, step_offset: int = 0, step_limit: int = 20
) -> dict[str, Any]:
    result = record.get("result") or {}
    waiting = record.get("waiting") or {}
    audit = record.get("audit") or []
    return {
        "task_id": record["task_id"],
        "status": record["status"],
        "created_at": record.get("created_at"),
        "updated_at": record.get("updated_at"),
        "reported_at": record.get("reported_at"),
        "goal_preview": _goal_preview(record, limit=200),
        "waiting_question": waiting.get("question", ""),
        "need_credential": bool(waiting.get("need_credential")),
        "steps_used": _steps_used(record),
        "max_steps": _max_steps(record),
        "duration_s": result.get("duration_s", 0.0),
        "summary": result.get("summary", ""),
        "error_code": result.get("error_code", ""),
        "error_detail": sandbox_store.redact_text(
            result.get("error_detail") or "", limit=1000),
        "artifacts": [
            {key: item.get(key) for key in ("path", "status", "size", "artifact_id", "filename")}
            for item in (result.get("artifacts") or [])
            if isinstance(item, dict)
        ],
        "steps_total": len(audit),
        "step_offset": step_offset,
        "steps": _audit_steps(record, offset=step_offset, limit=step_limit),
        "audit_tail": [
            {key: entry.get(key) for key in ("step", "tool", "ok", "exit_code")}
            for entry in audit[-5:]
        ],
    }


def _build_credential_injection(credential_ids: list[str] | None) -> dict[str, Any] | None:
    """Resolve vault credential ids to last-hop injection material.

    Returns None when no credentials were requested.  Vault failures are
    re-raised as SandboxTaskError carrying the vault's stable error code
    (credential_disabled_or_missing / vault_key_unavailable / ...).
    """
    if not credential_ids:
        return None
    from core import credential_vault

    try:
        return credential_vault.build_injection([str(item) for item in credential_ids])
    except credential_vault.VaultError as exc:
        raise SandboxTaskError(exc.code) from exc


def _register_task_secrets(task_id: str, injection: dict[str, Any] | None) -> None:
    if not injection:
        return
    from core.sensitive_redaction import register_active_secrets

    register_active_secrets(task_id, list(injection.get("secrets") or []))


def _clear_task_secrets(task_id: str) -> None:
    from core.sensitive_redaction import clear_active_secrets

    clear_active_secrets(task_id)


async def start_sandbox_task(
    principal: TaskPrincipal,
    *,
    goal: str,
    context_brief: str = "",
    expected_outputs: list[str] | None = None,
    request_id: str,
    origin: str = "tool",
    credential_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Create a sandbox task and return an immediate acceptance receipt."""
    config = None
    if not sandbox_enabled(config):
        raise SandboxTaskError("sandbox_not_enabled")
    provider = _provider(config)
    if provider is None:
        raise SandboxTaskError("sandbox_not_configured")
    injection = _build_credential_injection(credential_ids)
    block = get_sandbox_config(config)
    quota = quota_from_config(block)
    if len(_running) >= quota.max_concurrent_sessions:
        raise SandboxTaskError("sandbox_concurrency_exceeded")
    goal = str(goal or "").strip()
    if not goal:
        raise SandboxTaskError("sandbox_goal_required")
    fingerprint = hashlib.sha256(
        json.dumps([origin, request_id, goal, context_brief, expected_outputs or []],
                   ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    receipt, created = task_manager.create_task(
        principal,
        capability=CAPABILITY,
        source="autonomy" if origin == "autonomy_loop" else "tool",
        idempotency_key=f"sandbox-task:{origin}:{request_id}",
        ttl_seconds=quota.task_ttl_s,
        retry_policy=RetryPolicy.NEVER.value,
        causation_ref=CausationRef("tool_request", fingerprint),
        request_fingerprint=fingerprint,
        request_summary={"kind": "sandbox_task"},
    )
    task_id = receipt["task_id"]
    if not created:
        existing = sandbox_store.load_record(principal.uid, principal.char_id, task_id)
        if existing is not None:
            return _public_record(existing)
        return {"task_id": task_id, "status": receipt["status"], "duplicate": True}
    lease = task_manager.claim_next(principal, task_id=task_id, capabilities={CAPABILITY})
    if lease is None:
        raise SandboxTaskError("sandbox_task_claim_failed")
    from core.agent_runtime.work_sessions import (
        create_work_session,
        start_work_session,
    )

    session = create_work_session(
        principal,
        task_id=task_id,
        capability=CAPABILITY,
        artifact_kind="sandbox_artifact",
        context=(goal + "\n" + str(context_brief or ""))[:12000],
        idempotency_key=f"sandbox-session:{task_id}",
    )
    start_work_session(principal, session["work_session_id"])
    request = SandboxTaskRequest(
        task_id=task_id,
        uid=principal.uid,
        char_id=principal.char_id,
        goal=goal[:MAX_GOAL_CHARS],
        context_brief=str(context_brief or "")[:MAX_CONTEXT_BRIEF_CHARS],
        expected_outputs=[str(item)[:256] for item in (expected_outputs or [])][:MAX_EXPECTED_OUTPUTS],
        quota=quota,
    )
    record: dict[str, Any] = {
        "task_id": task_id,
        "uid": principal.uid,
        "char_id": principal.char_id,
        "status": "running",
        "created_at": time.time(),
        "updated_at": time.time(),
        "goal_digest": hashlib.sha256(goal.encode("utf-8")).hexdigest(),
        "goal_preview": sandbox_store.redact_text(goal, limit=400),
        "max_steps": quota.max_steps,
        "work_session_id": session["work_session_id"],
        "audit": [],
        "result": None,
        "reported_at": None,
    }
    sandbox_store.save_record(record)
    _register_task_secrets(task_id, injection)
    cancel_event = asyncio.Event()
    background = asyncio.create_task(
        _run_and_finish(
            principal, lease, request, provider, cancel_event,
            injection=injection,
        )
    )
    _running[task_id] = {"task": background, "cancel_event": cancel_event}
    return {"task_id": task_id, "status": "running", "accepted": True}


async def _run_and_finish(principal, lease, request, provider, cancel_event, resume=None,
                        injection: dict[str, Any] | None = None) -> None:
    from core.agent_runtime.sandbox_worker import SandboxWorkerRunner

    task_id = request.task_id
    from core.agent_runtime.chat_tasks import owns_reply
    if owns_reply(principal, task_id):
        # asyncio copies the context but not its mutable attachment list. A
        # fast worker must never attach its file to both the dispatch and reply.
        from core.tools.chat_artifacts import begin_turn_collection
        begin_turn_collection()
    record = sandbox_store.load_record(principal.uid, principal.char_id, task_id) or {}

    def _on_audit(entry: dict[str, Any]) -> None:
        sandbox_store.append_audit(record, entry)
        sandbox_store.save_record(record)

    runner = SandboxWorkerRunner(provider, chat_turn=_chat_turn_override)
    try:
        outcome = await runner.run(
            request, cancel_event=cancel_event, on_audit=_on_audit, resume=resume,
            session_env=(injection or {}).get("env") or None,
            credential_note=_handles_note(injection),
        )
    except asyncio.CancelledError:
        outcome = None
    if outcome is not None and outcome.waiting_input is not None:
        # Parked, not finished: freeze the park state into the record, keep
        # the lease/request in-process for reply_sandbox_task, wake the main
        # brain, and leave TaskManager/WorkSession open (non-terminal).
        waiting = outcome.waiting_input
        record["status"] = "waiting_input"
        record["waiting"] = {
            "session_id": waiting["session_id"],
            "messages": waiting["messages"],
            "steps_used": waiting["steps_used"],
            "question": waiting["question"],
            "need_credential": waiting["need_credential"],
            "credential_hint": waiting["credential_hint"],
            "asked_at": time.time(),
        }
        record["steps_used"] = waiting["steps_used"]
        record["updated_at"] = time.time()
        sandbox_store.save_record(record)
        _waiting[task_id] = {
            "lease": lease, "request": request, "provider": provider,
            "session_id": waiting["session_id"],
        }
        from core.agent_runtime.chat_tasks import set_waiting
        set_waiting(principal, task_id, True)
        _emit_waiting_signal(principal, record)
        _running.pop(task_id, None)
        # This leg is over; a reply leg re-registers its own injected values.
        _clear_task_secrets(task_id)
        return
    try:
        if outcome is None:
            from core.agent_runtime.sandbox_contracts import SandboxTaskResult

            outcome_result = SandboxTaskResult(
                task_id=task_id, status="cancelled", summary="Runner task was cancelled."
            )
            artifact_bytes: dict[str, bytes] = {}
        else:
            outcome_result = outcome.result
            artifact_bytes = _scrub_artifact_bytes(outcome.artifact_bytes, injection)
        stored_artifacts = _store_artifacts(principal, outcome_result.artifacts, artifact_bytes)
        if outcome_result.status == "completed" and not any(
            item.get("artifact_id") for item in stored_artifacts
        ):
            # WorkSession 的 sandbox_artifact 契约要求终态挂一个产物：用脱敏
            # 结论摘要作为结果产物（同时经 turn_sink 随主脑汇报下发）。
            try:
                from core.tools import chat_artifacts

                raw = chat_artifacts.write_artifact(
                    f"sandbox-result-{task_id[:8]}.md",
                    outcome_result.summary or "(no summary)",
                    user_id=principal.uid, char_id=principal.char_id,
                )
                stored_artifacts.append({
                    "path": "result-summary.md", "status": "ready",
                    "artifact_id": json.loads(raw)["id"],
                    "filename": f"sandbox-result-{task_id[:8]}.md",
                })
            except Exception:
                logger.warning("sandbox summary artifact store failed", exc_info=True)
        result_dict = outcome_result.to_dict()
        result_dict["artifacts"] = stored_artifacts
        record["status"] = outcome_result.status
        record["result"] = result_dict
        record["updated_at"] = time.time()
        sandbox_store.save_record(record)
        _finish_task_manager(principal, lease, outcome_result)
        _finish_work_session(principal, record, outcome_result)
        _emit_completion_signal(principal, record, outcome_result)
    finally:
        _running.pop(task_id, None)
        _clear_task_secrets(task_id)


def _store_artifacts(principal, artifacts, artifact_bytes) -> list[dict[str, Any]]:
    """Land pulled artifacts in chat_artifacts (text) / image store (binary)."""
    stored: list[dict[str, Any]] = []
    for item in artifacts:
        entry = dict(item)
        if entry.get("status") == "ready":
            data = artifact_bytes.get(str(entry.get("path") or ""))
            if data is not None:
                filename = Path(str(entry["path"])).name
                try:
                    from core.tools import chat_artifacts

                    suffix = Path(filename).suffix.lower()
                    if suffix in chat_artifacts.IMAGE_EXTENSIONS:
                        record = chat_artifacts.store_generated_image(
                            data, ext=suffix, user_id=principal.uid, char_id=principal.char_id
                        )
                        entry["artifact_id"] = record["id"]
                        entry["filename"] = record["filename"]
                    else:
                        raw = chat_artifacts.write_artifact(
                            filename, data.decode("utf-8"),
                            user_id=principal.uid, char_id=principal.char_id,
                        )
                        entry["artifact_id"] = json.loads(raw)["id"]
                        entry["filename"] = filename
                except Exception:
                    entry["status"] = "store_failed"
                    logger.warning("sandbox artifact store failed", exc_info=True)
        stored.append(entry)
    return stored


def _finish_task_manager(principal, lease, result) -> None:
    metadata = {
        "outcome_code": result.status,
        "counters": {"steps": result.steps_used, "artifacts": len(result.artifacts)},
    }
    try:
        if result.status == "completed":
            task_manager.complete_task(principal, lease, result_metadata=metadata)
        elif result.status == "cancelled":
            try:
                task_manager.acknowledge_cancel(principal, lease)
            except Exception:
                task_manager.fail_task(principal, lease, error_code="sandbox_cancelled")
        elif result.status == "outcome_unknown":
            task_manager.unknown_task(
                principal, lease,
                error_code=result.error_code or "outcome_unknown",
                recovery_reason="sandbox_result_unknown",
            )
        else:
            task_manager.fail_task(
                principal, lease, error_code=result.error_code or f"sandbox_{result.status}"
            )
    except Exception:
        logger.warning("sandbox task manager finish failed", exc_info=True)


def _finish_work_session(principal, record, result) -> None:
    session_id = record.get("work_session_id")
    if not session_id:
        return
    try:
        from core.agent_runtime import work_sessions

        if result.status == "completed":
            artifact_id = next(
                (item.get("artifact_id") for item in (record.get("result") or {}).get("artifacts") or []
                 if isinstance(item, dict) and item.get("artifact_id")),
                "",
            )
            work_sessions.complete_work_session(
                principal, session_id, artifact_id=str(artifact_id or ""), artifact_version=1
            )
        elif result.status == "cancelled":
            work_sessions.cancel_work_session(principal, session_id)
        elif result.status == "outcome_unknown":
            work_sessions.unknown_work_session(principal, session_id)
        else:
            work_sessions.fail_work_session(
                principal, session_id, error_code=result.error_code or "sandbox_failed"
            )
    except Exception:
        logger.warning("sandbox work session finish failed", exc_info=True)


def _emit_completion_signal(principal, record, result) -> None:
    """Wake the main brain via autonomy; the gate/Dream layers decide delivery."""
    try:
        from core.agent_runtime.goal_loop import consume_task_result
        consume_task_result(principal.uid, principal.char_id, record["task_id"])
    except Exception:
        logger.warning("Goal sandbox result reconciliation deferred", exc_info=True)
    try:
        from core.autonomy.models import ActionMode, Signal
        from core.autonomy.store import enqueue_signal

        from core.agent_runtime.chat_tasks import owns_reply
        if owns_reply(principal, record["task_id"]):
            return
        signal = Signal(
            source="sandbox_task_completed",
            reason="A cloud sandbox task finished and may be reported to the owner.",
            evidence=[{
                "fact": "sandbox_task_completed",
                "task_id": record["task_id"],
                "source_ref": f"sandbox-task:{record['task_id']}",
                "read_tool": "get_sandbox_task",
                "status": result.status,
                "summary": result.summary[:300],
                "artifact_count": len(result.artifacts),
            }],
            expiry=time.time() + 3600,
            priority=0.6,
            action_mode=ActionMode.TALK.value,
        )
        enqueue_signal(
            principal.uid, principal.char_id, signal,
            dedupe_key=f"sandbox-task:{record['task_id']}",
        )
        # Delivered: mark reported so the live status hint stops resurfacing
        # this terminal task (idempotent — only the first delivery stamps).
        if record.get("reported_at") is None:
            record["reported_at"] = time.time()
            sandbox_store.save_record(record)
    except Exception:
        logger.warning("sandbox completion signal failed", exc_info=True)


def _emit_waiting_signal(principal, record) -> None:
    """Wake the main brain via the same autonomy signal queue as completions."""
    try:
        from core.autonomy.models import ActionMode, Signal
        from core.autonomy.store import enqueue_signal

        waiting = record.get("waiting") or {}
        signal = Signal(
            source="sandbox_task_waiting_input",
            reason="A cloud sandbox subagent parked itself and asked its supervisor a question.",
            evidence=[{
                "fact": "sandbox_task_waiting_input",
                "task_id": record["task_id"],
                "source_ref": f"sandbox-task:{record['task_id']}",
                "read_tool": "reply_sandbox_task",
                "status": "waiting_input",
                "question": str(waiting.get("question") or "")[:300],
                "need_credential": bool(waiting.get("need_credential")),
            }],
            expiry=time.time() + 3600,
            priority=0.7,
            action_mode=ActionMode.TALK.value,
        )
        enqueue_signal(
            principal.uid, principal.char_id, signal,
            dedupe_key=(
                f"sandbox-task:{record['task_id']}:waiting:"
                f"{int(waiting.get('steps_used') or 0)}"
            ),
        )
    except Exception:
        logger.warning("sandbox waiting signal failed", exc_info=True)


def get_sandbox_task(
    principal: TaskPrincipal,
    task_id: str,
    *,
    step_offset: int = 0,
    step_limit: int = 20,
    collect_artifacts: bool = True,
) -> dict[str, Any]:
    record = sandbox_store.load_record(principal.uid, principal.char_id, task_id)
    if record is None:
        raise SandboxTaskError("sandbox_task_not_found")
    if record["status"] in _TERMINAL and record.get("reported_at") is None:
        # The main brain has now seen this terminal result: stamp it so the
        # live status hint does not resurface it every turn (idempotent).
        record["reported_at"] = time.time()
        sandbox_store.save_record(record)
    offset = max(0, int(step_offset or 0))
    limit = min(100, max(1, int(step_limit or 20)))
    public = _public_record(record, step_offset=offset, step_limit=limit)
    if collect_artifacts and record["status"] in _TERMINAL:
        _collect_terminal_artifacts(principal, record)
    return public


def list_sandbox_tasks(
    principal: TaskPrincipal, *, status: str = "", limit: int = 10
) -> dict[str, Any]:
    """Recent sandbox task summaries for this (uid, char_id) scope only."""
    records = sandbox_store.iter_scope_records(principal.uid, principal.char_id)
    wanted = str(status or "").strip()
    bounded = min(50, max(1, int(limit or 10)))
    tasks: list[dict[str, Any]] = []
    for record in sorted(
        records, key=lambda r: float(r.get("updated_at") or 0), reverse=True
    ):
        if wanted and str(record.get("status") or "") != wanted:
            continue
        result = record.get("result") or {}
        tasks.append({
            "task_id": record.get("task_id"),
            "status": record.get("status"),
            "goal_preview": _goal_preview(record, limit=200),
            "steps_used": _steps_used(record),
            "max_steps": _max_steps(record),
            "created_at": record.get("created_at"),
            "updated_at": record.get("updated_at"),
            "artifact_count": len(result.get("artifacts") or []),
        })
        if len(tasks) >= bounded:
            break
    return {"tasks": tasks, "count": len(tasks)}


def _collect_terminal_artifacts(principal, record) -> None:
    """Attach stored artifacts to the current turn collection, if one is live.

    Delivery downstream flows through the unified turn sink; without a live
    collection this is a no-op and artifacts stay addressable by id.
    """
    result = record.get("result") or {}
    for item in result.get("artifacts") or []:
        artifact_id = item.get("artifact_id") if isinstance(item, dict) else None
        if not artifact_id:
            continue
        try:
            from core.tools import chat_artifacts

            stored = chat_artifacts.get_artifact_record(
                str(artifact_id), uid=principal.uid, char_id=principal.char_id
            )
            if stored is not None:
                chat_artifacts._collect(stored)
        except Exception:
            pass


async def reply_sandbox_task(
    principal: TaskPrincipal,
    task_id: str,
    *,
    reply_text: str = "",
    credential_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Resume a waiting_input task in place with the supervisor's reply.

    The parked provider session is verified through the provider itself
    before resuming.  If it was already recycled (idle destroy / TTL), the
    task lands honestly in failed with outcome_unknown semantics instead of
    pretending the reply was delivered.  ``credential_ids`` (PR-3) are
    validated against the Credential Vault — every id must exist and be
    enabled — and injected into the resumed session as one-shot env vars;
    the subagent only ever sees the handle names.
    """
    injection = _build_credential_injection(credential_ids)
    record = sandbox_store.load_record(principal.uid, principal.char_id, task_id)
    if record is None:
        raise SandboxTaskError("sandbox_task_not_found")
    if record.get("status") != "waiting_input":
        raise SandboxTaskError("sandbox_task_not_waiting_input")
    waiting = record.get("waiting") or {}
    session_id = str(waiting.get("session_id") or "")
    ctx = _waiting.get(task_id)
    provider = (ctx or {}).get("provider") or _provider(None)
    session_alive = False
    if provider is not None and session_id:
        try:
            await provider.list_files(session_id, "")
            session_alive = True
        except Exception:
            session_alive = False
    if not session_alive or ctx is None:
        return _fail_waiting_task(principal, record, ctx)
    record["status"] = "running"
    record["updated_at"] = time.time()
    sandbox_store.save_record(record)
    _waiting.pop(task_id, None)
    from core.agent_runtime.chat_tasks import set_waiting
    set_waiting(principal, task_id, False)
    _register_task_secrets(task_id, injection)
    resume = {
        "session_id": session_id,
        "messages": waiting.get("messages") or [],
        "steps_used": int(waiting.get("steps_used") or 0),
        "reply_text": str(reply_text or ""),
    }
    cancel_event = asyncio.Event()
    background = asyncio.create_task(
        _run_and_finish(
            principal, ctx["lease"], ctx["request"], provider, cancel_event,
            resume=resume, injection=injection,
        )
    )
    _running[task_id] = {"task": background, "cancel_event": cancel_event}
    return {"task_id": task_id, "status": "running", "resumed": True}


def _fail_waiting_task(principal, record, ctx) -> dict[str, Any]:
    """Terminal landing for a parked task whose session can no longer resume."""
    from core.agent_runtime.sandbox_contracts import SandboxTaskResult

    result = SandboxTaskResult(
        task_id=record["task_id"],
        status="failed",
        summary=(
            "The sandbox session was already recycled before the reply "
            "arrived, so the parked work's outcome is unknown "
            "(outcome_unknown). Please re-dispatch the task."
        ),
        error_code="sandbox_session_not_found",
        steps_used=int((record.get("waiting") or {}).get("steps_used") or 0),
    )
    result_dict = result.to_dict()
    result_dict["artifacts"] = []
    record["status"] = "failed"
    record["result"] = result_dict
    record["updated_at"] = time.time()
    sandbox_store.save_record(record)
    _waiting.pop(record["task_id"], None)
    _clear_task_secrets(record["task_id"])
    lease = (ctx or {}).get("lease")
    if lease is not None:
        _finish_task_manager(principal, lease, result)
    _finish_work_session(principal, record, result)
    _emit_completion_signal(principal, record, result)
    return _public_record(record)


def format_live_status_hint(uid: str, char_id: str) -> str:
    """Compact read-only sandbox status lines for the prompt layer (1-4 lines).

    Covers running tasks, waiting_input tasks (with the subagent's question
    summary) and terminal tasks not yet reported (``reported_at is None``;
    records written before PR-2 have no such field and count as unreported).
    Returns "" when there is nothing worth surfacing.  Never raises.
    """
    try:
        records = sandbox_store.iter_scope_records(uid, char_id)
    except Exception:
        return ""
    lines: list[str] = []
    for record in sorted(
        records, key=lambda r: float(r.get("updated_at") or 0), reverse=True
    ):
        status = str(record.get("status") or "")
        task_ref = str(record.get("task_id") or "")[:8]
        if status == "waiting_input":
            question = str((record.get("waiting") or {}).get("question") or "")[:80]
            lines.append(
                f"云沙盒子代理（任务 {task_ref}）停下来问：{question}"
                "——需要你用 reply_sandbox_task 回复它，或先问主人。"
            )
        elif status == "running":
            audit = record.get("audit") or []
            last_tool = str(audit[-1].get("tool") or "") if audit else ""
            progress = f"已执行 {_steps_used(record)}/{_max_steps(record)} 步"
            if last_tool:
                progress += f"，最近：{last_tool}"
            lines.append(f"云沙盒任务 {task_ref} 正在后台运行中（{progress}）。")
        elif status in _TERMINAL and record.get("reported_at") is None:
            from core.agent_runtime.chat_tasks import owns_reply
            if owns_reply(TaskPrincipal.reality(uid, char_id), record["task_id"]):
                continue
            summary = str((record.get("result") or {}).get("summary") or "")[:60]
            lines.append(f"云沙盒任务 {task_ref} 已结束（{status}），结果还没转述给主人：{summary}")
        if len(lines) >= 4:
            break
    return "\n".join(lines[:4])


def cancel_sandbox_task(principal: TaskPrincipal, task_id: str) -> dict[str, Any]:
    record = sandbox_store.load_record(principal.uid, principal.char_id, task_id)
    if record is None:
        raise SandboxTaskError("sandbox_task_not_found")
    if record["status"] in _TERMINAL:
        return _public_record(record)
    if record["status"] == "waiting_input":
        # No runner is alive to observe a cancel event: land the parked task
        # as cancelled directly and best-effort destroy its frozen session.
        from core.agent_runtime.sandbox_contracts import SandboxTaskResult

        ctx = _waiting.pop(task_id, None)
        result = SandboxTaskResult(
            task_id=task_id,
            status="cancelled",
            summary="Cancelled while waiting for supervisor input.",
            steps_used=int((record.get("waiting") or {}).get("steps_used") or 0),
        )
        result_dict = result.to_dict()
        result_dict["artifacts"] = []
        record["status"] = "cancelled"
        record["result"] = result_dict
        record["updated_at"] = time.time()
        sandbox_store.save_record(record)
        _clear_task_secrets(task_id)
        if ctx is not None:
            _finish_task_manager(principal, ctx["lease"], result)
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(
                    ctx["provider"].destroy_session(str(ctx.get("session_id") or ""))
                )
            except RuntimeError:
                pass
        _finish_work_session(principal, record, result)
        return _public_record(record)
    try:
        task_manager.request_cancel(principal, task_id)
    except Exception:
        pass
    running = _running.get(task_id)
    if running is not None:
        running["cancel_event"].set()
    record["status"] = "cancelling"
    record["updated_at"] = time.time()
    sandbox_store.save_record(record)
    return _public_record(record)


def _observability_item(record: dict[str, Any]) -> dict[str, Any]:
    result = record.get("result") or {}
    audit = record.get("audit") or []
    status = str(record.get("status") or "unknown")
    waiting = record.get("waiting") or {}
    return {
        "task_id": record.get("task_id"),
        "status": status,
        "uid": record.get("uid"),
        "char_id": record.get("char_id"),
        "created_at": record.get("created_at"),
        "updated_at": record.get("updated_at"),
        "steps_used": _steps_used(record),
        "max_steps": _max_steps(record),
        "duration_s": result.get("duration_s", 0.0),
        "goal_preview": _goal_preview(record, limit=120),
        "waiting_question": (
            sandbox_store.redact_text(waiting.get("question") or "", limit=160)
            if status == "waiting_input" else ""
        ),
        "artifact_count": len(result.get("artifacts") or []),
        "last_tool": str(audit[-1].get("tool") or "") if audit else "",
        "audit_tail": [
            {key: entry.get(key) for key in ("step", "tool", "ok", "exit_code")}
            for entry in audit[-3:]
        ],
    }


def observability_snapshot(
    limit: int = 100, *, status: str = "", uid: str = "", char_id: str = ""
) -> dict[str, Any]:
    """Redacted aggregate for the admin observability endpoint.

    Contains counts and bounded, redacted metadata only: no raw goal text
    beyond a redacted preview, no summaries, no host paths, no credentials.
    """
    records = sandbox_store.iter_all_records(limit=500)
    records = [
        record for record in records
        if (not status or str(record.get("status") or "") == status)
        and (not uid or str(record.get("uid") or "") == uid)
        and (not char_id or str(record.get("char_id") or "") == char_id)
    ][: max(1, int(limit or 100))]
    by_status: dict[str, int] = {}
    steps: list[int] = []
    durations: list[float] = []
    quota_hits = 0
    items: list[dict[str, Any]] = []
    for record in records:
        status = str(record.get("status") or "unknown")
        by_status[status] = by_status.get(status, 0) + 1
        result = record.get("result") or {}
        if result:
            steps.append(int(result.get("steps_used") or 0))
            durations.append(float(result.get("duration_s") or 0.0))
            quota_hits += sum(int(v) for v in (result.get("quota_hits") or {}).values())
        items.append(_observability_item(record))
    snap = capability_snapshot()
    return {
        "enabled": snap["enabled"],
        "configured": snap["configured"],
        "provider": snap["provider"],
        "running": snap["running"],
        "total": len(records),
        "by_status": by_status,
        "avg_steps": round(sum(steps) / len(steps), 2) if steps else 0.0,
        "avg_duration_s": round(sum(durations) / len(durations), 3) if durations else 0.0,
        "quota_hits": quota_hits,
        "items": items,
    }


def observability_task_detail(
    task_id: str, *, uid: str = "", char_id: str = ""
) -> dict[str, Any] | None:
    """One task's full redacted board detail for the admin observability API.

    The frozen ``waiting.messages`` are never returned — only the question
    metadata.  Artifact entries resolve through chat_artifacts when they
    carry an artifact_id, so download/preview URLs match the chat routes.
    """
    record: dict[str, Any] | None = None
    if uid and char_id:
        record = sandbox_store.load_record(uid, char_id, task_id)
    if record is None:
        for candidate in sandbox_store.iter_all_records(limit=500):
            if str(candidate.get("task_id") or "") != str(task_id):
                continue
            if uid and str(candidate.get("uid") or "") != uid:
                continue
            if char_id and str(candidate.get("char_id") or "") != char_id:
                continue
            record = candidate
            break
    if record is None:
        return None
    result = record.get("result") or {}
    waiting = record.get("waiting") or {}
    status = str(record.get("status") or "unknown")
    artifacts: list[dict[str, Any]] = []
    for item in result.get("artifacts") or []:
        if not isinstance(item, dict):
            continue
        entry: dict[str, Any] = {
            "artifact_id": item.get("artifact_id") or "",
            "filename": item.get("filename") or Path(str(item.get("path") or "")).name,
            "mime": "application/octet-stream",
            "size": int(item.get("size") or 0),
            "previewable": False,
            "download_url": "",
            "preview_url": "",
        }
        if item.get("artifact_id"):
            try:
                from core.tools import chat_artifacts

                stored = chat_artifacts.get_artifact_record(
                    str(item["artifact_id"]),
                    uid=str(record.get("uid") or ""),
                    char_id=str(record.get("char_id") or ""),
                )
                if stored is not None:
                    payload = chat_artifacts.public_payload(stored)
                    entry.update({
                        "filename": payload["filename"],
                        "mime": payload["mime"],
                        "size": payload["size"],
                        "previewable": bool(payload["previewable"]),
                        "preview_v1": payload["preview_v1"],
                        "download_url": payload["download_url"],
                        "preview_url": payload.get("preview_url", ""),
                    })
            except Exception:
                pass
        artifacts.append(entry)
    return {
        "task_id": record.get("task_id"),
        "status": status,
        "uid": record.get("uid"),
        "char_id": record.get("char_id"),
        "created_at": record.get("created_at"),
        "updated_at": record.get("updated_at"),
        "steps_used": _steps_used(record),
        "max_steps": _max_steps(record),
        "duration_s": result.get("duration_s", 0.0),
        "error_code": result.get("error_code", ""),
        "error_detail": sandbox_store.redact_text(
            result.get("error_detail") or "", limit=1000),
        "goal_preview": _goal_preview(record, limit=400),
        "summary": sandbox_store.redact_text(result.get("summary") or "", limit=1000),
        "waiting": (
            {
                "question": sandbox_store.redact_text(waiting.get("question") or "", limit=400),
                "need_credential": bool(waiting.get("need_credential")),
                "credential_hint": sandbox_store.redact_text(
                    waiting.get("credential_hint") or "", limit=200),
                "asked_at": waiting.get("asked_at"),
            }
            if status == "waiting_input" else None
        ),
        "audit": _audit_steps(record),
        "artifacts": artifacts,
    }


async def shutdown() -> None:
    tasks = [entry["task"] for entry in list(_running.values()) if not entry["task"].done()]
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
    for ctx in list(_waiting.values()):
        try:
            await ctx["provider"].destroy_session(str(ctx.get("session_id") or ""))
        except Exception:
            pass
    _waiting.clear()
