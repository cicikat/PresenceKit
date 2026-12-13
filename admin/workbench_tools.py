"""One review receipt covers exactly one workbench target."""
from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, model_validator

from admin.permission_preview import BoundPreview, Confirmation, _global_changes, _role_additions, _role_config
from core import character_context
from core.tool_exposure import global_exposure


class ToolTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["global", "character", "running"]
    char_id: str | None = None

    @model_validator(mode="after")
    def check_identity(self):
        if self.mode == "character":
            if not self.char_id or self.char_id != self.char_id.strip():
                raise ValueError("请指定编辑角色")
        elif "char_id" in self.model_fields_set:
            raise ValueError("编辑对象不一致")
        return self


class WorkbenchConfirmation(Confirmation):
    model_config = ConfigDict(extra="forbid")
    target: ToolTarget


def _card(char):
    from core.asset_registry import get_registry
    from core.character_loader import validate_card_document
    from core.data_paths import safe_character_id
    from core.sandbox import get_paths

    entry = get_registry().resolve(safe_character_id(char), "character")
    source = entry.path()
    target = get_paths().character_card_write_path(char)
    if entry.id != char or source.is_symlink() or target.is_symlink():
        raise ValueError("invalid role card")
    if target.exists() and target.resolve() != source.resolve():
        raise ValueError("role card replaced")
    if source.suffix.lower() != ".json":
        raise HTTPException(409, "此角色卡不是 JSON，不能批量修改角色工具权限")
    raw = source.read_bytes()
    document = json.loads(raw)
    validate_card_document(document)
    return source, target, hashlib.sha256(raw).hexdigest(), document


def _path_changes(cfg, ext, path, allowed):
    """Only lift role restrictions inside the global and deployment boundaries."""
    from core.tool_dispatcher import _TOOL_REGISTRY

    base = global_exposure(cfg, path)
    cats, tools, denies = ("tool_" + key + "_" + path for key in ("categories", "tools", "exclude"))
    previous = ext.get(cats, base["categories"])
    named = ext.get(tools)
    excluded = ext.get(denies, [])
    categories = {n: str(t.get("category") or "other") for n, t in _TOOL_REGISTRY.items()}
    permitted = {n for n in allowed if categories[n] in base["categories"]
                 and (base["tools"] is None or n in base["tools"]) and n not in base["exclude_tools"]}
    more_categories = sorted({categories[n] for n in permitted} - set(previous))
    extra = sorted(permitted - set(named)) if isinstance(named, list) else []
    removed = sorted(permitted.intersection(excluded))
    if more_categories:
        ext[cats] = previous + more_categories
        # A mixed category can include frozen or external tools, e.g. social readers under info.
        blocked = [n for n, cat in categories.items() if cat in more_categories and n not in permitted
                   and n not in base["exclude_tools"] and (named is None or n in named)]
        if blocked:
            excluded = list(dict.fromkeys(excluded + sorted(blocked)))
    if extra:
        ext[tools] = named + extra
    if removed or excluded != ext.get(denies, []):
        ext[denies] = [n for n in excluded if n not in permitted]
    return {"categories": more_categories, "added": extra, "removed_exclusions": removed}


class WorkbenchPlan(BoundPreview):
    def __init__(self, cfg, auth, target, summary):
        self.actor, self.entry = auth.label, "workbench"
        self.target = target
        self.additions = {}
        self.original = None
        self.card = None
        self.uid = str((cfg.get("scheduler") or {}).get("owner_id") or "").strip()
        self.changes = {"target": target.model_dump(exclude_none=True), "routing": [],
                        "global": {}, "role": {"character": None, "tools": []}}
        names = summary["enabled_tools"]
        if target.mode == "global":
            self.changes["global"] = _global_changes(cfg.original, cfg, names)
        else:
            self.char = (target.char_id if target.mode == "character"
                         else character_context.selected_character_id_or_none())
            if not self.char or not self.uid:
                raise HTTPException(409, "请先在功能开关中选择角色或全局默认")
            try:
                self._prepare_character(cfg.original, names)
            except HTTPException:
                raise
            except Exception:
                raise HTTPException(409, "无法核对编辑角色，未写入") from None
        self.data = [self.actor, self.entry, cfg.original, cfg, self.changes,
                     self.original, self.card, self.additions, names]

    def _prepare_character(self, cfg, names):
        from core.deployment_capabilities import tool_allowed
        from core.tool_runtime.policy import tool_enabled_for_character
        self.original = _role_config(self.uid, self.char)
        self.card = _card(self.char)
        self.updated_card = deepcopy(self.card[-1])
        ext = self.updated_card.get("presence_ext", {})
        allowed = [n for n in names if tool_enabled_for_character(n, self.char) and tool_allowed(n)[0]]
        paths = {p: _path_changes(cfg, ext, p, allowed) for p in ("path_a", "path_c")}
        if ext:
            self.updated_card["presence_ext"] = ext
        self.additions = _role_additions(allowed, self.original)
        self.changes["role"] = {"owner": self.uid, "character": self.char,
                                "tools": sorted(self.additions), "paths": paths,
                                "blocked": sorted(set(names) - set(allowed))}

    def verify(self, approval):
        if approval.include_role:
            raise HTTPException(409, "工作台只允许确认一个编辑对象")
        super().verify(approval)

    def apply_character(self):
        from core.autonomy import store
        from core.safe_write import safe_write_json

        with store._scope_lock(self.uid, self.char):
            if (self.target.mode == "running" and self.char != character_context.selected_character_id_or_none()
                    or _role_config(self.uid, self.char) != self.original or _card(self.char) != self.card):
                raise HTTPException(409, "角色设置已变化，请重新预览")
            updated = deepcopy(self.original)
            updated.setdefault("tools", {}).update(self.additions)
            if self.additions:
                if (not store.replace_config(self.uid, self.char, updated)
                        or _role_config(self.uid, self.char) != updated):
                    raise HTTPException(503, "角色自主权限保存失败，请重新核对")
            if self.card[-1] != self.updated_card:
                if not safe_write_json(self.card[1], self.updated_card, keep_bak=False):
                    if self.additions and not store.replace_config(self.uid, self.char, self.original):
                        raise HTTPException(503, "对话权限保存失败，角色自主权限回滚失败，请重新核对")
                    raise HTTPException(503, "角色对话权限保存失败，请重新核对")
                from core.asset_registry import reload_registry
                reload_registry()
                if _card(self.char)[-1] != self.updated_card:
                    raise HTTPException(503, "角色对话权限未能核对，请刷新")
        return {"ok": True, "target": self.changes["target"], "role": self.changes["role"],
                "autonomy_changed": sorted(self.additions)}
