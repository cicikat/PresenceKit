"""Metadata-only cache measurement at the prepared chat request boundary.

Fingerprints are keyed per process, capped, and not provider cache keys.
Missing provider cache usage is not a miss. Do not retain inputs here.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from contextvars import ContextVar

_KEY = secrets.token_bytes(32)
_MAX_BLOCKS = 12
_stream_usage: ContextVar[dict | None] = ContextVar("prompt_cache_stream_usage", default=None)


def begin_stream_measurement(enabled: bool):
    row = {} if enabled else None
    return _stream_usage.set(row), row


def end_stream_measurement(token):
    try:
        _stream_usage.reset(token)
    except ValueError:
        # An abandoned async generator may be finalized in another context.
        pass


def collect_stream_usage(usage):
    row = _stream_usage.get()
    if row is not None and isinstance(usage, dict):
        row.update(cache_counts(usage))


def _count(value):
    return value if type(value) is int and value >= 0 else None


def _nested(usage, key):
    value = usage.get(key)
    return value if isinstance(value, dict) else {}


def cache_counts(usage):
    data = usage if isinstance(usage, dict) else {}
    incoming = _count(data.get("prompt_tokens"))
    if incoming is None:
        incoming = _count(data.get("input_tokens"))
    if incoming is None:
        incoming = _count(data.get("promptTokenCount"))
    cached = written = None
    source = "missing"
    for field, container, name in (
        ("prompt_cache_hit_tokens", data, "deepseek"),
        ("cached_tokens", _nested(data, "prompt_tokens_details"), "chat_completions"),
        ("cached_tokens", _nested(data, "input_tokens_details"), "responses"),
        ("cachedContentTokenCount", data, "gemini"),
        ("cache_read_input_tokens", data, "anthropic"),
    ):
        cached = _count(container.get(field))
        if cached is not None:
            source = name
            break
    if source == "anthropic" or "cache_creation_input_tokens" in data:
        written = _count(data.get("cache_creation_input_tokens"))
        if incoming is not None:
            incoming += (cached if source == "anthropic" else 0) + (written or 0)
    if incoming is not None and cached is not None and cached > incoming:
        cached, source = None, "invalid"
    return {"input_tokens": incoming, "cached_input_tokens": cached,
            "cache_write_input_tokens": written, "usage_source": source}


def _serialize(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def actual_measurement(messages, tools, *, mode, usage=None, counts=None):
    """Summarize prepared semantic inputs, not unobservable upstream bytes."""
    measurement = dict(counts or cache_counts(usage))
    measurement.update(mode=mode, message_count=len(messages), tool_count=len(tools or ()))
    try:
        # Do not canonicalize object order or include internal message metadata.
        state = hmac.new(_KEY, b"prepared-messages-v1\n", hashlib.sha256)
        hashes = []
        for message in messages[:_MAX_BLOCKS]:
            content = message.get("content")
            if isinstance(content, list) and any(isinstance(part, dict) and part.get("type") not in {"text", "input_text"} for part in content):
                break  # Never hash a binary/media payload.
            payload = _serialize({k: v for k, v in message.items() if not k.startswith("_")})
            state.update(len(payload).to_bytes(8, "big"))
            state.update(payload)
            hashes.append(state.hexdigest()[:24])
        tool_hash = hmac.new(_KEY, b"ordered-tools-v1\n" + _serialize(tools or []), hashlib.sha256)
        measurement.update(prepared_prefix_fingerprints=hashes, tool_fingerprint=tool_hash.hexdigest()[:24])
    except (TypeError, ValueError, OverflowError, UnicodeError):
        pass
    return measurement
