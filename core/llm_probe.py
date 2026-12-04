"""Strict probe parsing, XML tool descriptions and leak detection."""
from __future__ import annotations
from dataclasses import dataclass

_LEAKED_TOOL_TOKEN_CHAR = "｜"
_LEAKED_TOOL_TOKEN_MIN_COUNT = 2


def _looks_like_leaked_tool_call_markup(text: str) -> bool:
    """探测 content 里是否混进了模型自己的工具调用内部 special token，没被网关
    正确解析进结构化 tool_calls 字段、原样漏进了普通文本（Brief 122 排查
    cedar_toy 时发现的新故障：`finish_reason` 没标 tool_calls，`content` 里却是一段
    以 `<｜...｜>` 形式包裹的内部 token）。

    刻意不针对某一个具体模型/版本的具体 token 名字做匹配——不同模型内部命名
    不同（这次是 deepseek-v4-pro，以后可能是别的、名字也可能变），只认这类
    token 的共同特征：用全角竖线"｜"包裹分隔符。这个字符在正常中文/英文对话
    文本里几乎不会出现，出现两次以上就宁可判过、丢弃这段 content，也不放过
    一次泄漏——展示给用户比误判更糟。
    """
    return bool(text) and text.count(_LEAKED_TOOL_TOKEN_CHAR) >= _LEAKED_TOOL_TOKEN_MIN_COUNT


@dataclass(frozen=True)
class ProbeParseResult:
    """Strict, protocol-neutral result of decoding an isolated probe response."""

    status: str
    tool_calls: list[dict]
    encoding: str | None


def parse_probe_response(
    response: object,
    *,
    allowed_tool_names: set[str] | frozenset[str] | None = None,
) -> ProbeParseResult:
    """Decode a function-calling sentinel or XML probe encoding fail-closed.

    Probe output is control data, never chat content.  A malformed payload,
    unknown tool, or non-object arguments invalidates the entire response so a
    partially decoded call can never execute.
    """
    if not isinstance(response, str) or not response.strip():
        return ProbeParseResult("no_tool_selected", [], None)

    raw_calls: object
    encoding: str
    if response.startswith("__TOOL_CALL__:"):
        encoding = "function_calling"
        try:
            raw_calls = json.loads(response[len("__TOOL_CALL__:"):])
        except json.JSONDecodeError:
            return ProbeParseResult("probe_parse_failed", [], encoding)
    elif "<tool_call" in response or "</tool_call>" in response:
        encoding = "xml"
        matches = re.findall(r"<tool_call>(.*?)</tool_call>", response, re.DOTALL)
        if not matches:
            return ProbeParseResult("probe_parse_failed", [], encoding)
        decoded: list[object] = []
        cursor = 0
        for block in re.finditer(r"<tool_call>(.*?)</tool_call>", response, re.DOTALL):
            if response[cursor:block.start()].strip():
                return ProbeParseResult("probe_parse_failed", [], encoding)
            try:
                decoded.append(json.loads(block[1].strip()))
            except json.JSONDecodeError:
                return ProbeParseResult("probe_parse_failed", [], encoding)
            cursor = block.end()
        if response[cursor:].strip():
            return ProbeParseResult("probe_parse_failed", [], encoding)
        raw_calls = decoded
    else:
        # A probe is required to emit either an empty response or a supported
        # control encoding.  Prose must not fall through into the chat path.
        return ProbeParseResult("probe_parse_failed", [], None)

    if not isinstance(raw_calls, list) or not raw_calls:
        return ProbeParseResult("probe_parse_failed", [], encoding)

    calls: list[dict] = []
    for item in raw_calls:
        if not isinstance(item, dict):
            return ProbeParseResult("probe_parse_failed", [], encoding)
        name = item.get("name")
        arguments = item.get("arguments", {})
        if not isinstance(name, str) or not name or not isinstance(arguments, dict):
            return ProbeParseResult("arguments_invalid", [], encoding)
        if allowed_tool_names is not None and name not in allowed_tool_names:
            return ProbeParseResult("tool_unknown", [], encoding)
        calls.append({"name": name, "arguments": arguments})

    return ProbeParseResult("tool_selected", calls, encoding)


def parse_tool_call_response(response: str) -> list[dict] | None:
    """Compatibility wrapper for callers that do not supply an exposure set."""
    parsed = parse_probe_response(response)
    return parsed.tool_calls or None


def _build_xml_tool_desc(tools: list[dict]) -> str:
    """为 xml_fallback 模式构建工具说明，注入到 system 消息"""
    lines = [
        "你可以使用以下工具。需要调用工具时，用如下格式输出（只输出 JSON，不要多余文字）：",
        "<tool_call>",
        '{"name": "工具名", "arguments": {"参数名": "参数值"}}',
        "</tool_call>",
        "",
        "可用工具：",
    ]
    for tool in tools:
        func = tool.get("function", tool)
        name = func.get("name", "")
        desc = func.get("description", "")
        params = func.get("parameters", {}).get("properties", {})
        param_str = ", ".join(
            f'{k}({v.get("type","any")})' for k, v in params.items()
        )
        lines.append(f"- {name}({param_str}): {desc}")
    return "\n".join(lines)
