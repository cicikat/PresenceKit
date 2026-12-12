"""Strict v1 phone protocol: no package identifiers, content, or event stream."""
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, model_validator

Category = Literal["games", "media", "social", "reading", "work", "other", "unknown"]
Alias = Annotated[str, Field(min_length=1, max_length=24, pattern=r"^[\p{L}\p{N}_ -]+$")]
Stamp = Annotated[int, Field(gt=0, lt=10_000_000_000)]
Revision = Annotated[int, Field(ge=0, lt=2**53)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Policy(Contract):
    read: bool
    proactive: bool
    history: bool
    level: Literal["totals", "category", "alias"]
    muted: bool

    @model_validator(mode="after")
    def dependencies(self):
        if self.history and not self.read:
            raise ValueError("history_requires_read")
        return self


class Change(Contract):
    revision: Revision
    policy: Policy


class Recent(Contract):
    observed_at: Stamp
    status: Literal["available", "screen_off", "paused", "unavailable", "unknown"]
    category: Category | None = None
    previous_category: Category | None = None
    alias: Alias | None = None
    previous_alias: Alias | None = None
    transition: Literal["opened", "switched", "continued", "background", "screen_off", "unknown"] | None = None
    continuous_seconds: int | None = Field(default=None, ge=0, le=86400)
    switches_5m: int | None = Field(default=None, ge=0, le=300)
    interactive_seconds: int | None = Field(default=None, ge=0, le=3600)


class Top(Contract):
    category: Category
    alias: Alias | None = None
    seconds: int = Field(ge=0, le=32 * 86400)


class Overview(Contract):
    observed_at: Stamp
    start_at: Stamp
    timezone: str = Field(max_length=64)
    covered_days: int = Field(ge=0, le=31)
    period_days: int = Field(ge=1, le=31)
    interactive_seconds: int = Field(ge=0, le=32 * 86400)
    sessions: int = Field(ge=0, le=500000)
    top: list[Top] = Field(default_factory=list, max_length=5)
    mixed_timezone: bool

    @model_validator(mode="after")
    def valid_window(self):
        try:
            if self.timezone != "UTC":
                ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("invalid_timezone") from None
        span = self.observed_at - self.start_at
        if (self.covered_days > self.period_days or not 0 <= span <= 32 * 86400
                or self.interactive_seconds > span + 1
                or any(row.seconds > span + 1 for row in self.top)):
            raise ValueError("inconsistent_overview")
        return self


class Update(Contract):
    revision: Revision
    sequence: int = Field(gt=0, lt=2**53)
    paused: bool = False
    recent: Recent | None = None
    week: Overview | None = None
    month: Overview | None = None

    @model_validator(mode="after")
    def non_empty(self):
        if self.paused:
            if self.recent or self.week or self.month:
                raise ValueError("pause_has_payload")
        elif not self.recent:
            raise ValueError("missing_recent")
        if self.week and (self.week.period_days > 7 or self.week.observed_at - self.week.start_at > 8 * 86400):
            raise ValueError("invalid_week")
        return self

    def sanitized(self, policy, now):
        if not (policy.read or policy.proactive):
            raise PermissionError
        if (self.week or self.month) and not (policy.read and policy.history):
            raise PermissionError
        periods = {}
        for name, item in (("recent", self.recent), ("week", self.week), ("month", self.month)):
            if not item:
                continue
            if not now - 60 < item.observed_at <= now + 5:
                raise ValueError("stale_observation")
            row = item.model_dump(exclude_none=True)
            if name == "recent" and item.status != "available":
                row = {"status": item.status, "observed_at": item.observed_at}
            if policy.level == "totals" and (row.get("top") or "category" in row or "previous_category" in row):
                raise PermissionError
            if not policy.read or policy.level != "alias":
                if "alias" in row or "previous_alias" in row or any("alias" in x for x in row.get("top", [])):
                    raise PermissionError
            periods[name] = row
        return periods
