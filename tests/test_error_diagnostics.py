"""E2-01: Trace Explorer read model over the api_call_log ledger."""
from types import SimpleNamespace

import pytest

from core import api_call_log
from core.errors.diagnostics import export_bundle, trace_timeline
from core.errors.trace import TraceContext, use_trace


@pytest.fixture()
def ledger(tmp_path, monkeypatch):
    path = tmp_path / "api_calls.jsonl"
    monkeypatch.setattr(
        api_call_log, "get_paths",
        lambda: SimpleNamespace(api_call_log=lambda: path),
    )
    return path


def _append(**kw):
    base = dict(caller="llm_client", purpose="chat", provider="p",
                model="m", duration_ms=5, ok=True)
    base.update(kw)
    assert api_call_log.append(**base) is True


def test_timeline_finds_chain_and_failure_node(ledger):
    root = TraceContext.new()
    with use_trace(root):
        _append(ok=False, error_category="llm.rate_limited",
                logical_call_id="lc1", attempt_id="a1", route_role="primary")
        _append(ok=True, logical_call_id="lc1", attempt_id="a2",
                route_role="fallback", switch_reason="rate_limited")
    _append(caller="other")  # different trace: must not leak into the chain

    result = trace_timeline(trace_id=root.trace_id)
    assert result["found"] is True
    assert result["attempts"] == 2
    assert result["failovers"] == 1
    assert result["failure_node"]["error_category"] == "llm.rate_limited"
    stages = [n["stage"] for n in result["nodes"]]
    assert stages == ["llm_client", "llm_client"]


def test_no_records_is_not_storage_unavailable(ledger):
    result = trace_timeline(trace_id="0" * 32)
    assert result["found"] is False
    assert result["storage_unavailable"] is False


def test_lookup_by_request_and_task_ids(ledger):
    _append(ok=False, request_id="req_9", error_category="x")
    assert trace_timeline(request_id="req_9")["found"] is True
    assert trace_timeline(task_id="task_none")["found"] is False


def test_export_bundle_is_redacted(ledger):
    _append(ok=False, error_category="Bearer abcdefghijklmnopqrstuvwxyz")
    bundle = export_bundle(request_id="")
    # no lookup key -> empty bundle, and nothing raw leaks through nodes
    assert bundle["found"] is False
    root = TraceContext.new()
    with use_trace(root):
        _append(ok=True)
    bundle = export_bundle(trace_id=root.trace_id)
    assert bundle["found"] is True
    assert all("Bearer" not in str(v) for node in bundle["nodes"] for v in node.values())
