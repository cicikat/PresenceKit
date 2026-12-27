"""Bounded, read-only inputs shared by the two Minecraft model routes."""
import json
import logging

from core.activity import transcript

logger = logging.getLogger(__name__)
START = "【MC游戏内发生的】"
END = "【MC游戏内结束】"


def frame(value):
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return START + "\n" + text.replace(START, "〔游戏记录〕").replace(END, "〔记录结束〕") + "\n" + END


def recent_dialogue(char_id, uid, sid, older=(), *, rounds=6):
    # One contiguous window across reconnects. Deduplicate by event identity,
    # never by text (a player may intentionally repeat a question).
    rows = transcript.load_recent(char_id, uid, "minecraft", sid, limit=rounds * 2)
    seen, history = set(), []
    for entry in reversed([*older, *rows]):
        identity = (entry.get("ts"), entry.get("type"), entry.get("text"))
        if identity in seen or not entry.get("text"):
            continue
        seen.add(identity)
        history.append({k: entry[k] for k in ("ts", "type", "text", "proactive") if k in entry})
        if len(history) >= rounds * 2:
            break
    return history[::-1]


def live_facts(snapshot, fast):
    # A command receipt is newer than the heartbeat it was based on.
    current = snapshot.get("current")
    result = fast and fast.get("receipt")
    if result:
        # Prefer a newer heartbeat for this action over the acceptance snapshot.
        latest = next((r for r in reversed(snapshot.get("receipts", []))
                       if result.get("command_id") and r.get("command_id") == result["command_id"]), None)
        if latest and result.get("status") == "running":
            result = latest
            fast = {**fast, "receipt": result}
    if result and not (current and result.get("status") == "running"
                       and current.get("command_id") == result.get("command_id")):
        current = ({"action": fast["action"], "command_id": result.get("command_id")}
                   if result.get("status") == "running" else None)
    seen, history = set(), []
    for entry in (current, result):
        if entry:
            seen.add(entry.get("command_id"))
    for entry in reversed(snapshot.get("receipts", [])):
        if entry.get("action") == "say" or entry.get("command_id") in seen:
            continue
        seen.add(entry.get("command_id"))
        history.append(entry)
        if len(history) == 3:
            break
    return {"game": {k:v for k,v in (snapshot.get("game") or {}).items() if k != "expedition"}, "current": current, "recent_results": history[::-1],
            "decision": {k: v for k, v in (fast or {}).items() if k != "revision"}}


async def reality_memory(uid, char_id, name, text):
    from core.memory import episodic_memory, user_identity
    parts = []
    try:
        parts.append((await user_identity.format_for_prompt(uid, char_id=char_id))[:900])
    except Exception:
        logger.debug("Minecraft identity read unavailable", exc_info=True)
    try:
        if text:
            episodes = episodic_memory.retrieve(uid, topic=text, top_k=2, char_id=char_id,
                                                char_name=name, allow_strengthen=False)
            parts.append(episodic_memory.format_for_prompt(episodes, char_name=name)[:1000])
    except Exception:
        logger.debug("Minecraft episodic read unavailable", exc_info=True)
    return "\n".join(part for part in parts if part)
