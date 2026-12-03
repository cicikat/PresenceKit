"""Shared response types and provider-neutral error diagnostics."""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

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
    return UpstreamResponseFormatError(
        f"{message}; {_diagnostic(mc, response)}",
        http_status=normalized_status,
        category=category or _http_error_category(normalized_status),
    )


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
