"""A personal wish is a preference among available survival skills, never a grant."""
import time

from core.activity import minecraft_world as world, minecraft_survival as survival

LABEL = {"explore":"勘察附近", "find_tree":"寻找树林", "plant":"种一株作物"}
STATUS = {"pending":"待执行", "running":"进行中", "paused":"暂停", "canceled":"已取消",
          "completed":"已完成", "unknown":"结果待核实"}


def candidates(b, cfg, game):
    if (not cfg.model_enabled or not cfg.allow_survival or b.home.active or b.trip or b.reaction_paused
            or game.get("work_plan") or game.get("self_preservation") or not game.get("owner_visible")
            or (game.get("project") or {}).get("missing") or game.get("owner_moving")
            or (game.get("survival") or {}).get("activity") != "idle"
            or (game.get("survival") or {}).get("needs") or game.get("daylight") != "day"
            or (game.get("health") or 0) < 16 or (game.get("food") or 0) < 15):
        return {}
    return {a:p for a,p in survival.options(cfg,game)
            if a in LABEL and a not in b.wish.get("veto",[]) and b.work.available(game,(a,p))}


def save(b, **changes):
    data = {**b.wish, **changes, "version":1, "updated":int(time.time())}
    world.set_record(b, "wish", data)
    b.wish = data


def offer(b, cfg, game):
    if b.wish.get("status") in ("pending","running","paused","unknown"):
        return []
    return list(candidates(b,cfg,game))


def adopt(b, cfg, game, action, cause):
    if action not in offer(b,cfg,game):
        return
    save(b, action=action, status="pending", cause=cause[:48], source="character",
         owner="companion", limit=1, evidence="proposal", yield_to="shared_work")


def choose(b, cfg, game):
    action = b.wish.get("action")
    if b.wish.get("status") != "pending" or b.model_calls >= cfg.model_calls_per_session:
        return
    available = candidates(b, cfg, game)
    if action in available:
        return action, available[action]


def observe(b, receipt):
    if not b.wish_command or receipt.get("command_id") != b.wish_command:
        return
    status = receipt.get("status")
    if status in ("running","accepted"):
        return
    b.wish_command = ""
    if b.wish.get("status") != "running":
        return
    save(b, status="completed" if status == "succeeded" else "unknown", evidence="body_receipt")


def control(b, text):
    action = b.wish.get("action")
    if action not in LABEL:
        return "暂时没有个人项目。"
    if text == "!pk wish cancel":
        save(b,status="canceled",veto=sorted(set(b.wish.get("veto",[])) | {action}))
    elif b.wish["status"] in ("pending","paused","running"):
        if text == "!pk wish pause":
            save(b,status="paused")
        elif text == "!pk wish join" and b.wish["status"] != "running":
            save(b,status="pending",owner="shared")
    return LABEL[action] + "，" + STATUS[b.wish["status"]]