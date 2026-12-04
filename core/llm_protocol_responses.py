"""OpenAI Responses API request, conversion and stream implementation.

Functions are rebound through core.llm_protocol so legacy facade patches remain live.
"""
from __future__ import annotations

def _message_text(content: Any) -> str:
    if not isinstance(content, str):
        raise ValueError("Responses input only supports string message content in this adapter")
    return content


def responses_input(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert the existing structured conversation without flattening its order."""
    result: list[dict[str, Any]] = []
    for message in canonical_tool_history(messages):
        item_type = message.get("type")
        if item_type == "function_call":
            call_id = message.get("call_id")
            name = message.get("name")
            arguments = message.get("arguments")
            if not all(isinstance(value, str) and value for value in (call_id, name, arguments)):
                raise ValueError("Responses function-call history is missing call_id, name, or arguments")
            result.append({
                "type": "function_call", "call_id": call_id, "name": name, "arguments": arguments,
            })
            continue
        if item_type == "function_call_output":
            call_id = message.get("call_id")
            output = message.get("output")
            if not isinstance(call_id, str) or not call_id or not isinstance(output, str):
                raise ValueError("Responses function-call output history is invalid")
            result.append({"type": "function_call_output", "call_id": call_id, "output": output})
            continue
        if item_type == "message" and message.get("role") == "assistant":
            content = message.get("content")
            if not isinstance(content, list):
                raise ValueError("Responses assistant message history has invalid content")
            result.append({"type": "message", "role": "assistant", "content": list(content)})
            continue
        role = message.get("role")
        content = message.get("content")
        if role in {"system", "developer", "user"}:
            result.append({
                "type": "message",
                "role": role,
                "content": [{"type": "input_text", "text": _message_text(content)}],
            })
        elif role == "assistant":
            if content:
                result.append({
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": _message_text(content)}],
                })
            for call in message.get("tool_calls") or []:
                function = call.get("function") or {}
                call_id = call.get("id")
                name = function.get("name")
                arguments = function.get("arguments")
                if not all(isinstance(value, str) and value for value in (call_id, name, arguments)):
                    raise ValueError("assistant tool history is missing id, name, or JSON arguments")
                result.append({
                    "type": "function_call",
                    "call_id": call_id,
                    "name": wire_tool_name(name),
                    "arguments": arguments,
                })
        elif role == "tool":
            call_id = message.get("tool_call_id")
            if not isinstance(call_id, str) or not call_id:
                raise ValueError("tool history is missing tool_call_id")
            result.append({
                "type": "function_call_output",
                "call_id": call_id,
                "output": _message_text(content),
            })
        else:
            raise ValueError(f"unsupported message role for Responses API: {role!r}")
    return result


def responses_tools(
    tools: list[dict[str, Any]] | None, *, empty_placeholder: bool = False,
) -> list[dict[str, Any]] | None:
    if not tools:
        return None
    result: list[dict[str, Any]] = []
    for function, wire, desc, params in _tool_items(tools, empty_placeholder):
        item: dict[str, Any] = {"type": "function", "name": wire, "parameters": params, "description": desc}
        if "strict" in function:
            item["strict"] = function["strict"]
        result.append(item)
    return result


def _responses_kwargs(gen_kwargs: dict[str, Any]) -> dict[str, Any]:
    result = dict(gen_kwargs)
    if "max_tokens" in result:
        result["max_output_tokens"] = result.pop("max_tokens")
    # These parameters are accepted by Chat Completions but not by Responses.
    result.pop("frequency_penalty", None)
    result.pop("presence_penalty", None)
    return result


def _normalize_responses(mc: Any, response: Any) -> NormalizedResponse:
    output = getattr(response, "output", None)
    status = getattr(response, "status", None)
    if status != "completed":
        if status == "incomplete":
            raise _format_error(mc, "Responses API returned an incomplete response", response)
        if status == "failed":
            raise _format_error(mc, "Responses API returned a failed response", response)
        raise _format_error(mc, "Responses API response is missing completed status", response)
    if not isinstance(output, list) or not output:
        raise _format_error(mc, "Responses API output has no consumable items", response)

    text_parts: list[str] = []
    tool_calls: list[NormalizedToolCall] = []
    continuation_items: list[dict[str, Any]] = []
    saw_consumable = False
    for item in output:
        item_type = getattr(item, "type", None)
        if item_type == "message":
            content = getattr(item, "content", None)
            if not isinstance(content, list):
                raise _format_error(mc, "Responses message output has invalid content", response)
            output_text_parts: list[str] = []
            for part in content:
                if getattr(part, "type", None) != "output_text":
                    raise _format_error(mc, "Responses message output has an unknown content item", response)
                text = getattr(part, "text", None)
                if not isinstance(text, str):
                    raise _format_error(mc, "Responses output_text is not text", response)
                text_parts.append(text)
                output_text_parts.append(text)
            if output_text_parts:
                continuation_items.append({
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": text} for text in output_text_parts],
                })
                saw_consumable = True
        elif item_type == "function_call":
            call_id = getattr(item, "call_id", None)
            name = getattr(item, "name", None)
            if not isinstance(call_id, str) or not call_id or not isinstance(name, str) or not name:
                raise _format_error(mc, "Responses function call is missing call_id or name", response)
            arguments_raw = getattr(item, "arguments", None)
            tool_calls.append(NormalizedToolCall(
                id=call_id,
                name=internal_tool_name(name),
                arguments=_parse_arguments(mc, arguments_raw, response),
            ))
            continuation_items.append({
                "type": "function_call",
                "call_id": call_id,
                "name": name,
                "arguments": arguments_raw,
            })
            saw_consumable = True
        elif item_type == "reasoning":
            # Reasoning is archived separately, never rendered or put in history.
            # The current loop has no
            # stateful previous_response_id contract, so it is deliberately absent
            # from continuation input as well.
            continue
        else:
            raise _format_error(mc, f"Responses API output contains unknown item type {item_type!r}", response)
    if not saw_consumable:
        raise _format_error(mc, "Responses API output has no assistant text or function call", response)
    return NormalizedResponse(
        assistant_text="".join(text_parts),
        tool_calls=tool_calls,
        status=status,
        usage=_usage(getattr(response, "usage", None)),
        continuation_items=continuation_items,
        raw_response=response,
    )


async def _create_responses(mc, messages, *, tools, tool_choice, gen_kwargs, capture):
    responses = getattr(mc.client, "responses", None)
    if responses is None or not callable(getattr(responses, "create", None)):
        raise _format_error(mc, "installed OpenAI SDK does not support client.responses.create")
    kwargs = _responses_kwargs(gen_kwargs)
    kwargs.update(input=responses_input(messages), store=False)
    converted_tools = responses_tools(tools, empty_placeholder=_empty_placeholder(mc))
    if converted_tools:
        kwargs["tools"] = converted_tools
        kwargs["tool_choice"] = tool_choice or "auto"
    response = await responses.create(model=mc.model, **kwargs)
    capture.response(response)
    return _normalize_responses(mc, response)


async def _stream_responses_text(mc, messages, *, gen_kwargs, capture):
    responses = getattr(mc.client, "responses", None)
    if responses is None or not callable(getattr(responses, "create", None)):
        raise _format_error(mc, "installed OpenAI SDK does not support client.responses.create")

    stream = await responses.create(
        model=mc.model,
        input=responses_input(messages),
        stream=True,
        store=False,
        **_responses_kwargs(gen_kwargs),
    )
    completed = False
    emitted = ""
    function_argument_deltas: dict[str, str] = {}
    try:
        async for event in stream:
            event_type = getattr(event, "type", None)
            if event_type in {"response.reasoning_summary_text.delta", "response.reasoning_text.delta"}:
                source = "reasoning_summary" if "summary" in event_type else "reasoning_content"
                capture.add(source, getattr(event, "delta", None))
            if event_type == "response.output_text.delta":
                delta = getattr(event, "delta", None)
                if not isinstance(delta, str):
                    raise _format_error(mc, "Responses text delta is not text", event)
                emitted += delta
                yield delta
            elif event_type == "response.function_call_arguments.delta":
                item_id = str(getattr(event, "item_id", ""))
                delta = getattr(event, "delta", None)
                if not isinstance(delta, str):
                    raise _format_error(mc, "Responses function argument delta is not text", event)
                function_argument_deltas[item_id] = function_argument_deltas.get(item_id, "") + delta
            elif event_type in {"response.function_call_arguments.done", "response.output_item.done"}:
                continue
            elif event_type == "response.completed":
                from core.llm_reasoning_store import Capture
                final_capture = Capture(mc)
                final_capture.purpose = capture.purpose
                final_capture.response(getattr(event, "response", None))
                if final_capture.parts:
                    capture.parts = final_capture.parts
                normalized = _normalize_responses(mc, getattr(event, "response", None))
                capture.usage = normalized.usage
                if normalized.tool_calls:
                    raise _format_error(mc, "Responses text stream unexpectedly returned function calls", event)
                if normalized.assistant_text and not emitted:
                    emitted = normalized.assistant_text
                    yield normalized.assistant_text
                completed = True
            elif event_type in {"response.failed", "response.incomplete", "error"}:
                raise _format_error(mc, f"Responses stream terminated with {event_type}", event)
        if not completed:
            raise _format_error(mc, "Responses stream ended before response.completed")
    finally:
        await _close_text_stream(stream)
