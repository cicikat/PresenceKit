"""OpenAI Chat Completions request, history and stream implementation.

Functions are rebound through core.llm_protocol so legacy facade patches remain live.
"""
from __future__ import annotations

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


async def _create_chat_completions(mc, messages, *, tools, tool_choice, gen_kwargs, capture):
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


async def _stream_chat_text(mc, messages, *, gen_kwargs, capture):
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
