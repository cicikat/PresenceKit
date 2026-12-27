"""Learn short, receipt-backed skill chains. The persisted data contains no commands."""
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from core.activity import minecraft_wishes as wishes, minecraft_world as world

# Each effect is deliberately weaker than the full Mineflayer recipe resolver.
# Simulate on a detached inventory only. A template cannot supply arbitrary params.
EFFECTS = {
    "planks": ({"log":1}, {"planks":4}),
    "stick": ({"planks":2}, {"stick":4}),
    "torch": ({"stick":1, "fuel":1}, {"torch":4}),
    "handoff": ({"torch":4}, {"dropped":4}),
}
TTL = 30*86400


def simulate(sequence, inventory):
    bag = Counter(inventory)
    if not 2 <= len(sequence) <= 4 or len(set(sequence)) != len(sequence):
        return False
    previous = {}
    for step in sequence:
        if step not in EFFECTS:
            return False
        cost, effect = EFFECTS[step]
        if previous and not previous.keys() & cost.keys():
            return False
        if any(bag[k]<n for k,n in cost.items()):
            return False
        bag.subtract(cost)
        bag.update(effect)
        previous = effect
    return sequence[-1] in ("torch","handoff")


def inventory(game):
    bag = Counter()
    for item,n in wishes.stock(game).items():
        if item.endswith("_log"):
            bag["log"] += n
        elif item.endswith("_planks"):
            bag["planks"] += n
        elif item in ("coal","charcoal"):
            bag["fuel"] += n
        elif item in ("stick","torch"):
            bag[item] += n
    return bag


def examples(b):
    data = world.read(b.uid,b.char_id,b.world).get("skill_examples",{})
    if not isinstance(data,dict) or data.get("version") != 1:
        return []
    now = time.time()
    return [r for r in data["rows"][-32:] if isinstance(r,dict) and type(r.get("at")) is int
            and 0 <= now-r["at"] < TTL and isinstance(r.get("id"),str)
            and isinstance(r.get("steps"),list) and all(type(s) is str and s in EFFECTS for s in r["steps"])]


@dataclass
class Practice:
    learned: dict = field(default_factory=dict)
    history: list = field(default_factory=list)
    pending: str = ""
    expected: str = ""
    remaining: tuple = ()
    initial: dict = field(default_factory=dict)
    deadline: float = 0
    blocked: bool = False
    context: tuple = ()

    def reset(self):
        self.history.clear()
        self.initial.clear()
        self.pending = self.expected = ""
        self.remaining = self.context = ()
        self.blocked = False

    def load(self,b):
        self.learned.clear()
        if not b.learning:
            return
        try:
            samples = defaultdict(set)
            for row in examples(b):
                path = tuple(row["steps"])
                if row.get("failed"):
                    samples[path].clear()
                    continue
                bag = row.get("initial",{})
                if isinstance(bag,dict) and all(type(v) is int and 0<=v<=4096 for v in bag.values()) and simulate(path,bag):
                    samples[path].add(row["id"])
            self.learned = {p:len(ids) for p,ids in samples.items() if len(ids)>=2}
        except (OSError, ValueError, KeyError, TypeError):
            self.learned.clear()

    def record(self,b,key,path,failed=False):
        if not b.learning or len(path)<2:
            return
        try:
            rows = examples(b)
            identity = b.epoch+"/"+key
            if any(row["id"]==identity for row in rows):
                return
            rows.append({"id":identity,"steps":list(path),"initial":dict(self.initial),
                         "at":int(time.time()),"failed":failed,
                         "source":"body_receipt","confidence":"verified" if not failed else "invalidated"})
            world.set_record(b,"skill_examples",{"version":1,"rows":rows[-32:]})
            self.load(b)
        except (OSError, ValueError, KeyError, TypeError):
            b.progress_error = True
            self.learned.clear()

    def begin(self,b,choice,command,game,personal,chain):
        action, params = choice
        step = params.get("item") if action=="craft" else "handoff" if (
            action=="give" and params=={"item":"torch","count":4}) else None
        if not b.learning or step not in EFFECTS:
            self.reset()
            return
        context = (game.get("dimension"),"personal" if personal else b.work.agreement)
        now = time.monotonic()
        if self.context != context or now>self.deadline:
            self.reset()
        if chain and not self.remaining:
            self.history.clear()
        if not self.history:
            self.initial = dict(inventory(game))
        self.remaining = chain
        self.context = context
        self.deadline = now+120
        self.pending, self.expected = command, step

    def observe(self,b,r):
        if not self.pending or r.get("command_id") != self.pending or r.get("status") in ("running","accepted"):
            return
        command, step = self.pending,self.expected
        self.pending = ""
        item = r.get("item") or ""
        valid = (item=="torch" and r.get("dropped")==4 if step=="handoff" else
                 (item.endswith("_planks") if step=="planks" else item==step) and r.get("produced")==4)
        if not valid or r.get("status")!="succeeded" or time.monotonic()>self.deadline:
            if self.remaining:
                path = tuple(self.history)+self.remaining
                self.record(b,command,path,failed=True)
                self.learned.pop(path,None)
                self.blocked = True
            self.remaining = ()
            self.history.clear()
            return
        self.history = [*self.history,step][-4:]
        if self.remaining:
            self.remaining = self.remaining[1:]
        path = tuple(self.history)
        if simulate(path,self.initial):
            self.record(b,command,path)
        if step=="handoff" or (step=="torch" and self.context[-1]=="personal"):
            self.history.clear()

    def next(self,b,cfg,game):
        if (not b.learning or not self.learned or self.blocked or self.pending or not cfg.allow_survival
                or b.work.agreement!="mining" or b.home.active or b.trip or b.reaction_paused
                or game.get("work_plan") or not game.get("owner_visible") or game.get("threats")
                or game.get("self_preservation") or game.get("in_water") or game.get("owner_moving")
                or (game.get("survival") or {}).get("activity")!="mining"
                or (game.get("owner_distance") or 0)>8 or (game.get("health") or 0)<=10
                or {"food","space"}.intersection((game.get("survival") or {}).get("needs",[]))
                or (game.get("project") or {}).get("missing") or any(wishes.reserved(game).values())):
            return
        expected = wishes.lighting_steps(game)
        bag = inventory(game)
        can_give = cfg.allow_giving and "torch" not in b.work.uncertain
        if self.remaining:
            if time.monotonic()>self.deadline or self.context!=(game.get("dimension"),"mining"):
                return
            path = self.remaining
        else:
            choices = [p for p in self.learned if simulate(p,bag) and
                       (p==expected or (can_give and p==(*expected,"handoff")))]
            if not choices:
                return
            path = max(choices,key=lambda p:(len(p),self.learned[p]))
        if path[0]=="handoff":
            if not can_give or bag["torch"]!=4:
                return
            choice = ("give",{"item":"torch","count":4})
        elif cfg.allow_crafting and expected and (path==expected or path==(*expected,"handoff")):
            choice = ("craft",{"item":path[0]})
        else:
            return
        if b.work.available(game,choice):
            return choice,path
