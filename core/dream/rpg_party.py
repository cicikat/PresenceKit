"""Private, session-scoped RPG creation cards and actor visibility."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from core.dream import rpg_store
from core.dream.rpg_models import RpgCore

_ACTORS = ("player", "character")
_GROUPS = {"attributes": ("body", "mind", "agility"), "skills": ("observe", "persuade", "fight")}


def points(script: dict[str, Any]) -> int:
    value = script.get("rpg_points", 9)
    if type(value) is not int or not 6 <= value <= 12:
        raise ValueError("invalid RPG point budget")
    return value


def _card(raw: Any, budget: int, *, stored: bool) -> dict[str, Any]:
    allowed = {"job", "trait", "background", *_GROUPS}
    if stored:
        allowed.update(("hp", "sanity", "statuses"))
    if not isinstance(raw, dict) or raw.keys() - allowed:
        raise ValueError("invalid RPG card")
    card: dict[str, Any] = {}
    for key, minimum, maximum in (("job", 1, 40), ("trait", 1, 40), ("background", 0, 500)):
        value = raw.get(key, "")
        if not isinstance(value, str) or not minimum <= len(value.strip()) <= maximum or len(value) > maximum:
            raise ValueError("invalid RPG card text")
        card[key] = value.strip()
    total = 0
    for key, names in _GROUPS.items():
        group = raw.get(key)
        if not isinstance(group, dict) or set(group) != set(names):
            raise ValueError("invalid RPG scores")
        if any(type(score) is not int or not 0 <= score <= 5 for score in group.values()):
            raise ValueError("invalid RPG score")
        total += sum(group.values())
        card[key] = dict(group)
    if total != budget:
        raise ValueError("invalid RPG score total")
    for key, attr in (("hp", "body"), ("sanity", "mind")):
        maximum = 10 + card["attributes"][attr]
        current = raw.get(key) if stored else maximum
        if type(current) is not int or not 0 <= current <= maximum:
            raise ValueError("invalid RPG condition")
        card[key] = current
    statuses = raw.get("statuses") if stored else []
    if not isinstance(statuses, list) or not all(isinstance(item, str) for item in statuses):
        raise ValueError("invalid RPG statuses")
    card["statuses"] = list(statuses)
    return card


def _validate(raw: Any, budget: int, *, stored: bool) -> dict[str, Any]:
    if not isinstance(raw, dict) or set(raw) != {"version", *_ACTORS}:
        raise ValueError("invalid RPG party")
    if type(raw["version"]) is not int or raw["version"] != 1:
        raise ValueError("unsupported RPG party")
    return {"version": 1, **{actor: _card(raw[actor], budget, stored=stored) for actor in _ACTORS}}


def freeze(raw: Any, script: dict[str, Any]) -> dict[str, Any]:
    return _validate(raw, points(script), stored=False)


def _path(core: RpgCore) -> Path:
    return rpg_store.session_dir(core.owner_uid, core.dream_id, char_id=core.char_id) / "party.json"


def _identity(core: RpgCore) -> list[str]:
    return [core.owner_uid, core.char_id, core.dream_id, core.script_id]


def save(core: RpgCore, party: dict[str, Any]) -> bool:
    """Publish once. A failed creation never grants access as an unconfigured group."""
    if core.party_version != 1:
        return False
    try:
        budget = sum(sum(party["player"][key].values()) for key in _GROUPS)
        data = {"identity": _identity(core), "rpg_points": budget,
                "party": _validate(party, points({"rpg_points": budget}), stored=True)}
        payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
        path = _path(core)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        return True
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def view(core: RpgCore, actor: str) -> dict[str, Any] | None:
    if actor not in (*_ACTORS, "kp"):
        raise ValueError("invalid RPG viewer")
    if core.party_version is None:
        return None
    try:
        path = _path(core)
        if core.party_version != 1 or path.is_symlink():
            raise ValueError
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["identity"] != _identity(core) or "rpg_points" not in data:
            raise ValueError
        party = _validate(data["party"], points(data), stored=True)
    except (OSError, KeyError, TypeError, ValueError, RecursionError):
        raise ValueError("RPG party unavailable") from None
    if core.rules:
        from core.dream.rpg_projection import events_for_branch
        events, health = rpg_store.read_events_with_health(core.owner_uid, core.dream_id, char_id=core.char_id)
        if health == "invalid" or len(events) < core.next_event_seq - 1:
            raise ValueError("incomplete RPG history")
        for event in events_for_branch(events, core.active_branch_id or "root"):
            effect = event.get("combat")
            if not effect or event["seq"] >= core.next_event_seq:
                continue
            if (not isinstance(effect, dict) or effect.get("target") not in _ACTORS
                    or type(effect.get("damage")) is not int or not 1 <= effect["damage"] <= 5):
                raise ValueError("invalid combat record")
            card = party[effect["target"]]
            card["hp"] = max(0, card["hp"] - effect["damage"])
            status = "受伤" if card["hp"] else "失去行动能力"
            if status not in card["statuses"]:
                card["statuses"].append(status)
    for owner in _ACTORS:
        if actor not in ("kp", owner):
            del party[owner]["background"]
    return party


def echoes_background(party: dict[str, Any] | None, text: str) -> bool:
    """Prevent verbatim private model output from entering shared history."""
    if not party:
        return False
    for actor in _ACTORS:
        secret = party[actor].get("background")
        if secret and (secret == text.strip() or (len(secret) >= 3 and secret in text)):
            return True
    return False
