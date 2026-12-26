"""Replay split investigations and guard model-written facts before resolution."""
from __future__ import annotations

from typing import Any

from core.dream.rpg_models import KpProposal, RpgCore
from core.dream.rpg_projection import events_for_branch, snapshot_for_branch

_ACTORS = ("player", "character")
_SCOPES = {"player": "player_known_facts", "character": "character_knowledge", "kp_private": "kp_private_facts"}
_AUTO_LIMIT = 2


def _places(script: dict[str, Any]) -> list[str]:
    stages = script.get("stages")
    if not isinstance(stages, list):
        raise ValueError("missing RPG stages")
    places = []
    for stage in stages:
        place = stage.get("id") if isinstance(stage, dict) else None
        if not isinstance(place, str) or not place.strip() or place in places:
            raise ValueError("invalid RPG stage")
        places.append(place)
    return places


def validate(script: dict[str, Any]) -> dict[str, Any] | None:
    if "rpg_views" not in script:
        return None
    raw = script["rpg_views"]
    if not isinstance(raw, dict) or set(raw) != {"version", *_ACTORS}:
        raise ValueError("invalid RPG views")
    if type(raw["version"]) is not int or raw["version"] != 1:
        raise ValueError("unsupported RPG views")
    places = _places(script)
    if any(raw[actor] not in places for actor in _ACTORS):
        raise ValueError("unknown RPG starting location")
    return dict(raw)


def view(script: dict[str, Any], events: list[dict[str, Any]], core: RpgCore, actor: str) -> dict[str, Any] | None:
    if actor not in _ACTORS:
        raise ValueError("invalid RPG viewer")
    locations = validate(script)
    if locations is None:
        return None
    places = _places(script)
    branch_id = core.active_branch_id or "root"
    history = events_for_branch(events, branch_id)
    left = _AUTO_LIMIT
    witnessed = []
    for event in history:
        perspective = event.get("perspective")
        if perspective is None:
            continue
        if not isinstance(perspective, dict) or perspective.get("actor") not in _ACTORS:
            raise ValueError("invalid RPG perspective")
        action = perspective.get("action")
        if action == "move" or (action == "auto" and "to" in perspective):
            if perspective.get("to") not in places:
                raise ValueError("unknown RPG destination")
            locations[perspective["actor"]] = perspective["to"]
        if action == "manual":
            left = _AUTO_LIMIT
        elif action == "auto":
            left = max(0, left - 1)
        elif action not in ("move", "share", "give", "take", "pickup", "equip", "consume"):
            raise ValueError("invalid RPG perspective action")
        text = perspective.get("witnessed")
        if locations["player"] == locations["character"] and isinstance(text, str) and text.strip():
            witnessed.append(text)
    snapshot = snapshot_for_branch(history, branch_id=branch_id, revision=core.scene_revision)
    private = [
        {"id": key, "value": fact["value"]}
        for key, fact in snapshot[_SCOPES[actor]].items()
        if key not in snapshot["shared_facts"] and fact["knowledge"] in (None, "known")
    ]
    extra = {}
    if "rpg_map" in script:
        from core.dream import rpg_map
        places = [locations[actor]]
        try:
            layout = rpg_map.view(script, history, actor)
            places.extend(route["to"] for route in layout["routes"])
            extra["map"] = layout
        except (ValueError, KeyError, TypeError):
            # Keep the location and manual channel available if the map cannot be replayed.
            pass
    return {
        **extra,
        "version": 1, "place": locations[actor], "places": places,
        "together": locations["player"] == locations["character"],
        "auto_left": left, "private_facts": private, "witnessed": witnessed,
    }


def check(proposal: KpProposal, snapshot: dict[str, Any], actor: str, together: bool) -> None:
    """Only explicit, separately authorized sharing may publish a private fact."""
    if actor not in _ACTORS:
        raise ValueError("invalid RPG actor")
    spec = proposal.roll_spec
    if spec and (spec.actor not in (None, actor) or (not together and (spec.opposed or spec.combat))):
        raise ValueError("unauthorized RPG roll")
    shared = snapshot.get("shared_facts", {})
    existing = [
        (scope, key, fact["value"])
        for scope, field in _SCOPES.items()
        for key, fact in snapshot.get(field, {}).items()
        if key not in shared
    ]
    for branch in proposal.outcome_branches.values():
        projections = branch.projections
        if not together and (projections.public or branch.scene_updates):
            raise ValueError("shared update while apart")
        other = "character" if actor == "player" else "player"
        if not together and getattr(projections, other):
            initial_pair = (not snapshot.get("player_known_facts") and not snapshot.get("character_knowledge")
                            and getattr(projections, actor))
            if not initial_pair:
                raise ValueError("absent actor cannot witness a private update")
        private = [
            (scope, fact.fact_id, fact.value)
            for scope in _SCOPES
            for fact in getattr(projections, scope)
        ]
        public = [("public", fact.fact_id, fact.value) for fact in projections.public]
        public.extend(("public", update.key, update.value) for update in branch.scene_updates)
        # Include facts introduced by this same outcome, even on the first turn.
        protected = existing + private
        for scope, key, value in private + public:
            if scope != "public" and key in shared:
                raise ValueError("shared RPG fact cannot become private")
            for owner, fact_id, secret in protected:
                if owner != scope and (key == fact_id or (secret and (secret in value or secret in key))):
                    raise ValueError("private RPG fact disclosed")
