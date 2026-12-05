"""E0-00: unified error infrastructure core (model/registry/normalizer/serializer/trace).

Each test names the regression it guards: mis-classified HTTP faults, 429
conflation, unknown-as-network guessing, sensitive data leaking through the
safe serializer, outcome_unknown being marked retryable, and trace context
being lost across async tasks.
"""
from __future__ import annotations

import asyncio
import json
import ssl

import pytest

from core.errors import (
    CONTRACT_VERSION,
    ErrorInfo,
    PresenceKitError,
    TraceContext,
    child_span,
    current_trace,
    get_spec,
    normalize_error,
    to_public_envelope,
    use_trace,
)
from core.errors.normalize import HttpStatusError


# ── HTTP classification ──────────────────────────────────────────────────────

@pytest.mark.parametrize("status,code,category,retryable", [
    (401, "llm.authentication_failed", "authentication", False),
    (403, "auth.insufficient_scope", "authorization", False),
    (429, "llm.rate_limited", "rate_limit", True),
    (500, "llm.provider_unavailable", "dependency", True),
    (502, "llm.provider_unavailable", "dependency", True),
    (422, "validation.invalid_request", "validation", False),
    (400, "validation.invalid_request", "validation", False),
])
def test_http_status_classification(status, code, category, retryable):
    info = normalize_error(HttpStatusError(status), source="llm_provider", operation="chat_completion")
    assert info.code == code
    assert info.category == category
    assert info.retryable is retryable
    assert info.details["http_status"] == status


def test_http_401_for_generic_source_is_authentication_not_network():
    info = normalize_error(HttpStatusError(401), source="backend_api", operation="load")
    assert info.category == "authentication"
    assert info.code == "auth.authentication_failed"


def test_sandbox_401_uses_sandbox_code():
    info = normalize_error(HttpStatusError(401), source="sandbox_provider", operation="create_session")
    assert info.code == "sandbox.authentication_failed"


# ── 429 must not conflate limiter / node_busy / budget ───────────────────────

def test_429_auth_rate_limit_distinct_from_node_busy_and_budget():
    auth = normalize_error(HttpStatusError(429, code_hint="auth_rate_limited"),
                           source="backend_api", operation="login")
    busy = normalize_error(HttpStatusError(429, code_hint="node_busy"),
                           source="backend_api", operation="tts")
    budget = normalize_error(HttpStatusError(429, code_hint="session_model_budget"),
                             source="backend_api", operation="chat")
    assert auth.code == "auth.rate_limited" and auth.category == "rate_limit" and auth.retryable is True
    assert busy.code == "resource.node_busy" and busy.category == "resource_exhausted" and busy.retryable is True
    assert budget.code == "resource.session_model_budget" and budget.retryable is False
    assert len({auth.code, busy.code, budget.code}) == 3


def test_429_retry_after_header_is_authoritative_over_body_hint():
    exc = HttpStatusError(429, headers={"Retry-After": "7"}, retry_after_ms_hint=999)
    info = normalize_error(exc, source="llm_provider", operation="chat_completion")
    assert info.retry_after_ms == 7000


# ── transport faults are distinct ────────────────────────────────────────────

def test_timeout_connection_refused_tls_dns_are_distinct():
    timeout = normalize_error(asyncio.TimeoutError(), source="llm_provider", operation="chat_completion")
    refused = normalize_error(ConnectionRefusedError(111, "Connection refused"),
                              source="llm_provider", operation="chat_completion")
    tls = normalize_error(ssl.SSLError("certificate verify failed"),
                          source="llm_provider", operation="chat_completion")
    dns = normalize_error(OSError("Name or service not known"), source="llm_provider",
                          operation="chat_completion", exc_hint="dns")
    codes = {timeout.code, refused.code, tls.code, dns.code}
    assert timeout.category == "timeout"
    assert refused.code == "network.connection_refused"
    assert tls.code == "network.tls_failed"
    assert dns.code == "network.dns_failed"
    assert len(codes) == 4


def test_malformed_response_is_protocol_not_network():
    info = normalize_error(json.JSONDecodeError("bad", "doc", 0),
                           source="llm_provider", operation="chat_completion")
    assert info.code == "llm.invalid_response"
    assert info.category == "protocol"


def test_unknown_exception_is_internal_and_never_guessed_as_network():
    info = normalize_error(RuntimeError("something odd happened"),
                           source="memory", operation="recall")
    assert info.code == "internal.unexpected"
    assert info.category == "internal"
    assert info.retryable is False


# ── retryable / execution_state safety ───────────────────────────────────────

def test_retryable_can_be_overridden_by_execution_context():
    info = normalize_error(HttpStatusError(500), source="llm_provider",
                           operation="chat_completion", retryable_override=False)
    assert info.retryable is False


def test_outcome_unknown_is_never_retryable_even_if_caller_asks():
    info = normalize_error(HttpStatusError(500), source="sandbox_provider",
                           operation="exec_command", execution_state="outcome_unknown",
                           retryable_override=True)
    assert info.execution_state == "outcome_unknown"
    assert info.retryable is False


def test_error_info_model_enforces_outcome_unknown_not_retryable():
    info = ErrorInfo(code="tool.outcome_unknown", category="execution", severity="error",
                     source="tool_runtime", operation="execute", retryable=True,
                     execution_state="outcome_unknown")
    assert info.retryable is False


def test_cancellation_keeps_cancel_semantics():
    async def run():
        return normalize_error(asyncio.CancelledError(), source="agent", operation="run")
    info = asyncio.run(run())
    assert info.category == "cancelled"
    assert info.code == "internal.cancelled"
    assert info.retryable is False


# ── safe serializer / redaction ──────────────────────────────────────────────

SECRET = "sk-live-1234567890abcdef"

def test_public_envelope_never_leaks_stack_token_prompt_or_paths():
    info = ErrorInfo(
        code="llm.provider_unavailable", category="dependency", severity="error",
        source="llm_provider", operation="chat_completion", retryable=True,
        execution_state="not_started",
        details={
            "http_status": 503,
            "api_key": SECRET,
            "authorization": f"Bearer {SECRET}",
            "prompt": "private user prompt text",
            "stack": "Traceback ...",
            "path": "/home/hatch/private/data.db",
            "signed_url": f"https://example.com/x?token={SECRET}",
        },
    )
    envelope = to_public_envelope(info)
    blob = json.dumps(envelope, ensure_ascii=False)
    assert SECRET not in blob
    assert "private user prompt" not in blob
    assert "/home/hatch" not in blob
    assert "Traceback" not in blob
    assert envelope["error"]["code"] == "llm.provider_unavailable"
    assert envelope["error"]["details"] == {"http_status": 503}


def test_normalize_redacts_secret_from_details_and_safe_message():
    exc = HttpStatusError(500)
    info = normalize_error(exc, source="llm_provider", operation="chat_completion",
                           details={"endpoint_note": f"Authorization: Bearer {SECRET}"})
    assert SECRET not in json.dumps(info.to_internal_dict(), ensure_ascii=False)
    assert SECRET not in info.safe_message


def test_cookie_and_signed_url_redaction():
    from core.errors.redaction import redact_text
    out = redact_text(f"Cookie: session=abc123; see https://h.test/f?signature={SECRET}&ok=1")
    assert "abc123" not in out
    assert SECRET not in out


# ── registry ─────────────────────────────────────────────────────────────────

def test_registry_has_workorder_seed_codes_with_owner_and_message_key():
    for code in ("llm.authentication_failed", "tool.outcome_unknown",
                 "sandbox.worker_unavailable", "internal.unexpected"):
        spec = get_spec(code)
        assert spec is not None, code
        assert spec.message_key == f"errors.{code}"
        assert spec.owner


def test_contract_version_present():
    assert CONTRACT_VERSION == "1.0"


def test_presencekit_error_round_trips_through_normalizer():
    err = PresenceKitError("sandbox.worker_unavailable", source="sandbox_provider",
                           operation="create_session", retryable=True,
                           execution_state="not_started")
    info = normalize_error(err, source="ignored", operation="ignored")
    assert info.code == "sandbox.worker_unavailable"
    assert info.retryable is True


# ── trace context ────────────────────────────────────────────────────────────

def test_trace_context_propagates_across_async_tasks_and_child_spans():
    async def run():
        parent = TraceContext.new(request_id="req_1", turn_id="turn_1")
        with use_trace(parent):
            async def child():
                with child_span() as span:
                    return span
            span = await asyncio.create_task(child())
            assert span.trace_id == parent.trace_id
            assert span.parent_span_id == parent.span_id
            assert span.request_id == "req_1" and span.turn_id == "turn_1"
            return current_trace()
    ctx = asyncio.run(run())
    assert ctx is not None and ctx.trace_id


def test_trace_context_w3c_round_trip():
    ctx = TraceContext.new()
    headers = ctx.to_headers()
    assert headers["traceparent"].startswith("00-")
    restored = TraceContext.from_headers(headers)
    assert restored.trace_id == ctx.trace_id
    assert restored.parent_span_id == ctx.span_id


def test_missing_trace_context_creates_new_one_without_fabricating_links():
    ctx = TraceContext.from_headers({})
    assert ctx.trace_id and ctx.span_id
    assert ctx.request_id is None and ctx.turn_id is None
