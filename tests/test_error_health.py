"""E2-02: health probes (liveness vs readiness), metrics, alert dedupe."""
from types import SimpleNamespace

import pytest

from core import api_call_log
from core.errors import health as health_mod
from core.errors.health import AlertEvaluator, error_metrics, health_snapshot, register_probe


@pytest.fixture(autouse=True)
def _clean_probes():
    health_mod._PROBES.clear()
    health_mod._probe_cache.clear()
    yield
    health_mod._PROBES.clear()
    health_mod._probe_cache.clear()


def test_one_provider_down_does_not_mark_runtime_dead():
    register_probe("llm_provider", lambda: {"ready": False, "detail": "down"})
    register_probe("storage", lambda: {"ready": True, "detail": "ok"})
    snap = health_snapshot(now=1000.0)
    assert snap["live"] is True
    assert snap["degraded"] == ["llm_provider"]
    by_name = {d["name"]: d for d in snap["dependencies"]}
    assert by_name["storage"]["ready"] is True
    assert by_name["llm_provider"]["live"] is True


def test_probe_failure_is_not_ready_and_probes_are_rate_limited():
    calls = {"n": 0}

    def boom():
        calls["n"] += 1
        raise RuntimeError("probe exploded")

    register_probe("mcp", boom)
    first = health_snapshot(now=2000.0)
    second = health_snapshot(now=2005.0)
    assert first["dependencies"][0]["ready"] is False
    assert calls["n"] == 1  # cached within the minimum interval
    assert second["dependencies"][0]["ready"] is False


def test_metrics_aggregate_codes_and_outcome_unknown(tmp_path, monkeypatch):
    ledger = tmp_path / "api_calls.jsonl"
    monkeypatch.setattr(api_call_log, "get_paths",
                        lambda: SimpleNamespace(api_call_log=lambda: ledger))
    import time as _time

    for i in range(3):
        api_call_log.append(caller="llm", purpose="chat", provider="p", model="m",
                            duration_ms=1, ok=False, error_category="llm.rate_limited")
    api_call_log.append(caller="sandbox", purpose="exec", provider="w", model="",
                        duration_ms=1, ok=False, error_category="execution.outcome_unknown")
    api_call_log.append(caller="llm", purpose="chat", provider="p", model="m",
                        duration_ms=1, ok=True)
    metrics = error_metrics(window_hours=24.0, now=_time.time() + 5)
    assert metrics["by_error_code"]["llm.rate_limited"] == 3
    assert metrics["outcome_unknown"] == 1
    assert metrics["rate_limited_failures"] == 3
    assert metrics["attempts"]["total"] == 5


def test_alerts_dedupe_within_cooldown_and_skip_transients():
    evaluator = AlertEvaluator(cooldown_s=600.0, min_attempts=10,
                               failure_rate_threshold=0.5, outcome_unknown_threshold=3)
    calm = {"attempts": {"total": 3, "failure_rate": 1.0}, "outcome_unknown": 0, "ledger": {}}
    assert evaluator.evaluate(calm, now=0.0) == []  # too few attempts: transient
    storm = {"attempts": {"total": 40, "failure_rate": 0.8}, "outcome_unknown": 4,
             "ledger": {"fault_lines": 1, "unread_files": 0}}
    fired = evaluator.evaluate(storm, now=100.0)
    keys = {a["key"] for a in fired}
    assert keys == {"high_failure_rate", "outcome_unknown_spike", "ledger_read_faults"}
    assert evaluator.evaluate(storm, now=200.0) == []  # cooldown dedupe
    assert evaluator.evaluate(storm, now=1000.0) != []  # fires again after cooldown
