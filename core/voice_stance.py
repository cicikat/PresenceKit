"""Short-lived pointers to actual utterances. Never enqueue an intention."""
import time

from core import chat_voice as voice, chat_moods as moods

KINDS = {"view": "个人看法", "guess": "暂时推测", "report": "已报告的结果，仍以原证据为准"}
HABITS = {"advice": "反复建议", "question": "机械追问", "explain": "过度解释",
          "summary": "反复替对方概括", "agree": "迎合", "review": "反复自我复盘"}


def questions(context):
    speakers = {k:k for k,v in context.items() if v[0] == "assistant"}
    objects = {k:k for k,v in context.items() if v[0] == "user"}
    if not speakers or not objects:
        return {}
    return {
        "object": voice.choice("哪条用户原话指明当前对象？", objects),
        "stance": voice.choice("哪段实际已发原话最能代表角色目前判断？", speakers),
        "kind": voice.choice("该判断的性质，未知时不选", KINDS),
        "update": voice.choice("如何处理先前看法？", {"add":"新增", "keep":"保持", "revise":"修正",
                                                    "hold":"搁置", "expire":"过期"}),
        "previous": voice.choice("被修正、搁置或失效的旧判断来源", speakers),
        "interest": voice.choice("还有表达意愿吗？", {"open":"相关时可以展开", "hold":"暂不表达", "done":"已说完"}),
        "habit": voice.choice("比较近期沟通方式，有无不必要的反复？不把受邀分析算进去。", HABITS),
    }


def save(scope, rows, answers, status):
    if not voice.enabled("stance") or not voice.enabled("judge"):
        return
    by_id = {f"m{i}":r for i,r in enumerate(rows[-16:])}
    def pick(key):
        return answers.get(key) if status.get(key) == "valid" else None
    source, obj = by_id.get(pick("stance")), by_id.get(pick("object"))
    previous = by_id.get(pick("previous"))
    change = pick("update")
    now = time.time()
    with moods.lock(scope), moods.control.connection(scope) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS voice_views(
            anchor TEXT PRIMARY KEY, subject TEXT, kind TEXT, interest TEXT,
            formed REAL, updated REAL, replaces TEXT, habit TEXT)""")
        db.execute("DELETE FROM voice_views WHERE updated<?", (now-86400,))
        if change in ("expire","hold") and previous:
            db.execute("UPDATE voice_views SET interest=?,updated=? WHERE anchor=?",
                       (change, now, previous["anchor"]))
            return
        if change == "revise" and (not previous or previous == source):
            return
        habit = pick("habit")
        if habit in HABITS:
            db.execute("UPDATE voice_views SET habit=NULL")
        if (source and obj and pick("kind") in KINDS and change in ("add","keep","revise")
                and pick("interest") in ("open","hold","done")):
            old = previous["anchor"] if change == "revise" else ""
            db.execute("""INSERT INTO voice_views VALUES(?,?,?,?,?,?,?,?)
                ON CONFLICT(anchor) DO UPDATE SET kind=excluded.kind,interest=excluded.interest,
                updated=excluded.updated,habit=excluded.habit""",
                (source["anchor"], obj["anchor"], pick("kind"), pick("interest"), now, now,
                 old, habit if habit in HABITS else None))
            status["stance"] = "applied"
        db.execute("DELETE FROM voice_views WHERE anchor NOT IN "
                   "(SELECT anchor FROM voice_views ORDER BY updated DESC LIMIT 12)")


def annotate(ctx, history):
    if not (getattr(ctx, "voice_private", False) and voice.enabled("stance") and voice.enabled("judge")):
        return history, []
    scope = moods.MemoryScope.reality_scope(str(ctx.user_id), ctx.char_id)
    from contextlib import closing
    import sqlite3
    try:
        with closing(sqlite3.connect(moods.control._path(scope).resolve().as_uri()+"?mode=ro",
                                     uri=True, timeout=0)) as db:
            db.row_factory = sqlite3.Row
            views = db.execute("SELECT * FROM voice_views WHERE updated>? ORDER BY updated DESC",
                               (time.time()-86400,)).fetchall()
        if not views:
            return history, []
        turns = [r["_turn_id"] for r in history if r.get("_turn_id")][-32:]
        visible = {r["anchor"]:r for r in moods.targets(scope, turns)}
        valid = [v for v in views if v["anchor"] in visible and v["subject"] in visible]
        replaced = {v["replaces"] for v in valid}
        lines = []
        projected = list(history)
        count = 0
        for v in valid:
            if v["anchor"] in replaced or v["interest"] != "open":
                continue
            row = visible[v["anchor"]]
            matches = [i for i,m in enumerate(history)
                       if m.get("_turn_id")==row["turn"] and m["role"]=="assistant"]
            if len(matches) != 1:
                continue
            i = matches[0]
            kind = KINDS[v["kind"]]
            correction = "，这是修正后的说法" if v["replaces"] in visible else ""
            note = f"〔第{row['index']+1}段是当时的{kind}{correction}〕"
            projected[i] = dict(projected[i], content=projected[i]["content"] + note)
            count += 1
            if count == 2:
                break
        if valid and valid[0]["habit"] in HABITS:
            lines.append("最近有" + HABITS[valid[0]["habit"]] + "的倾向。")
        if count or lines:
            lines.append("只在相关时接续，可以改口或暂不提。按对方需要保留详细步骤、实际结果与未知项。")
        return projected, lines
    except Exception:
        return history, []
