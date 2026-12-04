"""Wake inbox retry and final-disposition policy."""
from __future__ import annotations

RETRY_INITIAL_SECONDS = 60
RETRY_MAX_SECONDS = 30 * 60
TERMINAL_TALK_DISPOSITIONS = frozenset({
    "suppressed_unanswered_cap", "proactive_off", "talk_canceled", "expired_before_talk",
})


def retry_delay(disposition: str, attempts: int) -> float:
    if disposition == "active_window_filtered":
        return RETRY_INITIAL_SECONDS
    if disposition in {"daily_budget_filtered", "global_gap_filtered", "dnd_filtered"}:
        return min(RETRY_MAX_SECONDS, 15 * 60)
    if disposition in {"blocked_dream", "perceive_duplicate"}:
        return min(RETRY_MAX_SECONDS, 5 * 60)
    return min(RETRY_MAX_SECONDS, RETRY_INITIAL_SECONDS * (2 ** max(0, attempts - 1)))
