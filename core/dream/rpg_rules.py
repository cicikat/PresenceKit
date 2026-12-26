"""Declarative, deterministic RPG rules. No scripting or model-supplied modifiers."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from core.dream import rpg_dice
from core.dream.rpg_models import RollSpec


@dataclass(frozen=True)
class _Pack:
    sides: int
    direction: str
    critical: int
    damage: int
    scale: int = 1


_PACKS = {
    "light": _Pack(6, "high", 1, 1),
    "d100": _Pack(100, "low", 5, 2, scale=5),
    "d20": _Pack(20, "high", 1, 2),
    "survival": _Pack(10, "low", 1, 3),
}


def validate(raw: Any) -> dict[str, Any]:
    """Return a detached copy of the declared configuration, never a fallback."""
    if not isinstance(raw, dict) or type(raw.get("version")) is not int or raw["version"] != 1:
        raise ValueError("unsupported RPG rules version")
    name = raw.get("id")
    if not isinstance(name, str) or (name not in _PACKS and name != "custom"):
        raise ValueError("unknown RPG rules")
    fields = {"version", "id"}
    if name == "custom":
        fields.update(("sides", "direction", "critical", "damage"))
        if raw.get("direction") not in ("low", "high"):
            raise ValueError("invalid roll direction")
        for field, minimum, maximum in (("sides", 6, 100), ("critical", 1, 5), ("damage", 1, 5)):
            if type(raw.get(field)) is not int or not minimum <= raw[field] <= maximum:
                raise ValueError("invalid RPG rules parameter")
        if raw["critical"] * 2 > raw["sides"]:
            raise ValueError("overlapping critical ranges")
    if set(raw) != fields:
        raise ValueError("invalid RPG rules fields")
    return dict(raw)


def public(rules: dict[str, Any]) -> dict[str, Any]:
    return {key: rules[key] for key in ("version", "id", "direction", "damage") if key in rules}


def _score(party: dict[str, Any], actor: str, group: str, key: str) -> int:
    try:
        score = party[actor][group][key]
    except (KeyError, TypeError):
        raise ValueError("RPG card required") from None
    if type(score) is not int or not 0 <= score <= 5:
        raise ValueError("invalid RPG card score")
    return score


def _pack(rules):
    config = validate(rules)
    if config["id"] == "custom":
        return _Pack(config["sides"], config["direction"], config["critical"], config["damage"])
    return _PACKS[config["id"]]


def effective(rules, spec, party) -> RollSpec:
    pack = _pack(rules)
    if not isinstance(spec, RollSpec) or not spec.actor or not spec.skill:
        raise ValueError("actor and skill required")
    if spec.combat and (not spec.opposed or spec.skill != "fight"):
        raise ValueError("combat requires opposed fight")
    sign = 1 if pack.direction == "high" else -1
    return spec.model_copy(update={
        "dice_sides": pack.sides, "dice_count": 2 if spec.opposed else 1,
        "modifier": sign * pack.scale * _score(party, spec.actor, "skills", spec.skill),
    })


def resolve(
    rules: dict[str, Any], spec: RollSpec, party: dict[str, Any], *, seed: str, nonce: str,
) -> tuple[rpg_dice.DiceResolution, dict[str, Any]]:
    """Faces are always in actor/defender order. The outcome is the actor's."""
    pack = _pack(rules)
    roll = effective(rules, spec, party)
    actor = spec.actor
    defender = "character" if actor == "player" else "player"
    sign = 1 if pack.direction == "high" else -1
    modifier = roll.modifier
    other = sign * pack.scale * _score(party, defender, "skills", spec.skill)
    faces = rpg_dice.roll_faces(roll, seed=seed, nonce=nonce)
    total = faces[0] + modifier
    target = faces[1] + other if spec.opposed else spec.dc
    margin = (total - target) * sign
    # Normalize both directions so the best face is always pack.sides.
    rank = faces[0] if sign > 0 else pack.sides + 1 - faces[0]
    best, worst = rank > pack.sides - pack.critical, rank <= pack.critical
    if spec.opposed:
        # Critical labels never overturn a contested result, including ties.
        won = margin > 0
        if won:
            outcome = "critical_success" if best else "success"
        else:
            outcome = "critical_failure" if worst else "failure"
    elif best:
        outcome = "critical_success"
    elif worst:
        outcome = "critical_failure"
    elif margin >= 0:
        outcome = "success"
    elif margin == -1:
        outcome = "success_with_cost"
    else:
        outcome = "failure"

    effect: dict[str, Any] = {}
    if spec.combat:
        player_agility = _score(party, "player", "attributes", "agility")
        character_agility = _score(party, "character", "attributes", "agility")
        effect = {
            "first": "player" if player_agility >= character_agility else "character",
            "target": defender if margin > 0 else actor,
            "damage": pack.damage,
        }
    return rpg_dice.DiceResolution(seed=seed, nonce=nonce, faces=faces, total=total, outcome=outcome), effect
