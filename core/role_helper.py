"""Explicit, no-fallback auxiliary route. No tool or transcript inheritance."""
import asyncio


def role_helper_ready(char_id: str | None = None) -> bool:
    from core.model_registry import resolve_category_info

    try:
        info = resolve_category_info("role_helper", char_id=char_id)
    except ValueError:
        return False
    return bool(info["effective_preset"] and info["source"] == "category"
                and info.get("api_protocol") != "systemone")


async def ask_role_helper(
    messages: list[dict], *, char_id: str | None, max_tokens: int = 100, timeout: float = 6,
) -> str:
    from core.llm_client import chat

    if not role_helper_ready(char_id):
        raise ValueError("role_helper_route_unconfigured")
    if not 0 < timeout <= 30 or not 0 < max_tokens <= 1024:
        raise ValueError("role_helper_budget_invalid")
    if not messages or any(row.get("role") not in {"system", "user"} for row in messages):
        raise ValueError("role_helper_messages_invalid")
    return await asyncio.wait_for(
        chat(messages, call_category="role_helper", char_id=char_id, max_tokens_override=max_tokens),
        timeout=timeout,
    )
