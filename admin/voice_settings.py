"""Target and update rules for the existing TTS endpoints."""
from __future__ import annotations

from copy import deepcopy

from fastapi import HTTPException

from core.output.voice_policy import GSV_CONTROLS


def validate_role(char_id: str):
    from core.asset_registry import get_registry
    from core.data_paths import safe_character_id
    try:
        safe_character_id(char_id)
        entry = get_registry().resolve(char_id, "character")
        if getattr(entry, "hidden", False):
            raise ValueError("hidden character")
    except ValueError as exc:
        raise HTTPException(422, "未知角色 ID") from exc


def voice_target(char_id: str | None, session: str | None, label: str) -> str | None:
    from core.character_context import configured_character_id
    if session is not None:
        from admin.session_requests import session_grant
        grant = session_grant(session, label)
        if char_id is not None and grant.char_id != char_id:
            raise HTTPException(409, "session_character_mismatch")
        return grant.char_id
    try:
        from core.character_loader import load
        target = (configured_character_id() or None) if char_id is None else char_id
        if target is not None:
            validate_role(target)
            load(target)
        return target
    except HTTPException:
        raise
    except Exception as error:
        raise HTTPException(409, "active_character_unavailable") from error


def set_bar(tts: dict, value: bool):
    tts["desktop_enabled"] = value
    tts.setdefault("auto_play", {}).setdefault("desktop_pet", value)


def update_target(root: dict, body) -> dict:
    from core.output.voice_adapter import role_tts_generated_name, role_tts_preset_name
    fields = set(body.model_dump(exclude_none=True, exclude_unset=True)) - {"char_id", "inherit"}
    if body.inherit and (fields or not body.char_id):
        raise HTTPException(422, "恢复继承须单独指定角色")
    if body.char_id is None:
        return root
    validate_role(body.char_id)
    routes = root.setdefault("role_routes", {})
    if body.inherit:
        routes.pop(body.char_id, None)
        return root
    if not fields - {"desktop_enabled"}:
        raise HTTPException(422, "请选择角色合成参数")
    name = role_tts_generated_name(body.char_id)
    presets = root.setdefault("presets", {})
    source = role_tts_preset_name(body.char_id, root)
    if any(other != body.char_id and route == name for other, route in routes.items()):
        raise HTTPException(409, "该方案正被其他角色使用")
    # A newly detached role copies its card preset, never an abandoned override.
    target = deepcopy(presets.get(source) or {})
    presets[name] = target
    routes[body.char_id] = name
    return target


def sync_legacy_controls(target: dict, body):
    block = (target.get("providers") or {}).get("gsv")
    if isinstance(block, dict):
        for key in GSV_CONTROLS:
            if key in block and getattr(body, key) is not None:
                block[key] = getattr(body, key)
