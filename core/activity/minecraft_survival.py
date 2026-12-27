"""Autonomous supply and movement choices within the current character's grants."""
import time
from dataclasses import dataclass, field

from core.activity import minecraft_household as household


@dataclass(frozen=True)
class Intent:
    action: str
    item: str | None
    needs: tuple[str, ...]
    night: bool
    owner_moving: bool
    activity: str
    place: str
    material: str | None


def episode(game):
    state = game.get("survival") or {}
    return (game.get("dimension"), state.get("episode"), state.get("activity"), state.get("material"))


@dataclass
class Work:
    # One actual attempt per opportunity. New resources, targets or a change
    # of activity open new choices without a timer or repeated item handoffs.
    context: tuple = ()
    attempted: set = field(default_factory=set)
    delivered: set = field(default_factory=set)
    command: str = ""
    pending: tuple = ()

    confirm_torch: bool = False
    agreement: str = ""
    expires: float = 0
    dimension: str = ""
    handoff: str = ""
    torch_command: str = ""
    uncertain: set = field(default_factory=set)

    def agree(self, game, intent):
        self.agreement = intent
        self.dimension = game.get("dimension")
        self.expires = time.monotonic() + 300
        if intent == "mining":
            self.delivered.discard("torch")

    def apply(self, game):
        if self.dimension != game.get("dimension") or time.monotonic() >= self.expires:
            self.agreement = ""
        state = game.get("survival") or {}
        if self.agreement and game.get("owner_visible") and state.get("activity") != "combat":
            game["survival"] = dict(state, intent=self.agreement, evidence="owner",
                                    activity="mining" if self.agreement == "mining" else state.get("activity"))
        if self.confirm_torch and not self.agreement and state.get("activity") == "mining":
            game["survival"] = dict(state, intent="enough", evidence="previous_declines")
        if self.handoff:
            game["handoff"] = self.handoff

    def refresh(self, game, receipts):
        self.apply(game)
        if self.context != episode(game):
            self.context = episode(game)
            self.attempted.clear()
            self.delivered.clear()
        for r in receipts:
            if self.command and r.get("command_id") == self.command and r.get("status") != "running":
                if self.pending and self.pending[0] == self.context and r.get("status") in ("succeeded", "outcome_unknown"):
                    self.delivered.add(self.pending[1])
                if self.pending and r.get("status") in ("succeeded", "outcome_unknown"):
                    self.handoff = "dropped_unconfirmed" if r["status"] == "succeeded" else "unknown"
                    self.uncertain.add(self.pending[1])
                self.command = ""
                self.pending = ()

    def key(self, game, choice):
        action, params = choice
        stock = tuple(sorted((i["name"], i["count"]) for i in game.get("inventory", [])))
        targets = {"chop_tree": "visible_trees", "collect_iron": "visible_iron",
                   "plant": "nearby_blocks", "harvest": "nearby_blocks"}
        if action in ("explore", "find_tree"):
            return ("survey", game.get("daylight"))
        target = game.get(targets.get(action, "nearby_blocks"), [])
        return action, tuple(sorted(params.items())), stock, tuple(
            tuple(block.get(k) for k in ("name", "x", "y", "z", "age", "vacant")) for block in target
        )

    def available(self, game, choice):
        action, params = choice
        if action == "accompany":
            return True
        if (action == "craft" and "torch" in self.uncertain
                and (game.get("survival") or {}).get("activity") == "mining"
                and params.get("item") in ("torch","stick","planks")):
            return False
        if action == "give" and params["item"] in self.delivered | self.uncertain:
            return False
        return self.key(game, choice) not in self.attempted

    def submitted(self, game, choice, receipt):
        action, params = choice
        if action == "accompany":
            return
        self.attempted.add(self.key(game, choice))
        self.pending = (self.context, params["item"]) if action == "give" else ()
        if self.pending:
            self.uncertain.add(params["item"])
            self.handoff = "pending"
        self.command = receipt.get("command_id", "")
        if params.get("item") == "torch":
            self.torch_command = self.command
        self.refresh(game, [receipt])


def select(cfg, game, preference=None, work=None):
    """An optional role/personality scorer can rank safe choices but cannot supply parameters."""
    candidates = [c for c in options(cfg, game) if not work or work.available(game, c)]
    if not candidates or preference is None:
        return candidates[0] if candidates else None
    state = game.get("survival") or {}
    def score(choice):
        action, params = choice
        intent = Intent(action, params.get("item"), tuple(state.get("needs", ())),
                        bool(state.get("hazards", {}).get("night")), bool(game.get("owner_moving")),
                        state.get("activity", "unknown"), state.get("place", "unknown"), state.get("material"))
        return preference(intent)
    return max(candidates, key=score)


def options(cfg, game):
    """Choose a low-cost next step. Existing plans and explicit waits take precedence."""
    if game.get("work_plan") or (game.get("survival") or {}).get("sleeping"):
        return
    state = game.get("survival") or {}
    activity = state.get("activity")
    distance = game.get("owner_distance") or 0
    traveling = game.get("owner_moving") and activity in (None, "travel")
    if ((traveling and distance > 4) or (activity and distance > 20)
            or (activity == "combat" and distance > 5)):
        yield "accompany", {}
        return
    if game.get("threats") or game.get("in_water") or activity == "combat":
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
    if state.get("intent") == "mining":
        yield from cooperation(cfg, game, state, stacks)
        return
    if cfg.allow_pickup:
        recovery = (game.get("survival") or {}).get("recoverable", [])
        for item in game.get("dropped_items", []):
            if type(item.get("entity_id")) is int and (item["entity_id"] in recovery or
                    (item.get("offered") and (game.get("health") or 0) > 10 and distance <= 8)):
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
        if state.get("intent") != "enough" and "light" in needs and (stacks.get("coal") or stacks.get("charcoal")):
            yield "craft", {"item": "torch"}
        if table and "pickaxe" in needs and stacks.get("cobblestone", 0) >= 3 and stacks["stick"] >= 2:
            yield "craft", {"item": "stone_pickaxe"}
        if table and "weapon" in needs and cfg.allow_defend and stacks.get("cobblestone", 0) >= 2:
            yield "craft", {"item": "stone_sword"}

    if game.get("daylight") in ("dusk", "night") or state.get("hazards", {}).get("night"):
        if distance > 4:
            yield "accompany", {}
        return
    if not activity or activity == "travel":
        return
    yield from cooperation(cfg, game, state, stacks)


def cooperation(cfg, game, state, stacks):
    """Use current resources and re-evaluate the next step after each receipt."""
    activity = state["activity"]
    fuel = stacks.get("coal") or stacks.get("charcoal")
    logs = [k for k in stacks if k.endswith("_log")]
    boards = sum(n for k, n in stacks.items() if k.endswith("_planks"))
    material = state.get("material")
    if activity == "building" and material in (game.get("project") or {}).get("remaining", {}):
        return
    if activity == "building" and material and (material.endswith("_planks") or material in {"dirt","stone","cobblestone"}):
        if cfg.allow_giving and stacks.get(material):
            yield "give", {"item": material, "count": min(64, stacks[material])}
        elif cfg.allow_crafting and logs and logs[0].removesuffix("_log") + "_planks" == material:
            yield "craft", {"item": "planks"}
    if activity == "mining" and state.get("intent") != "enough":
        # Reserve only ingredients this step might actually consume.
        held = {k for project in ("project","pen")
                for k,n in (game.get(project) or {}).get("remaining",{}).items() if n}
        if cfg.allow_giving and stacks.get("torch", 0) >= 4 and "torch" not in held:
            yield "give", {"item": "torch", "count": min(64, stacks["torch"])}
        elif (cfg.allow_crafting and fuel and stacks.get("torch", 0) < 4
              and not held.intersection({"coal","charcoal","stick","torch"})):
            if stacks.get("stick"):
                yield "craft", {"item": "torch"}
            elif (boards >= 2 or logs) and not any(k.endswith(("_log","_planks")) for k in held):
                yield "craft", {"item": "stick"}
        if state.get("intent") == "mining":
            return
        if cfg.allow_mining and not game.get("owner_moving") and game.get("visible_iron") and any(
                stacks.get(t + "_pickaxe") for t in ("stone", "iron", "diamond", "netherite")):
            yield "collect_iron", {"count": 1, "radius": 8}
    if cfg.allow_farming and activity in ("farming", "idle"):
        blocks = game.get("nearby_blocks", [])
        empty = any(b["name"] == "farmland" and b.get("vacant") for b in blocks)
        for action, params in household.options(game):
            if (action == "plant" and empty) or action == "harvest":
                yield action, params
    if cfg.allow_smelting and fuel and stacks.get("raw_iron") and any(
            b["name"] == "furnace" for b in game.get("nearby_blocks", [])):
        yield "smelt_iron", {}
    if activity != "logging" and cfg.allow_wood and game.get("visible_trees") and not logs and boards < 4:
        yield "chop_tree", {}
    if cfg.allow_crafting and logs and boards < 4 and activity in ("idle", "logging"):
        yield "craft", {"item": "planks"}
    if activity == "idle" and state.get("lost_sight") and (game.get("owner_distance") or 0) > 6:
        yield "accompany", {}
    if cfg.allow_exploration and activity == "idle" and not state.get("hazards", {}).get("night"):
        if cfg.allow_wood and not logs and boards < 4 and not game.get("visible_trees"):
            yield "find_tree", {}
        else:
            yield "explore", {}
