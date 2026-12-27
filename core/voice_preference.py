"""Rank authored examples only. Derive support from live, independently verified reactions."""
import asyncio
import hashlib
import json
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing

from core import chat_moods as moods, chat_voice as voice

counts = Counter()


def groups(raw, name):
    from core.prompt_persona_assets import _parse_mes_example
    if isinstance(raw, list):
        raw = "<START>".join(raw)
    result = {}
    for block in re.split("<START>", raw or "", flags=re.I):
        pair = [[m["role"], m["content"]] for m in _parse_mes_example(block, name)]
        if any(role == "assistant" for role, _ in pair):
            result[hashlib.sha256(json.dumps(pair).encode()).hexdigest()] = pair
    return result


def active():
    return all(voice.enabled(key) for key in ("preference", "judge", "history"))


def correct(scope, source):
    # Retire inferences, including pending writes, without modifying the reactions.
    with moods.lock(scope), moods.control.connection(scope) as db:
        if not active() or source["side"] != "user" or source not in moods.snapshot(scope, [source["turn"]]):
            return False
        db.execute("CREATE TABLE IF NOT EXISTS voice_reset (id INTEGER PRIMARY KEY, cutoff INTEGER)")
        db.execute("INSERT OR REPLACE INTO voice_reset SELECT 1,COALESCE(MAX(revision),0) FROM mutations")
        counts["corrections"] += 1
        return True


def record(scope, row, example):
    with moods.lock(scope), moods.control.connection(scope) as db:
        if not active() or row["side"] != "assistant":
            return False
        if row not in moods.snapshot(scope, [row["turn"]]) or not row["bonus"]:
            return False
        db.execute("CREATE TABLE IF NOT EXISTS voice_reset (id INTEGER PRIMARY KEY, cutoff INTEGER)")
        if db.execute("SELECT 1 FROM voice_reset WHERE cutoff>=?", (row["version"],)).fetchone():
            return False
        db.execute("""CREATE TABLE IF NOT EXISTS voice_preferences(
            anchor TEXT PRIMARY KEY REFERENCES bubble_moods(anchor) ON DELETE CASCADE,
            version INTEGER NOT NULL, example TEXT NOT NULL)""")
        db.execute("INSERT OR REPLACE INTO voice_preferences VALUES(?,?,?)",
                   (row["anchor"], row["version"], example))
        return True


async def learn(scope, body, version):
    from core import character_loader
    try:
        rows = await asyncio.to_thread(moods.snapshot, scope, [body["turn"]])
        row = next((r for r in rows if r["anchor"] == body["anchor"] and r["version"] == version
                    and r["bonus"]), None)
        if not row or not active():
            return
        card = await asyncio.to_thread(character_loader.load, scope.character_id)
        samples = groups(card.mes_example, card.name)
        ids = {f"s{i}": key for i, key in enumerate(list(samples)[:8])}
        if len(ids) < 2:
            counts["no_examples"] += 1
            return
        pos = rows.index(row)
        nearby = rows[max(0, pos-2):pos+3]
        state = {"target": row["text"][:480], "emoji": row["emoji"],
                 "context":[[r["side"],r["text"][:180]] for r in nearby],
                 "examples":{k:[[role,text[:160]] for role,text in samples[v][:4]] for k,v in ids.items()}}
        questions = {
            "why":voice.choice("用户可能在回应什么？无法确定就不选，不推断认同。",
                               {"style":"表达方式", "topic":"话题", "event":"事件"}),
            "style":voice.choice("哪组资料的交流方式相近？忽略人物、情节和字面相似。", {k:k for k in ids}),
        }

        async def consume(answers, status):
            if (answers.get("why") == "style" and answers.get("style") in ids and
                    status.get("why") == status.get("style") == "valid"):
                used = await asyncio.to_thread(record, scope, row, ids[answers["style"]])
                status["style"] = "applied" if used else "expired"
                counts["recorded" if used else "expired"] += 1
            elif "weak" in status.values():
                counts["weak"] += 1
            else:
                counts["unmatched"] += 1
        await voice.evaluate(scope.character_id, state, questions, consume)
    except Exception:
        counts["failed"] += 1


def ranked(ctx, raw, actual):
    samples = groups(raw, ctx.character.name)
    samples = {k:v for k,v in samples.items() if not any(t in actual for _,t in v)}
    order = list(samples)
    if active() and len(order) > 1:
        try:
            scope = moods.MemoryScope.reality_scope(str(ctx.user_id),ctx.char_id)
            path = moods.control._path(scope)
            if not path.exists():
                return [item for k in order for item in samples[k]]
            with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0)) as db:
                refs = db.execute("""SELECT p.example,b.turn_id,b.anchor FROM voice_preferences p
                    JOIN bubble_moods b ON b.anchor=p.anchor AND b.version=p.version
                    WHERE b.emoji!='' AND b.version > COALESCE((SELECT cutoff FROM voice_reset WHERE id=1),0)
                    ORDER BY b.version DESC LIMIT 32""").fetchall()
            support = defaultdict(set)
            if refs:
                valid = {r["anchor"] for r in moods.targets(scope,[t for _,t,_ in refs])
                         if r["side"] == "assistant"}
                for key,turn,anchor in refs:
                    if anchor in valid:
                        support[key].add(turn)
            order.sort(key=lambda k: len(support[k]) if len(support[k]) >= 2 else 0, reverse=True)
            if order != list(samples):
                counts["reranked"] += 1
        except sqlite3.OperationalError as exc:
            if "no such table" not in str(exc):
                counts["read_failed"] += 1
        except Exception:
            counts["read_failed"] += 1
    return [item for k in order for item in samples[k]]
