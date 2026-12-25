"""Game records are evidence for a bounded conversation, never Reality facts."""
from contextlib import contextmanager
from contextvars import ContextVar

from core.activity.minecraft_context import frame

_current = ContextVar("minecraft_recall", default=None)


@contextmanager
def bind(uid, char_id):
    turn = {"owner": (str(uid), char_id), "read": False}
    token = _current.set(turn)
    try:
        yield
    finally:
        turn.update(owner=None, read=False)
        _current.reset(token)


def recalled(uid, char_id):
    turn = _current.get()
    return bool(turn and turn["owner"] == (str(uid), char_id) and turn["read"])


def render_records(uid, char_id, result):
    """Keep mixed search results in order and mark only the Minecraft portions."""
    import json
    from core.tools.tool_result import TOOL_RESULT_CHAR_CAP
    source = result.get("source_ref", "")
    items = result.get("items", [])
    def game(item):
        return source.startswith("activity:minecraft:") or item.get("source_ref", "").startswith("activity:minecraft:")

    if not any(game(item) for item in items):
        return json.dumps(result, ensure_ascii=False)
    turn = _current.get()
    if turn and turn["owner"] == (str(uid), char_id):
        turn["read"] = True
    # Keep the closing delimiter even when the dispatcher would truncate a long page.
    from core.activity.minecraft_context import START, END
    parts = []
    if source:
        parts.append(source)
    parts.append(json.dumps({k: v for k, v in result.items() if k not in ("items", "source_ref")}))
    for item in items:
        raw = json.dumps(item, ensure_ascii=False).replace(START, "〔游戏记录〕").replace(END, "〔记录结束〕")
        room = TOOL_RESULT_CHAR_CAP - sum(len(part) + 1 for part in parts) - 60
        if room < 80:
            parts.append("…请缩小分页范围继续查询")
            break
        if len(raw) > room:
            raw = raw[:room] + "…请用偏移量续查"
        parts.append(START + raw + END if game(item) else raw)
    if source:
        # The explicit reference and page metadata belong to the same game.
        return START + "\n" + "\n".join(p.replace(START, "").replace(END, "") for p in parts) + "\n" + END
    return "\n".join(parts)


def prompt_reference(uid, char_id):
    """Only explicit recalls are carried forward. Rebuilding a prompt never renews them."""
    from core.memory.short_term import get_history
    rows = get_history(uid, max_turns=3, char_id=char_id)
    recalled_rows = [{"role": item["role"], "text": item["content"][:500]}
                     for item in rows if item.get("_source") == "minecraft_echo"]
    if not recalled_rows:
        return ""
    return frame({"游戏回忆·不作为现实事实": recalled_rows})
