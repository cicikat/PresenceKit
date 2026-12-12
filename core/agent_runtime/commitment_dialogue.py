"""Narrow owner-only dialogue over existing Reality sources, never over model output."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import re
import time
from zoneinfo import ZoneInfo

from core.agent_runtime import commitments as c, self_wake

QUERY = re.compile(r"(?:你(?:上次|之前)?答应(?:过|了)?我什么|(?:我们)?还有什么没做完|(?:查看|列出|还有哪些)(?:我的|我们的)?(?:约定|承诺|未完事项)|上次读到哪[里儿]?|约定进度)")
CANCEL = re.compile(rf"({c.EVENT_NAME})?(?:不用(?:再)?问了|不用了|不用跟进了|算了|取消了|记错了)|取消(?:约定|承诺|跟进|读书续接)")
MOVE = re.compile(rf"({c.EVENT_NAME})(?:改期?到|推迟到|延后到|改成)(.{{1,25}})")
CLOSE = re.compile(r"这本书(?:已经)?(?:读完了|看完了)|这个话题聊完了")
KEY = re.compile(r"^(.*?)\s*#([a-f0-9]{8})(?:v(\d{1,8}))?$")
READING = re.compile(r"读到|这本书|接着读|继续读|第.{1,5}章|《[^》]+》")
LABELS = {"awaiting_share": "工作已完成，尚无分享回执", "pending": "待履行", "waiting": "等待条件", "needs_confirmation": "需要确认",
          "done": "已履行", "cancelled": "已取消", "awaiting_ack": "尚无送达回执",
          "unknown": "发送结果不明，暂不重试", "withdrawn": "已撤回"}


def transition(state, item, status, reason, **fields):
    """Invalidate old wake revisions under the same state lock as the update."""
    for pin in state.get("pins", []):
        if ((pin.get("commitment_link") or {}).get("id") == item["id"]
                and pin["commitment_link"]["revision"] <= item["revision"]
                and pin["status"] in ("scheduled", "in_flight")):
            pin.update(status="cancelled", revision=pin["revision"] + 1, updated_at=time.time())
    version = item["revision"] + 1
    now = time.time()
    item.update(revision=version, last_reason=reason, status=status, updated_at=now, next_check=None)
    item.update(fields)
    item["changes"] = (item["changes"] + [dict(at=now, reason=reason, revision=version)])[-12:]


def visible(uid, char_id, *, topics=False):
    if not c.eligible(uid, char_id):
        return []
    state = self_wake._load_store(uid, char_id)
    result = []
    for item in reversed(list(state.get("commitments", {}).values())):
        if item["status"] == "withdrawn" or topics and item["kind"] != "topic":
            continue
        clause = c.read_clause(uid, char_id, item)
        if clause:
            from core.agent_runtime.commitment_links import projection
            result.append((projection(uid, char_id, item), clause))
    return result


def topic_anchor(uid, char_id, content, thread_state):
    """Return one related source to the existing thread anchor, not a new layer."""
    if not READING.search(content) or not c.eligible(uid, char_id):
        return ""
    current = (thread_state.get("active_thread") or {}).get("thread_id")
    index = thread_state.get("message_thread_index") or {}
    titles = re.findall("《[^》]+》", content)
    matches = []
    for item, clause in visible(uid, char_id, topics=True):
        if item["status"] in c.TERMINAL or not READING.search(clause):
            continue
        if titles and not any(title in clause for title in titles):
            continue
        same = bool(current and current == index.get(item["source_id"]))
        if same or titles:
            matches.append((same, clause))
    candidates = [clause for same, clause in matches if same] or [x[1] for x in matches]
    return "\n待续话题（用户原话）：" + candidates[0] if len(candidates) == 1 else ""


def local_date(uid, char_id, value):
    from core.autonomy.store import load
    name = load(uid, char_id)["config"]["schedule"]["timezone"]
    zone = None if name == "local" else ZoneInfo(name)
    now = datetime.fromtimestamp(time.time(), zone)
    if re.fullmatch(r"(?:下周|本周|周)[一二三四五六日天]", value):
        day = "一二三四五六日".index(value[-1].replace("天", "日"))
        offset = day - now.weekday() + (7 if value.startswith("下周") else 0)
        if offset <= 0:
            raise ValueError("ambiguous_week")
        return (now + timedelta(days=offset)).date().isoformat()
    date = datetime.strptime(value, "%Y-%m-%d").date()
    if date <= now.date():
        raise ValueError("ambiguous_date")
    return date.isoformat()


def change(uid, char_id, key, revision, action, date=None):
    with c.transaction(uid, char_id) as state:
        item = state.get("commitments", {}).get(key)
        if not c.eligible(uid, char_id) or not item or not c.read_clause(uid, char_id, item):
            return "这条约定的来源已不可用。"
        if item["revision"] != revision or item["status"] in c.TERMINAL:
            return "这件事的进度已变，请先查看约定。"
        if item.get("schedule_id"):
            return "这件事由原提醒管理，请直接修改或取消原提醒。"
        if action == "cancel":
            transition(state, item, "cancelled", "owner_cancelled")
            extra = "原目标未取消。" if item.get("goal_id") else ""
            return "已取消这条约定，不再跟进。" + extra
        if action == "finish" and item["kind"] == "topic":
            transition(state, item, "done", "owner_closed")
            return "这段已读完，续接到这里结束。"
        if action == "move" and date and item["kind"] in ("topic", "followup") and not item["delivery"]:
            transition(state, item, "waiting", "owner_rescheduled", event_date=date, signal_id=None)
            when = "，等你说结束后再跟进" if item["kind"] == "followup" else ""
            return f"已改到 {date}{when}。"
        return "这件事现在不能直接改期，请先确认进度。"


def describe(item, clause):
    date = f"，已改到 {item['event_date']}" if item.get("event_date") else ""
    return f"#{item['id'][:8]}v{item['revision']} 「{clause}」{LABELS[item['status']]}{date}"


def handle(uid, char_id, text):
    text = text.strip().rstrip("。？！?!").strip()
    code, version = "", None
    if key := KEY.fullmatch(text):
        text, code, version = key.groups()
    query, cancel, move, finish = (p.fullmatch(text) for p in (QUERY, CANCEL, MOVE, CLOSE))
    if text in {"算了", "不用了", "取消了", "记错了"} and not code:
        return None
    if not any((query, cancel, move, finish)) or not c.eligible(uid, char_id):
        return None
    candidates = [(i, s) for i, s in visible(uid, char_id)
                  if not code or i["id"].startswith(code)]
    if query:
        if "答应" in text:
            candidates = [(i, s) for i, s in candidates if i["actor"] == "assistant"]
        if "读到" in text:
            candidates = [(i, s) for i, s in candidates if i["kind"] == "topic"]
        if "没做完" in text:
            candidates = [(i, s) for i, s in candidates if i["status"] not in c.TERMINAL]
        if not candidates and "答应" in text and self_wake._load_store(uid, char_id).get("commitment_pending"):
            return "请引用我当时的回复再问，我会按原话核对。"
        return "\n".join(describe(i, s) for i, s in candidates[:10]) or "没有查到可核对的约定。"
    candidates = [(i, s) for i, s in candidates if i["status"] not in c.TERMINAL]
    if move and move[1] not in ("这本书", "约定", "跟进"):
        candidates = [(i, s) for i, s in candidates if c.event_label(s) == move[1]]
    elif cancel and cancel[1] and cancel[1] not in ("这个", "那个", "约定", "承诺", "这本书"):
        candidates = [(i, s) for i, s in candidates if c.event_label(s) == cancel[1]]
    elif "问了" in text or "跟进" in text:
        candidates = [(i, s) for i, s in candidates if i["kind"] == "followup"]
    elif "书" in text or finish:
        candidates = [(i, s) for i, s in candidates if i["kind"] == "topic"]
    if not candidates:
        return "没有可修改的约定。" if code or "约定" in text else None
    if not code and len(candidates) == 1 and candidates[0][0]["kind"] == "topic":
        from core.memory.session_working_memory import SessionWorkingMemory, store_for_scope
        scope = c.MemoryScope.reality_scope(uid, char_id)
        threads = SessionWorkingMemory(store_for_scope(scope)).load_state(
            owner_id=uid, character_id=char_id, session_id=f"reality:{uid}:{char_id}")
        active = (threads.get("active_thread") or {}).get("thread_id")
        if not active or active != threads.get("message_thread_index", {}).get(candidates[0][0]["source_id"]):
            return "你指的是哪一件？请先查看约定，再加上具体编号。"
    if len(candidates) > 1:
        return "你指哪一件？请在原话后加上编号。\n" + "\n".join(describe(*x) for x in candidates[:6])
    item = candidates[0][0]
    date = None
    if move:
        try:
            date = local_date(uid, char_id, move[2])
        except (ValueError, KeyError):
            return "要改到具体哪一天？请写明年、月、日，格式为 YYYY-MM-DD。"
    return change(uid, char_id, item["id"], int(version or item["revision"]),
                  "move" if move else "finish" if finish else "cancel", date)


async def route(uid, char_id, text):
    if not text or len(text) > 100:
        return None
    candidate = text.strip().rstrip("。？！?!").split("#", 1)[0].strip()
    if not any(p.fullmatch(candidate) for p in (QUERY, CANCEL, MOVE, CLOSE)):
        return None
    try:
        return await asyncio.to_thread(handle, uid, char_id, text)
    except Exception:
        c.LOG.warning("Commitment lookup unavailable", exc_info=False)
        return "暂时无法核对约定，请稍后再查。"
