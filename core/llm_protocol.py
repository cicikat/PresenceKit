"""Protocol boundary for OpenAI and Anthropic Messages API calls.

The rest of PresenceKit consumes normalized assistant text and tool calls.  This
module is the only place that knows either wire format.
"""
from __future__ import annotations

import hashlib
import json
import re
from types import SimpleNamespace
from dataclasses import dataclass
from typing import Any, AsyncIterator


VALID_API_PROTOCOLS = frozenset({"chat_completions", "responses", "anthropic_messages", "systemone", "gemini_generate_content"})
VALID_ANTHROPIC_AUTH_MODES = frozenset({"x_api_key", "bearer"})


class UpstreamResponseFormatError(RuntimeError):
    """The gateway response does not match the preset's declared protocol."""

    def __init__(
        self,
        message: str,
        *,
        http_status: int | None = None,
        category: str = "protocol_incompatible",
    ) -> None:
        super().__init__(message)
        self.http_status = http_status
        self.category = category


def _empty_placeholder(mc: Any) -> bool:
    """Preset-level switch: inject an optional placeholder param into empty-parameter tools."""
    return getattr(mc, "tool_empty_params_placeholder", False) is True


def _protocol(mc: Any) -> str:
    """Keep older test doubles and external callers on the legacy default."""
    value = getattr(mc, "api_protocol", "chat_completions")
    return value if isinstance(value, str) else "chat_completions"


@dataclass
class NormalizedToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class NormalizedResponse:
    assistant_text: str
    tool_calls: list[NormalizedToolCall]
    status: str
    usage: dict[str, Any] | None
    continuation_items: list[dict[str, Any]]
    raw_response: Any


def _diagnostic(mc: Any, response: Any = None) -> str:
    status = getattr(response, "status_code", None)
    suffix = f" http_status={status}" if status is not None else ""
    return (
        f"preset={mc.name!r} provider={mc.provider_kind!r} model={mc.model!r} "
        f"api_protocol={_protocol(mc)!r} response_type={type(response).__name__}{suffix}"
    )


def _http_error_category(status: int | None) -> str:
    if status == 404:
        return "upstream_not_found"
    if status in (401, 403):
        return "upstream_auth_failed"
    if status == 429:
        return "upstream_rate_limited"
    if status is not None and 400 <= status < 500:
        return "upstream_request_rejected"
    if status is not None and status >= 500:
        return "upstream_unavailable"
    return "protocol_incompatible"


def error_category_for_exception(exc: BaseException) -> str:
    """Map an outbound LLM failure to the API ledger category, never a body."""
    if isinstance(exc, UpstreamResponseFormatError):
        if exc.category != "protocol_incompatible":
            return exc.category
        if isinstance(exc.http_status, int):
            return _http_error_category(exc.http_status)
        return exc.category
    status = getattr(exc, "status_code", None)
    if not isinstance(status, int):
        response = getattr(exc, "response", None)
        status = getattr(response, "status_code", None)
    return _http_error_category(status if isinstance(status, int) else None)


def _format_error(
    mc: Any,
    message: str,
    response: Any = None,
    *,
    category: str | None = None,
) -> UpstreamResponseFormatError:
    status = getattr(response, "status_code", None)
    normalized_status = status if isinstance(status, int) else None
    error = UpstreamResponseFormatError(
        f"{message}; {_diagnostic(mc, response)}",
        http_status=normalized_status,
        category=category or _http_error_category(normalized_status),
    )
    if status in (400, 415, 422):
        from core.chat_images import rejected_image
        try:
            error.image_rejected = rejected_image(status, response.text[:2048])
        except (AttributeError, RuntimeError):
            pass
    return error


def _as_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        return dump(exclude_none=True)
    if hasattr(value, "__dict__"):
        return dict(vars(value))
    return {}


def _parse_arguments(mc: Any, value: Any, response: Any = None) -> dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    if not isinstance(value, str):
        raise _format_error(mc, "tool call arguments are not a JSON string", response)
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise _format_error(mc, "tool call arguments are invalid JSON", response) from exc
    if not isinstance(parsed, dict):
        raise _format_error(mc, "tool call arguments must decode to an object", response)
    return parsed


def _usage(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    result = _as_dict(value)
    return result or None


def _chat_tool_call_arguments(value: Any) -> str:
    if value is None:
        return "{}"
    if isinstance(value, str):
        return value if value else "{}"
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    raise ValueError("assistant tool arguments must be a JSON string or object")


def _chat_tool_calls(calls: Any) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for call in calls or []:
        if isinstance(call, dict):
            function = call.get("function") or {}
            call_id = call.get("id")
            name = function.get("name")
            arguments = function.get("arguments")
            extra_content = call.get("extra_content")
        else:
            function = getattr(call, "function", None)
            call_id = getattr(call, "id", None)
            name = getattr(function, "name", None)
            arguments = getattr(function, "arguments", None)
            extra_content = _tool_call_extra_content(call)
        if not isinstance(call_id, str) or not call_id or not isinstance(name, str) or not name:
            raise ValueError("assistant tool history is missing id or name")
        item: dict[str, Any] = {
            "id": call_id,
            "type": "function",
            "function": {"name": wire_tool_name(name), "arguments": _chat_tool_call_arguments(arguments)},
        }
        # Gemini (OpenAI-compatible) returns extra_content.google.thought_signature
        # on tool calls; it must be echoed back verbatim within the same turn or
        # the next tool-loop request is rejected with HTTP 400.
        if isinstance(extra_content, dict) and extra_content:
            item["extra_content"] = extra_content
        result.append(item)
    return result


def _tool_call_extra_content(call: Any) -> Any:
    """Read vendor extra_content from an SDK tool call (attribute or pydantic extra)."""
    value = getattr(call, "extra_content", None)
    if value is None:
        extra = getattr(call, "model_extra", None)
        if isinstance(extra, dict):
            value = extra.get("extra_content")
    return value


def _chat_message_content(content: Any, *, allow_parts: bool) -> str | list[Any]:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if allow_parts and isinstance(content, list):
        return list(content)
    raise ValueError("Chat Completions message content must be text")


def _chat_assistant_message(message: Any, *, include_tool_calls: bool = False) -> dict[str, Any]:
    """Rebuild a Chat Completions assistant message; never echo SDK model_dump()."""
    content = getattr(message, "content", None)
    result: dict[str, Any] = {
        "role": "assistant",
        "content": content if isinstance(content, str) else "",
    }
    if not include_tool_calls:
        return result
    calls = _chat_tool_calls(getattr(message, "tool_calls", None))
    if calls:
        result["tool_calls"] = calls
    return result


def _normalize_chat_completion(mc: Any, response: Any) -> NormalizedResponse:
    choices = getattr(response, "choices", None)
    if not isinstance(choices, list) or not choices:
        raise _format_error(mc, "expected an OpenAI ChatCompletion with choices[0].message", response)
    choice = choices[0]
    message = getattr(choice, "message", None)
    if message is None or not hasattr(message, "content"):
        raise _format_error(mc, "ChatCompletion response is missing choices[0].message.content", response)

    tool_calls: list[NormalizedToolCall] = []
    if getattr(choice, "finish_reason", None) == "tool_calls" and getattr(message, "tool_calls", None):
        for call in message.tool_calls:
            function = getattr(call, "function", None)
            call_id = getattr(call, "id", None)
            name = getattr(function, "name", None)
            if not isinstance(call_id, str) or not call_id or not isinstance(name, str) or not name:
                raise _format_error(mc, "ChatCompletion tool call is missing id or name", response)
            tool_calls.append(
                NormalizedToolCall(
                    id=call_id,
                    name=internal_tool_name(name),
                    arguments=_parse_arguments(mc, getattr(function, "arguments", None), response),
                )
            )
    return NormalizedResponse(
        assistant_text=getattr(message, "content", None) or "",
        tool_calls=tool_calls,
        status=str(getattr(choice, "finish_reason", "") or ""),
        usage=_usage(getattr(response, "usage", None)),
        continuation_items=[_chat_assistant_message(message, include_tool_calls=bool(tool_calls))],
        raw_response=response,
    )


def _message_text(content: Any) -> str:
    if not isinstance(content, str):
        raise ValueError("Responses input only supports string message content in this adapter")
    return content


def canonical_tool_history(messages: list[dict[str, Any]], *, validate: bool = True) -> list[dict[str, Any]]:
    """Rebuild semantic tool receipts without carrying provider-private items.

    Diagnostics contain schema failures only, never arguments or result bodies.
    Assistant blocks and Responses items become the existing chat-shaped contract.
    """
    result: list[dict[str, Any]] = []
    for message in messages:
        item = dict(message)
        kind = item.get("type")
        if kind == "function_call":
            item = {"role": "assistant", "content": "", "tool_calls": [{
                "id": item.get("call_id"), "type": "function", "function": {
                    "name": item.get("name"), "arguments": item.get("arguments")}}]}
        elif kind == "function_call_output":
            item = {"role": "tool", "tool_call_id": item.get("call_id"), "content": item.get("output")}
        elif kind == "message":
            blocks = item.get("content")
            if not isinstance(blocks, list):
                raise ValueError("invalid Responses message history")
            role = item.get("role")
            if role == "assistant":
                if any(not isinstance(b, dict) or b.get("type") != "output_text" for b in blocks):
                    raise ValueError("invalid Responses assistant history")
                item = {"role": "assistant", "content": "".join(b.get("text", "") for b in blocks)}
            elif role in {"system", "developer", "user"}:
                if any(not isinstance(b, dict) or b.get("type") != "input_text" for b in blocks):
                    raise ValueError("invalid Responses input history")
                item = {"role": role, "content": "".join(b.get("text", "") for b in blocks)}
            else:
                raise ValueError("invalid Responses message role")
        elif item.get("role") == "assistant" and isinstance(item.get("content"), list):
            blocks = item["content"]
            if any(not isinstance(b, dict) or b.get("type") not in {"text", "tool_use"} for b in blocks):
                raise ValueError("unsupported assistant history block")
            calls = []
            for b in blocks:
                if b.get("type") == "tool_use":
                    if not isinstance(b.get("input"), dict):
                        raise ValueError("invalid tool-use input")
                    calls.append({"id": b.get("id"), "type": "function", "function": {
                        "name": b.get("name"), "arguments": json.dumps(b["input"], ensure_ascii=False)}})
            item["content"] = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
            if calls:
                item["tool_calls"] = calls
        elif item.get("role") == "user" and isinstance(item.get("content"), list) and any(
            isinstance(b, dict) and b.get("type") == "tool_result" for b in item["content"]
        ):
            for b in item["content"]:
                if b.get("type") != "tool_result" or not isinstance(b.get("content"), str):
                    raise ValueError("unsupported mixed tool-result history")
                result.append({"role": "tool", "tool_call_id": b.get("tool_use_id"),
                               "content": b["content"],
                               **({"is_error": True} if b.get("is_error") else {})})
            continue
        if (item.get("role") == "assistant" and result and result[-1].get("role") == "assistant"
                and (item.get("tool_calls") or result[-1].get("tool_calls"))):
            previous = result[-1]
            previous["content"] = (previous.get("content") or "") + (item.get("content") or "")
            previous["tool_calls"] = [*(previous.get("tool_calls") or []), *(item.get("tool_calls") or [])]
        else:
            result.append(item)
    if not validate:
        return result
    pending: dict[str, str] = {}
    seen: set[str] = set()
    for item in result:
        role = item.get("role")
        if role in {"system", "developer"}:
            continue
        if role == "tool":
            call_id = item.get("tool_call_id")
            if (not isinstance(call_id, str) or not isinstance(item.get("content"), str)
                    or call_id not in pending):
                raise ValueError("orphan, duplicate or invalid tool receipt")
            if item.get("name") and wire_tool_name(item["name"]) != pending[call_id]:
                raise ValueError("tool receipt name mismatch")
            del pending[call_id]
            continue
        if pending:
            raise ValueError("missing tool receipt before next message")
        for call in _chat_tool_calls(item.get("tool_calls")):
            call_id = call["id"]
            if call_id in seen:
                raise ValueError("duplicate tool call ID")
            try:
                args = json.loads(call["function"]["arguments"])
            except (ValueError, TypeError) as exc:
                raise ValueError("invalid tool argument JSON") from exc
            if not isinstance(args, dict):
                raise ValueError("tool arguments must be an object")
            pending[call_id] = call["function"]["name"]
            seen.add(call_id)
    if pending:
        raise ValueError("missing tool receipt at end of history")
    return result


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
        if role == "user" and isinstance(content, list):
            from core.image_input import parts
            result.append({"type": "message", "role": role, "content": parts(content, "responses")})
        elif role in {"system", "developer", "user"}:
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


def anthropic_messages_input(messages: list[dict[str, Any]]) -> tuple[str | None, list[dict[str, Any]]]:
    """Convert the internal chat-shaped history to Anthropic Messages input.

    Anthropic keeps system instructions in a dedicated top-level field and
    represents tool results as user content blocks.  Keeping this conversion in
    the protocol boundary means the pipeline can continue to use its existing
    Chat/Responses-neutral loop context.
    """
    system_parts: list[str] = []
    result: list[dict[str, Any]] = []
    pending_tool_results: list[dict[str, Any]] = []

    def flush_tool_results() -> None:
        nonlocal pending_tool_results
        if pending_tool_results:
            result.append({"role": "user", "content": pending_tool_results})
            pending_tool_results = []

    for message in canonical_tool_history(messages):
        role = message.get("role")
        content = message.get("content")
        if role in {"system", "developer"}:
            if not isinstance(content, str):
                raise ValueError("Anthropic system/developer message content must be text")
            system_parts.append(content)
            continue
        if role == "tool":
            call_id = message.get("tool_call_id")
            if not isinstance(call_id, str) or not call_id:
                raise ValueError("Anthropic tool history is missing tool_call_id")
            if not isinstance(content, str):
                raise ValueError("Anthropic tool history content must be text")
            pending_tool_results.append({
                "type": "tool_result", "tool_use_id": call_id, "content": content,
                **({"is_error": True} if message.get("is_error") else {}),
            })
            continue

        flush_tool_results()
        if role not in {"user", "assistant"}:
            raise ValueError(f"unsupported message role for Anthropic Messages API: {role!r}")
        if role == "user" and isinstance(content, list) and any(
            isinstance(item, dict) and item.get("type") == "image_url" for item in content
        ):
            from core.image_input import parts
            content = parts(content, "anthropic")
        # Chat-compatible dispatches may carry null text alongside structured calls.
        if role == "assistant" and content is None and message.get("tool_calls"):
            content = ""
        if not isinstance(content, (str, list)):
            raise ValueError("Anthropic user/assistant message content must be text or content blocks")
        if role == "assistant" and message.get("tool_calls"):
            blocks = [{"type": "text", "text": content}] if content else []
            for call in _chat_tool_calls(message["tool_calls"]):
                blocks.append({"type": "tool_use", "id": call["id"],
                               "name": call["function"]["name"],
                               "input": json.loads(call["function"]["arguments"])})
            content = blocks
        result.append({"role": role, "content": content})

    flush_tool_results()
    if not result:
        raise ValueError("Anthropic Messages API requires at least one user or assistant message")
    return ("\n\n".join(part for part in system_parts if part), result)


def anthropic_messages_tools(
    tools: list[dict[str, Any]] | None, *, empty_placeholder: bool = False,
) -> list[dict[str, Any]] | None:
    """Translate the existing OpenAI function schema to Anthropic's tool schema."""
    if not tools:
        return None
    result: list[dict[str, Any]] = []
    for function, wire, desc, params in _tool_items(tools, empty_placeholder):
        item: dict[str, Any] = {"name": wire, "input_schema": params, "description": desc}
        if "strict" in function:
            item["strict"] = function["strict"]
        result.append(item)
    return result


def _anthropic_message_url(mc: Any) -> str:
    base_url = str(getattr(mc, "base_url", "") or "").rstrip("/")
    if not base_url:
        raise _format_error(mc, "Anthropic Messages API requires base_url")
    if base_url.endswith("/v1/messages"):
        return base_url
    if base_url.endswith("/v1"):
        return f"{base_url}/messages"
    return f"{base_url}/v1/messages"


def _anthropic_headers(mc: Any) -> dict[str, str]:
    key = str(getattr(mc, "api_key", "") or "")
    auth_mode = str(getattr(mc, "anthropic_auth_mode", "x_api_key") or "x_api_key")
    if auth_mode not in VALID_ANTHROPIC_AUTH_MODES:
        raise _format_error(mc, f"unknown anthropic_auth_mode {auth_mode!r}")
    headers = {
        "content-type": "application/json",
        "anthropic-version": "2023-06-01",
    }
    if auth_mode == "bearer":
        headers["authorization"] = f"Bearer {key}"
    else:
        headers["x-api-key"] = key
    return headers


def _anthropic_tool_choice(value: str | None) -> dict[str, str] | None:
    if value is None:
        return None
    mapping = {"auto": "auto", "none": "none", "required": "any"}
    if value not in mapping:
        raise ValueError(f"unsupported Anthropic tool_choice: {value!r}")
    return {"type": mapping[value]}


def _anthropic_messages_request(
    mc: Any,
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None,
    tool_choice: str | None,
    gen_kwargs: dict[str, Any],
    stream: bool = False,
) -> tuple[str, dict[str, str], dict[str, Any], Any]:
    system, converted_messages = anthropic_messages_input(messages)
    kwargs = dict(gen_kwargs)
    timeout = kwargs.pop("timeout", None)
    max_tokens = kwargs.pop("max_tokens", 1024)
    extra_body = kwargs.pop("extra_body", None)
    if not isinstance(max_tokens, int) or max_tokens <= 0:
        raise ValueError("Anthropic max_tokens must be a positive integer")
    if extra_body is not None and not isinstance(extra_body, dict):
        raise ValueError("Anthropic extra_body must be an object")

    payload: dict[str, Any] = {
        "model": mc.model,
        "max_tokens": max_tokens,
        "messages": converted_messages,
        **kwargs,
    }
    if system:
        payload["system"] = system
    converted_tools = anthropic_messages_tools(tools, empty_placeholder=_empty_placeholder(mc))
    if converted_tools:
        payload["tools"] = converted_tools
        payload["tool_choice"] = _anthropic_tool_choice(tool_choice or "auto")
    if extra_body:
        # `reasoning_extra_body` is intentionally a provider escape hatch.  For
        # native Anthropic presets it carries native Anthropic fields directly.
        payload.update(extra_body)
    if stream:
        payload["stream"] = True
    return _anthropic_message_url(mc), _anthropic_headers(mc), payload, timeout


def _normalize_anthropic_messages(mc: Any, response: Any) -> NormalizedResponse:
    if not isinstance(response, dict):
        raise _format_error(mc, "Anthropic Messages response is not a JSON object", response)
    content = response.get("content")
    status = response.get("stop_reason")
    if not isinstance(content, list):
        raise _format_error(mc, "Anthropic Messages response has invalid content", response)
    if not isinstance(status, str) or not status:
        raise _format_error(mc, "Anthropic Messages response is missing stop_reason", response)

    text_parts: list[str] = []
    tool_calls: list[NormalizedToolCall] = []
    continuation_content: list[dict[str, Any]] = []
    for block in content:
        if not isinstance(block, dict):
            raise _format_error(mc, "Anthropic Messages content block is invalid", response)
        block_type = block.get("type")
        if block_type == "text":
            text = block.get("text")
            if not isinstance(text, str):
                raise _format_error(mc, "Anthropic text block is not text", response)
            text_parts.append(text)
            continuation_content.append({"type": "text", "text": text})
        elif block_type == "tool_use":
            call_id = block.get("id")
            name = block.get("name")
            arguments = block.get("input")
            if not isinstance(call_id, str) or not call_id or not isinstance(name, str) or not name:
                raise _format_error(mc, "Anthropic tool_use block is missing id or name", response)
            if not isinstance(arguments, dict):
                raise _format_error(mc, "Anthropic tool_use input must be an object", response)
            tool_calls.append(NormalizedToolCall(id=call_id, name=internal_tool_name(name), arguments=dict(arguments)))
            continuation_content.append({
                "type": "tool_use", "id": call_id, "name": name, "input": dict(arguments),
            })
        elif block_type in {"thinking", "redacted_thinking"}:
            # Internal reasoning is neither rendered nor carried into the local
            # loop history. The independent archive already captured returned
            # plaintext thinking before normalization; it is not prompt memory.
            continue
        else:
            raise _format_error(mc, f"Anthropic Messages content has unknown block type {block_type!r}", response)
    if not continuation_content:
        raise _format_error(mc, "Anthropic Messages response has no text or tool call", response)
    return NormalizedResponse(
        assistant_text="".join(text_parts),
        tool_calls=tool_calls,
        status=status,
        usage=_usage(response.get("usage")),
        continuation_items=[{"role": "assistant", "content": continuation_content}],
        raw_response=response,
    )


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


def _is_required_only_branch(branch: Any) -> bool:
    """True when a composition branch only names required keys (plus optional description)."""
    if not isinstance(branch, dict) or not branch:
        return False
    allowed = {"required", "description"}
    if set(branch.keys()) - allowed:
        return False
    required = branch.get("required")
    return isinstance(required, list) and bool(required) and all(isinstance(item, str) and item for item in required)


def _portable_tool_schema(schema):
    """Encode type unions as anyOf without altering the accepted JSON values.

    Also drop object-level anyOf/oneOf branches that only list ``required``
    keys.  Some OpenAI-compatible Gemini relays reject that composition even
    though official OpenAI accepts it; local execute still validates the
    original registry/MCP schema.
    """
    from copy import deepcopy

    if not isinstance(schema, dict):
        return deepcopy(schema)
    result = deepcopy(schema)
    enum = result.get("enum")
    if isinstance(enum, list) and any(not isinstance(value, str) for value in enum):
        # Gemini-compatible relays decode enum as repeated string even when the
        # parameter itself is numeric. Keep its JSON type and describe choices;
        # execute still checks the unchanged original schema's exact enum.
        result.pop("enum")
        choices = json.dumps(enum, ensure_ascii=False, separators=(",", ":"))
        description = str(result.get("description") or "").strip()
        result["description"] = f"{description} Allowed JSON values: {choices}.".strip()
    for key in ("properties", "$defs", "definitions", "patternProperties"):
        if isinstance(result.get(key), dict):
            result[key] = {name: _portable_tool_schema(value) for name, value in result[key].items()}
    for key in ("items", "additionalProperties", "not", "contains", "if", "then", "else"):
        if isinstance(result.get(key), dict):
            result[key] = _portable_tool_schema(result[key])
    for key in ("anyOf", "oneOf", "allOf", "prefixItems"):
        if isinstance(result.get(key), list):
            result[key] = [_portable_tool_schema(value) for value in result[key]]
    for key in ("anyOf", "oneOf"):
        alternatives = result.get(key)
        if isinstance(alternatives, list) and alternatives and all(
            _is_required_only_branch(branch) for branch in alternatives
        ):
            del result[key]
    types = result.get("type")
    if isinstance(types, list) and types:
        del result["type"]
        # Duplicate sibling constraints into each branch so existing anyOf
        # constraints remain intersected with the type union.
        return {"anyOf": [dict(deepcopy(result), type=kind) for kind in types]}
    return result


_WIRE_NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_BANNED_SCHEMA_KEYS = ("additionalProperties", "$ref", "format", "default", "examples", "$schema")
_JSON_OBJECT_HINT = "（JSON 对象字符串）"
# wire name -> internal name; filled whenever a tool spec is exported.
_WIRE_TO_INTERNAL: dict[str, str] = {}


def wire_tool_name(name: str) -> str:
    """Deterministic provider-safe name: ^[A-Za-z0-9_-]{1,64}$ (idempotent for valid names)."""
    if _WIRE_NAME_RE.match(name):
        return name
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "_", name) or "tool"
    digest = hashlib.sha1(name.encode("utf-8")).hexdigest()[:8]
    return f"{cleaned[:55].rstrip('_') or 'tool'}_{digest}"


def internal_tool_name(name: str) -> str:
    """Map a name returned by the provider back to the internal tool name."""
    return _WIRE_TO_INTERNAL.get(name, name)


def _inline_refs(schema: Any, defs: dict[str, Any], depth: int = 0) -> Any:
    if isinstance(schema, list):
        return [_inline_refs(v, defs, depth) for v in schema]
    if not isinstance(schema, dict):
        return schema
    ref = schema.get("$ref")
    if isinstance(ref, str):
        target = defs.get(ref.rsplit("/", 1)[-1]) if depth < 5 else None
        if isinstance(target, dict):
            merged = {k: v for k, v in schema.items() if k != "$ref"}
            return _inline_refs({**target, **merged}, defs, depth + 1)
        desc = schema.get("description") or ""
        return {"type": "string", "description": f"{desc}{_JSON_OBJECT_HINT}".strip()}
    return {k: _inline_refs(v, defs, depth) for k, v in schema.items()}


def _strip_schema(schema: Any, top: bool = False) -> Any:
    if isinstance(schema, list):
        return [_strip_schema(v) for v in schema]
    if not isinstance(schema, dict):
        return schema
    result = {k: v for k, v in schema.items() if k not in _BANNED_SCHEMA_KEYS}
    for key in ("$defs", "definitions"):
        result.pop(key, None)
    props = result.get("properties")
    if isinstance(props, dict):
        result["properties"] = {n: _strip_schema(v) for n, v in props.items()}
    for key in ("items", "not", "contains", "if", "then", "else"):
        if isinstance(result.get(key), dict):
            result[key] = _strip_schema(result[key])
    for key in ("anyOf", "oneOf", "allOf", "prefixItems"):
        if isinstance(result.get(key), list):
            result[key] = [_strip_schema(v) for v in result[key]]
    if result.get("type") == "object" and not top and not (
        isinstance(result.get("properties"), dict) and result["properties"]
    ):
        desc = str(result.get("description") or "").strip()
        return {"type": "string", "description": f"{desc}{_JSON_OBJECT_HINT}".strip()}
    return result


def portable_tool_spec(
    name: str, description: Any, schema: Any, *, empty_placeholder: bool = False,
) -> tuple[str, str, dict[str, Any]]:
    """Single egress cleaner for tool specs: (wire_name, description, parameters)."""
    from copy import deepcopy

    internal = str(name)
    wire = wire_tool_name(internal)
    if wire != internal:
        _WIRE_TO_INTERNAL[wire] = internal
    desc = description.strip() if isinstance(description, str) else ""
    if not desc:
        desc = f"Tool {internal}"
    params = deepcopy(schema) if isinstance(schema, dict) and schema else {"type": "object", "properties": {}}
    defs = {**(params.get("definitions") or {}), **(params.get("$defs") or {})}
    params = _inline_refs(params, defs)
    params = _portable_tool_schema(params)
    params = _strip_schema(params, top=True)
    if params.get("type") != "object":
        params = {"type": "object", "properties": {}}
    if not isinstance(params.get("properties"), dict):
        params["properties"] = {}
    if empty_placeholder and not params["properties"]:
        params["properties"] = {"_noop": {"type": "string", "description": "unused, may be omitted"}}
    return wire, desc, params


def coerce_tool_args(schema: Any, args: Any) -> Any:
    """Undo the string downgrade of property-less objects (json.loads; dicts pass through)."""
    if not isinstance(schema, dict) or not isinstance(args, dict):
        return args
    props = schema.get("properties")
    if not isinstance(props, dict):
        return args

    def _bare_obj(s: Any) -> bool:
        return isinstance(s, dict) and s.get("type") == "object" and not s.get("properties")

    def _loads(value: Any, want: type) -> Any:
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
            except ValueError:
                return value
            if isinstance(parsed, want):
                return parsed
        return value

    out = dict(args)
    out.pop("_noop", None)
    for key, sub in props.items():
        if key not in out or not isinstance(sub, dict):
            continue
        if _bare_obj(sub):
            out[key] = _loads(out[key], dict)
        elif sub.get("type") == "array":
            value = _loads(out[key], list)
            if isinstance(value, list) and _bare_obj(sub.get("items")):
                value = [_loads(v, dict) for v in value]
            out[key] = value
    return out


def _tool_items(tools, empty_placeholder: bool):
    for tool in tools:
        function = tool.get("function", tool)
        name = function.get("name")
        parameters = function.get("parameters") or {"type": "object", "properties": {}}
        if not isinstance(name, str) or not name or not isinstance(parameters, dict):
            raise ValueError("invalid function tool schema")
        wire, desc, params = portable_tool_spec(
            name, function.get("description"), parameters, empty_placeholder=empty_placeholder,
        )
        yield function, wire, desc, params


def chat_completions_tools(
    tools: list[dict[str, Any]] | None, *, empty_placeholder: bool = False,
) -> list[dict[str, Any]] | None:
    """Rebuild OpenAI function tools via the portable egress cleaner."""
    if not tools:
        return None
    result: list[dict[str, Any]] = []
    for function, wire, desc, params in _tool_items(tools, empty_placeholder):
        item: dict[str, Any] = {
            "type": "function",
            "function": {"name": wire, "description": desc, "parameters": params},
        }
        if "strict" in function:
            item["function"]["strict"] = function["strict"]
        result.append(item)
    return result


def chat_completions_input(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rebuild Chat Completions history; never echo SDK dumps or internal keys."""
    result: list[dict[str, Any]] = []
    for message in canonical_tool_history(messages):
        if message.get("type") in {"function_call", "function_call_output"}:
            raise ValueError("Chat Completions history cannot carry Responses API items")
        role = message.get("role")
        if role in {"system", "developer"}:
            result.append({
                "role": role,
                "content": _chat_message_content(message.get("content"), allow_parts=False),
            })
            continue
        if role == "user":
            result.append({
                "role": "user",
                "content": _chat_message_content(message.get("content"), allow_parts=True),
            })
            continue
        if role == "assistant":
            item: dict[str, Any] = {
                "role": "assistant",
                "content": _chat_message_content(message.get("content"), allow_parts=False),
            }
            calls = _chat_tool_calls(message.get("tool_calls"))
            if calls:
                item["tool_calls"] = calls
            result.append(item)
            continue
        if role == "tool":
            call_id = message.get("tool_call_id")
            if not isinstance(call_id, str) or not call_id:
                raise ValueError("tool history is missing tool_call_id")
            item = {
                "role": "tool",
                "tool_call_id": call_id,
                "content": _chat_message_content(message.get("content"), allow_parts=False),
            }
            name = message.get("name")
            if isinstance(name, str) and name:
                item["name"] = name
            result.append(item)
            continue
        raise ValueError(f"unsupported message role for Chat Completions API: {role!r}")
    return result


async def _create(
    mc: Any,
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None,
    tool_choice: str | None,
    gen_kwargs: dict[str, Any],
    capture,
) -> NormalizedResponse:
    """Call the declared wire protocol and normalize its response."""
    protocol = _protocol(mc)
    if protocol == "gemini_generate_content":
        from core.llm_gemini_protocol import generate
        return await generate(mc, messages, tools=tools, tool_choice=tool_choice, gen_kwargs=gen_kwargs, capture=capture)
    if protocol == "chat_completions":
        kwargs = dict(gen_kwargs)
        try:
            wire_messages = chat_completions_input(messages)
            converted_tools = chat_completions_tools(tools, empty_placeholder=_empty_placeholder(mc))
        except ValueError as exc:
            raise _format_error(mc, str(exc)) from exc
        if converted_tools:
            kwargs.update(tools=converted_tools, tool_choice=tool_choice or "auto")
        if getattr(mc, "force_stream", False) is True:
            return await _collect_chat_stream(mc, wire_messages, kwargs, capture)
        response = await mc.client.chat.completions.create(model=mc.model, messages=wire_messages, **kwargs)
        capture.response(response)
        return _normalize_chat_completion(mc, response)
    if protocol == "anthropic_messages":
        url, headers, payload, timeout = _anthropic_messages_request(
            mc, messages, tools=tools, tool_choice=tool_choice, gen_kwargs=gen_kwargs,
        )
        response = await mc.client.post(url, headers=headers, json=payload, timeout=timeout)
        try:
            response.raise_for_status()
        except Exception as exc:
            raise _format_error(mc, "Anthropic Messages API returned an HTTP error", response) from exc
        try:
            payload = response.json()
        except Exception as exc:
            raise _format_error(mc, "Anthropic Messages API returned invalid JSON", response) from exc
        capture.response(payload)
        return _normalize_anthropic_messages(mc, payload)
    if protocol != "responses":
        raise _format_error(mc, "unknown api_protocol")
    responses = getattr(mc.client, "responses", None)
    if responses is None or not callable(getattr(responses, "create", None)):
        raise _format_error(mc, "installed OpenAI SDK does not support client.responses.create")
    kwargs = _responses_kwargs(gen_kwargs)
    kwargs.update(
        input=responses_input(messages),
        store=False,
    )
    converted_tools = responses_tools(tools, empty_placeholder=_empty_placeholder(mc))
    if converted_tools:
        kwargs["tools"] = converted_tools
        kwargs["tool_choice"] = tool_choice or "auto"
    response = await responses.create(model=mc.model, **kwargs)
    capture.response(response)
    return _normalize_responses(mc, response)


def _empty_chat_delta(delta: Any, *, allow_assistant_role: bool = False) -> bool:
    """Only empty transport trailers may follow a completed buffered turn."""
    if delta is None:
        return True
    dump = getattr(delta, "model_dump", None)
    fields = dump(exclude_none=True) if callable(dump) else vars(delta)
    if allow_assistant_role and fields.get("role") == "assistant":
        fields = {key: value for key, value in fields.items() if key != "role"}
    return all(value is None or value == "" or value == [] or value == {}
               for value in fields.values())


def _tool_snapshot_replay(delta: Any, calls: dict[int, dict]) -> str:
    """Match a complete action snapshot; never append repeated tool fragments."""
    fields = _as_dict(delta)
    rest = SimpleNamespace(**{key: value for key, value in fields.items() if key != 'tool_calls'})
    if not _empty_chat_delta(rest, allow_assistant_role=True):
        return 'delta_fields'
    snapshots = getattr(delta, 'tool_calls', None)
    if not calls or not isinstance(snapshots, list) or len(snapshots) != len(calls):
        return 'call_count'
    seen = set()
    for call in snapshots:
        fields = _as_dict(call)
        if any(value not in (None, '', [], {}) for key, value in fields.items()
               if key not in {'index', 'id', 'type', 'function', 'extra_content'}):
            return 'call_fields'
        index = getattr(call, 'index', None)
        if type(index) is not int or index not in calls or index in seen:
            return 'index'
        seen.add(index)
        if getattr(call, 'type', None) not in (None, 'function'):
            return 'type'
        saved = calls[index]
        if getattr(call, 'id', None) != saved['id']:
            return 'id'
        function = getattr(call, 'function', None)
        if any(value not in (None, '', [], {}) for key, value in _as_dict(function).items()
               if key not in {'name', 'arguments'}):
            return 'function_fields'
        for key in ('name', 'arguments'):
            if getattr(function, key, None) != saved[key]:
                return key
        if _tool_call_extra_content(call) != saved['extra_content']:
            return 'extra_content'
    return 'match'


def _complete_tool_packet(delta: Any) -> dict | None:
    """Recognize the observed one-complete-call, index-zero gateway envelope."""
    snapshots = getattr(delta, 'tool_calls', None)
    if not isinstance(snapshots, list) or len(snapshots) != 1:
        return None
    call = snapshots[0]
    function = getattr(call, 'function', None)
    item = {'id': getattr(call, 'id', None), 'name': getattr(function, 'name', None),
            'arguments': getattr(function, 'arguments', None),
            'extra_content': _tool_call_extra_content(call)}
    if any(not isinstance(item[key], str) or not item[key] for key in ('id', 'name', 'arguments')):
        return None
    if getattr(call, 'type', None) != 'function' or not isinstance(item['extra_content'], (dict, type(None))):
        return None
    try:
        if not isinstance(json.loads(item['arguments']), dict):
            return None
    except (TypeError, ValueError):
        return None
    return item if _tool_snapshot_replay(delta, {0: item}) == 'match' else None


def _empty_choice_metadata(choice: Any) -> bool:
    return all(value in (None, '', [], {}) for key, value in _as_dict(choice).items()
               if key not in {'index', 'delta', 'finish_reason'})


async def _collect_chat_stream(mc, messages, kwargs, capture) -> NormalizedResponse:
    """Buffer a complete SSE turn; never execute partial tool arguments."""
    stream = await mc.client.chat.completions.create(
        model=mc.model, messages=messages, **{**kwargs, "stream": True,
            "stream_options": {**(kwargs.get("stream_options") or {}), "include_usage": True}},
    )
    parts: list[str] = []
    calls: dict[int, dict] = {}
    finish = None
    usage = None
    compatible = getattr(mc, "stream_compatibility", "strict") == "openlux"
    terminal_choice = None
    terminal_id = None
    terminal_delta = None
    split_tool_packets = False
    packet_stop = False
    try:
        async for chunk in stream:
            usage = getattr(chunk, "usage", None) or usage
            capture.usage = _usage(usage)
            choices = getattr(chunk, "choices", None)
            if not choices:
                continue
            if compatible and (len(choices) != 1 or getattr(choices[0], "index", 0) != 0):
                raise _format_error(mc, "Chat stream contains unexpected choice indices")
            choice = choices[0]
            if getattr(choice, "index", 0) != 0:
                continue
            delta = getattr(choice, "delta", None)
            if finish is not None:
                if split_tool_packets and not _empty_choice_metadata(choice):
                    raise _format_error(mc, 'Split tool packets contain unexpected choice fields')
                # Some gateways retain an empty choices[0] in the usage
                # trailer and repeat the same terminal marker. Never merge
                # new content or tool fragments after completion.
                tail_finish = getattr(choice, "finish_reason", None)
                if compatible and terminal_id and getattr(chunk, "id", None) == terminal_id and _as_dict(choice) == terminal_choice:
                    continue
                allowed_finish = (None, finish, "stop") if compatible and finish == "tool_calls" else (None, finish)
                if tail_finish in allowed_finish and _empty_chat_delta(delta, allow_assistant_role=compatible):
                    if tail_finish == 'stop' and terminal_id and getattr(chunk, 'id', None) == terminal_id:
                        packet_stop = True
                    continue
                # A full action snapshot can differ from the final delta (or
                # omit empty fields). Require exact assembled action identity,
                # arguments and signature; retain the first validated copy.
                replay = _tool_snapshot_replay(delta, calls)
                if replay == 'match' and not _empty_choice_metadata(choice):
                    replay = 'choice_fields'
                if (compatible and finish == tail_finish == 'tool_calls'
                        and terminal_id and getattr(chunk, 'id', None) == terminal_id
                        and replay == 'match'):
                    continue
                # This gateway emits a terminal packet per sibling function,
                # reusing index zero. Buffer distinct complete calls in wire
                # order, and require its outer stop trailer before releasing.
                if (compatible and not packet_stop and finish == tail_finish == 'tool_calls'
                        and terminal_id and getattr(chunk, 'id', None) == terminal_id
                        and _empty_choice_metadata(choice) and _empty_choice_metadata(terminal_choice)):
                    sibling = _complete_tool_packet(delta)
                    first_packet = _complete_tool_packet(terminal_delta)
                    if (sibling is not None and first_packet is not None
                            and (split_tool_packets or (len(calls) == 1 and calls.get(0) == first_packet))
                            and sibling['id'] not in {item['id'] for item in calls.values()}):
                        calls[max(calls) + 1] = sibling
                        split_tool_packets = True
                        continue
                # Log shape only: no gateway text, arguments, or credentials.
                fields = _as_dict(delta) if delta is not None else {}
                shape = ','.join(sorted(key for key, value in fields.items()
                                        if value not in (None, '', [], {})))
                tail_text = getattr(delta, "content", None)
                text_matches = bool(''.join(parts)) and isinstance(tail_text, str) and tail_text == ''.join(parts)
                raise _format_error(mc, f"Chat stream contains choices after completion "
                                    f"(finish={finish!r}, tail_finish={tail_finish!r}, "
                                    f"delta_fields={shape!r}, compatibility={'openlux' if compatible else 'strict'}, "
                                    f"buffered_chars={sum(map(len, parts))}, buffered_tools={len(calls)}, "
                                    f"tail_content_matches_buffer={text_matches}, "
                                    f"tool_snapshot_replay={replay}, "
                                    f"same_terminal_id={bool(terminal_id) and getattr(chunk, 'id', None) == terminal_id}, "
                                    f"same_terminal_choice={_as_dict(choice) == terminal_choice})")
            for key in ("reasoning_content", "reasoning"):
                capture.add(key, getattr(delta, key, None))
            text = getattr(delta, "content", None)
            if text is not None:
                if not isinstance(text, str):
                    raise _format_error(mc, "Chat stream content delta is not text")
                parts.append(text)
                capture.text.append(text)
            for call in getattr(delta, "tool_calls", None) or []:
                if getattr(call, "type", None) not in (None, "function"):
                    raise _format_error(mc, "Chat stream contains unsupported tool call type")
                index = getattr(call, "index", None)
                if type(index) is not int or index < 0:
                    raise _format_error(mc, "Chat stream tool call is missing index")
                accumulated = calls.setdefault(index, {"id": "", "name": "", "arguments": "", "extra_content": None})
                function = getattr(call, "function", None)
                extra_content = _tool_call_extra_content(call)
                if isinstance(extra_content, dict) and extra_content:
                    accumulated["extra_content"] = extra_content
                for key, fragment in (
                    ("id", getattr(call, "id", None)),
                    ("name", getattr(function, "name", None)),
                    ("arguments", getattr(function, "arguments", None)),
                ):
                    if fragment is not None:
                        if not isinstance(fragment, str):
                            raise _format_error(mc, "Chat stream tool delta is not text")
                        accumulated[key] += fragment
            finish = getattr(choice, "finish_reason", None)
            if finish is not None:
                terminal_choice = _as_dict(choice)
                terminal_id = getattr(chunk, "id", None)
                terminal_delta = delta
        if finish is None:
            raise _format_error(mc, "Chat stream ended before finish_reason")
        if split_tool_packets and not packet_stop:
            raise _format_error(mc, "Split tool packets ended before outer stop trailer")
        if calls and finish != "tool_calls":
            raise _format_error(mc, "Chat stream ended without completing tool calls")
        if finish == "tool_calls" and not calls:
            raise _format_error(mc, "Chat stream completed tools without tool calls")
        if len({call["id"] for call in calls.values()}) != len(calls):
            raise _format_error(mc, "Chat stream contains duplicate tool call ids")
        response = SimpleNamespace(
            choices=[SimpleNamespace(
                finish_reason=finish,
                message=SimpleNamespace(
                    content="".join(parts),
                    tool_calls=[SimpleNamespace(
                        id=call["id"], type="function", extra_content=call["extra_content"],
                        function=SimpleNamespace(name=call["name"], arguments=call["arguments"]),
                    ) for _, call in sorted(calls.items())],
                ),
            )],
            usage=usage,
        )
        return _normalize_chat_completion(mc, response)
    except Exception as exc:
        # Preserve displayable prose for failed-turn UI only. This does not
        # normalize a truncated turn or release any incomplete tool call.
        if parts and not calls:
            from core.thinking import strip_think_tags
            from core.tool_grounding import ToolProtocolStreamFilter
            visible_filter = ToolProtocolStreamFilter()
            visible = visible_filter.feed(strip_think_tags(''.join(parts)))
            visible += visible_filter.finish()
            if not visible_filter.blocked and visible.strip():
                exc.partial_text = visible
        raise
    finally:
        await stream.close()


async def _close_text_stream(stream):
    """SDK streams expose close(); async-generator boundaries expose aclose()."""
    import inspect
    close = getattr(stream, "close", None) or getattr(stream, "aclose", None)
    if close is not None:
        result = close()
        if inspect.isawaitable(result):
            await result


async def _stream_text(
    mc: Any,
    messages: list[dict[str, Any]],
    *,
    gen_kwargs: dict[str, Any],
    capture,
) -> AsyncIterator[str]:
    """Yield text deltas while validating the declared protocol's stream state."""
    if _protocol(mc) == "gemini_generate_content":
        from core.llm_gemini_protocol import stream_text as gemini_stream
        async for text in gemini_stream(mc, messages, gen_kwargs=gen_kwargs, capture=capture):
            yield text
        return
    if _protocol(mc) == "chat_completions":
        try:
            wire_messages = chat_completions_input(messages)
        except ValueError as exc:
            raise _format_error(mc, str(exc)) from exc
        stream = await mc.client.chat.completions.create(
            model=mc.model, messages=wire_messages, stream=True, **{**gen_kwargs,
                "stream_options": {**(gen_kwargs.get("stream_options") or {}), "include_usage": True}},
        )
        try:
            async for chunk in stream:
                if getattr(chunk, "usage", None) is not None:
                    capture.usage = _usage(chunk.usage)
                choices = getattr(chunk, "choices", None)
                if not isinstance(choices, list) or not choices:
                    continue
                delta = getattr(choices[0], "delta", None)
                for key in ("reasoning_content", "reasoning"):
                    capture.add(key, getattr(delta, key, None))
                text = getattr(delta, "content", None)
                if text:
                    yield text
        finally:
            await _close_text_stream(stream)
        return
    if _protocol(mc) == "anthropic_messages":
        url, headers, payload, timeout = _anthropic_messages_request(
            mc, messages, tools=None, tool_choice=None, gen_kwargs=gen_kwargs, stream=True,
        )
        completed = False
        async with mc.client.stream("POST", url, headers=headers, json=payload, timeout=timeout) as response:
            try:
                response.raise_for_status()
            except Exception as exc:
                raise _format_error(mc, "Anthropic Messages stream returned an HTTP error", response) from exc
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                raw_data = line[5:].strip()
                if not raw_data:
                    continue
                if raw_data == "[DONE]":
                    completed = True
                    continue
                try:
                    event = json.loads(raw_data)
                except json.JSONDecodeError as exc:
                    raise _format_error(mc, "Anthropic Messages stream contains invalid JSON", response) from exc
                event_type = event.get("type") if isinstance(event, dict) else None
                if event_type in {"message_start", "message_delta"}:
                    usage = (event.get("message") or {}).get("usage") if event_type == "message_start" else event.get("usage")
                    if isinstance(usage, dict):
                        capture.usage = {**(getattr(capture, "usage", None) or {}), **usage}
                if event_type == "content_block_start":
                    block = event.get("content_block") or {}
                    if block.get("type") == "thinking":
                        capture.add("thinking", block.get("thinking"))
                if event_type == "content_block_delta":
                    delta = event.get("delta") or {}
                    if delta.get("type") == "thinking_delta":
                        capture.add("thinking", delta.get("thinking"))
                    if delta.get("type") == "text_delta":
                        text = delta.get("text")
                        if not isinstance(text, str):
                            raise _format_error(mc, "Anthropic text stream delta is not text", response)
                        if text:
                            yield text
                elif event_type == "message_stop":
                    completed = True
                elif event_type == "error":
                    raise _format_error(mc, "Anthropic Messages stream terminated with error", response)
                # message_start/content_block_start/message_delta/content_block_stop
                # carry lifecycle or non-rendered thinking data only.
        if not completed:
            raise _format_error(mc, "Anthropic Messages stream ended before message_stop")
        return
    if _protocol(mc) != "responses":
        raise _format_error(mc, "unknown api_protocol")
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
                # These events establish tool/item completion. The final completed
                # response below remains the authoritative normalized result.
                continue
            elif event_type == "response.completed":
                # The completed response is authoritative; avoid storing both its
                # reasoning and the same streamed deltas.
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
            # Other lifecycle events (created, queued, in_progress, content part) do
            # not carry user-visible text and are intentionally ignored.
        if not completed:
            raise _format_error(mc, "Responses stream ended before response.completed")

    finally:
        await _close_text_stream(stream)


async def create(mc, messages, *, tools=None, tool_choice=None, gen_kwargs):
    """Archive returned reasoning independently, including rejected completions."""
    if _protocol(mc) == "systemone":
        raise ValueError("System One requires the typed decision adapter")
    from core.llm_reasoning_store import Capture
    capture = Capture(mc)
    try:
        result = await _create(mc, messages, tools=tools, tool_choice=tool_choice,
                               gen_kwargs=gen_kwargs, capture=capture)
        capture.usage = result.usage
        capture.status = "completed"
        return result
    finally:
        _record_usage(capture, messages)
        await capture.save()


async def stream_text(mc, messages, *, gen_kwargs):
    """Archive reasoning deltas and inline tags, including interrupted streams."""
    if _protocol(mc) == "systemone":
        raise ValueError("System One does not generate or stream text")
    from core.llm_reasoning_store import Capture
    capture = Capture(mc)
    source = _stream_text(mc, messages, gen_kwargs=gen_kwargs, capture=capture)
    try:
        async for text in source:
            capture.text.append(text)
            yield text
        capture.status = "completed"
    finally:
        try:
            await source.aclose()
        finally:
            from core.prompt_cache_metrics import collect_stream_usage
            collect_stream_usage(getattr(capture, "usage", None))
            _record_usage(capture, messages)
            await capture.save()


def _record_usage(capture, messages):
    from core.conversation_stats import record
    record("model_call", event_id="model:" + capture.call_id,
           usage=getattr(capture, "usage", None))
    images = sum(1 for message in messages
                 for block in (message.get("content") if isinstance(message.get("content"), list) else [])
                 if isinstance(block, dict) and block.get("type") in {"image_url", "image", "input_image"})
    if images:
        record("image_view", event_id="images:" + capture.call_id, count=images)
