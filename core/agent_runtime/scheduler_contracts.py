"""Shared schedule store constants and typed errors.

This leaf module is imported by both the stable capability facade and extracted
store/CRUD modules so those modules never need to import the facade at startup.
"""
from __future__ import annotations

from typing import Any

SCHEMA = "agent-runtime-schedule-store.v1"
OBSERVABILITY_CAPABILITY = "character-reminders.v1"
MAX_HISTORY = 20
MAX_SCHEDULES = 200
MAX_CONTENT_CHARS = 2000
MIN_RECURRENCE_SECONDS = 60
DEFAULT_TTL_SECONDS = 365 * 86400
STATUS_SCHEDULED = "scheduled"
STATUS_IN_FLIGHT = "in_flight"
STATUS_CANCELLED = "cancelled"
STATUS_COMPLETED = "completed"
ACTIVE_STATUSES = frozenset({STATUS_SCHEDULED, STATUS_IN_FLIGHT})
RESTORABLE_STATUSES = frozenset({STATUS_CANCELLED})


class ScheduleError(ValueError):
    def __init__(self, code: str, *, extra: dict[str, Any] | None = None):
        super().__init__(code)
        self.code = code
        self.extra = extra or {}
