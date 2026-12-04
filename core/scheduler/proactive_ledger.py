"""Compatibility facade for the shared proactive ledger service."""
from core.proactive.ledger import (
    _CONTINUITY_KEY, _DAILY_COUNT_KEY, _DAILY_DAY_KEY, _NEXT_ALLOWED_KEY,
    _RECENT_KEY, _cfg, _continuity, _daily_budget, _default_owner_uid,
    _gap_seconds, _load, _logical_day_str, _persist, _roll_daily_if_needed,
    _state, _loaded, _loaded_path_token, can_send, continuity_hint,
    continuity_status, record_send, record_user_message, snapshot,
)
