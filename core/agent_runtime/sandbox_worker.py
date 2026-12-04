"""Sandbox subagent runner: a complete multi-step agent with no persona.

The runner builds a purely technical system prompt and runs its own tool
loop against a SandboxProvider session.  It physically never imports or
reads the persona, memory-layer, episodic, mood or short-term modules: the
only inputs are the bounded SandboxTaskRequest fields.  Its internal tools
(sandbox_bash / sandbox_read_file / ...) exist only inside this loop and are
never registered in the main chat tool registry.

Failure honesty: budget exhaustion, cancellation, provider loss and LLM
errors all land in explicit terminal statuses; nothing is silently swallowed
or reported as success.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from core.agent_runtime import sandbox_store
from core.agent_runtime.sandbox_contracts import (
    SandboxTaskRequest,
    SandboxTaskResult,
)
from core.agent_runtime.sandbox_provider import (
    SandboxProvider,
    SandboxProviderError,
)

SANDBOX_SYSTEM_PROMPT = """You are an automated execution agent working inside an isolated sandbox container.
Complete the assigned technical task using the provided tools.

Rules:
- Work only inside the sandbox working directory. Never ask for credential values, host paths, or any data outside the sandbox directly; no plaintext secret will ever be provided to you.
- If you are genuinely blocked on a decision only your supervisor can make, or you need the owner to supply a credential (you may only describe which site/account it is for, never receive its value), call sandbox_ask_supervisor and stop. Your session and progress are preserved and the task resumes in place once the supervisor replies.
- Verify before you conclude: run the command, read the output, and check results instead of guessing.
- If a command fails, read the error, adjust, and retry within budget. Report failures honestly; never fabricate output or claim success you did not observe.
- Keep steps purposeful. When the task is done, call sandbox_submit_result with a concise factual summary and the relative paths of any files that should be returned.
- Your summary is a technical report for an automated supervisor: facts, outcomes, and blockers only."""

_BUDGET_REMINDER = (
    "Budget reminder: you are near the step/time budget. Stop exploring, "
    "verify what you have, and call sandbox_submit_result now with an honest summary."
)


def _tool_schema(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": required},
        },
    }


SANDBOX_TOOL_SCHEMAS: list[dict] = [
    _tool_schema(
        "sandbox_bash",
        "Run one shell command in the sandbox working directory.",
        {
            "command": {"type": "string", "description": "Shell command to execute."},
            "timeout_s": {"type": "integer", "description": "Optional per-command timeout in seconds."},
        },
        ["command"],
    ),
    _tool_schema(
        "sandbox_read_file",
        "Read a UTF-8 text file inside the sandbox.",
        {"path": {"type": "string", "description": "Sandbox-relative file path."}},
        ["path"],
    ),
    _tool_schema(
        "sandbox_write_file",
        "Write (create or overwrite) a UTF-8 text file inside the sandbox.",
        {
            "path": {"type": "string", "description": "Sandbox-relative file path."},
            "content": {"type": "string", "description": "Full file content."},
        },
        ["path", "content"],
    ),
    _tool_schema(
        "sandbox_edit_file",
        "Replace the first exact occurrence of old_text in a sandbox file.",
        {
            "path": {"type": "string", "description": "Sandbox-relative file path."},
            "old_text": {"type": "string", "description": "Exact text to replace."},
            "new_text": {"type": "string", "description": "Replacement text."},
        },
        ["path", "old_text", "new_text"],
    ),
    _tool_schema(
        "sandbox_list_files",
        "List files in a sandbox directory.",
        {"path": {"type": "string", "description": "Optional sandbox-relative directory."}},
        [],
    ),
    _tool_schema(
        "sandbox_ask_supervisor",
        "Park this task and ask your supervisor a question. Use only when blocked on a supervisor/owner decision or when a credential is required. Your sandbox session, conversation and step budget are frozen (not destroyed) and the task resumes in place after the supervisor replies via reply_sandbox_task. Never put any secret value in the question or hint.",
        {
            "question": {"type": "string", "description": "The single question to ask the supervisor, with enough context to answer it."},
            "need_credential": {"type": "boolean", "description": "True when answering requires the owner to supply a credential."},
            "credential_hint": {"type": "string", "description": "Metadata only: which site/account the credential is for (site name, URL, username). Never a secret value."},
        },
        ["question"],
    ),
    _tool_schema(
        "sandbox_submit_result",
        "Finish the task: submit the final summary and artifact paths to return.",
        {
            "summary": {"type": "string", "description": "Concise factual summary of what was done and verified."},
            "artifacts": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Sandbox-relative paths of files to return to the supervisor.",
            },
        },
        ["summary"],
    ),
]

SANDBOX_TOOL_NAMES = frozenset(
    schema["function"]["name"] for schema in SANDBOX_TOOL_SCHEMAS
)


@dataclass
class SandboxRunOutcome:
    result: SandboxTaskResult | None
    artifact_bytes: dict[str, bytes] = field(default_factory=dict)
    audit: list[dict[str, Any]] = field(default_factory=list)
    # Set instead of ``result`` when the subagent parked itself with
    # sandbox_ask_supervisor: {session_id, messages, steps_used, question,
    # need_credential, credential_hint}.  The session is left alive.
    waiting_input: dict[str, Any] | None = None


ChatTurnCallable = Callable[..., Awaitable[Any]]


def _freeze_messages(messages: list[dict]) -> list[dict]:
    """Snapshot loop messages for a waiting_input park (redacted, bounded).

    Frozen messages are persisted in sandbox_store and replayed on resume,
    so every text field passes through the store redactor first and the
    internal ``_submitted``/``_asked`` markers are stripped.
    """
    frozen: list[dict] = []
    for message in messages:
        clean = {
            key: value for key, value in message.items()
            if key in {"role", "content", "tool_call_id", "tool_calls", "name"}
        }
        if isinstance(clean.get("content"), str):
            clean["content"] = sandbox_store.redact_text(clean["content"], limit=8000)
        frozen.append(clean)
    return frozen


class SandboxWorkerRunner:
    """Multi-step tool loop bound to one sandbox session."""

    def __init__(
        self,
        provider: SandboxProvider,
        *,
        chat_turn: ChatTurnCallable | None = None,
    ) -> None:
        self._provider = provider
        self._chat_turn = chat_turn

    async def _llm(self, messages: list[dict], tools: list[dict]) -> Any:
        if self._chat_turn is not None:
            return await self._chat_turn(
                messages, tools, call_category="sandbox_worker"
            )
        from core.llm_client import chat_turn

        return await chat_turn(messages, tools, call_category="sandbox_worker")

    def _user_brief(self, request: SandboxTaskRequest, credential_note: str = "") -> str:
        parts = [f"Task: {request.goal}"]
        if credential_note:
            # Handle names + site/username metadata only; never a secret.
            parts.append(credential_note)
        if request.context_brief:
            parts.append(f"Context: {request.context_brief}")
        if request.expected_outputs:
            parts.append("Expected outputs: " + "; ".join(request.expected_outputs))
        quota = request.quota
        parts.append(
            "Sandbox limits: "
            f"max {quota.max_steps} steps, {quota.task_ttl_s}s total, "
            f"{quota.cmd_timeout_s}s per command, {quota.memory_mb}MB memory."
        )
        return "\n".join(parts)

    async def run(
        self,
        request: SandboxTaskRequest,
        *,
        cancel_event: asyncio.Event | None = None,
        on_audit: Callable[[dict[str, Any]], None] | None = None,
        resume: dict[str, Any] | None = None,
        session_env: dict[str, str] | None = None,
        credential_note: str = "",
    ) -> SandboxRunOutcome:
        """Run the tool loop; with ``resume`` continue a parked session in place.

        ``resume`` carries {session_id, messages, steps_used, reply_text} as
        frozen by an earlier sandbox_ask_supervisor park.  The same provider
        session is reused (never recreated); a vanished session surfaces as
        outcome_unknown through the normal provider-error path.
        """
        started = time.monotonic()
        audit: list[dict[str, Any]] = []

        def _audit(entry: dict[str, Any]) -> None:
            audit.append(entry)
            if on_audit is not None:
                on_audit(entry)

        def _finish(status: str, summary: str = "", error_code: str = "",
                    artifacts: list[dict[str, Any]] | None = None,
                    artifact_bytes: dict[str, bytes] | None = None,
                    steps: int = 0) -> SandboxRunOutcome:
            result = SandboxTaskResult(
                task_id=request.task_id,
                status=status,
                summary=sandbox_store.redact_text(summary, limit=2000),
                steps_used=steps,
                duration_s=round(time.monotonic() - started, 3),
                artifacts=artifacts or [],
                error_code=error_code,
            )
            return SandboxRunOutcome(result=result, artifact_bytes=artifact_bytes or {}, audit=audit)

        keep_session = False
        if resume is not None:
            session_id = str(resume.get("session_id") or "")
            if not session_id:
                return _finish("failed", error_code="sandbox_session_not_found")
        else:
            try:
                session_id = await self._provider.create_session(request.quota)
            except SandboxProviderError as exc:
                return _finish("failed", error_code=exc.code)
            except Exception:
                return _finish("failed", error_code="sandbox_provider_error")
        if session_env:
            # Last-hop injection: plaintext env exists only inside this
            # session's provider-side env construction for this leg.
            try:
                await self._provider.set_session_env(session_id, dict(session_env))
            except SandboxProviderError as exc:
                if resume is None:
                    try:
                        await self._provider.destroy_session(session_id)
                    except Exception:
                        pass
                return _finish(
                    "failed",
                    summary="Credential injection into the sandbox session failed.",
                    error_code=exc.code,
                )

        submitted: dict[str, Any] | None = None
        asked: dict[str, Any] | None = None
        steps_used = int(resume.get("steps_used") or 0) if resume is not None else 0
        try:
            if resume is not None:
                messages = [dict(m) for m in (resume.get("messages") or [])]
                if not messages:
                    messages = [
                        {"role": "system", "content": SANDBOX_SYSTEM_PROMPT},
                        {"role": "user", "content": self._user_brief(request, credential_note)},
                    ]
                reply_text = str(resume.get("reply_text") or "").strip()
                reply_content = (
                    "Supervisor reply to your question: " + reply_text
                    if reply_text else
                    "Your supervisor resumed this task without additional text. Continue with your best judgement."
                )
                if credential_note:
                    reply_content += "\n" + credential_note
                messages.append({"role": "user", "content": reply_content})
            else:
                messages = [
                    {"role": "system", "content": SANDBOX_SYSTEM_PROMPT},
                    {"role": "user", "content": self._user_brief(request, credential_note)},
                ]
            deadline = started + request.quota.task_ttl_s
            reminded = False
            while steps_used < request.quota.max_steps:
                if cancel_event is not None and cancel_event.is_set():
                    return _finish("cancelled", summary="Cancelled by request.", steps=steps_used)
                if time.monotonic() > deadline:
                    return _finish("timeout", summary="Task exceeded its total time budget.",
                                   error_code="sandbox_task_ttl_exceeded", steps=steps_used)
                remaining = request.quota.max_steps - steps_used
                if remaining <= 2 and not reminded:
                    messages.append({"role": "system", "content": _BUDGET_REMINDER})
                    reminded = True
                steps_used += 1
                try:
                    turn = await self._llm(messages, SANDBOX_TOOL_SCHEMAS)
                except Exception:
                    return _finish("failed", summary="Model call failed.",
                                   error_code="sandbox_llm_error", steps=steps_used)
                tool_calls = list(getattr(turn, "tool_calls", None) or [])
                if not tool_calls:
                    content = str(getattr(turn, "content", "") or "").strip()
                    if content:
                        return _finish("completed", summary=content, steps=steps_used)
                    return _finish("failed", summary="Model returned an empty response.",
                                   error_code="sandbox_llm_empty", steps=steps_used)
                messages.append(self._assistant_message(turn, tool_calls))
                for call in tool_calls:
                    if cancel_event is not None and cancel_event.is_set():
                        return _finish("cancelled", summary="Cancelled by request.", steps=steps_used)
                    payload, entry = await self._execute_tool(session_id, request, call, steps_used)
                    _audit(entry)
                    messages.append({
                        "role": "tool",
                        "tool_call_id": str(call.get("id") or ""),
                        "content": payload,
                    })
                    if submitted is None and isinstance(call, dict) and call.get("_submitted"):
                        submitted = call["_submitted"]
                    if asked is None and isinstance(call, dict) and call.get("_asked"):
                        asked = call["_asked"]
                if asked is not None:
                    break
                if submitted is not None:
                    break
            if asked is not None:
                keep_session = True
                return SandboxRunOutcome(
                    result=None,
                    audit=audit,
                    waiting_input={
                        "session_id": session_id,
                        "messages": _freeze_messages(messages),
                        "steps_used": steps_used,
                        "question": str(asked.get("question") or ""),
                        "need_credential": bool(asked.get("need_credential")),
                        "credential_hint": str(asked.get("credential_hint") or ""),
                    },
                )
            if submitted is None:
                return _finish("failed", summary="Step budget exhausted before the task submitted a result.",
                               error_code="sandbox_step_budget_exhausted", steps=steps_used)
            artifacts, artifact_bytes = await self._collect_artifacts(
                session_id, request, submitted.get("artifacts") or []
            )
            return _finish(
                "completed",
                summary=str(submitted.get("summary") or ""),
                artifacts=artifacts,
                artifact_bytes=artifact_bytes,
                steps=steps_used,
            )
        except SandboxProviderError as exc:
            if exc.code in {"sandbox_worker_unavailable", "sandbox_session_not_found"}:
                return _finish("outcome_unknown", summary="Sandbox worker became unreachable mid-task.",
                               error_code=exc.code, steps=steps_used)
            return _finish("failed", error_code=exc.code, steps=steps_used)
        finally:
            if not keep_session:
                try:
                    await self._provider.destroy_session(session_id)
                except Exception:
                    pass

    def _assistant_message(self, turn: Any, tool_calls: list[dict]) -> dict:
        prepared = getattr(turn, "assistant_message", None)
        if isinstance(prepared, dict) and prepared.get("tool_calls"):
            return prepared
        return {
            "role": "assistant",
            "content": str(getattr(turn, "content", "") or ""),
            "tool_calls": [
                {
                    "id": str(call.get("id") or ""),
                    "type": "function",
                    "function": {
                        "name": str(call.get("name") or ""),
                        "arguments": json.dumps(call.get("arguments") or {}, ensure_ascii=False),
                    },
                }
                for call in tool_calls
            ],
        }

    async def _execute_tool(
        self, session_id: str, request: SandboxTaskRequest, call: dict, step: int
    ) -> tuple[str, dict[str, Any]]:
        name = str(call.get("name") or "")
        args = call.get("arguments") or {}
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except ValueError:
                args = {}
        if not isinstance(args, dict):
            args = {}
        started = time.monotonic()
        ok = True
        exit_code: int | None = None
        try:
            if name == "sandbox_bash":
                result = await self._provider.exec_command(
                    session_id, str(args.get("command") or ""),
                    timeout_s=args.get("timeout_s"),
                )
                exit_code = result.exit_code
                ok = result.exit_code == 0 and not result.timed_out
                # Dynamic redaction: any value injected for this task is
                # force-redacted before output can reach the subagent LLM,
                # the audit trail or the supervisor.
                from core.sensitive_redaction import redact_registered_secrets

                stdout = redact_registered_secrets(result.stdout, request.task_id)
                stderr = redact_registered_secrets(result.stderr, request.task_id)
                payload = json.dumps({
                    "exit_code": result.exit_code,
                    "timed_out": result.timed_out,
                    "stdout": stdout,
                    "stderr": stderr,
                }, ensure_ascii=False)
                snippet = stdout or stderr
            elif name == "sandbox_read_file":
                from core.sensitive_redaction import redact_registered_secrets

                content = redact_registered_secrets(
                    await self._provider.read_file(session_id, str(args.get("path") or "")),
                    request.task_id,
                )
                payload = content
                snippet = content
            elif name == "sandbox_write_file":
                await self._provider.write_file(
                    session_id, str(args.get("path") or ""), str(args.get("content") or "")
                )
                payload = json.dumps({"written": True, "path": str(args.get("path") or "")})
                snippet = payload
            elif name == "sandbox_edit_file":
                path = str(args.get("path") or "")
                content = await self._provider.read_file(session_id, path)
                old = str(args.get("old_text") or "")
                if not old or old not in content:
                    ok = False
                    payload = json.dumps({"edited": False, "error": "old_text_not_found"})
                    snippet = payload
                else:
                    await self._provider.write_file(
                        session_id, path, content.replace(old, str(args.get("new_text") or ""), 1)
                    )
                    payload = json.dumps({"edited": True, "path": path})
                    snippet = payload
            elif name == "sandbox_list_files":
                entries = await self._provider.list_files(session_id, str(args.get("path") or ""))
                payload = json.dumps({"entries": entries}, ensure_ascii=False)
                snippet = payload
            elif name == "sandbox_ask_supervisor":
                hint = str(args.get("credential_hint") or "")
                call["_asked"] = {
                    "question": sandbox_store.redact_text(
                        str(args.get("question") or ""), limit=1000),
                    "need_credential": bool(args.get("need_credential")),
                    # Metadata only (site / account description).  This tool
                    # has no secret parameter by design; the hint is still
                    # redacted before it is frozen into the task record.
                    "credential_hint": sandbox_store.redact_text(hint, limit=300),
                }
                payload = json.dumps({"waiting_input": True})
                snippet = payload
            elif name == "sandbox_submit_result":
                call["_submitted"] = {
                    "summary": str(args.get("summary") or ""),
                    "artifacts": [str(item) for item in (args.get("artifacts") or [])][:16],
                }
                payload = json.dumps({"submitted": True})
                snippet = payload
            else:
                ok = False
                payload = json.dumps({"error": "unknown_sandbox_tool"})
                snippet = payload
        except SandboxProviderError as exc:
            ok = False
            payload = json.dumps({"error": exc.code}, ensure_ascii=False)
            snippet = payload
            if exc.code in {"sandbox_worker_unavailable", "sandbox_session_not_found"}:
                raise
        entry = {
            "at": time.time(),
            "step": step,
            "tool": name,
            "ok": ok,
            "exit_code": exit_code,
            "duration_s": time.monotonic() - started,
            "snippet": snippet,
        }
        return payload, entry

    async def _collect_artifacts(
        self, session_id: str, request: SandboxTaskRequest, paths: list[str]
    ) -> tuple[list[dict[str, Any]], dict[str, bytes]]:
        artifacts: list[dict[str, Any]] = []
        payloads: dict[str, bytes] = {}
        for raw_path in paths:
            try:
                rel, data = await self._provider.pull_artifact(session_id, raw_path, request.quota)
            except SandboxProviderError as exc:
                artifacts.append({"path": str(raw_path), "status": "rejected", "error_code": exc.code})
                continue
            artifacts.append({"path": rel, "status": "ready", "size": len(data)})
            payloads[rel] = data
        return artifacts, payloads
