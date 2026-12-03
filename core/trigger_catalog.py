"""Stable trigger lifecycle labels shared by scheduler and autonomy."""
from __future__ import annotations

MIGRATED_TRIGGERS: frozenset[str] = frozenset({
    "hr_critical", "birthday_midnight", "birthday_eve", "birthday_afternoon",
    "birthday_night", "period_reminder", "morning_greeting", "night_reminder",
    "good_night", "midday", "daily_journal", "diary_reminder",
    "diary_share_reminder", "random_message", "hr_high", "sensor_aware",
    "sleep_end", "weather_alert", "topic_followup", "timenode", "festival",
    "holiday_boost", "spontaneous_recall", "garden_bloom",
    "garden_harvest_expired", "garden_handle_gift", "garden_handle_self",
    "garden_vase_wilted", "reminders", "overflow", "presence_nag",
    "dream_exit", "coplay_commentary",
})
MAINTENANCE_ONLY_TRIGGERS: frozenset[str] = frozenset({
    "coplay_watch", "gmail_poll", "diary_inject", "episodic_decay",
    "episodic_sweep", "inner_diary_write", "dlq_monitor", "log_maintenance",
    "garden_water", "garden_daily", "hidden_state_decay",
    "hidden_state_consolidate", "storyline_weekly", "event_log_salvage",
    "memory_janitor", "memory_consolidation", "private_exchange",
    "spend_monitor", "event_edge_proposer",
})
RETIRED_TRIGGER_EXECUTORS: frozenset[str] = frozenset({
    "scheduler_pipeline_send", "manual_direct_trigger",
})
ACTIVE_TRIGGERS: frozenset[str] = frozenset({
    "letter_writer", "desktop_wake", "phone_ambient", "dream_postcards",
    "heart_rate", "interval", "memory_reactivation", "overflow_autonomy",
    "restart", "schedule", "topic_reactivation",
})
TRIGGER_MIGRATION_STATUS: dict[str, str] = {
    **{name: "migrated" for name in MIGRATED_TRIGGERS},
    **{name: "maintenance-only" for name in MAINTENANCE_ONLY_TRIGGERS},
    **{name: "retired" for name in RETIRED_TRIGGER_EXECUTORS},
    **{name: "active" for name in ACTIVE_TRIGGERS},
}
TRIGGER_ALIASES: dict[str, str] = {
    "morning": "morning_greeting",
    "night": "night_reminder",
    "weather": "weather_alert",
    "birthday": "birthday_midnight",
    "watch_hr_critical": "hr_critical",
    "watch_hr_high": "hr_high",
    "watch_sleep_end": "sleep_end",
    "weather_alert_light": "weather_alert",
    "weather_alert_heavy": "weather_alert",
}


def trigger_migration_status(name: str) -> str:
    key = str(name or "")
    canonical = TRIGGER_ALIASES.get(key, key)
    return TRIGGER_MIGRATION_STATUS.get(canonical, "unregistered")


def canonical_trigger_name(name: str) -> str:
    """Normalize a compatibility producer label to its lifecycle owner."""
    key = str(name or "")
    return TRIGGER_ALIASES.get(key, key)
