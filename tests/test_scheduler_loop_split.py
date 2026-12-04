"""Regression checks for scheduler loop's split-module compatibility facade."""
import core.scheduler.loop as loop
import core.scheduler.state_store as state_store
import core.scheduler.delivery as delivery
import core.scheduler.maintenance as maintenance


def test_moved_functions_execute_against_loop_facade_globals():
    # A facade monkeypatch must be visible from moved implementations, not a
    # stale copy captured when the worker module was imported.
    assert loop._pipeline_send.__globals__ is loop.__dict__
    assert loop._is_ready.__globals__ is loop.__dict__
    assert loop._check_reminders.__globals__ is loop.__dict__
    assert state_store._record_attempt_failure.__name__ == "_record_attempt_failure"
    assert delivery._pipeline_send.__name__ == "_pipeline_send"
    assert maintenance._check_reminders.__name__ == "_check_reminders"


def test_loop_facade_and_split_modules_stay_within_size_budget():
    from pathlib import Path
    root = Path(__file__).parents[1] / "core" / "scheduler"
    assert len((root / "loop.py").read_text().splitlines()) <= 350
    for name in ("state_store", "delivery", "maintenance"):
        assert len((root / f"{name}.py").read_text().splitlines()) <= 550
