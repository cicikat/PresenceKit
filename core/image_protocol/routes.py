"""Protocol hints and short-lived, positive-only, in-process capabilities."""
from __future__ import annotations

import hashlib
import re
import threading
import time
from collections import OrderedDict
from urllib.parse import urlsplit

from core import config_loader
from .errors import GenerationError

KINDS = {"auto", "openai_compatible", "chat", "gemini", "async", "venice", "runware"}
TTL = 6 * 3600
_LIMIT = 256
_lock = threading.Lock()
_cache = OrderedDict()
_generation = 0


def hints(preset):
    kind = preset.get("provider_kind") or "auto"
    if kind not in KINDS:
        raise GenerationError("unsupported_protocol")
    model = preset["model"].lower().split("/")[-1]
    native = "imagen" if model.startswith("imagen") else "gemini"
    if kind != "auto":
        return [{"openai_compatible": "images", "gemini": native}.get(kind, kind)]
    url = urlsplit(preset["base_url"])
    if url.hostname == "queue.fal.run":
        return ["async"]
    if (url.hostname == "generativelanguage.googleapis.com" and not url.path.rstrip("/").endswith("/openai")
            or url.path.rstrip("/").endswith("/v1beta") and native == "gemini" and model.startswith("gemini")):
        return [native]
    if native == "imagen":
        return ["imagen", "images"]
    if re.search(r"gemini.*image|nano[-_ ]?banana", model):
        return ["chat", "images"]
    return ["images", "chat"]


def _scope(preset, char_id):
    credential = hashlib.sha256(preset.get("api_key", "").encode()).digest()
    return (str(config_loader.get_config_path()), char_id or "", preset.get("name", ""),
            preset["base_url"].rstrip("/"), credential)


def _expire():
    for key, (_, deadline) in list(_cache.items()):
        if time.monotonic() >= deadline:
            _cache.pop(key)


def routes(preset, char_id, editing):
    choices = hints(preset)
    if preset.get("provider_kind", "auto") != "auto":
        return choices, False, None
    key = (_scope(preset, char_id), preset["model"], "edit" if editing else "generation")
    with _lock:
        _expire()
        cached = _cache.get(key)
        if cached and cached[0] in choices:
            choices.remove(cached[0])
            choices.insert(0, cached[0])
        return choices, bool(cached), (key, _generation)


def remember(ticket, protocol):
    if ticket:
        key, generation = ticket
        with _lock:
            if _generation == generation:
                _cache[key] = protocol, time.monotonic() + TTL
                _cache.move_to_end(key)
                while len(_cache) > _LIMIT:
                    _cache.popitem(last=False)


def capabilities(preset, char_id, *, clear=False):
    global _generation
    scope = _scope(preset, char_id)
    with _lock:
        _expire()
        rows = []
        for key, (protocol, deadline) in list(_cache.items()):
            if key[0] == scope:
                rows.append({"model": key[1], "mode": key[2], "protocol": protocol,
                             "expires_in_s": max(0, int(deadline - time.monotonic()))})
                if clear:
                    del _cache[key]
        if clear:
            _generation += 1  # An earlier in-flight probe cannot undo a clear.
        return rows
