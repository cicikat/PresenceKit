"""Confirmed, reversible surface trails. Only the active binding owns travel permission."""
import math
import re
import time
import uuid
from collections import deque
from dataclasses import dataclass, field

from core.activity import minecraft_frontier, minecraft_lessons, minecraft_world as world


def atlas(b):
    data = world.read(b.uid, b.char_id, b.world).get("trails", {})
    if data.get("version", 1) != 1:
        raise ValueError("unsupported_trails")
    return {"version": 1, "source": "ground_contact", "confidence": "observed",
            "marks": {}, "edges": [], "blocked": [], **data}


def cell(game):
    probe = game.get("expedition", {})
    steps = probe.get("steps", [])
    if not probe.get("grounded") or not steps or steps[-1]["dim"] != game.get("dimension"):
        return None
    pos = game.get("position") or {}
    point = steps[-1]["cell"]
    if all(k in pos and -.06 <= pos[k] - v <= 1.06 for k, v in zip("xyz", point)):
        return point


def record(b, game):
    if not b.recording:
        return
    steps = game.get("expedition", {}).get("steps", [])[-64:]
    if not steps or steps[-1]["n"] <= b.recorded:
        return
    data = atlas(b)
    for a, z in zip(steps, steps[1:]):
        if z["n"] <= b.recorded or not z["linked"] or z["n"] != a["n"] + 1:
            continue
        x, y = a["cell"], z["cell"]
        if a["dim"] != z["dim"] or x[1] != y[1] or math.dist(x, y) > 1.42:
            continue
        pair = [a["dim"], *sorted([x, y])]
        data["edges"].append([*pair, int(time.time())])
        data["blocked"] = [r for r in data["blocked"] if r[:3] != pair]
    data["edges"] = data["edges"][-8192:]
    world.set_record(b, "trails", data)
    b.recorded = steps[-1]["n"]


def route(data, dim, start, end):
    graph = {}
    blocked = {tuple(map(tuple, e[1:3])) for e in data["blocked"] if e[0] == dim}
    for d, a, z, checked in data["edges"]:
        if d != dim or checked < time.time() - 30 * 86400 or (tuple(a), tuple(z)) in blocked:
            continue
        graph.setdefault(tuple(a), set()).add(tuple(z))
        graph.setdefault(tuple(z), set()).add(tuple(a))
    queue = deque([tuple(start)])
    previous = {tuple(start): None}
    while queue:
        p = queue.popleft()
        if list(p) == end:
            points = []
            while p is not None:
                points.append(list(p))
                p = previous[p]
            return points[::-1]
        for q in sorted(graph.get(p, ())):
            if q not in previous:
                previous[q] = p
                queue.append(q)
    return []


def daylight(game):
    ticks = game.get("time_of_day")
    return (12000 - ticks) / 20 if isinstance(ticks, (int, float)) and 0 <= ticks < 12000 else 0


def estimate(path):
    return sum(math.dist(a, z) for a, z in zip(path, path[1:])) / 2 + 10


@dataclass
class Trip:
    path: list
    deadline: float
    stop_version: int
    token: str = field(default_factory=lambda: uuid.uuid4().hex)
    index: int = 0
    target: int = 0
    pending: str = ""
    limit: int = 0
    used: float = 0
    allowance: float = 0
    deviation: int = 0
    farthest: int = 0
    lowest_food: int = 20
    meetup: list | None = None
    recall: bool = False
    phase: str = "outbound"


def request(b, cfg, snapshot, text):
    game = snapshot.get("game") or {}
    probe = game.get("expedition") or {}
    if probe.get("v") != 1:
        return "桥接程序不支持远行，仍按原方式同行。"
    if text.startswith("!pk help") or text == "来帮我":
        if not b.trip:
            return "请确认集合点。当前没有授权中的返程路线。"
        name = text.removeprefix("!pk help").strip() if text != "来帮我" else ""
        target = b.trip.path[0]
        if name:
            mark = atlas(b)["marks"].get(name)
            if not mark or mark[0] != game.get("dimension") or mark[1] not in b.trip.path[:b.trip.index+1]:
                return "地标不在已核实的返程路上，请另选集合点。"
            target = mark[1]
        if b.trip.phase == "returning" and b.trip.pending and b.trip.path.index(target) > b.trip.target:
            return "正在返航，所选地标已在身后，请选更靠近出发点的位置。"
        b.trip.meetup, b.trip.recall = target, True
        return "当前短段结束后沿原路去约定点会合。"
    if text == "!pk home":
        if not b.trip:
            return "当前没有远行任务。"
        b.trip.meetup = None
        b.trip.recall = True
        return "走完当前短段后提前返回出发点。"
    if b.trip:
        return "已有远行任务，可提前返航或撤销。"
    if not cfg.allow_exploration or not cfg.allow_survival:
        return "远行需要开启探索和自主生存。"
    if probe.get("presence") != "visible" or (game.get("owner_distance") or 0) > 6:
        return "请先到我身边确认路线。"
    p = cell(game)
    if p is None or game.get("dimension") != "overworld":
        return "需要站在主世界可核实的安全地面。"
    data = atlas(b)
    mark = re.fullmatch(r"!pk mark (\w{1,16})", text)
    if mark:
        name = mark[1]
        if len(data["marks"]) >= 64 and name not in data["marks"]:
            return "地标已满。"
        data["marks"][name] = ["overworld", p, int(time.time())]
        world.set_record(b, "trails", data)
        b.recording = True
        b.recorded = probe["steps"][-1]["n"]
        return "已记录地标并开始记录同行路线。"
    match = re.fullmatch(r"!pk trip (\w{1,16}) ([1-9]\d{0,3}) ([1-9]\d{0,3})", text)
    scout = re.fullmatch(r"!pk scout ([1-9]\d{0,3}) ([1-9]\d{0,3})", text)
    if scout and not probe.get("rays"):
        return "没有核实到可见的安全边缘。"
    if not scout and (not match or match[1] not in data["marks"]):
        return "用 !pk trip 地标 单程格数上限 往返秒数。已知地标：" + "、".join(list(data["marks"])[-8:])
    if snapshot.get("current") or game.get("self_preservation"):
        return "请先停下当前动作。"
    if scout:
        path = [p]
    else:
        dim, end, _ = data["marks"][match[1]]
        path = route(data, dim, p, end)
    if not scout and (len(path) < 2 or sum(math.dist(a, z) for a, z in zip(path, path[1:])) > int(match[2])):
        return "没有范围内可核实的往返路线。"
    budget = min(int(scout[2] if scout else match[3]), daylight(game))
    meals = sum(i["count"] for i in game.get("inventory", []) if i["name"] in
                {"bread", "cooked_beef", "cooked_porkchop", "baked_potato", "golden_carrot"})
    extra = minecraft_lessons.extra_meals(b, int(scout[1]) if scout else len(path)-1)
    meals -= extra
    if meals < 1 and extra:
        return f"上次途中饥饿，建议额外准备 {extra} 份食物再出发。"
    reserve = 0 if probe.get("equipment") else 10
    if (budget < 2 * estimate(path) + reserve or (game.get("health") or 0) < 16 or (game.get("food") or 0) < 16
            or meals < math.ceil(len(path) / 192) or game.get("threats")):
        return "日照、归期、补给或安全余量不足，暂不出发。"
    b.trip = Trip(path, time.monotonic() + budget, snapshot.get("owner_stop_revision", 0))
    b.trip.allowance = int(scout[1] if scout else match[2])
    b.discovery = ""
    if scout:
        b.trip.limit = min(int(scout[1]), 192*meals)
        b.recording, b.recorded = True, probe["steps"][-1]["n"]
    b.objective, b.pause_reason, b.route_reason = "outbound", "", ""
    b.companion_goal = None
    b.revision += 1
    if scout:
        return "会沿可见安全地面找村庄线索，保留返程余量。"
    return "按已走路线出发，到达或余量不足就返回这里。"


def finish(b, reason):
    trip = b.trip
    if trip and trip.farthest and reason == "returned":
        if trip.lowest_food < 14:
            minecraft_lessons.remember(b, trip.token, "low_food", distance=trip.farthest, food=trip.lowest_food)
        minecraft_lessons.remember(b, trip.token+"-return", "returned", distance=trip.farthest, food=trip.lowest_food)
    b.trip = None
    b.route_reason = reason
    b.objective = "wait_here"
    b.revision += 1


def blocked(b, t):
    minecraft_lessons.remember(b, t.pending, "blocked", distance=t.index)
    data = atlas(b)
    lo, hi = sorted([t.index, t.target])
    for i in range(lo, hi):
        data["blocked"].append(["overworld", *sorted(t.path[i:i+2]), int(time.time())])
    data["blocked"] = data["blocked"][-512:]
    world.set_record(b, "trails", data)


def advance(b, snapshot):
    t = b.trip
    game = snapshot.get("game") or {}
    if (snapshot.get("status") != "connected" or snapshot.get("owner_stop_revision", 0) != t.stop_version
            or game.get("dimension") != "overworld" or b.progress_error or b.reaction_paused
            or (game.get("expedition") or {}).get("presence") not in ("visible", "online")
            or time.monotonic() >= t.deadline or abs(time.time()*1000 - snapshot.get("observed_at", 0)) > 6000):
        return finish(b, "authorization_or_safety_lost")
    if snapshot.get("current"):
        if snapshot["current"].get("command_id") != t.pending:
            finish(b, "interrupted")
        return
    here = cell(game)
    if t.pending:
        receipt = next((r for r in snapshot.get("receipts", []) if r.get("command_id") == t.pending), {})
        if receipt.get("status") != "succeeded" or here != t.path[t.target]:
            if receipt.get("error") in ("route_blocked", "path_unavailable"):
                blocked(b, t)
            return finish(b, "blocked_or_unverified")
        t.deviation += receipt.get("detour_cost", 0)
        t.index, t.pending = t.target, ""
        t.farthest = max(t.index, t.farthest)
        if type(game.get("food")) in (int,float):
            t.lowest_food = min(t.lowest_food, game["food"])
    if here != t.path[t.index] or game.get("self_preservation") or game.get("threats"):
        return finish(b, "unsafe_position")
    if t.limit and not t.recall and t.phase == "outbound" and t.index == len(t.path)-1:
        if t.index:
            # An endpoint alone does not establish a safe reverse trail.
            if not route(atlas(b), game["dimension"], here, t.path[0]):
                return finish(b, "unverified_return")
        minecraft_frontier.extend(b, game, here)
    if (t.recall or t.index == len(t.path)-1 or (game.get("food") or 0) < 14
            or (game.get("health") or 0) < 16
            or min(t.deadline-time.monotonic(), daylight(game)) < estimate(t.path[:t.index+17]) + 10):
        if t.phase != "returning":
            t.deviation = 0
        t.phase = b.objective = "returning"
    if t.meetup and here == t.meetup:
        return finish(b, "met" if (game.get("owner_visible") and (game.get("owner_distance") or 0) <= 3) else "waiting")
    if t.phase == "returning" and not t.index:
        return finish(b, "returned")
    t.target = min(len(t.path)-1, t.index+16) if t.phase == "outbound" else max(t.path.index(t.meetup) if t.meetup else 0, t.index-16)
    segment = t.path[min(t.index,t.target):max(t.index,t.target)+1]
    t.pending = uuid.uuid4().hex
    params = {"trip": t.token, "dimension": "overworld", "path": segment if t.target > t.index else segment[::-1]}
    if game["expedition"].get("detours") == 1:
        full = t.path if t.phase == "outbound" else t.path[:t.farthest+1]
        distance = sum(math.dist(a,z) for a,z in zip(full,full[1:]))
        slack = min(daylight(game), t.deadline-time.monotonic()) - estimate(t.path[:max(t.index,t.target)+1])
        params["extra"] = max(0, min(8, int(t.allowance-distance-t.deviation), int(slack)))
    return params