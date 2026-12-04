"""Scheduler-independent logical-day calculation shared by durable ledgers."""
from __future__ import annotations
from datetime import date, datetime, timedelta

LOGICAL_DAY_CUTOFF_HOUR = 5


def logical_day(now: datetime | None = None, cutoff_hour: int = LOGICAL_DAY_CUTOFF_HOUR) -> date:
    """Return the logical day; times before the cutoff belong to yesterday."""
    current = now or datetime.now()
    day = current.date()
    if current.hour < cutoff_hour:
        return day - timedelta(days=1)
    return day
