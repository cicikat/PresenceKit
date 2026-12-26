"""Embedding preset validation, activation and redacted admin views."""

from typing import Optional

from fastapi import HTTPException
from pydantic import BaseModel

from admin.routers.settings_llm_shared import looks_placeholder, mask_key


class EmbeddingSettingsUpdate(BaseModel):
    preset: Optional[str] = None
    activate: Optional[str] = None
    base_url: Optional[str] = None
    api_key:  Optional[str] = None
    model:    Optional[str] = None
    dim:      Optional[int] = None


def embedding_view(cfg: dict) -> dict:
    target = cfg.get("embedding", {})
    base_url = target.get("base_url", "")
    api_key  = target.get("api_key", "")
    model    = target.get("model", "")
    dim      = target.get("dim")
    from core.memory.embedding import connection_configured
    configured = target.get("provider_kind") == "openai_compat" and connection_configured(target) and bool(dim)
    return {
        "base_url": "" if looks_placeholder(base_url) else base_url,
        "model": "" if looks_placeholder(model) else model,
        "dim": dim,
        "api_key_masked": mask_key(api_key) if api_key and not looks_placeholder(api_key) else "",
        "api_key_set": bool(api_key) and not looks_placeholder(api_key),
        "configured": configured,
    }


_EMBED_FIELDS = ("provider_kind", "base_url", "model", "dim", "api_key")


def embedding_catalog(cfg: dict) -> dict:
    current = cfg.get("embedding", {})
    presets = current.get("presets") or {}
    # Compare the live fields so onboarding and legacy writes cannot leave a stale label.
    active = next((name for name, row in presets.items()
                   if all(row.get(k) == current.get(k) for k in _EMBED_FIELDS)), None)
    return {
        **embedding_view(cfg),
        "active_preset": active,
        "presets": {name: embedding_view({"embedding": row}) for name, row in presets.items()},
    }


def apply_embedding_update(full_cfg: dict, body: EmbeddingSettingsUpdate) -> None:
    if body.dim is not None and not (1 <= body.dim <= 8192):
        raise HTTPException(status_code=422, detail="dim 必须在 1~8192 之间（须与 model 实际输出维度一致）")

    updates: dict = {}
    for key in ("base_url", "api_key", "model"):
        v = getattr(body, key)
        if v is not None and v.strip() != "":
            updates[key] = v.strip()
    if body.dim is not None:
        updates["dim"] = body.dim
    section = full_cfg.setdefault("embedding", {})
    if body.activate is not None or body.preset is not None:
        presets = section.setdefault("presets", {})
        name = (body.activate if body.activate is not None else body.preset).strip()
        if not name or len(name) > 64 or name in {"__proto__", "constructor", "prototype"}:
            raise HTTPException(422, "无效的向量连接名")
        if body.activate is not None:
            if updates or body.preset is not None or name not in presets:
                raise HTTPException(422, "请选择已保存的向量连接")
            row = presets[name]
        else:
            previous = presets.get(name, {})
            if "api_key" not in updates and updates.get("base_url", previous.get("base_url")) != previous.get("base_url"):
                raise HTTPException(422, "新建连接或更换地址时请填写 API Key")
            row = {**previous, **updates, "provider_kind": "openai_compat"}
        if not embedding_view({"embedding": row})["configured"]:
            raise HTTPException(422, "请填写地址、模型、维度和 API Key")
        if not presets and embedding_view(full_cfg)["configured"]:
            # Preserve the existing single connection before the first switch.
            original = "default" if name != "default" else "original"
            presets[original] = {k: section[k] for k in _EMBED_FIELDS}
        if body.activate is not None:
            section.update({k: row[k] for k in _EMBED_FIELDS})
        else:
            presets[name] = row
    else:
        if not updates:
            raise HTTPException(422, "至少提供 base_url / api_key / model / dim 之一")
        if ("base_url" in updates and updates["base_url"] != section.get("base_url")
                and "api_key" not in updates and embedding_view(full_cfg)["api_key_set"]):
            raise HTTPException(422, "更换地址时请填写 API Key")
        section.setdefault("provider_kind", "openai_compat")
        section.update(updates)
