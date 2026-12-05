"""E0-02 static contract: legacy LLM fallback symbols/config must not return.

Source matching is used here because the guarded property *is* the absence
of named symbols (workorder E0-02 item 14) — a static contract, not a
behaviour assertion.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).parent.parent


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_error_handler_has_no_retry_wrapper_or_tool_fail_responses():
    text = _read("core/error_handler.py")
    assert "def with_retry" not in text
    assert "TOOL_FAIL_RESPONSES" not in text
    assert "get_tool_fail_response" not in text
    assert "fallback_message" not in text


def test_reply_generation_does_not_wrap_chat_in_with_retry():
    text = _read("core/owner_chat/reply_generation.py")
    assert "with_retry" not in text


def test_config_example_has_no_error_fallback_block():
    text = _read("config.example.yaml")
    assert "fallback_message" not in text
    assert "max_retries: 3\n  retry_delay_seconds" not in text


def test_tool_spec_and_image_gen_have_no_fallback_message():
    assert "fallback_message" not in _read("core/tool_runtime/contracts.py")
    assert "fallback_message" not in _read("core/tools/image_gen.py")
