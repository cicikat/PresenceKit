"""Autonomous supply and movement choices within the current character's grants."""
from dataclasses import dataclass

from core.activity import minecraft_household as household


@dataclass(frozen=True)
class Intent:
    action: str
    item: str | None
    needs: tuple[str, ...]
    night: bool
    owner_moving: bool


def select(cfg, game, preference=None):
    """An optional role/personality scorer can rank safe choices but cannot supply parameters."""
    candidates = list(options(cfg, game))
    if not candidates or preference is None:
        return candidates[0] if candidates else None
    state = game.get("survival") or {}
    def score(choice):
        action, params = choice
        intent = Intent(action, params.get("item"), tuple(state.get("needs", ())),
                        bool(state.get("hazards", {}).get("night")), bool(game.get("owner_moving")))
        return preference(intent)
    return max(candidates, key=score)


def options(cfg, game):
    """Choose a low-cost next step. Existing plans and explicit waits take precedence."""
    if game.get("work_plan"):
        return
    if game.get("owner_moving") and (game.get("owner_distance") or 0) > 4:
        yield "accompany", {}
        return
    if game.get("threats") or game.get("in_water"):
        return
    needs = (game.get("survival") or {}).get("needs", [])
    stacks = {}
    for item in game.get("inventory", []):
        stacks[item["name"]] = stacks.get(item["name"], 0) + item["count"]
    if "space" in needs and game.get("chests") and cfg.allow_storage:
        for name in ("cobblestone", "cobbled_deepslate", "gravel", "dirt"):
            if stacks.get(name, 0) >= (80 if name == "dirt" else 64):
                yield "deposit", {"box": game["chests"][0]["box"], "item": name, "count": 64}
    if "space" in needs:
        return
    if cfg.allow_pickup:
        recovery = (game.get("survival") or {}).get("recoverable", [])
        for item in game.get("dropped_items", []):
            if item.get("entity_id") in recovery:
                yield "pickup", {"entity_id": item["entity_id"]}
    if "food" in needs and cfg.allow_storage:
        for chest in game.get("chests", []):
            for name in ("bread", "cooked_beef", "baked_potato", "cooked_chicken"):
                if chest["contents"].get(name, 0):
                    yield "withdraw", {"box": chest["box"], "item": name, "count": 1}
    if "food" in needs and cfg.allow_cooking and (stacks.get("coal") or stacks.get("charcoal")):
        for action, params in household.options(game):
            if action == "cook":
                yield action, params
    table = any(b["name"] == "crafting_table" for b in game.get("nearby_blocks", []))
    if "food" in needs and cfg.allow_cooking and table and stacks.get("wheat", 0) >= 3:
        yield "bake_bread", {}
    if cfg.allow_crafting and stacks.get("stick", 0):
        if "light" in needs and (stacks.get("coal") or stacks.get("charcoal")):
            yield "craft", {"item": "torch"}
        if table and "pickaxe" in needs and stacks.get("cobblestone", 0) >= 3 and stacks["stick"] >= 2:
            yield "craft", {"item": "stone_pickaxe"}
        if table and "weapon" in needs and cfg.allow_defend and stacks.get("cobblestone", 0) >= 2:
            yield "craft", {"item": "stone_sword"}
    return
