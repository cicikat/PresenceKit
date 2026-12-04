"""Compatibility facade for the shared user-activity state machine."""
from core.proactive.state import (
    ACTIVE_TO_QUIET_AFTER_RECENT_CHAT_SECONDS, ACTIVE_TO_QUIET_BASE_SECONDS,
    CHAT_TO_QUIET_BASE_SECONDS, HIGH_EMOTION_INTENSITY, MEDIUM_EMOTION_INTENSITY,
    QUIET_TO_ACTIVE_EVENTS, QUIET_TO_ACTIVE_PERSIST_SECONDS,
    QUIET_TO_ACTIVE_WINDOW_SECONDS, RECENT_CHAT_WINDOW_SECONDS, TriggerState,
    TriggerStateMachine, _UserTriggerState, _current_machine, _duration_factor,
    _emotion_factor, _now, _reset_for_tests, calculate_final_delay_seconds,
    feed_sensor_tick, get_state, notify_owner_turn, snapshot,
)
