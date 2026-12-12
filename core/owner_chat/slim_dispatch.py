"""Single dispatch attempt and guarded closing for the optional slim executor."""
import logging

from core.owner_chat.tool_loop_prompt import _voice_reanchor
from core.prompt_language import text as _pt

logger = logging.getLogger("core.pipeline")


async def slim_dispatch_attempt(
    messages, *, uid, char_id, session_state, is_group, is_proactive,
    stream, slim_cfg, run_llm, guard_tool_meta_leak, guard_unverified_claim,
    anti_collapse_prefix_retry,
):
    """Gray slim-executor path (tool-loop slimming order, 2026-12-09).

    One dispatch call: the main model either answers naturally / calls
    tools directly (→ return None, legacy Path C loop runs unchanged) or
    issues a ``dispatch_tool_task`` packet. A packet is executed by the
    slim executor (packet + allowlisted schemas only); on success the
    main model gets exactly one closing call with the structured result.
    Any executor non-success (insufficient / escalate / failed) also
    falls back to the legacy loop — the gray path can only ever *save*
    tokens, never lose capability. Returns the final reply (str or
    async generator) or None for fallback.
    """
    from core import llm_client
    from core.owner_chat.dispatch_packet import (
        DISPATCH_TOOL_NAME, DISPATCH_TOOL_SCHEMA, DispatchPacket,
    )
    from core.owner_chat.slim_executor import SlimExecutor
    from core.tool_dispatcher import _TOOL_REGISTRY, execute_structured

    try:
        turn = await llm_client.chat_turn(
            messages, [DISPATCH_TOOL_SCHEMA],
            call_category="chat", char_id=char_id, is_proactive=is_proactive,
        )
    except Exception:
        logger.warning("[slim_executor] dispatch call failed, falling back", exc_info=True)
        return None
    dispatch_calls = [
        call for call in (turn.tool_calls or [])
        if call.get("name") == DISPATCH_TOOL_NAME
    ]
    if not dispatch_calls:
        return None
    packet = DispatchPacket.from_arguments(dispatch_calls[0].get("arguments"))
    gray_categories = {
        str(item) for item in (slim_cfg.get("categories") or [])
    }
    if gray_categories:
        packet_categories = {
            _TOOL_REGISTRY.get(name, {}).get("category")
            for name in packet.tool_allowlist
        }
        if not packet_categories <= gray_categories:
            logger.info(
                "[slim_executor] packet categories %s outside gray set %s, falling back",
                packet_categories, gray_categories,
            )
            return None

    allowed = frozenset(packet.tool_allowlist)

    async def _execute(name, args):
        return await execute_structured(
            name, args, uid, uid, is_group, session_state,
            origin="assistant_loop", char_id=char_id,
            allowed_tool_names=allowed,
        )

    async def _executor_llm(msgs, tools):
        return await llm_client.chat_turn(
            msgs, tools, call_category="chat",
            char_id=char_id, is_proactive=is_proactive,
        )

    executor = SlimExecutor(llm_turn=_executor_llm, execute_tool=_execute)
    try:
        outcome = await executor.run(packet, registry=_TOOL_REGISTRY)
    except Exception:
        logger.warning("[slim_executor] executor run failed, falling back", exc_info=True)
        return None
    try:
        from core.observe.prompt_capture import record_call_detail
        record_call_detail(uid, tools=outcome.tool_schemas, steps=[{
            "kind": "slim_dispatch",
            "packet": packet.to_dict(),
            "executor_messages": outcome.messages,
            "status": outcome.status,
            "gaps": outcome.gaps,
        }])
    except Exception:
        logger.warning("[slim_executor] prompt capture failed", exc_info=True)
    if outcome.status != "success":
        logger.info(
            "[slim_executor] outcome=%s gaps=%s, falling back to legacy loop",
            outcome.status, outcome.gaps,
        )
        return None

    # Closing: exactly one main-model call. Its messages keep the
    # original assembled prefix byte-identical (cache-friendly) and only
    # append the structured result + voice reanchor.
    closing_msgs = list(messages)
    closing_msgs.append({
        "role": "system",
        "content": _pt(
            "工具执行器已按你的派单完成，结果如下（结构化数据，不是台词）。"
            "据此用你自己的话回复，不要复述结构化字段：\n"
        ) + outcome.render_for_main(),
        "_layer": "11_tool_grounding",
    })
    closing_msgs.append({"role": "system", "content": _voice_reanchor(char_id)})
    final_text = await run_llm(
        closing_msgs, is_proactive=is_proactive, char_id=char_id, require_complete=True,
    )
    final_text = await anti_collapse_prefix_retry(
        closing_msgs, final_text, char_id=char_id, is_proactive=is_proactive,
    )
    from core.control_markers import strip_control_markers
    final_text = await guard_unverified_claim(
        closing_msgs, strip_control_markers(final_text),
        successful_tool_call=True, char_id=char_id, is_proactive=is_proactive,
    )
    final_text = await guard_tool_meta_leak(
        closing_msgs, final_text, char_id=char_id, is_proactive=is_proactive,
    )

    async def _single_chunk(text: str):
        if text:
            yield text

    return _single_chunk(final_text) if stream else final_text
