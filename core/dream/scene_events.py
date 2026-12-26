"""Deterministic minute clock and bounded, transactional scene rules."""
from __future__ import annotations

import operator
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

if TYPE_CHECKING:
    from core.dream.scene_variables import Action, Variable

_MAX_TIME = 2**53 - 1
_DAY = 1440
_COMPARE = {"eq": operator.eq, "ne": operator.ne, "lt": operator.lt,
            "le": operator.le, "gt": operator.gt, "ge": operator.ge}


class _Model(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True,
                              populate_by_name=True, serialize_by_alias=True)


class Clock(_Model):
    start: int = Field(default=0, ge=0, le=_MAX_TIME)
    step: int = Field(ge=1, le=_MAX_TIME)


class Condition(_Model):
    id: str | None = Field(default=None, pattern=r"^([A-Za-z0-9_-]{1,64}|\$(minute|day|time))$")
    op: Literal["eq", "ne", "lt", "le", "gt", "ge"] | None = None
    value: int | bool | str | None = None
    all: list[Condition] | None = Field(default=None, min_length=1, max_length=16)
    any: list[Condition] | None = Field(default=None, min_length=1, max_length=16)
    negate: Condition | None = Field(default=None, alias="not")

    @model_validator(mode="after")
    def shape(self):
        parts = (self.id, self.op, self.value)
        leaf = all(v is not None for v in parts)
        if not leaf and any(v is not None for v in parts):
            raise ValueError("incomplete scene comparison")
        if leaf + sum(v is not None for v in (self.all, self.any, self.negate)) != 1:
            raise ValueError("expected one scene condition")
        return self

    def validate_refs(self, by_id, *, has_clock: bool, player: bool):
        stack = [(self, 1)]
        nodes = 0
        while stack:
            node, depth = stack.pop()
            nodes += 1
            if depth > 8 or nodes > 64:
                raise ValueError("scene condition too complex")
            if node.id is None:
                children = node.all or node.any or [node.negate]
                stack.extend((child, depth + 1) for child in children)
                continue
            if node.id.startswith("$"):
                if not has_clock:
                    raise ValueError("clock required")
                expected = int
            else:
                var = by_id.get(node.id)
                if not var or (player and var.visibility not in ("player", "public")):
                    raise ValueError("unavailable condition variable")
                expected = type(var.initial)
            if type(node.value) is not expected or (expected is bool and node.op not in ("eq", "ne")):
                raise ValueError("incompatible scene comparison")

    def matches(self, values: dict, now: int) -> bool:
        if self.all:
            return all(c.matches(values, now) for c in self.all)
        if self.any:
            return any(c.matches(values, now) for c in self.any)
        if self.negate:
            return not self.negate.matches(values, now)
        clock = {"$time": now, "$minute": now % _DAY, "$day": now // _DAY + 1}
        current = clock.get(self.id, values.get(self.id))
        if type(current) is not type(self.value):
            raise ValueError("invalid scene comparison input")
        return _COMPARE[self.op](current, self.value)


class Event(_Model):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    when: Condition
    changes: list[dict] = Field(min_length=1, max_length=32)
    once: bool = True
    cooldown: int = Field(default=0, ge=0, le=_MAX_TIME)
    daily: bool = False

    @model_validator(mode="after")
    def check(self):
        from core.dream.scene_variables import Change

        if self.once and self.daily:
            raise ValueError("daily events must repeat")
        for item in self.changes:
            Change.model_validate(item)
        return self


def validate_plan(variables: list[Variable], actions: list[Action], clock: Clock | None,
                  events: list[Event]) -> None:
    from core.dream.scene_variables import Change, _check_batch

    by_id = {var.id: var for var in variables}
    if len(events) > 32 or len({event.id for event in events}) != len(events):
        raise ValueError("invalid scene events")
    paused = by_id.get("paused")
    if (clock or events) and paused and (paused.type != "bool" or paused.visibility != "public"):
        raise ValueError("paused must be a public boolean")
    for action in actions:
        if action.when:
            action.when.validate_refs(by_id, has_clock=clock is not None, player=True)
    for event in events:
        if not clock and (event.cooldown or event.daily):
            raise ValueError("clock required")
        event.when.validate_refs(by_id, has_clock=clock is not None, player=False)
        _check_batch(by_id, [Change.model_validate(c) for c in event.changes], "director")


def display(minutes: int) -> str:
    days, minute = divmod(minutes, _DAY)
    return f"第{days + 1}天 {minute // 60:02d}:{minute % 60:02d}"


def allowed(action: dict, local: dict) -> bool:
    if action.get("when") is None:
        return True
    return Condition.model_validate(action["when"]).matches(local.get("values", {}), local.get("time", 0))


class _History(_Model):
    last: int = Field(ge=0, le=_MAX_TIME)
    latched: bool


def validate_history(history, event_ids, now):
    if not isinstance(history, dict):
        raise ValueError("missing scene history")
    records = {key: _History.model_validate(row) for key, row in history.items()}
    if records.keys() - event_ids or any(r.last > now for r in records.values()):
        raise ValueError("invalid scene history")
    return records


def step(options: dict, local: dict, *, tick: bool) -> dict:
    """Return a replacement scene only after the entire cascade converges."""
    from core.dream.scene_variables import apply

    result = local.copy()
    if not options.get("clock") and not options.get("events"):
        return result
    clock = Clock.model_validate(options["clock"]) if options.get("clock") else None
    events = [Event.model_validate(e) for e in options.get("events", [])]
    now = local.get("time", clock.start if clock else 0)
    values = local.get("values", {})
    history = local.get("event_state", {})
    if (type(now) is not int or not 0 <= now <= _MAX_TIME or not isinstance(values, dict)
            or not isinstance(history, dict) or len(events) > 32):
        raise ValueError("invalid scene state")
    records = validate_history(history, {e.id for e in events}, now)
    if clock and tick and values.get("paused") is not True:
        now += clock.step
        if now > _MAX_TIME:
            raise ValueError("scene clock out of range")
    if clock:
        result["time"] = now

    trace = []
    while values.get("paused") is not True:
        fired = False
        for index, event in enumerate(events):
            previous = records.get(event.id)
            if previous and event.once:
                continue
            if not event.when.matches(values, now):
                if previous:
                    previous.latched = False
                continue
            if previous and (now - previous.last < event.cooldown or (
                    now // _DAY == previous.last // _DAY if event.daily else previous.latched)):
                continue
            if len(trace) >= 32:
                raise ValueError("scene event limit exceeded")
            values = apply(options, values, event.changes, "director")
            records[event.id] = _History(last=now, latched=True)
            trace.append({"index": index, "time": now})
            fired = True
            # An earlier condition can fall and rise again between consecutive scans.
            # Re-arm immediately after the atomic batch, not just at the next scan.
            for candidate in events:
                record = records.get(candidate.id)
                if (record and record.latched and not candidate.once and not candidate.daily
                        and not candidate.when.matches(values, now)):
                    record.latched = False
            if values.get("paused") is True:
                break
        if not fired:
            break
    if events:
        result.update(values=values, timeline=trace[-16:],
                      event_state={key: r.model_dump() for key, r in records.items()})
    return result
