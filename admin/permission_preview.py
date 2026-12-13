"""Bound, expiring confirmation of a tool or model-routing change. No grants on preview."""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from copy import deepcopy

from fastapi import HTTPException
from pydantic import BaseModel, Field, StrictBool

from admin.audit import log_event
from core import character_context
from core.tool_exposure import global_exposure

_KEY = secrets.token_bytes(32)
_TTL = 300


class Confirmation(BaseModel):
    receipt: str = Field(max_length=90)
    include_role: StrictBool = False


def _signature(timestamp, data):
    # Config mappings may mix numeric keys (account IDs) and strings. Preserve
    # the order from the file; a reordered config just requires a new preview.
    encoded = json.dumps([timestamp, data], default=str, ensure_ascii=False).encode()
    return hmac.new(_KEY, encoded, hashlib.sha256).hexdigest()


def _global_changes(before, after, names):
    from admin.routers.settings_tools import _static_tool_enabled
    gates = [f"{key}.{flag}" for key, flag in [
        ("tool_loop", "enabled"), ("tool_preflight", "enabled"), ("action_trace", "enabled"),
        ("studio_spaces", "enabled"), ("self_management", "enabled"),
        ("fs_access", "enabled"), ("fs_access", "backend_read"),
    ] if (before.get(key) or {}).get(flag) is not True]
    paths = {}
    for path in ("path_a", "path_c"):
        old, new = global_exposure(before, path), global_exposure(after, path)
        paths[path] = {
            "categories": sorted(set(new["categories"]) - set(old["categories"])),
            "added": sorted(set(new["tools"] or []) - set(old["tools"] or [])),
            "removed_exclusions": sorted(set(old["exclude_tools"]) - set(new["exclude_tools"])),
        }
    tools = before.get("tools") or {}
    return {"gates": gates, "paths": paths,
            "enabled": [name for name in names if not _static_tool_enabled(name, tools)],
            "explicit": [name for name in names if name not in tools]}


def _role_config(uid, char_id):
    from core.autonomy import store
    # The normal read path recovers to defaults. Never use recovery defaults to overwrite a damaged file.
    path = store._path(uid, char_id)
    if path.exists():
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or not isinstance(raw.get("config", {}), dict):
            raise ValueError("bad autonomy state")
    return store.load(uid, char_id)["config"]


def _role_additions(names, config):
    from core.autonomy.policy import tool_eligibility
    from core.tool_dispatcher import _TOOL_REGISTRY, get_tool_effect, is_side_effect_tool
    policy = {"enabled": True, "mcp_explicit": False, "outcome_unknown": "fail_closed"}
    tools = config.get("tools", {})
    additions = {}
    for name in names:
        if _TOOL_REGISTRY[name].get("self_management") or (tools.get(name) or {}).get("enabled") is True:
            continue
        effect = get_tool_effect(name) or ("write" if is_side_effect_tool(name) else "read")
        allowed, _ = tool_eligibility(name, policy, registry=_TOOL_REGISTRY, effect=effect)
        if allowed:
            additions[name] = {**(tools.get(name) or {}), **policy}
    return additions


class BoundPreview:
    def preview(self):
        now = int(time.time())
        return {**self.changes, "receipt": f"{now}.{_signature(now, self.data)}"}

    def verify(self, approval: Confirmation | None):
        stamp, _, signature = (approval.receipt if approval else "").partition(".")
        if (not stamp.isascii() or not stamp.isdecimal() or not 0 <= time.time() - int(stamp) <= _TTL
                or not signature.isascii() or not hmac.compare_digest(signature, _signature(int(stamp), self.data))
                or (approval.include_role and not self.additions)):
            log_event("admin_preview_rejected", label=self.actor, path=self.entry)
            raise HTTPException(409, "请重新预览并确认，未写入")


class Plan(BoundPreview):
    def __init__(self, cfg, auth, entry, *, tools=None, routing=None):
        self.actor = auth.label
        self.entry = entry
        self.uid = str((cfg.get("scheduler") or {}).get("owner_id") or "").strip()
        self.char = character_context.selected_character_id_or_none()
        self.original = None
        self.additions = {}
        if tools and self.uid and self.char:
            try:
                self.original = _role_config(self.uid, self.char)
                self.additions = _role_additions(tools["enabled_tools"], self.original)
            except Exception:
                raise HTTPException(409, "无法确认角色自主权限，未写入") from None
        self.changes = {
            "global": _global_changes(cfg.original, cfg, tools["enabled_tools"]) if tools else {},
            "routing": routing or [],
            "role": {"character": self.char, "owner": self.uid, "tools": sorted(self.additions)},
        }
        self.data = [self.actor, entry, cfg.original, cfg, self.changes, self.original]

    def apply_role(self, approval: Confirmation):
        if not approval.include_role:
            return []
        from core.autonomy import store
        with store._scope_lock(self.uid, self.char):
            if (self.char != character_context.selected_character_id_or_none()
                    or _role_config(self.uid, self.char) != self.original):
                raise RuntimeError("role no longer matches preview")
            updated = deepcopy(self.original)
            updated.setdefault("tools", {}).update(self.additions)
            if (not store.replace_config(self.uid, self.char, updated)
                    or _role_config(self.uid, self.char) != updated):
                raise RuntimeError("role update not confirmed")
        return sorted(self.additions)
