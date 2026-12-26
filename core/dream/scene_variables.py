"""Typed local scene values. The caller owns persistence and request receipts."""
from __future__ import annotations

import re
from core.dream.scene_events import Condition
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Actor = Literal["player", "character", "director"]
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
Value = int | bool | str
_TYPES = {"int": int, "bool": bool, "string": str}
_MAX_INT = 2**53 - 1
_UNSAFE = re.compile(r"[<>{}\x00-\x1f\x7f]|https?://|javascript:|__TAURI__", re.I)


def _plain(text: str) -> str:
    # Match the desktop card's 128 UTF-16 code unit limit, including emoji.
    if _UNSAFE.search(text) or len(text.encode("utf-16-le")) > 256:
        raise ValueError("invalid scene text")
    return text


class _Model(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)


class _Named(_Model):
    id: Identifier
    label: str = Field(min_length=1, max_length=128)

    @field_validator("label")
    @classmethod
    def validate_label(cls, label: str) -> str:
        if not label.strip():
            raise ValueError("empty label")
        return _plain(label)


class Variable(_Named):
    type: Literal["int", "bool", "string"]
    initial: Value
    min: int | None = None
    max: int | None = None
    visibility: Literal["public", "player", "character", "director"]
    writers: list[Actor] = Field(max_length=3)
    format: str = Field(default="{value}", max_length=134)

    @model_validator(mode="after")
    def validate_definition(self):
        if len(set(self.writers)) != len(self.writers):
            raise ValueError("duplicate writer")
        if self.format.count("{value}") != 1:
            raise ValueError("invalid scene format")
        _plain(self.format.replace("{value}", ""))
        for limit in (self.min, self.max):
            if limit is None:
                continue
            if (self.type == "bool" or abs(limit) > _MAX_INT
                    or (self.type == "string" and not 0 <= limit <= 128)):
                raise ValueError("invalid scene bounds")
        self.display(self.initial)
        return self

    def display(self, value: Value) -> str:
        if type(value) is not _TYPES[self.type]:
            raise ValueError("wrong scene value type")
        if self.type == "bool":
            text = "是" if value else "否"
        else:
            size = len(value) if isinstance(value, str) else value
            if (abs(size) > _MAX_INT or (self.min is not None and size < self.min)
                    or (self.max is not None and size > self.max)):
                raise ValueError("scene value out of range")
            text = str(value)
        return _plain(self.format.replace("{value}", text))


class Change(_Model):
    id: Identifier
    op: Literal["set", "add"]
    value: Value


class Action(_Named):
    when: Condition | None = None
    changes: list[Change] = Field(min_length=1, max_length=32)


def _index(variables: list[Variable]) -> dict[str, Variable]:
    by_id = {v.id: v for v in variables}
    if len(by_id) != len(variables) or len(variables) > 32:
        raise ValueError("invalid scene variables")
    if sum(v.visibility in ("public", "player") for v in variables) > 7:
        raise ValueError("too many visible variables")
    return by_id


def _check_batch(by_id: dict[str, Variable], changes: list[Change], actor: Actor) -> None:
    if not 1 <= len(changes) <= 32 or len({c.id for c in changes}) != len(changes):
        raise ValueError("invalid scene batch")
    for change in changes:
        variable = by_id.get(change.id)
        if (not variable or actor not in variable.writers
                or (actor != "director" and variable.visibility not in ("public", actor))):
            raise ValueError("scene write denied")
        if change.op == "add":
            # The operand has a type; only the result must fit the variable's bounds.
            if variable.type != "int" or type(change.value) is not int or abs(change.value) > _MAX_INT:
                raise ValueError("invalid scene increment")
        else:
            variable.display(change.value)


def validate_plan(variables: list[Variable], actions: list[Action]) -> None:
    by_id = _index(variables)
    if len(actions) > 5 or len({a.id for a in actions}) != len(actions):
        raise ValueError("invalid scene actions")
    for action in actions:
        _check_batch(by_id, action.changes, "player")


def _definitions(options: dict) -> dict[str, Variable]:
    raw = options.get("variables", [])
    if not isinstance(raw, list) or len(raw) > 32:
        raise ValueError("invalid scene variables")
    return _index([Variable.model_validate(item) for item in raw])


def initial(options: dict) -> dict[str, Value]:
    return {key: var.initial for key, var in _definitions(options).items()}


def apply(options: dict, values: dict, changes: list[dict], actor: Actor) -> dict[str, Value]:
    """Check every input and result before returning a replacement map."""
    by_id = _definitions(options)
    if (not isinstance(values, dict) or values.keys() != by_id.keys()
            or not isinstance(changes, list) or len(changes) > 32):
        raise ValueError("invalid scene state")
    batch = [Change.model_validate(raw) for raw in changes]
    _check_batch(by_id, batch, actor)
    result = values.copy()
    for key, variable in by_id.items():
        variable.display(values[key])
    for change in batch:
        value = change.value
        if change.op == "add":
            value = values[change.id] + value
        by_id[change.id].display(value)
        result[change.id] = value
    return result


def project(options: dict, values: dict, actor: Actor | Literal["public"]) -> list[dict[str, str]]:
    """Only project declared, viewer-visible text. Never pass through stored objects."""
    if actor not in ("player", "character", "director", "public") or not isinstance(values, dict):
        raise ValueError("invalid scene view")
    rows = []
    for key, variable in _definitions(options).items():
        if variable.visibility in ("public", actor):
            rows.append({"label": variable.label, "value": variable.display(values.get(key))})
    return rows
