from __future__ import annotations


def test_manifest_implementation_resolves_safe_write_through_facade(monkeypatch, sandbox):
    from core.memory import history_reconciliation
    from core.memory.scope import MemoryScope
    from tests.fixtures.public_assets import TEST_CHAR_ID

    scope = MemoryScope.reality_scope("facade-patch-owner", TEST_CHAR_ID)
    monkeypatch.setattr(history_reconciliation, "safe_write_json", lambda *args, **kwargs: False)
    try:
        history_reconciliation.create_manifest(scope, now=1)
    except OSError as exc:
        assert "history_reconciliation_state_write_failed" in str(exc)
    else:
        raise AssertionError("facade safe_write_json patch did not reach implementation")


def test_runner_implementation_resolves_status_apply_and_consolidate_through_facade(monkeypatch):
    from core.memory import history_reconciliation

    observed = []
    monkeypatch.setattr(history_reconciliation, "status", lambda _scope: observed.append("status") or {
        "paused": True, "pause_reason": "test", "source_item_executable": 0,
        "source_item_counts": {}, "executable": 0,
    })
    monkeypatch.setattr(history_reconciliation, "apply_batch", lambda *args, **kwargs: observed.append("apply"))
    monkeypatch.setattr(history_reconciliation, "consolidate_imported_events", lambda *args, **kwargs: observed.append("consolidate"))
    result = history_reconciliation.run_first_night
    assert result.__globals__ is history_reconciliation.__dict__
    assert history_reconciliation._closeout_report.__globals__ is history_reconciliation.__dict__
