"""History-only topic excerpts. All boundaries originate at user-message capture."""
from __future__ import annotations

import re
import unicodedata

from core.reality_clock import evidence_time

MAX_QUOTES = 2
MAX_QUOTE = 96
_END = re.compile(r"""(?:[。！？!?]+|(?<!\.)\.(?=\s|$)|\n)[」』”’"')）】]*""")


def _sentence_prefix(raw: str) -> str:
    body = raw.strip()
    if len(body) > MAX_QUOTE:
        cut = max((m.end() for m in _END.finditer(body[:MAX_QUOTE + 1]) if m.end() <= MAX_QUOTE), default=0)
        body = body[:cut].strip()
    return " ".join(body.split())


def _key(text):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", str(text or "")).casefold())


def _read(thread):
    """Unversioned [end, time] pairs may start mid-sentence: omit rather than guessing."""
    summary = thread.get("summary") or ""
    ends = thread.get("excerpt_ends")
    if not isinstance(summary, str) or not isinstance(ends, list) or len(ends) > MAX_QUOTES:
        return []
    rows = []
    start = 0
    for row in ends:
        if not isinstance(row, list) or len(row) != 3:
            return []
        end, ts, ref = row
        if (type(end) is not int or not start < end <= len(summary) or end - start > MAX_QUOTE
                or not isinstance(ref, str) or not ref.strip()):
            return []
        rows.append((summary[start:end], ts, ref))
        start = end + 1
    return rows if start == len(summary) + 1 else []


def append_excerpt(thread, message):
    text = _sentence_prefix(message.text)
    if not text or not message.message_id or not evidence_time(message.ts):
        return
    rows = [r for r in _read(thread) if _key(r[0]) != _key(text)]
    rows = (rows + [(text, message.ts, message.message_id)])[-MAX_QUOTES:]
    summary, ends = "", []
    for quote, ts, ref in rows:
        summary += ("；" if summary else "") + quote
        ends.append([len(summary), ts, ref])
    thread.update(summary=summary, excerpt_ends=ends)


class TopicAnchor(str):
    """Carry verified quote boundaries through the builder, never parse legacy prose."""

    def __new__(cls, value, rows=()):
        instance = super().__new__(cls, value)
        instance.rows = tuple(rows)
        return instance


def project(rows, covered=(), covered_ids=()):
    occupied = [_key(text) for text in covered if text]
    result = []
    for quote, stamp, source in rows:
        key = _key(quote)
        if not key or source in covered_ids or any(key in body for body in occupied):
            continue
        result.append((quote, stamp, source))
        occupied.append(key)
    if not result:
        return ""
    text = "\n".join(f"[{stamp} · 用户消息] {quote}" for quote, stamp, _ in result)
    return TopicAnchor(text, result)


def build_anchor(thread, covered, covered_ids, scope=None):
    rows = []
    times = {}
    for quote, ts, ref in _read(thread):
        when = evidence_time(ts)
        if when and ref in thread.get("evidence_refs", ()):
            rows.append((quote, when.strftime("%Y-%m-%d"), ref))
            times[ref] = ts
    anchor = project(rows, covered, covered_ids)
    if not anchor or scope is None:
        return anchor
    from core.memory.event_query import get_event
    verified = []
    for quote, stamp, ref in anchor.rows:
        source = get_event(scope, ref, busy_timeout_ms=100) or {}
        if (source.get("actor") == "user" and source.get("occurred_at") == times[ref]
                and _sentence_prefix(source.get("memory_text") or "") == quote):
            verified.append((quote, stamp, ref))
    return project(verified)
