"""E0-06: api_call_log JSONL fault tolerance.

One corrupt line must not kill a query, faults must be countable, and
append must report its result instead of failing silently.
"""
import json
from types import SimpleNamespace

from core import api_call_log


def _patch_paths(monkeypatch, ledger):
    monkeypatch.setattr(
        api_call_log,
        "get_paths",
        lambda: SimpleNamespace(api_call_log=lambda: ledger),
    )


def _write_ledger(tmp_path):
    ledger = tmp_path / "api_calls.jsonl"
    good1 = {"ts": 100.0, "caller": "llm_client", "provider": "openai", "ok": True}
    good2 = {"ts": 200.0, "caller": "web_search", "provider": "ddgs", "ok": False}
    ledger.write_text(
        json.dumps(good1) + "\n"
        + "{corrupt json\n"
        + json.dumps(good2) + "\n"
        + '["not", "a", "dict"]\n'
        + "\n",
        encoding="utf-8",
    )
    return ledger


def test_one_corrupt_line_does_not_kill_query(tmp_path, monkeypatch):
    ledger = _write_ledger(tmp_path)
    _patch_paths(monkeypatch, ledger)
    before = api_call_log.read_fault_count()

    rows, grouped = api_call_log.query()

    assert len(rows) == 2
    assert grouped == {"openai": 1, "ddgs": 1}
    after = api_call_log.read_fault_count()
    assert after["fault_lines"] - before["fault_lines"] == 2


def test_iter_rows_and_stats_tolerate_and_report_faults(tmp_path, monkeypatch):
    ledger = _write_ledger(tmp_path)
    _patch_paths(monkeypatch, ledger)

    rows = api_call_log._iter_rows()
    assert len(rows) == 2

    stats = api_call_log.failover_stats(window_hours=24.0, now=1_000_000.0)
    assert stats["read_fault_lines"] >= 2
    assert stats["attempts"]["total"] == 0  # rows are outside the window


def test_append_returns_true_and_row_is_queryable(tmp_path, monkeypatch):
    ledger = tmp_path / "api_calls.jsonl"
    _patch_paths(monkeypatch, ledger)

    assert api_call_log.append(
        caller="llm_client", purpose="chat", provider="openai",
        model="m", duration_ms=5, ok=True,
    ) is True
    rows, _ = api_call_log.query()
    assert len(rows) == 1


def test_append_returns_false_instead_of_raising(monkeypatch):
    def _boom():
        raise RuntimeError("no paths")

    monkeypatch.setattr(api_call_log, "get_paths", _boom)
    assert api_call_log.append(
        caller="x", purpose="y", provider="z", model="m",
        duration_ms=1, ok=False,
    ) is False
