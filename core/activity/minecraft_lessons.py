"""Bounded, per-world game evidence. Advice can only make a trip more conservative."""
import time

from core.activity import minecraft_world as world

TTL = 30 * 86400
KINDS = {"low_food", "returned", "blocked", "torch_declined", "handoff_unknown"}
CONTROLS = {"!pk lessons", "!pk lessons clear", "!pk lessons off", "!pk lessons on",
            "!pk lessons correct food", "!pk lessons correct torch"}


def records(b):
    saved = world.read(b.uid, b.char_id, b.world).get("lessons", {})
    if not isinstance(saved, dict) or saved.get("version", 1) != 1:
        return []
    if not isinstance(saved.get("items", []), list):
        return []
    now = time.time()
    return [r for r in saved.get("items", [])[-64:] if isinstance(r, dict) and r.get("kind") in KINDS
            and type(r.get("at")) is int and 0 <= now-r["at"] < TTL]


def refresh(b):
    try:
        b.work.confirm_torch = b.learning and sum(r["kind"] == "torch_declined" for r in records(b)) >= 2
    except (OSError, ValueError, TypeError):
        b.work.confirm_torch = False


def write(b, rows):
    world.set_record(b, "lessons", {"version":1, "items":rows[-64:]})


def remember(b, key, kind, *, distance=0, food=None):
    if not b.learning or kind not in KINDS:
        return
    try:
        rows = records(b)
        evidence = b.epoch + "/" + key
        if any(r.get("id") == evidence for r in rows):
            return
        owner = kind == "torch_declined"
        rows.append(dict(id=evidence, kind=kind, at=int(time.time()), distance=distance,
                         food=food, source="owner" if owner else "observation",
                         confidence="explicit" if owner else "observed",
                         review="owner_correction" if owner else "next_trip",
                         suggestion={"low_food":"extra_meal","blocked":"recheck_path",
                                     "torch_declined":"confirm_before_giving",
                                     "handoff_unknown":"verify"}.get(kind,"baseline")))
        write(b, rows)
    except (OSError, ValueError, TypeError):
        b.progress_error = True


def extra_meals(b, distance):
    b.advice = ""
    if not b.learning:
        return 0
    try:
        history = [r for r in records(b) if r["kind"] in ("low_food","returned")
                   and (r["kind"] != "returned" or (r.get("food") or 0) >= 14)
                   and 0 < r.get("distance", 0) <= distance*1.5][-3:]
    except (OSError, ValueError, TypeError):
        return 0
    if not history or history[-1]["kind"] != "low_food":
        return 0
    b.advice = "low_food"
    return min(2, sum(r["kind"] == "low_food" for r in history))


def control(b, text):
    if text != "!pk lessons":
        b.practice.reset()
    if text.endswith((" on"," off")):
        b.learning = text.endswith(" on")
        b.practice.load(b)
        b.advice = ""
        return "本次共玩已恢复经验参考。" if b.learning else "本次共玩不再记录或采用经验。"
    rows = records(b)
    if text.endswith(" clear"):
        world.set_record(b,"skill_examples",None)
        b.practice.load(b)
        write(b, [])
        b.advice = ""
        return "已清除本存档的经验，保留路线、工程和箱子。"
    if " correct " in text:
        kind = "low_food" if text.endswith(" food") else "torch_declined"
        write(b, [r for r in rows if r["kind"] != kind])
        b.advice = ""
        return "已撤销这类判断，下一次按现场复核。"
    counts = {k:sum(r["kind"] == k for r in rows) for k in KINDS}
    return (f"近三十天有 {counts['low_food']} 次途中饥饿、{counts['returned']} 次核实返航、"
            f"{counts['blocked']} 次道路受阻、{counts['torch_declined']} 次明确不需要火把。已学会 {len(b.practice.learned)} 个技能组合。")
