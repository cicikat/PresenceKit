"""Bounded text projections. User patterns never enter a regex compiler."""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_RULES = 12
_MAX_TEXT = 4096
_MAX_MATCHES = 64
UNSAFE = re.compile(r"[<>\x00-\x08\x0b\x0c\x0e-\x1f]|https?://|javascript:|__TAURI__|"
                    r"\b(?:fetch|eval|require)\s*\(|\b(?:window|document)\s*\.|=>", re.I)
_MACRO = re.compile(r"{{\s*(char|user|time|getvar::([A-Za-z0-9_-]{1,64}))\s*}}", re.I | re.ASCII)
_META = frozenset(r"\^$.*+?{}[]()|")


class Transform(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)
    stage: Literal["input", "context", "display"]
    pattern: str = Field(min_length=1, max_length=48)
    replacement: str = Field(max_length=128)

    @field_validator("pattern")
    @classmethod
    def literal(cls, pattern):
        body = pattern.removeprefix("^").removesuffix("$")
        if not body or not _META.isdisjoint(body) or UNSAFE.search(body):
            raise ValueError("anchored literal required")
        return pattern

    @field_validator("replacement")
    @classmethod
    def plain(cls, replacement):
        if UNSAFE.search(replacement) or re.search(r"{{|}}|\$[0-9&\x60'$]", replacement):
            raise ValueError("literal replacement required")
        return replacement

    def replace(self, text):
        prefix, suffix = self.pattern.startswith("^"), self.pattern.endswith("$")
        body = self.pattern.removeprefix("^").removesuffix("$")
        if (prefix and not text.startswith(body)) or (suffix and not text.endswith(body)):
            return text, None
        if prefix and suffix:
            return (self.replacement if text == body else text), None
        if suffix:
            result = text[:-len(body)] + self.replacement
        else:
            if not prefix and text.count(body) > _MAX_MATCHES:
                return text, "matches"
            result = text.replace(body, self.replacement, 1 if prefix else _MAX_MATCHES)
        if len(result) > _MAX_TEXT:
            return text, "length"
        return result, None


def apply(text, rules, stage, *, char, user, variables, time):
    """Caller supplies only visible values and a single UTC timestamp for the turn."""
    if not rules:
        return text, []
    if len(rules) > MAX_RULES or len(text) > _MAX_TEXT:
        reason = "rules" if len(rules) > MAX_RULES else "length"
        return text, [dict(index=0, stage=stage, reason=reason)]
    warnings = []
    if stage in ("input", "display"):
        names = {"char": char, "user": user or "你", "time": time}

        def expand(match):
            if match[2]:
                return str(variables.get(match[2], match[0]))
            return names[match[1].lower()]

        expanded, count = _MACRO.subn(expand, text, count=_MAX_MATCHES + 1)
        if count > _MAX_MATCHES or len(expanded) > _MAX_TEXT:
            reason = "matches" if count > _MAX_MATCHES else "length"
            warnings.append(dict(index=0, stage=stage, reason=reason))
        else:
            text = expanded
    for index, raw in enumerate(rules, 1):
        if isinstance(raw, dict) and raw.get("stage") != stage:
            continue
        try:
            rule = Transform.model_validate(raw)
        except ValueError:
            reason = "invalid"
        else:
            if rule.stage != stage:
                continue
            candidate, reason = rule.replace(text)
            if candidate.strip():
                text = candidate
            elif not reason:
                reason = "invalid"
        if reason:
            warnings.append(dict(index=index, stage=stage, reason=reason))
    return text, warnings
