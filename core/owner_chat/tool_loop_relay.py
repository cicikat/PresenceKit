"""Fallback resolution for an explicitly marked tool-loop intent."""
from __future__ import annotations

import logging
import uuid

logger = logging.getLogger("core.pipeline")


async def resolve_relay_intent(
    intent_text: str,
    *,
    llm_client,
    tools: list[dict],
    categories: list[str],
    char_id: str,
    is_proactive: bool,
    get_relay_prompt,
) -> list[dict]:
    """Resolve only tools already exposed in this turn; never widen its surface."""
    from core.error_handler import log_error
    from core.prompt_language import text as pt

    exposed_tool_names = {
        str((tool.get("function") or tool).get("name") or "")
        for tool in tools
    }
    exposed_tool_names.discard("")
    relay_system = get_relay_prompt(
        categories,
        allowed_tool_names=exposed_tool_names,
        char_id=char_id,
    )
    relay_system += pt("\n未加载的分类只能调用当前提供的 load_tools_ 入口（参数为 {}），不能直接选择具体工具。")
    try:
        relay_response = await llm_client.chat(
            [
                {"role": "system", "content": relay_system},
                {"role": "user", "content": intent_text},
            ],
            tools=tools,
            call_category="probe",
            char_id=char_id,
            is_proactive=is_proactive,
        )
    except Exception as error:
        log_error("pipeline.run_agentic_loop.relay_resolve", error)
        return []
    parsed = llm_client.parse_probe_response(
        relay_response,
        allowed_tool_names=exposed_tool_names,
    )
    raw_calls = parsed.tool_calls if parsed.status == "tool_selected" else []
    resolved = []
    for call in raw_calls:
        name = call.get("name")
        if not name:
            continue
        resolved.append({
            "id": f"relay_{uuid.uuid4().hex[:8]}",
            "name": name,
            "arguments": call.get("arguments") or {},
        })
    return resolved
