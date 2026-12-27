"""Small visibility deltas and verified paths are independent evidence."""
import math
import time

from core.activity import minecraft_world as world


def extend(b, game, here):
    trip = b.trip
    data = world.read(b.uid,b.char_id,b.world).get("survey", {})
    if data.get("version", 1) != 1:
        raise ValueError("survey_version")
    now = int(time.time())
    seen = {tuple(p):at for p,at in data.get("seen", []) if now-at < 86400*7}
    visits = data.get("visits", [])[-256:]
    clues = data.get("clues", [])[-31:]
    dim = game["dimension"]
    origin = [dim,*here]
    residents = [a for a in game.get("animals",[]) if a["name"] == "villager"]
    bells = [a for a in game.get("nearby_blocks",[]) if a["name"] == "bell"]
    if residents or bells:
        close = all(any(math.dist(here,[a[k] for k in "xyz"]) <= 5 for a in group)
                    for group in (residents,bells))
        b.discovery = "bell_and_resident_nearby" if close else "visible_clue"
        clues.append(dict(at=now, point=origin, source="visible", evidence=b.discovery))
        trip.recall = True
    choices, delta = [], {}
    remaining = trip.limit - trip.used - trip.deviation
    for dx,dz,n in game["expedition"].get("rays", [])[:8]:
        if not (max(abs(dx),abs(dz)) == 1 and 1 <= n <= 10):
            continue
        ray = []
        for i in range(1,n+1):
            point = [here[0]+i*dx,here[1],here[2]+i*dz]
            delta[(dim,*point)] = now
            if i*math.hypot(dx,dz) <= remaining:
                ray.append(point)
        if not ray or any(p in trip.path for p in ray):
            continue
        gain = sum((dim,*p) not in seen for p in ray)
        distance = math.dist(here,ray[-1])
        repeat = sum(v["end"] == [dim,*ray[-1]] for v in visits)
        score = gain + len(ray) - distance*.25 - 12*repeat
        choices.append((score,ray,distance))
    if choices and not trip.recall:
        _, ray, distance = max(choices, key=lambda item:item[0])
        visits.append(dict(point=origin, end=[dim,*ray[-1]], at=now, source="visible_lane"))
        trip.path.extend(ray)
        trip.used += distance
    seen.update(delta)
    world.set_record(b,"survey",dict(version=1,source="visible",seen=list(seen.items())[-4096:],
                                     visits=visits, clues=clues, last="frontier" if choices else "no_safe_lane"))