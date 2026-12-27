"""A bounded home task network. Text is never interpreted as an executable step."""
import time
from collections import Counter
from dataclasses import dataclass, field

from core.activity import minecraft_world as world

# Strictly earlier prerequisites make cycles and recursive expansion impossible.
STAGES = ("blueprint", "survey", "supply", "build", "verify")


@dataclass
class Home:
    active: bool = False
    surveyed: bool = False
    checked: dict = field(default_factory=dict)
    pending: str = ""
    action: str = ""
    attempts: set = field(default_factory=set)
    state: dict = field(default_factory=dict)

    def save(self, b, status, phase, reason="", **extra):
        data = dict(version=1, goal="home", source="owner", priority=2, owner="companion",
                    status=status, phase=phase, reason=reason, **extra)
        if data == self.state:
            return
        world.set_record(b, "home_goal", {**data, "updated": int(time.time()),
                         "tasks": [{"name": name, "requires": list(STAGES[max(0,i-1):i]),
                                    "status": status if name == phase or status in ("completed","canceled")
                                    else "completed" if i < STAGES.index(phase) else "pending"}
                                   for i, name in enumerate(STAGES)]})
        self.state = data

    def pause(self, b, reason):
        self.active = False
        self.save(b, "canceled" if reason == "cancel" else "paused", self.state.get("phase","survey"), reason)

    def observe(self, b, result):
        if not self.pending or result.get("command_id") != self.pending or result.get("status") in ("accepted","running"):
            return
        self.pending = ""
        if self.action == "plan_home" and result.get("site"):
            if (result.get("status") == "succeeded" and result.get("total")
                    and result.get("placed") == result["total"] and result.get("remaining") == {}):
                self.active = False
                self.save(b, "completed", "verify", evidence="verified_blocks")
                return
            if result.get("error") == "build_materials_insufficient" and result.get("remaining"):
                self.surveyed = True
                return
        elif self.action != "plan_home" and result.get("status") == "succeeded":
            if self.action == "inspect_chest" and result.get("container"):
                self.checked[world._box_id(result["container"])] = time.monotonic()
            return
        self.pause(b, "check_outcome")

    def decide(self, b, cfg, game):
        project = world.read(b.uid,b.char_id,b.world).get("project") or {}
        if not project.get("design"):
            return "blueprint", None, "design_required"
        if not (cfg.allow_survival and cfg.allow_building):
            return "survey", None, "permission"
        if not game.get("owner_visible") or game.get("threats") or game.get("in_water"):
            return "survey", None, "unsafe"
        build = "plan_home", {k:project[k] for k in ("design","site") if k in project}
        if not self.surveyed:
            return "survey", build, ""
        missing = game.get("project", {}).get("missing", {})
        if not missing:
            return "build", build, ""
        # Compare the bounded alternatives by their effects. Only execute one,
        # then replan from actual inventory, including work done by the player.
        stock = Counter()
        for item in game.get("inventory", []):
            stock[item["name"]] += item["count"]
        options = []
        for name, need in sorted(missing.items()):
            for box in game.get("chests", []):
                n = box["contents"].get(name, 0)
                if not n or not cfg.allow_storage:
                    continue
                key = box["box"]
                if time.monotonic() - self.checked.get(key, -100) > 15:
                    options.append((2, "inspect_chest", {"box":key}))
                else:
                    count = min(n,64) if min(n,64) <= need else 1
                    options.append((1/count, "withdraw", {"box":key,"item":name,"count":count}))
            if not name.endswith("_planks") or not cfg.allow_crafting:
                continue
            log = name.removesuffix("_planks") + "_log"
            first = next((k for k in stock if k.endswith("_log")), None)
            if first == log and stock[log] > project.get("remaining", {}).get(log,0):
                options.append((1/min(need,4), "craft", {"item":"planks"}))
            elif not first and cfg.allow_wood and (game.get("visible_trees") or [{}])[0].get("name") == log:
                options.append((3, "chop_tree", {}))
        if not options:
            return "supply", None, "missing_material_or_skill"
        _, action, params = min(options, key=lambda entry: entry[0])
        return "supply", (action, params), ""

    def next(self, b, cfg, game):
        phase, choice, reason = self.decide(b, cfg, game)
        project = game.get("project", {})
        missing = project.get("missing", {})
        reserved = {k:n-missing.get(k,0) for k,n in project.get("remaining",{}).items()}
        key = (phase, repr(choice), repr(missing), repr(game.get("inventory")), repr(game.get("chests")))
        if key in self.attempts or len(self.attempts) >= 256:
            reason, choice = "await_new_evidence", None
        self.save(b, "running" if choice else "blocked", phase, reason, missing=missing,
                  reserved=reserved, evidence="site_and_inventory" if self.surveyed else "unverified",
                  skill=choice[0] if choice else "", recheck="inventory_or_site")
        if choice:
            self.attempts.add(key)
        return choice