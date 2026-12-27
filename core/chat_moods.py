"""One current reaction per verified private bubble. No message bodies stored."""
import asyncio
import hashlib
import json

from core import conversation_control as control
from core.chat_voice import enabled
from core.conversation_recovery import lock
from core.memory import event_query
from core.memory.scope import MemoryScope
from core.response_processor import split_reply_bubbles, strip_render_tags

PALETTE = "👍 ❤️ 😂 😮 😢 🙏 🥰 🤔 😭 😅 🥹 🫂 🤭 😍 😘 😌 😆 😡 🥳 👀 ✨ 🎉 🔥 💕 👏 🥲 🙃 💔 ❤️‍🔥 🫶 🧑‍💻 👩‍🚀 🏳️‍🌈".split()
PALETTE += [base + skin for base in "👍🙏👏🫶" for skin in "🏻🏼🏽🏾🏿"]


def targets(scope, turns):
    with event_query.read_session(scope):
        for turn in dict.fromkeys(turns):
            for e in event_query.recall_turn_events(scope, turn):
                side = e["actor"]
                if (side not in ("user", "assistant") or e["channel"] not in ("desktop", "mobile")
                        or e["kind"] != side + "_message" or e["tombstoned"]
                        or "visible_text" in e["truncated_fields"] or not e["visible_text"]):
                    continue
                raw = e["visible_text"]
                parts = split_reply_bubbles(strip_render_tags(raw)) if side == "assistant" else [raw.strip()]
                for i, text in enumerate(parts):
                    identity = [scope.uid, scope.character_id, turn, side, e["event_id"], raw, i, text]
                    anchor = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
                    yield dict(turn=turn, side=side, index=i, text=text, anchor=anchor)


def _schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS bubble_moods(
        anchor TEXT PRIMARY KEY, turn_id TEXT NOT NULL, emoji TEXT NOT NULL,
        version INTEGER NOT NULL, op TEXT UNIQUE NOT NULL)""")


def snapshot(scope, turns):
    if not enabled():
        return []
    with lock(scope), control.connection(scope) as db:
        _schema(db)
        rows = []
        for item in targets(scope, turns):
            saved = db.execute("SELECT emoji,version FROM bubble_moods WHERE anchor=?",
                               (item["anchor"],)).fetchone()
            emoji, version = saved or ("", 0)
            rows.append(dict(item, emoji=emoji, version=version,
                             bonus=int(bool(emoji) and item["side"] == "assistant")))
        return rows


def write(scope, body, *, character=False):
    if (set(body) != {"turn", "anchor", "version", "emoji", "op"}
            or type(body["version"]) is not int or body["version"] < 0
            or not all(isinstance(body[k], str) and 0 < len(body[k]) <= 160
                       for k in ("turn", "op", "anchor"))
            or body["emoji"] not in [*PALETTE, ""]):
        raise control.ControlError("invalid_mood", 422)
    turn, anchor, emoji, op = (body[k] for k in ("turn", "anchor", "emoji", "op"))
    with lock(scope), control.connection(scope) as db:
        _schema(db)
        db.execute("BEGIN IMMEDIATE")
        if character and (not enabled("judge") or body["version"] != 0 or not emoji):
            raise control.ControlError("character_mood_disabled", 409)
        side = "user" if character else "assistant"
        if not enabled("character" if character else "enabled") or not any(
                r["side"] == side and r["anchor"] == anchor for r in targets(scope, [turn])):
            raise control.ControlError("mood_target_unavailable", 409)
        prev = db.execute("SELECT * FROM bubble_moods WHERE anchor=?", (anchor,)).fetchone()
        if prev and prev["op"] == op and prev["emoji"] == emoji:
            return prev["version"], False
        if (prev["version"] if prev else 0) != body["version"] or db.execute(
                "SELECT 1 FROM bubble_moods WHERE op=?", (op,)).fetchone():
            raise control.ControlError("stale_mood", 409)
        rev = control._mutation(db, "mood", {"turn_id": turn, "anchor": anchor, "removed": not emoji})
        db.execute("INSERT OR REPLACE INTO bubble_moods VALUES(?,?,?,?,?)", (anchor, turn, emoji, rev, op))
        return rev, True


async def commit(scope, body, *, character=False):
    version, changed = await asyncio.to_thread(write, scope, body, character=character)
    if changed:
        if not character:
            from core import voice_preference, chat_voice
            voice_preference.counts["set" if body["emoji"] else "cleared"] += 1
            if body["emoji"] and voice_preference.active():
                chat_voice.schedule(lambda: voice_preference.learn(scope, body, version))
        await control._notify(scope, version, kind="mood")
    return {"version": version}


def annotate(ctx, history):
    if not getattr(ctx, "voice_private", False) or not enabled():
        return history
    try:
        scope = MemoryScope.reality_scope(str(ctx.user_id), ctx.char_id)
        turns = list(dict.fromkeys(m["_turn_id"] for m in history if m.get("_turn_id")))[-64:]
        if not turns or not control._path(scope).exists():
            return history
        # Chat must not wait for a pending reaction write or a recovery.
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(control._path(scope).resolve().as_uri() + "?mode=ro",
                                     uri=True, timeout=0)) as db:
            placeholders = ",".join("?" for _ in turns)
            turns = [r[0] for r in db.execute(
                f"SELECT DISTINCT turn_id FROM bubble_moods WHERE emoji!='' AND turn_id IN ({placeholders})",
                turns)]
        if not turns:
            return history
        marks = {}
        for item in snapshot(scope, turns):
            if item["emoji"]:
                who = "用户" if item["side"] == "assistant" else "角色"
                key = item["turn"], item["side"]
                marks.setdefault(key, []).append(f"〔{who}在第{item['index']+1}段留下 {item['emoji']}〕")
        return [dict(m, content=m["content"] + "".join(marks.get((m.get("_turn_id"), m["role"]), [])))
                for m in history]
    except Exception:
        return history
