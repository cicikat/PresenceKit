"""World-specific, receipt-based progress. Raw dialogue stays in the activity transcript."""
import hashlib
import json

from core.activity import transcript
from core.safe_write import safe_write_json
from core.sandbox import get_paths

LABELS = {"place_station":"摆放设施", "inspect_chest":"查看箱子", "deposit":"存放物品",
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


def save_project(b, project):
    save = read(b.uid, b.char_id, b.world)
    save["project"] = project
    if not safe_write_json(path(b.uid, b.char_id, b.world), save, keep_bak=False):
        raise OSError("project_not_saved")


def attach(b, snapshot):
    game = snapshot.get("game")
    if not game:
        return
    save = read(b.uid,b.char_id,b.world)
    project = save.get("project")
    if project:
        game["project"] = {k:v for k,v in project.items() if k not in ("design","command_id")}
        if "remaining" in project:
            missing = dict(project["remaining"])
            for stack in game.get("inventory", []):
                name = stack["name"]
                if name in missing:
                    missing[name] -= stack["count"]
            game["project"]["missing"] = {k:n for k,n in missing.items() if n > 0}
    if save.get("craft_goal"):
        game["craft_goal"] = save["craft_goal"]
    else:
        game.pop("craft_goal", None)
    chest = save.get("storage")
    if chest and chest.get("dimension") == game.get("dimension"):
        game["storage"] = chest


def observe(b, snapshot, chat=""):
    save = read(b.uid, b.char_id, b.world)
    old = dict(save)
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
            save["storage"] = {**r["container"], "contents": r.get("contents", {})}
        if action == "craft" and r.get("requested") and r.get("status") == "failed":
            save["craft_goal"] = {k:r[k] for k in ("requested","missing","error") if k in r}
        if action == "craft" and r.get("status") == "succeeded" and r.get("item") == save.get("craft_goal", {}).get("requested"):
            save.pop("craft_goal", None)
        project = save.get("project")
        if project and r.get("command_id") == project.get("command_id") and action in ("plan_home","build_house"):
            save["project"] = {**project, **{k:r[k] for k in ("site","placed","total","status","error","missing","remaining") if k in r}}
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
    save.pop("storage", None)
    save.pop("craft_goal", None)
    if "project" in save:
        save["design"] = save.pop("project")["design"]
        save.pop("construction", None)
    return {**save, "previous_chat": history}


def summary(uid, char_id, cfg):
    save = read(uid, char_id, key(cfg))
    if not save:
        return {}
    facts = [LABELS[a] for a in save.get("milestones", []) if a in LABELS]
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
