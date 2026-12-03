"""LLM call logging and request snapshot telemetry."""
from __future__ import annotations


def _log_empty_completion(mc, normalized, content: str) -> None:
    """Diagnose empty output without logging response bodies or reasoning."""
    if content.strip() or normalized.tool_calls:
        return
    raw_text = normalized.assistant_text
    status = normalized.status
    known_statuses = {
        "stop", "length", "tool_calls", "content_filter", "end_turn",
        "max_tokens", "stop_sequence", "tool_use", "completed", "incomplete",
    }
    choices = getattr(normalized.raw_response, "choices", None)
    message = getattr(choices[0], "message", None) if isinstance(choices, list) and choices else None
    reasoning = getattr(message, "reasoning_content", None)
    raw_calls = getattr(message, "tool_calls", None)
    logger.warning(
        "[llm_client.empty_completion] protocol=%s status=%s "
        "raw_text_chars=%d cleaned_text_chars=%d reasoning_chars=%d "
        "raw_tool_calls=%d normalized_tool_calls=%d",
        getattr(mc, "api_protocol", "chat_completions"),
        status if status in known_statuses else "unknown",
        len(raw_text) if isinstance(raw_text, str) else 0,
        len(content),
        len(reasoning) if isinstance(reasoning, str) else 0,
        len(raw_calls) if isinstance(raw_calls, list) else 0,
        len(normalized.tool_calls),
    )


def _private_gmail_context(messages: list[dict]) -> bool:
    return any(message.get("_private_gmail_result") or message.get("_private_character_intent") or message.get("_private_device_file")
               for message in messages)


def _purpose_token(call_category: str | None, *, private_gmail: bool = False):
    if private_gmail:
        return set_capture_purpose(GMAIL_PRIVATE_PURPOSE)
    return set_capture_purpose(call_category or "chat")


def _record_api_call(
    *,
    provider: str,
    model: str,
    purpose: str,
    started_at: float,
    ok: bool,
    output_hint: str = "",
    error_category: str = "",
    protocol: str = "",
    logical_call_id: str = "",
    attempt_id: str = "",
    route_role: str = "",
    switch_reason: str = "",
    skip_reason: str = "",
    logical_final: bool | None = None,
    sdk_retry_policy: str = "",
) -> None:
    from core.api_call_log import append

    append(
        caller="llm_client",
        purpose=purpose,
        provider=provider,
        model=model,
        duration_ms=int((time.perf_counter() - started_at) * 1000),
        ok=ok,
        output_hint=output_hint,
        error_category=error_category,
        protocol=protocol,
        logical_call_id=logical_call_id,
        attempt_id=attempt_id,
        route_role=route_role,
        switch_reason=switch_reason,
        skip_reason=skip_reason,
        logical_final=logical_final,
        sdk_retry_policy=sdk_retry_policy,
    )


def _record_debug_request(
    *,
    provider: str,
    model: str,
    purpose: str,
    messages: list[dict],
    tools: list[dict] | None,
    request_kwargs: dict[str, Any],
    private_gmail: bool = False,
) -> None:
    """Persist an opt-in semantic request snapshot without affecting the call."""
    from core.input_provenance import current
    provenance = current()
    if provenance is not None and provenance.source == "development":
        return
    if private_gmail or purpose in PRIVATE_DESKTOP_PURPOSES:
        return
    from core.llm_debug_requests import append

    append(
        provider=provider,
        model=model,
        purpose=purpose,
        messages=messages,
        tools=tools,
        request_kwargs=request_kwargs,
    )


def _log_completed_call(*, provider: str, model: str, purpose: str, started_at: float) -> None:
    duration_ms = int((time.perf_counter() - started_at) * 1000)
    logger.info(
        "[llm_client] 对话 API 调用 model=%s purpose=%s duration_ms=%d",
        model,
        purpose,
        duration_ms,
    )
