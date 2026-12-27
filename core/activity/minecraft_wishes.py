"""A personal wish is a preference among available survival skills, never a grant."""
import time
from collections import Counter

from core.activity import minecraft_world as world, minecraft_survival as survival

LABEL = {"explore":"勘察附近", "find_tree":"寻找树林", "plant":"种一株作物",
         "lighting":"准备照明物资", "garden":"播种一小片田"}
STATUS = {"pending":"待执行", "running":"进行中", "paused":"暂停", "canceled":"已取消",
          "completed":"已完成", "unknown":"结果待核实"}


def stock(game):
    result = Counter()
    for item in game.get("inventory", []):
        result[item["name"]] += item["count"]
    return result


def reserved(game):
    held = Counter()
    for key in ("project","pen"):
        project = game.get(key) or {}
        if project.get("status") != "succeeded":
            held.update(project.get("remaining",project.get("bill",{})))
    return held


def lighting_steps(game):
    items = stock(game)
    # Mineflayer picks the first matching ingredient. Avoid ambiguous recipes
    # entirely when any matching stack is reserved for a shared build.
    held = reserved(game)
    if (items["torch"] >= 4 or not (items["coal"] or items["charcoal"])
            or any(n and items[k] and (k.endswith(("_log","_planks")) or k in
                   ("coal","charcoal","stick")) for k,n in held.items())):
        return ()
    if items["stick"]:
        return ("torch",)
    if any(k.endswith("_planks") and n>=2 for k,n in items.items()):
        return ("stick","torch")
    if any(k.endswith("_log") and n for k,n in items.items()):
        return ("planks","stick","torch")
    return ()


def candidates(b, cfg, game):
    if (not cfg.model_enabled or not cfg.allow_survival or b.home.active or b.trip or b.reaction_paused
            or game.get("threats") or game.get("in_water") or b.work.agreement
            or game.get("work_plan") or game.get("self_preservation") or not game.get("owner_visible")
            or (game.get("project") or {}).get("missing") or game.get("owner_moving")
            or (game.get("survival") or {}).get("activity") != "idle"
            or {"space","food"}.intersection((game.get("survival") or {}).get("needs",[]))
            or game.get("daylight") != "day"
            or (game.get("health") or 0) < 16 or (game.get("food") or 0) < 15):
        return {}
    result = {a:p for a,p in survival.options(cfg,game)
              if a in LABEL and b.work.available(game,(a,p))}
    steps = lighting_steps(game)
    if cfg.allow_crafting and steps:
        result["lighting"] = {"item":steps[0]}
    if "plant" in result and stock(game)[result["plant"]["item"]] >= 2 and sum(
            block.get("name")=="farmland" and bool(block.get("vacant"))
            for block in game.get("nearby_blocks",[])) >= 2:
        result["garden"] = result["plant"]
    veto = b.wish.get("veto",[])
    return {k:v for k,v in result.items() if k not in veto and not (k=="garden" and "plant" in veto)}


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
    steps = list(lighting_steps(game)) if action=="lighting" else ["plant","plant"] if action=="garden" else [action]
    params = candidates(b,cfg,game)[action]
    save(b, action=action, status="pending", cause=cause[:48], source="character",
         owner="companion", limit=len(steps), steps=steps, done=0, dimension=game.get("dimension"),
         seed=params.get("item") if action=="garden" else None, receipts=[],
         evidence="proposal", yield_to="shared_work")


def choose(b, cfg, game):
    action = b.wish.get("action")
    if b.wish.get("status") != "pending" or b.model_calls >= cfg.model_calls_per_session:
        return
    available = candidates(b, cfg, game)
    if b.wish.get("dimension") != game.get("dimension"):
        return
    if action == "lighting":
        if action not in available:
            return
        remaining = b.wish["steps"][b.wish["done"]:]
        item = available[action]["item"]
        if item in remaining:
            return "craft", {"item":item}
        return
    if action == "garden":
        if available.get("plant",{}).get("item") == b.wish.get("seed"):
            return "plant", available["plant"]
        return
    if action in available:
        return action, available[action]


def begin(b, choice):
    action, params = choice
    save(b,status="running",evidence="submitted", expected=params.get("item") if action=="craft" else action)
    b.wish_started = time.monotonic()


def observe(b, receipt):
    if not b.wish_command or receipt.get("command_id") != b.wish_command:
        return
    status = receipt.get("status")
    if status in ("running","accepted"):
        return
    b.wish_command = ""
    if b.wish.get("status") != "running":
        return
    expected = b.wish.get("expected")
    done = b.wish.get("done",0)
    if b.wish["action"] == "lighting":
        actual = receipt.get("item") or ""
        ok = (actual.endswith("_planks") if expected=="planks" else actual==expected)
        if not ok or receipt.get("produced") != 4:
            status = "unverified"
        done = b.wish["steps"].index(expected,done)
    crops = {"wheat_seeds":"wheat","beetroot_seeds":"beetroots","potato":"potatoes","carrot":"carrots"}
    if b.wish["action"] == "garden" and receipt.get("planted") != crops.get(b.wish.get("seed")):
        status = "unverified"
    if status != "succeeded":
        save(b,status="unknown",evidence="check_outcome")
        return
    complete = done+1 >= b.wish.get("limit",1)
    proof = {"step":expected, "item":receipt.get("item") or receipt.get("planted"),
             "produced":receipt.get("produced"), "at":int(time.time())}
    save(b,status="completed" if complete else "pending",done=done+1,evidence="body_receipt",
         receipts=[*b.wish.get("receipts",[]),proof][-3:])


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
    return (LABEL[action] + "，" + STATUS[b.wish["status"]]
            + f"（{b.wish.get('done',0)}/{b.wish.get('limit',1)}）")