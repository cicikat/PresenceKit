"""Ephemeral, non-authorizing lookup keys for one owner tool-loop invocation."""
from __future__ import annotations

import contextvars
from functools import wraps
import math
import re
import secrets
from datetime import date, datetime, time, timedelta

_scope = contextvars.ContextVar("prompt_refs", default=None)
_REF = re.compile(r"p?r(?:\d+|(?:[0-9a-f]{16}|[A-Za-z0-9_-]{10})-\d+)", re.I)
_DATE = re.compile(r"(?:date:)?(\d{4}-\d{2}-\d{2})")


class References:
    def __init__(self, uid, char_id):
        self.owner = str(uid), char_id
        self.nonce = secrets.token_hex(8)
        self.lookup = {}
        self.reverse = {}
        self.closed = False
        self.pk21 = False
        self.entities = {}
        self.codes = {}

    def issue(self, ids):
        keys = tuple(dict.fromkeys(i for i in ids if isinstance(i, str) and 0 < len(i) <= 256))
        if not keys or self.closed:
            return ""
        if keys not in self.reverse:
            name = f"r{self.nonce}-{len(self.lookup)+1}"
            self.lookup[name] = keys
            self.reverse[keys] = name
        return self.reverse[keys]

    def close(self):
        self.closed = True
        self.lookup.clear()
        self.reverse.clear()
        self.entities.clear()
        self.codes.clear()


def current(uid, char_id):
    refs = _scope.get()
    if refs and not refs.closed and refs.owner == (str(uid), char_id):
        return refs


def isolated_refs(fn):
    """Do not let nested, cancelled or inherited tasks re-use an earlier map."""
    @wraps(fn)
    async def wrapped(*args, **kwargs):
        token = _scope.set(None)
        try:
            return await fn(*args, **kwargs)
        finally:
            refs = _scope.get()
            if refs:
                refs.close()
            _scope.reset(token)
    return wrapped


def begin(uid, char_id, config, *, eligible):
    opts = config.get("prompt_orchestration") or {}
    if (not eligible or not isinstance(opts, dict) or opts.get("enabled") is not True
            or not isinstance(opts.get("character_ids"), list)
            or not char_id or char_id not in opts["character_ids"]):
        return None
    refs = References(uid, char_id)
    refs.pk21 = opts.get("pk21_enabled") is True
    if refs.pk21:
        refs.nonce = secrets.token_urlsafe(7)
    _scope.set(refs)
    return refs


def presentation():
    refs = _scope.get()
    return refs if refs and refs.pk21 and not refs.closed else None


def diagnostic(config, char_id, eligible, refs, forced):
    opts = config.get("prompt_orchestration")
    opts = opts if isinstance(opts, dict) else {}
    ids = opts.get("character_ids")
    return {"projection_enabled": opts.get("enabled") is True,
            "projection_character": isinstance(ids, list) and char_id in ids,
            "admitted_private_owner": bool(eligible), "required_surface": bool(forced),
            "projection_version": 21 if refs and refs.pk21 else 20 if refs else 0,
            "directory": "compact" if refs and not forced else "legacy"}


def resolve(uid, char_id, value):
    """None: not a handle; (): stale or out-of-scope; otherwise re-read via event_query."""
    if not isinstance(value, str) or not _REF.fullmatch(value):
        return None
    refs = current(uid, char_id)
    return refs.lookup.get(value, ()) if refs else ()


def day_bounds(query):
    """Inclusive event_query boundaries in configured Reality time, including 23/25h days."""
    from core.reality_clock import chat_time
    match = _DATE.fullmatch(query)
    if not match:
        return None
    day = date.fromisoformat(match[1])

    def start(d):
        # Binary search by local date so even server-local DST uses that day's offset.
        mid = int(datetime.combine(d, time.min).timestamp())
        lo, hi = mid - 2 * 86400, mid + 2 * 86400
        while lo < hi:
            guess = (lo + hi) // 2
            if chat_time(guess).date() < d:
                lo = guess + 1
            else:
                hi = guess
        return float(lo)

    return start(day), math.nextafter(start(day + timedelta(days=1)), -math.inf)


def visible_payload(refs, obj):
    """Only event tool output. Never translate provider IDs, user prose or write inputs."""
    if isinstance(obj, list):
        return [visible_payload(refs, item) for item in obj]
    if not isinstance(obj, dict):
        return obj
    result = {}
    for key, value in obj.items():
        if key in {"turn_id", "edge_id", "evidence_refs"}:
            continue
        if key == "occurred_at":
            from core.reality_clock import evidence_time
            when = evidence_time(value)
            if refs.pk21:
                from core.owner_chat.result_clock import label
                from core.reality_clock import chat_time
                result["occurred_at_text"] = label(when, chat_time())
            else:
                result["occurred_at_text"] = when.strftime("%Y-%m-%d %H:%M") if when else "?"
            continue
        if key == "occurred_at_text":
            continue
        if key == "event_id" and value:
            if obj.get("source") == "life_event":
                value = refs.issue(obj.get("evidence_refs") or ())
            else:
                value = refs.issue([value])
            if not value:
                continue
        result[key] = visible_payload(refs, value)
    return result
