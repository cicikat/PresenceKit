"""Scoped, source-backed promises; never grant capabilities from a conversation."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import logging
import re
import time

from core.agent_runtime import self_wake
from core.memory.scope import MemoryScope

LOG = logging.getLogger(__name__)
CHANNELS = {"desktop", "mobile", "qq"}
FLAG = "long_term_commitments"
TERMINAL = {"cancelled", "done", "withdrawn"}
REJECT = re.compile(r"[“”‘’「」『』\"？?]|(?:转述|举例|比如|例如|假设|如果|也许|可能|要不|应该|可以考虑|据说|听说|他说|她说|你说|不是说|别再|不用|不再|不要|并非|不一定|建议|想去|有空|不打算|并不|不想|不会|取消|不需要|算了|改天再说)")
FOLLOW = re.compile(r"^(?:我(?:答应你|保证)[，,：: ]*)?(?:等(?:你)?(?P<event>[^。；;！？!?]{1,32}?)(?:结束|完成|考完|回来|之后|后)[了以再，, ]*)?(?:我(?:会|一定|保证|再)|到时候我)(?:再|会|一定|记得|主动|来|去|到时候)*(?P<action>问问你|问你|跟你确认|找你聊聊|来问你|关心一下你|看看你|跟进一下|再来找你)(?P<detail>[^。；;！？!?]{0,44})$")
WORK = re.compile(r"^我(?:答应你[，,：: ]*|一定会|保证|会)(?:帮你|给你|为你)?(?:整理|完成|写好|做完|做一份|写一份|查好|准备好|准备一份|把.{1,20}(?:写好|做好|整理好))[^。；;！？!?]{1,80}$")
REMINDER = re.compile(r"^(?:请|记得|帮我)?(?:今天|明天|后天|(?:本|下)?周[一二三四五六日天]|[0-9-]{4,10})?\s*(?:上午|下午|中午|晚上)?(?:[零一二三四五六七八九十两0-9]{1,3}点(?:半|[0-9]{1,2}分)?|[0-9]{1,2}:[0-9]{2})提醒我.{1,64}$")
TOPIC = re.compile(r"^(?:我们|这(?:本|个|部|篇)|上次|下次|今天|《|先读|读到|看到|聊到).{0,68}?(?:下次|以后|明天)(?:我们)?(?:再|从.{1,15})?(?:接着|继续)(?:读|看|聊|讨论|讲|说|往下读).{0,25}$")
SPLIT = re.compile(r"[。！!；;\n]+|[，,](?=我(?:答应你|一定会|会|保证)(?:帮你|为你|整理|完成|写|做|准备))")
MAX_WAITING = 128
EVENT_NAME = r"[一-鿿A-Za-z0-9]{2,16}"
FINISHED = re.compile(rf"^(?:我(?:的)?)?(?P<label>{EVENT_NAME}?)(?:已经|刚刚|刚)?(?:结束|完成|完)(?:了|啦)[。！!]*$")
WHEN = re.compile(r"^(?:(?:本|下)?周[一二三四五六日天]|今天|明天|后天|[0-9]{1,2}月[0-9]{1,2}日)(?:的)?")


def event_label(clause):
    match = FOLLOW.fullmatch(clause)
    label = WHEN.sub("", match["event"] or "") if match else ""
    if not re.fullmatch(EVENT_NAME, label) or re.search(r"你|我|他|她|说|不|没|别|请|让|提醒|取消|如果|可能|或者", label):
        return ""
    return label


def completed_event(text):
    match = FINISHED.fullmatch(text.strip())
    return match["label"] if match else ""


def enabled(uid, char_id):
    from core.config_loader import get_config
    from core.feature_flag_scope import flag_enabled_for_character
    from core.owner_config import configured_owner_id
    if not uid or not char_id or str(uid) != configured_owner_id():
        return False
    cfg = get_config() or {}
    return flag_enabled_for_character(cfg, FLAG, char_id=char_id,
        global_enabled=(cfg.get(FLAG) or {}).get("enabled") is True)


def eligible(uid, char_id):
    try:
        return enabled(uid, char_id)
    except Exception:
        LOG.warning("Commitment eligibility unavailable", exc_info=False)
        return False


def classify(actor, text):
    """Only anchored affirmative language. Quotes and hypothetical messages fail closed."""
    if not isinstance(text, str) or not text.strip() or len(text) > 1200 or REJECT.search(text):
        return []
    found = []
    for sentence in SPLIT.split(text.strip()):
        sentence = sentence.strip()
        if not sentence or len(sentence) > 110:
            continue
        if actor == "user" and TOPIC.fullmatch(sentence):
            kind = "topic"
        elif actor == "user" and REMINDER.fullmatch(sentence):
            kind = "reminder"
        elif actor == "assistant" and FOLLOW.fullmatch(sentence):
            kind = "followup"
        elif actor == "assistant" and WORK.fullmatch(sentence):
            kind = "work"
        else:
            continue
        if (kind, sentence) not in found:
            found.append((kind, sentence))
    return found[:4]


def source_event(uid, char_id, event_id):
    from core.memory.event_query import get_event
    from core.conversation_recovery import hidden
    scope = MemoryScope.reality_scope(uid, char_id)
    if hidden(scope, event_id.rsplit(":", 1)[0]):
        return None
    row = get_event(scope, event_id)
    if not row or row["tombstoned"] or row.get("truncated_fields") or row.get("asr_low_confidence"):
        return None
    actor = row["actor"]
    if (not (row["source"] == "user_chat" or row["source"] == row["channel"] == "qq")
            or row["channel"] not in CHANNELS
            or actor not in ("user", "assistant") or row["kind"] != actor + "_message"
            or row["realm"] != "reality" or row["char_id"] != char_id or row["uid"] != uid
            or not row["turn_id"] or row["event_id"] != f"{row['turn_id']}:{actor}"):
        return None
    return row


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


@contextmanager
def transaction(uid, char_id):
    """Share the existing goal/pin lock and owner file. Never replace corrupt state."""
    from core.safe_write import safe_write_json
    path = self_wake._store_path(uid, char_id)
    with self_wake._lock_for(path):
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            state = {"pins": [], "idempotency": {}}
        if not isinstance(state, dict):
            raise ValueError("invalid wake store")
        before = json.dumps(state, ensure_ascii=False)
        yield state
        if json.dumps(state, ensure_ascii=False) != before:
            path.parent.mkdir(parents=True, exist_ok=True)
            if not safe_write_json(path, state):
                raise OSError("commitment update failed")


def read_clause(uid, char_id, item):
    ev = source_event(uid, char_id, item["source_id"])
    if ev and ev["actor"] == item["actor"]:
        for kind, clause in classify(ev["actor"], ev["visible_text"]):
            if kind == item["kind"] and digest(clause) == item["fingerprint"]:
                return clause
    return ""


def _add(state, ev, proof):
    items = state.setdefault("commitments", {})
    for kind, clause in classify(ev["actor"], ev["visible_text"]):
        key = digest(json.dumps([ev["event_id"], kind, clause], ensure_ascii=False))[:24]
        if key in items:
            continue
        match = FOLLOW.fullmatch(clause) if kind == "followup" else None
        status = ("pending" if kind == "topic" else "waiting" if match and match["event"]
                  else "needs_confirmation")
        item = dict(id=key, source_id=ev["event_id"], source_channel=ev["channel"],
            actor=ev["actor"], kind=kind, fingerprint=digest(clause), source_proof=proof,
            status=status, revision=1, created_at=ev["occurred_at"], updated_at=time.time(),
            next_check=None, last_reason="recorded", changes=[], delivery=None)
        from core.agent_runtime.commitment_links import associate
        if associate(state, item, ev, clause):
            items[key] = item


def stage(uid, char_id, turn_id, channel, actor):
    """Only new committed private chat turns can register a source. No history import."""
    if not turn_id or channel not in CHANNELS or not eligible(uid, char_id):
        return
    ev = source_event(uid, char_id, f"{turn_id}:{actor}")
    if not ev or ev["channel"] != channel or not classify(actor, ev["visible_text"]):
        return
    with transaction(uid, char_id) as state:
        if not eligible(uid, char_id):
            return
        if actor == "user":
            _add(state, ev, "owner_ingress")
        elif actor == "assistant":
            if any(item["source_id"] == ev["event_id"]
                   for item in state.get("commitments", {}).values()):
                return
            pending = state.setdefault("commitment_pending", {})
            pending.setdefault(turn_id, digest(ev["visible_text"]))
            while len(pending) > MAX_WAITING:
                pending.pop(next(iter(pending)))


def accept(uid, char_id, ids, proof):
    if proof not in {"verified_reply", "scoped_client_receipt"} or not eligible(uid, char_id):
        return
    waiting = self_wake._load_store(uid, char_id).get("commitment_pending", {})
    for turn_id in set(ids) & waiting.keys():
        row = source_event(uid, char_id, f"{turn_id}:assistant")
        if not row or digest(row["visible_text"]) != waiting[turn_id]:
            continue
        with transaction(uid, char_id) as state:
            pending = state.get("commitment_pending", {})
            if pending.get(turn_id) != waiting[turn_id] or not eligible(uid, char_id):
                continue
            _add(state, row, proof)
            del pending[turn_id]


def accept_reply(uid, char_id, reply_context):
    if not eligible(uid, char_id):
        return
    from core.reply_context import VERIFIED
    ctx = reply_context or {}
    if ctx.get("verification_status") == VERIFIED and ctx.get("author") == "assistant":
        previous = ctx.get("_source_turn_id")
        if previous and ctx.get("message_id") == f"{previous}:assistant":
            accept(uid, char_id, [previous], "verified_reply")
            from core.agent_runtime.commitment_execution import confirm_delivery
            confirm_delivery(uid, char_id, previous)
            from core.agent_runtime.commitment_links import confirm_share
            confirm_share(uid, char_id, previous)


def on_turn(uid, char_id, turn_id, channel, user_text, assistant_text, reply_context):
    if reply_context:
        accept_reply(uid, char_id, reply_context)
    if user_text and completed_event(user_text) and eligible(uid, char_id):
        from core.agent_runtime.commitment_execution import signal
        signal(uid, char_id, turn_id, channel, assistant_text)
    for actor, text in (("user", user_text), ("assistant", assistant_text)):
        if classify(actor, text):
            stage(uid, char_id, turn_id, channel, actor)


async def observe(callback, *args):
    """Signal loss cannot turn successful chat delivery into an outward retry."""
    import asyncio
    try:
        await asyncio.to_thread(callback, *args)
    except Exception:
        LOG.warning("Commitment evidence unavailable; no automatic retry", exc_info=False)


def observation(uid, char_id):
    """No IDs for actors, devices, turns, files or tasks; no conversation text."""
    from core.agent_runtime.commitment_links import projection
    state = self_wake._load_store(uid, char_id)
    items = state.get("commitments", {})
    rows = []
    for raw in sorted(items.values(), key=lambda x: x.get("updated_at", 0), reverse=True)[:25]:
        item = raw
        try:
            if not read_clause(uid, char_id, raw):
                item = dict(raw, status="withdrawn", next_check=None, last_reason="source_unavailable")
            else:
                item = projection(uid, char_id, raw, read_only=True)
        except Exception:
            item = dict(raw, status="needs_confirmation", last_reason="evidence_unavailable")
        rows.append({
            "ref": item["id"][:8], "kind": item["kind"], "source_channel": item["source_channel"],
            "source_proof": item["source_proof"], "status": item["status"], "revision": item["revision"],
            "last_reason": item["last_reason"], "next_check": item.get("next_check"),
            "receipt": bool(item.get("receipt")), "task_receipt": bool(item.get("task_receipt")),
            "changes": [{k: change[k] for k in ("at", "revision", "reason")}
                        for change in item.get("changes", [])[-3:]],
        })
    return {"char_id": char_id, "enabled": eligible(uid, char_id), "count": len(items),
            "pending_proof": len(state.get("commitment_pending", {})), "items": rows}
