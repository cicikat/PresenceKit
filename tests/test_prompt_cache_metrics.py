"""Contract tests for prompt cache diagnostics (no paid or real model calls)."""
import json
from types import SimpleNamespace

import pytest

from core import llm_failover, prompt_cache_metrics as metrics
from core.llm_failover import PreparedAttempt


@pytest.mark.parametrize(("usage", "expected"), [
    ({}, (None, None, None, "missing")),
    ({"prompt_tokens": 100}, (100, None, None, "missing")),
    ({"prompt_tokens": 100, "prompt_tokens_details": {"cached_tokens": 0}},
     (100, 0, None, "chat_completions")),
    ({"input_tokens": 100, "input_tokens_details": {"cached_tokens": 40}},
     (100, 40, None, "responses")),
    ({"prompt_tokens": 100, "prompt_cache_hit_tokens": 30, "prompt_cache_miss_tokens": 70},
     (100, 30, None, "deepseek")),
    ({"prompt_tokens": 100, "cachedContentTokenCount": 60},
     (100, 60, None, "gemini")),
    ({"input_tokens": 20, "cache_read_input_tokens": 40, "cache_creation_input_tokens": 5},
     (65, 40, 5, "anthropic")),
    ({"prompt_tokens": 100, "prompt_tokens_details": {"cached_tokens": 120}},
     (100, None, None, "invalid")),
])
def test_provider_counts_use_explicit_values_only(usage, expected):
    row = metrics.cache_counts(usage)
    assert tuple(row[k] for k in ("input_tokens", "cached_input_tokens", "cache_write_input_tokens",
                                  "usage_source")) == expected


def test_hashed_prefix_reports_first_drift_without_persisting_content():
    first = {"role": "system", "content": "PRIVATE_RECURRING_CARD"}
    one = metrics.actual_measurement([first, {"role": "user", "content": "SECRET_TURN_1"}],
                                     [{"name": "PRIVATE_TOOL"}], mode="create")
    two = metrics.actual_measurement([first, {"role": "user", "content": "SECRET_TURN_2"}],
                                     [{"name": "PRIVATE_TOOL"}], mode="create")
    assert one["prepared_prefix_fingerprints"][0] == two["prepared_prefix_fingerprints"][0]
    assert one["prepared_prefix_fingerprints"][1] != two["prepared_prefix_fingerprints"][1]
    assert one["tool_fingerprint"] == two["tool_fingerprint"]
    reverse = metrics.actual_measurement([first], [{"name": "B"}, {"name": "A"}], mode="create")
    ordered = metrics.actual_measurement([first], [{"name": "A"}, {"name": "B"}], mode="create")
    assert reverse["tool_fingerprint"] != ordered["tool_fingerprint"]
    media = metrics.actual_measurement([first, {"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,PRIVATE_MEDIA"}}
    ]}], [], mode="create")
    assert len(media["prepared_prefix_fingerprints"]) == 1
    assert not any(word in json.dumps([one, two, media]) for word in ("PRIVATE_", "SECRET_", "base64"))


@pytest.mark.asyncio
async def test_nonstream_counts_are_attached_to_the_existing_chat_attempt(monkeypatch, sandbox):
    from core import api_call_log, llm_protocol
    mc = SimpleNamespace(name="cache_main_create_fixture", provider_kind="openai",
                         model="fixture", api_protocol="chat_completions")
    monkeypatch.setattr(llm_failover, "resolve_fallback_client", lambda *a, **kw: (None, ""))
    async def fake_create(client, messages, **kwargs):
        assert messages == [{"role": "system", "content": "SENSITIVE_REQUEST_TEXT"}]
        return SimpleNamespace(usage={"prompt_tokens": 1000, "prompt_tokens_details": {"cached_tokens": 400}})
    monkeypatch.setattr(llm_protocol, "create", fake_create)
    got = await llm_failover.execute_create(
        caller="cache_metadata_fixture", call_category="chat", primary_mc=mc,
        prepare=lambda m: PreparedAttempt(messages=[{"role": "system", "content": "SENSITIVE_REQUEST_TEXT"}]),
    )
    assert got.ok
    rows, _ = api_call_log.query(caller="cache_metadata_fixture")
    assert len(rows) == 1
    row = rows[0]["prompt_cache"]
    assert (row["input_tokens"], row["cached_input_tokens"], row["mode"]) == (1000, 400, "create")
    assert "SENSITIVE_REQUEST_TEXT" not in json.dumps(rows)


@pytest.mark.asyncio
async def test_normal_stream_usage_and_absence_are_separate_and_do_not_leak_between_calls(monkeypatch, sandbox):
    from core import api_call_log, llm_protocol, llm_reasoning_store
    mc = SimpleNamespace(name="cache_stream_fixture", provider_kind="openai",
                         model="fixture", api_protocol="chat_completions")
    monkeypatch.setattr(llm_failover, "resolve_fallback_client", lambda *a, **kw: (None, ""))
    async def fake_source(client, messages, *, gen_kwargs, capture):
        yield "hello"
        if messages[0]["content"] == "fixture with usage":
            capture.usage = {"prompt_tokens": 1110, "prompt_tokens_details": {"cached_tokens": 990}}
    async def no_store(capture):
        pass
    monkeypatch.setattr(llm_protocol, "_stream_text", fake_source)
    monkeypatch.setattr(llm_reasoning_store.Capture, "save", no_store)
    for marker in ("fixture with usage", "fixture no usage"):
        chunks = [x async for x in llm_failover.execute_stream(
            caller="cache_stream_fixture", call_category="chat", primary_mc=mc,
            prepare=lambda m: PreparedAttempt(messages=[{"role": "system", "content": marker}]),
        )]
        assert chunks == ["hello"]
    rows, _ = api_call_log.query(caller="cache_stream_fixture")
    assert len(rows) == 2
    assert [r["prompt_cache"]["cached_input_tokens"] for r in rows] == [None, 990]
    assert [r["prompt_cache"]["usage_source"] for r in rows] == ["missing", "chat_completions"]
