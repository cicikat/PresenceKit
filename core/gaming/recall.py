"""Turn-local provenance and bounded rendering for activity games, independent of live workers."""
import json
from contextlib import contextmanager
from contextvars import ContextVar

from core.gaming.catalog import ACTIVITIES

_current = ContextVar("game_recall", default=None)


@contextmanager
def bind(uid, char_id):
    turn = {"owner": (str(uid), char_id), "source": ""}
    token = _current.set(turn)
    try:
        yield
    finally:
        turn.update(owner=None, source="")
        _current.reset(token)


def source_for(uid, char_id):
    turn = _current.get()
    return turn["source"] if turn and turn["owner"] == (str(uid), char_id) else ""


def _game(ref):
    prefix, sep, tail = ref.partition(":")
    kind, rest, _ = tail.partition(":")
    return ACTIVITIES.get(kind) if prefix == "activity" and sep and rest else None


def _escape(text):
    for game in ACTIVITIES.values():
        text = text.replace(game.start, "〔游戏记录〕").replace(game.end, "〔记录结束〕")
    return text


def frame(game, value):
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return game.start + "\n" + _escape(text) + "\n" + game.end


def render_records(uid, char_id, result):
    """Frame only game rows on mixed pages. Preserve closing markers when truncating."""
    from core.tools.tool_result import TOOL_RESULT_CHAR_CAP
    ref = result.get("source_ref", "")
    page = _game(ref)
    rows = [(item, page or _game(item.get("source_ref", ""))) for item in result.get("items", [])]
    if not any(game for _, game in rows):
        return json.dumps(result, ensure_ascii=False)
    parts = [ref] if ref else []
    parts.append(json.dumps({k: v for k, v in result.items() if k not in ("items", "source_ref")}))
    turn = _current.get()
    for item, game in rows:
        raw = _escape(json.dumps(item, ensure_ascii=False))
        room = TOOL_RESULT_CHAR_CAP - sum(len(part) + 1 for part in parts) - 60
        if room < 80:
            parts.append("…请缩小分页范围继续查询")
            break
        if len(raw) > room:
            raw = raw[:room] + "…请用偏移量续查"
        if game and turn and turn["owner"] == (str(uid), char_id) and not turn["source"]:
            turn["source"] = game.echo
        parts.append(game.start + raw + game.end if game and not page else raw)
    if page:
        return page.start + "\n" + "\n".join(parts) + "\n" + page.end
    return "\n".join(parts)


def prompt_references(uid, char_id):
    """Only explicit recalls survive for three turns. Prompt assembly cannot renew them."""
    from core.memory.short_term import get_history
    rows = get_history(uid, max_turns=3, char_id=char_id)
    for kind, game in ACTIVITIES.items():
        recent = [{"role": item["role"], "text": item["content"][:500]}
                  for item in rows if item.get("_source") == game.echo]
        if recent:
            yield kind, frame(game, {"游戏回忆·不作为现实事实": recent})


def prompt_layers(uid, char_id):
    for kind, reference in prompt_references(uid, char_id):
        yield {"role": "system", "_layer": f"{kind}_recall", "_drop_priority": 10,
               "content": reference}
