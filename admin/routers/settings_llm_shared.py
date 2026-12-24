"""Shared config hooks for the settings_llm router family.

The facade module ``admin.routers.settings_llm`` re-exports the names defined
here.  Existing tests monkeypatch the *facade* attributes
(``settings_llm.get_config`` / ``read_config_file`` / ``write_config_file`` /
``CONFIG_FILE``), so every submodule must resolve those hooks through this
module at call time instead of binding the defaults directly:

* ``get_config`` / ``read_config_file`` / ``write_config_file`` defined below
  are wrappers: when the facade attribute has been replaced (patched), the
  replacement wins; otherwise the real implementation runs.
* ``config_file()`` returns the facade's current ``CONFIG_FILE``.
* ``facade_override(name, default)`` applies the same rule to plain functions
  such as ``_rewrite_character_model_routing`` that tests patch on the facade
  while sibling submodules call them.
"""

import sys

from fastapi import HTTPException

from admin.config_control import read_config_file as _read_config_file_impl
from admin.config_control import write_config_file as _write_config_file_impl
from admin.secret_display import looks_placeholder, mask_key
from core.config_loader import get_config as _get_config_impl
from core.config_loader import get_config_path

CONFIG_FILE = get_config_path()

_FACADE_NAME = "admin.routers.settings_llm"


def resolve_base_chat_preset_name(cfg: dict) -> str | None:
    """当前 chat call_category 解析到的 preset 名；无 model_presets 块时返回 None。"""
    mp = cfg.get("model_presets")
    if not mp:
        return None
    active = mp.get("active_routing", "default")
    profiles = mp.get("routing_profiles", {})
    profile = profiles.get(active) or (next(iter(profiles.values())) if profiles else {})
    from core.model_registry import _default_preset_name
    return profile.get("chat") or _default_preset_name(mp) or next(iter(mp.get("presets", {})), None)


def _facade():
    return sys.modules.get(_FACADE_NAME)


def _resolve(name, impl, wrapper):
    facade = _facade()
    if facade is not None:
        candidate = vars(facade).get(name)
        if candidate is not None and candidate is not impl and candidate is not wrapper:
            return candidate
    return impl


def get_config(*args, **kwargs):
    """Facade-aware ``core.config_loader.get_config`` (patchable via facade)."""
    return _resolve("get_config", _get_config_impl, get_config)(*args, **kwargs)


def read_config_file(*args, **kwargs):
    """Facade-aware ``admin.config_control.read_config_file``."""
    return _resolve("read_config_file", _read_config_file_impl, read_config_file)(*args, **kwargs)


def write_config_file(*args, **kwargs):
    """Facade-aware ``admin.config_control.write_config_file``."""
    return _resolve("write_config_file", _write_config_file_impl, write_config_file)(*args, **kwargs)


def config_file():
    """Current ``CONFIG_FILE`` as seen on the facade (patchable via facade)."""
    facade = _facade()
    if facade is not None:
        value = vars(facade).get("CONFIG_FILE")
        if value is not None:
            return value
    return CONFIG_FILE


def facade_override(name, default):
    """Return the facade attribute ``name`` when replaced, else ``default``."""
    facade = _facade()
    if facade is not None:
        candidate = vars(facade).get(name)
        if candidate is not None and candidate is not default:
            return candidate
    return default


def _mask_presets(presets: dict) -> dict:
    masked = {}
    for name, p in presets.items():
        entry = dict(p)
        entry.setdefault("stream_compatibility", "strict")
        entry.setdefault("protocol_recovery", "off")
        if "api_key" in entry:
            entry["api_key"] = mask_key(entry["api_key"])
        masked[name] = entry
    return masked




def _require_model_presets_block(full_cfg: dict) -> dict:
    mp = full_cfg.get("model_presets")
    if not mp:
        raise HTTPException(
            status_code=400,
            detail="当前配置缺少 model_presets 块，不支持 preset/routing profile 管理。请先配置 model_presets。",
        )
    return mp


def _validate_decision_routes(mp: dict) -> None:
    from core.decision_contract import validate_routes
    errors = validate_routes(mp)
    if errors:
        raise HTTPException(status_code=422, detail="; ".join(errors))



async def _persist_model_presets(full_cfg: dict) -> None:
    """Persist config and invalidate every cached model client."""
    _validate_decision_routes(full_cfg.get("model_presets") or {})
    write_config_file(config_file(), full_cfg)

    from core import config_loader, llm_client
    config_loader.reload_config()
    await llm_client.reload_client()




def _image_presets_block(full_cfg: dict) -> dict:
    from core.image_presets import bootstrap_from_legacy
    block = full_cfg.get("image_presets")
    if not isinstance(block, dict) or not isinstance(block.get("presets"), dict) or not block["presets"]:
        full_cfg["image_presets"] = bootstrap_from_legacy(full_cfg)
    return full_cfg["image_presets"]


def _sync_legacy_image_slot(full_cfg: dict, name: str) -> None:
    """Keep named image_presets in lockstep when a legacy slot is still edited."""
    block = full_cfg.get("image_presets")
    if not isinstance(block, dict) or not isinstance(block.get("presets"), dict):
        return
    presets = block["presets"]
    from core.image_presets import bootstrap_from_legacy
    synthesized = bootstrap_from_legacy(
        {key: value for key, value in full_cfg.items() if key != "image_presets"}
    )
    if name in synthesized["presets"]:
        presets[name] = synthesized["presets"][name]


def _sync_legacy_image_route(full_cfg: dict) -> None:
    """When chat-upload mode is saved via the legacy endpoint, update named routes."""
    block = full_cfg.get("image_presets")
    if not isinstance(block, dict) or not isinstance(block.get("presets"), dict):
        return
    from core.image_presets import catalog
    cat = catalog({**full_cfg, "image_presets": None})
    routes = dict(block.get("routes") or {})
    routes["chat_upload"] = cat["routes"].get("chat_upload", routes.get("chat_upload", ""))
    block["routes"] = routes
    if "ocr" in cat["presets"] and "ocr" in block["presets"]:
        block["presets"]["ocr"] = cat["presets"]["ocr"]
