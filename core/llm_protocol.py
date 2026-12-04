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

from core.llm_protocol_errors import (
    NormalizedResponse, NormalizedToolCall, UpstreamResponseFormatError,
    VALID_API_PROTOCOLS, VALID_ANTHROPIC_AUTH_MODES,
)

def _empty_placeholder(mc: Any) -> bool:
    """Preset-level switch: inject an optional placeholder param into empty-parameter tools."""
    return getattr(mc, "tool_empty_params_placeholder", False) is True

def _protocol(mc: Any) -> str:
    """Keep older test doubles and external callers on the legacy default."""
    value = getattr(mc, "api_protocol", "chat_completions")
    return value if isinstance(value, str) else "chat_completions"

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

async def _create(
    mc: Any,
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None,
    tool_choice: str | None,
    gen_kwargs: dict[str, Any],
    capture,
) -> NormalizedResponse:
    """Dispatch to the preset's declared wire protocol."""
    protocol = _protocol(mc)
    if protocol == "gemini_generate_content":
        from core.llm_gemini_protocol import generate
        return await generate(mc, messages, tools=tools, tool_choice=tool_choice,
                              gen_kwargs=gen_kwargs, capture=capture)
    if protocol == "chat_completions":
        return await _create_chat_completions(mc, messages, tools=tools,
                                              tool_choice=tool_choice, gen_kwargs=gen_kwargs,
                                              capture=capture)
    if protocol == "anthropic_messages":
        return await _create_anthropic_messages(mc, messages, tools=tools,
                                                tool_choice=tool_choice, gen_kwargs=gen_kwargs,
                                                capture=capture)
    if protocol == "responses":
        return await _create_responses(mc, messages, tools=tools,
                                       tool_choice=tool_choice, gen_kwargs=gen_kwargs,
                                       capture=capture)
    raise _format_error(mc, "unknown api_protocol")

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
    """Dispatch streaming while keeping capture and finalization in the facade."""
    protocol = _protocol(mc)
    if protocol == "gemini_generate_content":
        from core.llm_gemini_protocol import stream_text as gemini_stream
        source = gemini_stream(mc, messages, gen_kwargs=gen_kwargs, capture=capture)
    elif protocol == "chat_completions":
        source = _stream_chat_text(mc, messages, gen_kwargs=gen_kwargs, capture=capture)
    elif protocol == "anthropic_messages":
        source = _stream_anthropic_text(mc, messages, gen_kwargs=gen_kwargs, capture=capture)
    elif protocol == "responses":
        source = _stream_responses_text(mc, messages, gen_kwargs=gen_kwargs, capture=capture)
    else:
        raise _format_error(mc, "unknown api_protocol")
    try:
        async for text in source:
            yield text
    finally:
        close = getattr(source, "aclose", None)
        if callable(close):
            await close()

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


from core.facade_compat import bind_module_functions
from core import (
    llm_protocol_anthropic as _anthropic_impl,
    llm_protocol_chat as _chat_impl,
    llm_protocol_errors as _errors_impl,
    llm_protocol_responses as _responses_impl,
)

bind_module_functions(globals(), _errors_impl, _chat_impl, _responses_impl, _anthropic_impl)
