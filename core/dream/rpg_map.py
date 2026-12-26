"""Branch-local map, inventory and quest replay for split RPG sessions."""
from __future__ import annotations

from typing import Any

from core.dream import rpg_views

_OTHER = {"player": "character", "character": "player"}
_ITEMS = ("pickup", "give", "take", "equip", "consume")


def _require(condition: Any) -> None:
    if not condition:
        raise ValueError("invalid RPG map or action")


def _named(rows: list, fields: set[str], optional: tuple[str, ...] = ()) -> dict[str, dict]:
    result = {}
    for row in rows:
        _require(isinstance(row, dict) and fields <= row.keys() <= fields.union(optional))
        for key in ("id", "label"):
            _require(isinstance(row[key], str) and row[key].strip())
        _require(row["id"] not in result)
        result[row["id"]] = row
    return result


def _reachable(starts: dict, places: set[str], links: list, items: dict) -> None:
    """Check possible access, including keys picked up or offered after meeting."""
    reached = {actor: {starts[actor]} for actor in _OTHER}
    keys = {actor: set() for actor in _OTHER}
    while True:
        before = sum(len(reached[a]) + len(keys[a]) for a in _OTHER)
        meeting = not reached["player"].isdisjoint(reached["character"])
        for actor, other in _OTHER.items():
            for key, item in items.items():
                if item["kind"] != "key":
                    continue
                owner = item["owner"]
                if owner == actor or owner in reached[actor] or (owner == "drop" and meeting):
                    keys[actor].add(key)
                if meeting and item.get("tradable") and key in keys[other]:
                    keys[actor].add(key)
            for link in links:
                if "key" in link and link["key"] not in keys[actor]:
                    continue
                if link["a"] in reached[actor] or link["b"] in reached[actor]:
                    reached[actor].update((link["a"], link["b"]))
        if before == sum(len(reached[a]) + len(keys[a]) for a in _OTHER):
            break
    _require(meeting and reached["player"] | reached["character"] == places)


def validate(script: dict[str, Any]) -> dict[str, Any] | None:
    if "rpg_map" not in script:
        return None
    starts = rpg_views.validate(script)
    _require(starts is not None)
    places = {stage["id"] for stage in script["stages"]}
    _require(places.isdisjoint({"player", "character", "drop"}))
    data = script["rpg_map"]
    _require(isinstance(data, dict) and set(data) == {"version", "links", "items", "quests", "supplies"})
    _require(type(data["version"]) is int and data["version"] == 1)
    _require(type(data["supplies"]) is int and 1 <= data["supplies"] <= 999)
    _require(all(isinstance(data[field], list) for field in ("links", "items", "quests")))
    items = _named(data["items"], {"id", "label", "kind", "owner"}, ("tradable",))
    for item in items.values():
        _require(item["kind"] in ("key", "gear", "food"))
        _require(isinstance(item["owner"], str) and item["owner"] in places | {"player", "character", "drop"})
        _require(type(item.get("tradable", False)) is bool)
    pairs = set()
    for link in data["links"]:
        _require(isinstance(link, dict) and {"a", "b"} <= link.keys() <= {"a", "b", "key"})
        _require(all(isinstance(link[end], str) and link[end] in places for end in ("a", "b")))
        pair = frozenset((link["a"], link["b"]))
        _require(len(pair) == 2 and pair not in pairs)
        pairs.add(pair)
        if "key" in link:
            _require(isinstance(link["key"], str) and items.get(link["key"], {}).get("kind") == "key")
    quests = _named(data["quests"], {"id", "label", "steps"})
    for quest in quests.values():
        steps = quest["steps"]
        _require(isinstance(steps, list) and steps)
        _require(all(isinstance(step, str) and step in places for step in steps))
    _reachable(starts, places, data["links"], items)
    return data


class _Replay:
    def __init__(self, script: dict, data: dict, history: list[dict]):
        self.routes = {stage["id"]: {} for stage in script["stages"]}
        for link in data["links"]:
            a, b = link["a"], link["b"]
            self.routes[a][b] = self.routes[b][a] = link.get("key")
        self.items = {item["id"]: item for item in data["items"]}
        self.owner = {key: item["owner"] for key, item in self.items.items()}
        self.equipped = set()
        self.quests = data["quests"]
        self.supplies = {actor: data["supplies"] for actor in _OTHER}
        self.visited = {actor: [] for actor in _OTHER}
        self.done = {actor: {q["id"]: 0 for q in self.quests} for actor in _OTHER}
        self.place = {}
        for actor in _OTHER:
            self.visit(actor, script["rpg_views"][actor])
        for event in history:
            perspective = event.get("perspective") or {}
            action = perspective.get("action")
            if action == "move" or (action == "auto" and "to" in perspective):
                self.apply(perspective.get("actor"), "move", perspective.get("to"))
            elif action in _ITEMS:
                self.apply(perspective.get("actor"), action, perspective.get("item"))
            if event.get("combat"):
                target = event["combat"].get("target")
                _require(target in _OTHER)
                for key, owner in self.owner.items():
                    if owner == "drop":
                        self.owner[key] = _OTHER[target]

    def visit(self, actor: str, place: str) -> None:
        self.place[actor] = place
        if place not in self.visited[actor]:
            self.visited[actor].append(place)
        for quest in self.quests:
            index = self.done[actor][quest["id"]]
            if index < len(quest["steps"]) and quest["steps"][index] == place:
                self.done[actor][quest["id"]] += 1

    def apply(self, actor: str, action: str, message: str) -> None:
        _require(isinstance(actor, str) and actor in _OTHER and isinstance(message, str))
        here = self.place[actor]
        other = _OTHER[actor]
        if action == "move":
            _require(self.supplies[actor] > 0 and message in self.routes[here])
            key = self.routes[here][message]
            _require(key is None or self.owner[key] == actor)
            self.supplies[actor] -= 1
            self.visit(actor, message)
            return
        _require(action in _ITEMS and message in self.owner)
        owner = self.owner[message]
        item = self.items[message]
        if action == "pickup":
            _require(owner == here)
            self.owner[message] = actor
        elif action in ("give", "take"):
            source, recipient = (actor, other) if action == "give" else (other, actor)
            _require(here == self.place[other] and item.get("tradable") and owner == source)
            self.equipped.discard(message)
            self.owner[message] = recipient
        elif action == "equip":
            _require(owner == actor and item["kind"] == "gear")
            self.equipped.symmetric_difference_update({message})
        else:
            _require(owner == actor and item["kind"] == "food")
            del self.owner[message]
            self.supplies[actor] += 3

    def project(self, actor: str) -> dict:
        here = self.place[actor]
        other = _OTHER[actor]
        inventory, ground, offers = [], [], []
        for key, owner in self.owner.items():
            item = self.items[key]
            public = {"id": key, "label": item["label"]}
            if owner == actor:
                inventory.append(dict(public, kind=item["kind"], equipped=key in self.equipped,
                                      tradable=item.get("tradable", False)))
            elif owner == here:
                ground.append(public)
            elif owner == other and here == self.place[other] and item.get("tradable"):
                offers.append(public)
        return {
            "version": 1, "visited": self.visited[actor], "supplies": self.supplies[actor],
            "routes": [{"to": to, "locked": key is not None and self.owner[key] != actor}
                       for to, key in self.routes[here].items()],
            "inventory": inventory, "ground": ground, "offers": offers,
            "quests": [{"id": q["id"], "label": q["label"], "done": self.done[actor][q["id"]],
                        "total": len(q["steps"])} for q in self.quests],
        }


def view(script: dict, history: list[dict], actor: str) -> dict | None:
    _require(isinstance(actor, str) and actor in _OTHER)
    data = validate(script)
    return None if data is None else _Replay(script, data, history).project(actor)


def plan(script: dict, history: list[dict], actor: str, action: str, message: str) -> None:
    """Validate on a disposable replay. The durable mutation belongs to the engine."""
    data = validate(script)
    _require(data is not None)
    _Replay(script, data, history).apply(actor, action, message)
