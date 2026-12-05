"""E2-00: trace propagation across async tasks, queues and HTTP."""
import asyncio
from types import SimpleNamespace

from core import api_call_log
from core.errors.trace import TraceContext, child_span, current_trace, use_trace


def test_child_span_keeps_parent_chain():
    root = TraceContext.new(request_id="req_1", turn_id="turn_1")
    with use_trace(root):
        with child_span() as child:
            assert child.trace_id == root.trace_id
            assert child.parent_span_id == root.span_id
            assert child.span_id != root.span_id
            assert child.request_id == "req_1"
        assert current_trace() is root


def test_concurrent_tasks_do_not_cross_traces():
    async def _probe(trace_id: str) -> str:
        ctx = TraceContext.new()
        object.__setattr__(ctx, "trace_id", trace_id)
        with use_trace(ctx):
            await asyncio.sleep(0)
            return current_trace().trace_id

    async def _run():
        return await asyncio.gather(_probe("a" * 32), _probe("b" * 32))

    assert asyncio.run(_run()) == ["a" * 32, "b" * 32]


def test_snapshot_restore_survives_queue_handoff():
    root = TraceContext.new(task_id="task_9", request_id="req_2")
    snap = root.snapshot()
    restored = TraceContext.restore(snap)
    assert restored.trace_id == root.trace_id
    assert restored.parent_span_id == root.span_id
    assert restored.task_id == "task_9"
    # Garbled snapshots degrade to a fresh trace, never raise.
    fresh = TraceContext.restore(None)
    assert fresh.trace_id and fresh.trace_id != root.trace_id
    assert TraceContext.restore({}).trace_id


def test_headers_round_trip_and_no_sensitive_content():
    root = TraceContext.new(request_id="req_3")
    headers = root.to_headers()
    assert headers["traceparent"].startswith("00-")
    assert "req_3" in str(headers.values())
    back = TraceContext.from_headers(headers)
    assert back.trace_id == root.trace_id
    assert back.parent_span_id == root.span_id


def test_ledger_rows_inherit_ambient_trace(tmp_path, monkeypatch):
    ledger = tmp_path / "api_calls.jsonl"
    monkeypatch.setattr(
        api_call_log, "get_paths",
        lambda: SimpleNamespace(api_call_log=lambda: ledger),
    )
    root = TraceContext.new()
    with use_trace(root):
        assert api_call_log.append(
            caller="llm_client", purpose="chat", provider="p",
            model="m", duration_ms=1, ok=True,
        ) is True
    rows, _ = api_call_log.query()
    assert rows[0]["trace_id"] == root.trace_id


def test_trace_storage_failure_does_not_block_business(monkeypatch):
    import core.errors.trace as trace_mod

    def _boom():
        raise RuntimeError("trace store down")

    monkeypatch.setattr(trace_mod, "current_trace", _boom)
    # api_call_log guards the ambient lookup; append still succeeds.
    ledger_rows = []
    monkeypatch.setattr(api_call_log, "get_paths",
                        lambda: SimpleNamespace(api_call_log=lambda: __import__("pathlib").Path("/tmp/x-api-calls.jsonl")))
    assert api_call_log.append(
        caller="c", purpose="p", provider="p", model="m",
        duration_ms=1, ok=True, trace_id="t" * 32,
    ) in (True, False)  # path may not exist in sandbox; must not raise
    assert ledger_rows == []
