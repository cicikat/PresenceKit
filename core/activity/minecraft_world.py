"""World-specific, receipt-based progress. Raw dialogue stays in the activity transcript."""
import hashlib
import json

from core.activity import transcript
from core.safe_write import safe_write_json
from core.sandbox import get_paths

LABELS = {"pickup":"拾取物品", "lure":"引动物入栏", "plan_pen":"建成围栏", "breed":"配对喂食", "place_station":"摆放设施", "inspect_chest":"查看箱子", "deposit":"存放物品",
          "withdraw":"取出物品", "give":"向玩家丢出物品", "cook":"烹饪", "bake_bread":"制作面包",
          "till":"耕地", "plant":"播种", "harvest":"收获", "feed":"饲喂", "chop_tree": "采木", "craft": "合成物品", "smelt_iron": "冶炼铁锭", "collect_iron": "采铁",
          "build_house": "建好小屋", "plan_home": "选址建好小屋", "explore": "勘察周围",
          "find_tree": "寻找树木", "find_village": "寻找村庄", "protect": "护送", "accompany": "结伴同行"}


def key(cfg):
    return hashlib.sha256(json.dumps([cfg.host.lower(), cfg.port, cfg.world_id]).encode()).hexdigest()[:24]


def path(uid, char_id, world):
    return get_paths().activity_sessions_root(uid=uid, char_id=char_id, activity_type="minecraft") / f"world-{world}.json"


def read(uid, char_id, world):
    file = path(uid, char_id, world)
    return json.loads(file.read_text("utf-8")) if file.exists() else {}


TOPICS = {"采木与工具": ("砍树", "采木", "木头", "斧", "工具", "工作台"),
          "采矿与冶炼": ("采矿", "挖矿", "烧铁", "烧矿", "铁矿", "熔炉", "石镐"),
          "选址与建家": ("小屋", "建家", "房子", "选址", "建造", "基地"),
          "找村庄": ("村庄", "村民", "村子"), "过夜与生存": ("天黑", "过夜", "床", "生存", "食物")}


def set_record(b, key, value):
    save = read(b.uid, b.char_id, b.world)
    if value is None:
        save.pop(key, None)
    else:
        save[key] = value
    if not safe_write_json(path(b.uid, b.char_id, b.world), save, keep_bak=False):
        raise OSError("project_not_saved")


def track_work(b, action, result):
    command = result.get("command_id")
    plan = read(b.uid, b.char_id, b.world).get("work_plan")
    if not command or not plan:
        return
    pending = [*plan.get("pending", []), command][-5:]
    set_record(b, "work_plan", {**plan, "pending":pending})
    if result.get("status") != "running":
        observe(b, {"receipts":[{**result, "action":action}]})


def _box_id(site):
    return "b" + hashlib.sha256(json.dumps([site[k] for k in ("dimension","x","y","z")]).encode()).hexdigest()[:12]


def _boxes(save):
    boxes = dict(save.get("chests", {}))
    old = save.get("storage")
    if old:
        boxes.setdefault(_box_id(old), {"checked_at": None, **old})
    return boxes


def protected_sites(uid, char_id, world, game=None):
    """Only pass coordinates needed by the local terrain guard, never chest contents."""
    save = read(uid, char_id, world)
    sites = [save.get("home"), save.get("likely_base"), *(save.get(k, {}).get("site") for k in ("construction", "project", "pen")),
             *_boxes(save).values()]
    unique = list(dict.fromkeys((site["dimension"], site["x"], site["y"], site["z"])
                                for site in sites if site))
    # Send nearby memories first within the bridge packet size, even for large worlds.
    if game and game.get("position"):
        pos = game["position"]
        unique.sort(key=lambda q: (q[0] != game.get("dimension"),
                                   sum((a - pos[k])**2 for a, k in zip(q[1:], "xyz"))))
    return [dict(dimension=d, x=x, y=y, z=z) for d, x, y, z in unique[:64]]


def _attach_chests(save, game):
    pos = game.get("position")
    near = []
    for key, box in _boxes(save).items():
        if box["dimension"] != game.get("dimension"):
            continue
        distance = sum((box[k]-pos[k])**2 for k in ("x","y","z")) if pos else 0
        if distance <= 24**2:
            near.append((distance, key, box))
    # Keep the model window bounded, independently of the number of saved sites.
    game["chests"] = [dict(box, box=key) for _,key,box in sorted(near)[:8]]
    game.pop("inspected_box", None)
    if any(c["box"] == save.get("inspected_box") for c in game["chests"]):
        game["inspected_box"] = save["inspected_box"]


def attach(b, snapshot):
    game = snapshot.get("game")
    if not game:
        return
    save = read(b.uid,b.char_id,b.world)
    _attach_chests(save, game)
    for key in ("work_plan", "craft_goal"):
        if save.get(key):
            game[key] = {k:v for k,v in save[key].items() if k != "pending"}
        else:
            game.pop(key, None)
    for key in ("project", "pen"):
        project = save.get(key)
        if not project:
            continue
        game[key] = {k:v for k,v in project.items() if k not in ("design","command_id")}
        if "remaining" in project:
            missing = dict(project["remaining"])
            for stack in game.get("inventory", []):
                name = stack["name"]
                if name in missing:
                    missing[name] -= stack["count"]
            game[key]["missing"] = {k:n for k,n in missing.items() if n > 0}


def observe(b, snapshot, chat=""):
    save = read(b.uid, b.char_id, b.world)
    old = dict(save)
    # Keep a lived-in base separate from an explicitly completed house.
    base = ((snapshot.get("game") or {}).get("survival") or {}).get("base")
    if (isinstance(base, dict) and base.get("dimension") == "overworld"
            and all(type(base.get(k)) is int for k in "xyz")):
        save["likely_base"] = {k: base[k] for k in ("dimension", "x", "y", "z")}
    boxes = _boxes(save)
    if chat:
        for topic, terms in TOPICS.items():
            if any(term in chat for term in terms):
                save["topics"] = ([t for t in save.get("topics", []) if t != topic] + [topic])[-3:]
        save["dialogues"] = ([s for s in save.get("dialogues", []) if s != b.session_id] + [b.session_id])[-6:]
    for r in snapshot.get("receipts", []):
        action = r.get("action")
        if action not in LABELS:
            continue
        if action in ("place_station", "inspect_chest", "deposit", "withdraw") and r.get("container") and r.get("status") == "succeeded":
            site = r["container"]
            box = _box_id(site)
            # Only a confirmed placement establishes ownership. Merely seeing or
            # inspecting a container cannot authorize it.
            if action == "place_station" or box in boxes:
                boxes[box] = {**site, "contents": r.get("contents", {}), "checked_at": r.get("finished_at")}
                if action == "inspect_chest":
                    save["inspected_box"] = box
        if save.get("work_plan") and r.get("command_id") and r.get("status") != "running":
            plan = save["work_plan"]
            if r["command_id"] in plan.get("pending", []):
                event = {k:r[k] for k in ("action","status","item","count","produced","error","missing","dropped","fed","offspring_seen","enclosed","gate_open") if k in r}
                if r.get("container") and _box_id(r["container"]) in boxes:
                    event["box"] = _box_id(r["container"])
                if "fed_ids" in r:
                    event["fed_count"] = len(r["fed_ids"])
                save["work_plan"] = {**plan, "evidence": [*plan.get("evidence", []), event][-5:],
                                     "pending": [c for c in plan["pending"] if c != r["command_id"]]}
        if action == "craft" and r.get("requested") and r.get("status") == "failed":
            save["craft_goal"] = {k:r[k] for k in ("requested","missing","error") if k in r}
        if action == "craft" and r.get("status") == "succeeded" and r.get("item") == save.get("craft_goal", {}).get("requested"):
            save.pop("craft_goal", None)
        key = "pen" if action == "plan_pen" else "project"
        project = save.get(key)
        if project and r.get("command_id") == project.get("command_id") and action in ("plan_home","build_house","plan_pen"):
            save[key] = {**project, **{k:r[k] for k in ("site","placed","total","status","error","missing","remaining") if k in r}}
        if action in {"plan_home", "build_house"} and r.get("site"):
            site = {k: r[k] for k in ("site", "material", "placed", "total", "status") if k in r}
            save["construction"] = site
            if r["status"] == "succeeded":
                save["home"] = site["site"]
        if r.get("status") == "succeeded":
            save["milestones"] = [a for a in save.get("milestones", []) if a != action] + [action]
            if action == "find_village" and r.get("clue"):
                save["village_clue"] = r["clue"]
            if action == "craft":
                save["last_craft"] = r.get("item")
    if boxes:
        save.pop("storage", None)
        save["chests"] = boxes
    if save != old:
        if not safe_write_json(path(b.uid, b.char_id, b.world), save, keep_bak=False):
            raise OSError("progress_not_saved")


def for_game(b):
    save = read(b.uid, b.char_id, b.world)
    history = []
    for sid in reversed(save.pop("dialogues", [])):
        if sid != b.session_id:
            history = transcript.load_recent(b.char_id, b.uid, "minecraft", sid, limit=8-len(history)) + history
        if len(history) >= 8:
            break
    # The live game already carries the latest inventory, shortages and chest.
    for key in ("storage","chests","inspected_box","work_plan","craft_goal","trails","home_goal","survey","lessons","skill_examples"):
        save.pop(key, None)
    if "pen" in save:
        save["pen_design"] = save.pop("pen")["design"]
    if "project" in save:
        save["design"] = save.pop("project")["design"]
        save.pop("construction", None)
    return {**save, "previous_chat": history}


def summary(uid, char_id, cfg):
    save = read(uid, char_id, key(cfg))
    if not save:
        return {}
    facts = [LABELS[a] for a in save.get("milestones", []) if a in LABELS]
    if _boxes(save):
        facts.append(f"自建储物箱 {len(_boxes(save))} 个")
    if save.get("work_plan"):
        facts.append("有未完成的共同计划")
    if save.get("pen") and save["pen"].get("status") != "succeeded":
        pen = save["pen"]
        facts.append(f"围栏已确认 {pen.get('placed', 0)}/{sum(pen['bill'].values())} 块")
    if save.get("likely_base"):
        facts.append("记得玩家在设施旁过夜的地点，可能是家")
    if save.get("topics"):
        facts.append("商量过" + "、".join(save["topics"]))
    if save.get("village_clue"):
        facts.append("有村庄线索，尚待确认")
    site = save.get("construction", {})
    if site and site.get("status") != "succeeded":
        facts.append(f"小屋施工已确认 {int(site.get('placed', 0))}/{int(site['total'])} 块，尚未验收")
    dialogues = save.get("dialogues", [])
    return {"game": "Minecraft", "progress": facts or ["有过共玩对话"],
            "recent_dialogue_refs": [f"activity:minecraft:{sid}:dialogue" for sid in dialogues[-2:]]}
