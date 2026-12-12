"""Numeric, context-local owner turn metrics. No prompts, IDs or new storage."""
from contextvars import ContextVar
import json
import logging
import time

_current = ContextVar("owner_timing", default=None)
logger = logging.getLogger(__name__)


def begin(start):
    row = dict(wait_ms=round(1000 * (time.monotonic() - start)), attempts=0, measured=0,
               input_tokens=0, paired_input=0, cached=0, attempt_ms=0, first_push_ms=None)
    return _current.set((start, row))


def first_push():
    state = _current.get()
    if state and state[1]["first_push_ms"] is None:
        state[1]["first_push_ms"] = round(1000 * (time.monotonic() - state[0]))


def record_attempt(duration_ms, prompt_cache):
    state = _current.get()
    if not state:
        return
    row = state[1]
    row["attempts"] += 1
    row["attempt_ms"] += duration_ms
    usage = prompt_cache or {}
    incoming = usage.get("input_tokens")
    if type(incoming) is int and incoming >= 0:
        row["measured"] += 1
        row["input_tokens"] += incoming
        cached = usage.get("cached_input_tokens")
        if type(cached) is int and 0 <= cached <= incoming:
            row["paired_input"] += incoming
            row["cached"] += cached


def finish(token, channel, stage, prepared, generated):
    start, row = _current.get()
    _current.reset(token)
    row.update(total_ms=round(1000 * (time.monotonic() - start)), stage=stage,
               channel=channel if channel in ("desktop", "mobile", "qq") else "other")
    for key, obj, attr in (("ctx_ms", prepared, "_t_ctx"), ("probe_ms", prepared, "_t_probe"),
                           ("prompt_ms", generated, "_t_prompt")):
        value = getattr(obj, attr, None)
        if isinstance(value, (int, float)):
            row[key] = round(1000 * value)
    if not row["measured"]:
        row["input_tokens"] = None
    logger.info("[owner_chat/baseline] %s", json.dumps(row, separators=(",", ":")))
