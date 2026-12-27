"""Bounded, post-delivery decisions. No chat, tool or notification dispatch."""
import asyncio
import time
from collections import OrderedDict

from core import chat_voice as voice, chat_moods as moods
from core.memory import event_query
from core.memory.scope import MemoryScope

_latest = OrderedDict()
_last_sent = OrderedDict()


def remember(cache, key, value):
    cache[key] = value
    cache.move_to_end(key)
    if len(cache) > 256:
        cache.popitem(last=False)


def recent(scope, turn):
    window = event_query.window(scope, turn + ":assistant", before=7, after=1,
                                messages_only=True, busy_timeout_ms=40)
    if not window or window["after"]:
        return []
    ids = [r["turn_id"] for r in window["before"] + [window["event"]]
           if r["channel"] in ("mobile", "desktop")]
    return moods.snapshot(scope, ids)


def packet(rows, turn):
    context = {}
    candidates = {}
    for i, row in enumerate(rows[-16:]):
        key = f"m{i}"
        context[key] = [row["side"], row["text"][:300], row["emoji"]]
        if row["side"] == "user" and not row["emoji"]:
            candidates[key] = row
    questions = {}
    if candidates and voice.enabled("character"):
        questions = {
            "want": voice.choice("结合交流习惯和最近反应，是否愿意另留一个表情？避免机械重复。",
                                 {"yes": "愿意", "no": "无需"}),
            "target": voice.choice("只针对本人刚说的话，不点转述、引用或任务。",
                                   {k: k for k in list(candidates)[-3:]}),
            "face": voice.choice("哪个表情符合此刻语境和角色？",
                                 {f"e{i}": f for i, f in enumerate(moods.PALETTE[:18])}),
        }
    if voice.enabled("stance"):
        from core.voice_stance import questions as stance_questions
        questions.update(stance_questions(context))
    if voice.enabled("preference") and voice.enabled("history"):
        current = {f"m{i}": f"m{i}" for i, r in enumerate(rows[-16:])
                   if r["turn"] == turn and r["side"] == "user"}
        if current:
            questions["correction"] = voice.choice(
                "用户本人哪句话明确否定了此前推断的交谈方式偏好？引用、事实更正、临时任务要求均不选。", current)
    return context, candidates, questions


async def run(scope, turn, guard, stamp):
    from core import character_loader
    cid = scope.character_id
    def current():
        return (_latest.get(scope) == stamp and time.monotonic() - stamp < 10
                and (not guard or not guard()) and voice.enabled("judge")
                and character_loader._active_character_id() in (None, cid))
    try:
        if not current():
            return
        rows = await asyncio.to_thread(recent, scope, turn)
        if not rows or not any(r["side"] == "assistant" and r["turn"] == turn for r in rows):
            return
        context, candidates, questions = packet(rows, turn)
        if not questions:
            return
        card = await asyncio.to_thread(character_loader.load, cid)
        state = {"messages": context, "personality": str(card.personality or "")[:240]}

        async def consume(answers, status):
            if not current() or rows != await asyncio.to_thread(recent, scope, turn) or not current():
                status.update(dict.fromkeys(questions, "expired"))
                return
            if status.get("correction") == "valid" and answers.get("correction"):
                from core.voice_preference import correct
                source = rows[-16:][int(answers["correction"][1:])]
                reset = await asyncio.to_thread(correct, scope, source)
                status["correction"] = "applied" if reset else "expired"
            if "stance" in questions:
                from core.voice_stance import save
                await asyncio.to_thread(save, scope, rows, answers, status)
            selected = candidates.get(answers.get("target"))
            if (not current() or not selected or answers.get("want") != "yes" or not voice.enabled("character")
                    or any(status.get(k) != "valid" for k in ("want", "target", "face"))):
                return
            if time.monotonic() - _last_sent.get(scope, -100) < 20:
                status["want"] = "rate_limited"
                return
            emoji = questions["face"].criteria[answers["face"]]
            await moods.commit(scope, dict(turn=selected["turn"], anchor=selected["anchor"],
                version=selected["version"], op="character-" + turn, emoji=emoji), character=True)
            remember(_last_sent, scope, time.monotonic())
            status["face"] = "applied"

        await voice.evaluate(cid, state, questions, consume)
    except Exception:
        # A missing card, expired session or unavailable event cannot authorize a reaction.
        return


def after_reply(uid, cid, turn, guard):
    try:
        scope = MemoryScope.reality_scope(str(uid), cid)
        stamp = time.monotonic()
        remember(_latest, scope, stamp)
        voice.schedule(lambda: run(scope, turn, guard, stamp))
    except Exception:
        return
