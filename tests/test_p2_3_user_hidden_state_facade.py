"""P2-3 user_hidden_state facade compatibility checks."""
from __future__ import annotations

from core.memory import user_hidden_state as facade
from core.memory import user_hidden_state_schema as schema


def test_facade_reexports_shared_schema_objects_and_primitives(monkeypatch):
    """Legacy imports preserve identity and projection hooks resolve facade patches."""
    assert facade.UserHiddenState is schema.UserHiddenState
    assert facade.ScalarState is schema.ScalarState
    assert facade.default_hidden_state is not None

    state = facade.default_hidden_state()
    assert isinstance(state, facade.UserHiddenState)
    facade.nudge_current_sensitivity(
        state, 3.0, facade.UpdateSource.REALITY_BEHAVIOR, "2026-12-03T00:00:00Z"
    )
    assert state.sensitivity.current.value == 53.0
    assert facade.apply_time_decay.__globals__ is vars(facade)
    assert facade.to_dream_snapshot.__globals__ is vars(facade)

    monkeypatch.setattr(facade, "confidence_gating_settings", lambda: (True, 1.0))
    snap = facade.to_dream_snapshot(state, "2026-12-03T00:00:00Z")
    assert snap["sensitivity"] == "unknown"
    assert snap["touch_appetite"] == "unknown"
