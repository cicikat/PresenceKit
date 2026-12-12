"""Stage routing card changes in memory; publish clients only after durable writes."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from threading import RLock

from fastapi import HTTPException

from admin.config_control import applying_saved_config
from admin.routers.settings_llm_shared import config_file, read_config_file, write_config_file
from core.safe_write import safe_write_bytes

_lock = RLock()


@dataclass(frozen=True)
class BindingChange:
    char_id: str
    target: Path
    before: bytes | None
    after: bytes


def plan_bindings(*, old_name: str, new_name: str | None) -> list[BindingChange]:
    from core.asset_registry import get_registry
    from core.character_loader import validate_card_document
    from core.sandbox import get_paths

    changes = []
    for entry in get_registry().list_all("character"):
        source = entry.path()
        if source.suffix.lower() != ".json":
            continue
        try:
            raw = source.read_bytes()
            card = json.loads(raw)
            ext = card.get("presence_ext") if isinstance(card, dict) else None
            if not isinstance(ext, dict) or ext.get("model_routing") != old_name:
                continue
            validate_card_document(card)
            if new_name is None:
                ext.pop("model_routing")
            else:
                ext["model_routing"] = new_name
            target = get_paths().character_card_write_path(entry.id)
            if target.resolve() != source.resolve() and target.exists():
                raise HTTPException(status_code=409, detail="角色卡来源已变化，请刷新后重试")
            before = raw if source.resolve() == target.resolve() else None
            after = json.dumps(card, ensure_ascii=False, indent=2).encode()
            changes.append(BindingChange(entry.id, target, before, after))
        except (OSError, ValueError, TypeError):
            raise HTTPException(status_code=409, detail="无法核对角色卡，请检查后重试") from None
    return changes


def _current(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _restore(written: list[BindingChange]) -> None:
    incomplete = False
    for edit in reversed(written):
        try:
            current = _current(edit.target)
            if current == edit.before:
                continue
            if current != edit.after:
                incomplete = True
                continue
            if edit.before is None:
                edit.target.unlink()
            elif not safe_write_bytes(edit.target, edit.before) or _current(edit.target) != edit.before:
                incomplete = True
        except OSError:
            incomplete = True
    if incomplete:
        raise HTTPException(status_code=503, detail="未能完整恢复角色绑定，请核对后再操作") from None


def _check_write_outcome(before: dict, after: dict) -> None:
    """Only roll back bindings if the failed write left routing untouched."""
    try:
        current = read_config_file(config_file()).get("model_presets")
    except Exception:
        current = None
    if current == before:
        return
    if current == after:
        raise HTTPException(
            status_code=503, detail="方案已保存，但未完成重载。请刷新核对生效状态。",
            headers={"X-Presence-Config-Status": "saved-reload-failed"},
        ) from None
    raise HTTPException(status_code=503, detail="无法确认方案保存状态，请先核对路由和角色绑定") from None


def _commit(config: dict, changes: list[BindingChange]) -> None:
    with _lock:
        baseline = getattr(config, "original", None)
        if baseline is not None and read_config_file(config_file()).get("model_presets") != baseline.get("model_presets"):
            raise HTTPException(status_code=409, detail="路由方案已变化，请刷新核对")
        written = []
        committing = False
        try:
            for edit in changes:
                if _current(edit.target) != edit.before:
                    raise HTTPException(status_code=409, detail="角色卡已变化，请刷新核对")
                written.append(edit)
                if not safe_write_bytes(edit.target, edit.after) or _current(edit.target) != edit.after:
                    raise OSError()
            committing = True
            write_config_file(config_file(), config)
        except Exception as exc:
            if committing and baseline is not None:
                _check_write_outcome(baseline.get("model_presets"), config.get("model_presets"))
            _restore(written)
            if isinstance(exc, HTTPException):
                raise
            raise HTTPException(status_code=503, detail="方案保存失败，已保留原绑定") from None


async def commit_routing(config: dict, changes: list[BindingChange]) -> list[str]:
    from core import asset_registry, character_loader, config_loader, llm_client, pipeline_registry

    _commit(config, changes)
    names = [change.char_id for change in changes]
    with applying_saved_config():
        config_loader.reload_config()
        if names:
            asset_registry.reload_registry()
            pipeline = pipeline_registry.get()
            active = pipeline.character_state.current_character_id() if pipeline else None
            if active in names:
                character_loader.reload_active_character(active)
        await llm_client.reload_client()
    return names
