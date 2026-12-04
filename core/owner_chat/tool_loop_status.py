"""UI-only transient status delivery for tool-loop executions."""
from __future__ import annotations

import asyncio
import uuid


async def execute_with_ephemeral_status(
    *,
    call_id: str,
    tool_name: str,
    tool_args: dict,
    index: int,
    total: int,
    origin: str,
    uid: str,
    char_id: str,
    is_group: bool,
    session_state,
    bypass_read_log: bool,
    pin_tool: str,
    pin_hashes: frozenset[str],
    caller_allowed_tool_names: frozenset[str] | None,
    tool_event_observer,
    waiting_after_s: float,
):
    """Execute through the stable dispatcher and optionally emit ephemeral updates."""
    from core.tool_dispatcher import ToolExecutionOutcome, execute_structured
    from core.tool_ephemeral import DEFAULT_TTL_S, ToolEphemeralEvent, notify

    execute_kwargs = {
        "origin": origin,
        "char_id": char_id,
        "bypass_read_log": bypass_read_log,
    }
    if tool_name == pin_tool:
        execute_kwargs["pin_reference_hashes"] = pin_hashes
    if caller_allowed_tool_names is not None:
        execute_kwargs["allowed_tool_names"] = caller_allowed_tool_names
    if tool_event_observer is None:
        return await execute_structured(
            tool_name, tool_args, uid, uid, is_group, session_state,
            **execute_kwargs,
        )

    # call_id is model-provided, so never expose it as the public status identifier.
    del call_id
    status_id = f"tool_{uuid.uuid4().hex}"
    waiting_task: asyncio.Task | None = None
    terminal = False

    async def emit(kind: str, *, attempt: int = 1, ui_label: str = "工具") -> None:
        nonlocal terminal, waiting_task
        if terminal:
            return
        if kind in {"finished", "failed", "outcome_unknown", "cancelled"}:
            terminal = True
            if waiting_task is not None:
                waiting_task.cancel()
                waiting_task = None
        event = ToolEphemeralEvent(
            status_id=status_id,
            kind=kind,
            tool_name=tool_name,
            ui_label=ui_label,
            index=index,
            total=total,
            attempt=attempt,
            ttl_s=DEFAULT_TTL_S,
        )
        await notify(tool_event_observer, event)

    async def delayed_waiting() -> None:
        try:
            await asyncio.sleep(waiting_after_s)
            if not terminal:
                await emit("waiting")
        except asyncio.CancelledError:
            return

    async def dispatcher_status(
        kind: str,
        *,
        attempt: int = 1,
        ui_label: str = "工具",
    ) -> None:
        nonlocal waiting_task
        await emit(kind, attempt=attempt, ui_label=ui_label)
        if kind == "queued" and waiting_task is None:
            waiting_task = asyncio.create_task(delayed_waiting())
        elif kind == "waiting" and waiting_task is not None:
            # A reconnect has already produced a truthful wait update.
            waiting_task.cancel()
            waiting_task = None

    try:
        return await execute_structured(
            tool_name, tool_args, uid, uid, is_group, session_state,
            **execute_kwargs,
            tool_status_observer=dispatcher_status,
        )
    finally:
        if waiting_task is not None:
            waiting_task.cancel()
