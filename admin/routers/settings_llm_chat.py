"""Chat-side basic settings routes split from settings_llm.

Covers /llm-params, /llm-debug-requests, /settings/base-model,
/model-presets/discover, /settings/embedding and /settings/setup-status.
All config access goes through settings_llm_shared so facade monkeypatches
keep working.
"""

from typing import Literal, Optional

from pydantic import BaseModel

from admin.routers.settings_llm_shared import looks_placeholder, mask_key, resolve_base_chat_preset_name

from fastapi import APIRouter, Depends, HTTPException
from admin.auth import require_scopes
from admin.routers.settings_llm_shared import (
    config_file, get_config, read_config_file, write_config_file,
)

router = APIRouter()


# ---------------------------------------------------------------------------
# /llm-params — 读写当前 chat preset 的生成参数
# （只读写 model_presets 当前 chat preset；扁平 llm: 合成已退出）
# ---------------------------------------------------------------------------

_SAMPLING_LIMITS = {
    "temperature": (0.0, 2.0),
    "top_p": (0.0, 1.0),
    "max_tokens": (100, 4000),
    "frequency_penalty": (0.0, 2.0),
}


class LlmParamsUpdate(BaseModel):
    target_profile: Optional[str] = None
    target_preset: Optional[str] = None
    temperature:       Optional[float] = None
    top_p:             Optional[float] = None
    max_tokens:        Optional[int]   = None
    frequency_penalty: Optional[float] = None


def _chat_preset_name(mp: dict, profile: dict) -> str | None:
    """Chat mapping, then default_preset, then first remaining preset name."""
    name = profile.get("chat") or str(mp.get("default_preset") or "").strip()
    presets = mp.get("presets", {})
    if name and name in presets:
        return name
    return next(iter(presets), None)


def _sampling_target(mp: dict) -> tuple[str, str | None]:
    profiles = mp.get("routing_profiles") or {}
    active = mp.get("active_routing", "default")
    if active not in profiles:
        active = next(iter(profiles), active)
    return active, _chat_preset_name(mp, profiles.get(active) or {})


def _get_chat_preset_params(cfg: dict) -> dict:
    """Keep the legacy global editing target; do not silently edit a character override."""
    from core.model_registry import resolve_params
    mp = cfg.get("model_presets") or {}
    _, name = _sampling_target(mp)
    if not name:
        return {}
    preset = mp["presets"][name]
    return resolve_params(mp.get("defaults", {}), preset.get("params", {}),
                          preset.get("provider_kind", "openai"))


@router.get("/llm-params", summary="获取 LLM 生成参数")
async def get_llm_params(auth=Depends(require_scopes("admin"))):
    """读取当前 chat preset 的生成参数。"""
    cfg = get_config()
    params = _get_chat_preset_params(cfg)
    mp = cfg.get("model_presets") or {}
    from core.model_registry import resolve_category_info, resolve_params
    profile, name = _sampling_target(mp)
    preset = (mp.get("presets") or {}).get(name, {})
    effective = resolve_category_info("chat") if mp else {}
    supported = resolve_params({}, {"frequency_penalty": 0.0}, preset.get("provider_kind", "openai"))
    return {
        "target_profile": profile,
        "target_preset": name,
        "effective_profile": effective.get("effective_profile"),
        "effective_preset": effective.get("effective_preset"),
        "limits": _SAMPLING_LIMITS,
        "temperature":       float(params.get("temperature",       0.7)),
        "top_p":             float(params.get("top_p",             0.9)),
        "max_tokens":        int(params.get("max_tokens",          1000)),
        "frequency_penalty": float(params.get("frequency_penalty", 0.0)),
        "frequency_penalty_supported": bool(supported) and preset.get("api_protocol") != "gemini_generate_content",
    }


@router.put("/llm-params", summary="修改 LLM 生成参数并热重载")
async def update_llm_params(body: LlmParamsUpdate, auth=Depends(require_scopes("admin"))):
    """修改当前 chat preset 的生成参数并热重载。无 model_presets 时 400。"""
    from admin.routing_changes import commit_routing
    from core.llm_gemini_protocol import validate_preset
    from core.model_registry import resolve_params

    updates = body.model_dump(exclude_none=True, include=set(_SAMPLING_LIMITS))
    if not updates:
        raise HTTPException(status_code=422, detail="没有要修改的生成参数")
    for key, value in updates.items():
        lower, upper = _SAMPLING_LIMITS[key]
        if not lower <= value <= upper:
            raise HTTPException(status_code=422, detail=f"{key} 必须在 {lower}~{upper} 之间")

    full_cfg = read_config_file(config_file())
    mp = full_cfg.get("model_presets")
    if not mp:
        raise HTTPException(status_code=400, detail="请先配置 model_presets。")
    profile, name = _sampling_target(mp)
    if (body.target_profile is not None and body.target_profile != profile
            or body.target_preset is not None and body.target_preset != name):
        raise HTTPException(status_code=409, detail="编辑目标已变化，请刷新后重试")
    if not name:
        raise HTTPException(status_code=400, detail="尚未配置可编辑的文本模型")
    preset = mp["presets"][name]
    if resolve_params({}, updates, preset.get("provider_kind", "openai")) != updates:
        raise HTTPException(status_code=422, detail="当前连接不支持所选参数")
    preset.setdefault("params", {}).update(updates)
    try:
        validate_preset(preset)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    await commit_routing(full_cfg, [])
    return {"message": "LLM 参数已更新", "params": updates}


# ---------------------------------------------------------------------------
# /llm-debug-requests — explicit opt-in full semantic request snapshots
# ---------------------------------------------------------------------------

class LlmDebugRequestsUpdate(BaseModel):
    enabled: Optional[bool] = None
    keep_days: Optional[int] = None


def _llm_debug_request_settings(cfg: dict) -> dict:
    raw = cfg.get("llm_debug_requests", {})
    raw = raw if isinstance(raw, dict) else {}
    try:
        keep_days = int(raw.get("keep_days", 1))
    except (TypeError, ValueError):
        keep_days = 1
    return {"enabled": bool(raw.get("enabled", False)), "keep_days": max(1, min(7, keep_days))}


@router.get("/llm-debug-requests", summary="读取 LLM 请求快照调试开关")
async def get_llm_debug_requests(_auth=Depends(require_scopes("admin"))):
    """Admin-only: snapshots contain prompt text and tool schemas."""
    return _llm_debug_request_settings(get_config())


@router.put("/llm-debug-requests", summary="更新 LLM 请求快照调试开关")
async def update_llm_debug_requests(body: LlmDebugRequestsUpdate, _auth=Depends(require_scopes("admin"))):
    if body.keep_days is not None and not 1 <= body.keep_days <= 7:
        raise HTTPException(status_code=422, detail="keep_days 必须在 1~7 之间")
    full_cfg = read_config_file(config_file())

    target = full_cfg.setdefault("llm_debug_requests", {})
    for field in body.model_fields_set:
        setattr_value = getattr(body, field)
        if setattr_value is not None:
            target[field] = setattr_value
    write_config_file(config_file(), full_cfg)

    from core import config_loader
    config_loader.reload_config()
    return _llm_debug_request_settings(full_cfg)


# ---------------------------------------------------------------------------
# /settings/base-model — 配置中心 §1「必填」：基础聊天模型连接
# 只读写 model_presets 主聊天 preset。扁平 llm: 合成已退出（Brief 93 §1 收口）。
# ---------------------------------------------------------------------------

def _base_model_view(cfg: dict) -> dict:
    preset_name = resolve_base_chat_preset_name(cfg)
    if preset_name:
        target = cfg.get("model_presets", {}).get("presets", {}).get(preset_name, {})
    else:
        target = {}
    base_url = target.get("base_url", "")
    api_key  = target.get("api_key", "")
    model    = target.get("model", "")
    configured = not (looks_placeholder(base_url) or looks_placeholder(api_key) or looks_placeholder(model))
    return {
        "mode": "preset" if preset_name else "missing",
        "preset_name": preset_name,
        "base_url": "" if looks_placeholder(base_url) else base_url,
        "model": "" if looks_placeholder(model) else model,
        "api_key_masked": mask_key(api_key) if api_key and not looks_placeholder(api_key) else "",
        "api_key_set": bool(api_key) and not looks_placeholder(api_key),
        "configured": configured,
    }


@router.get("/settings/base-model", summary="读取基础聊天模型连接（配置中心 §1 必填项）")
async def get_base_model(auth=Depends(require_scopes("admin"))):
    return _base_model_view(get_config())


class BaseModelUpdate(BaseModel):
    base_url: Optional[str] = None
    api_key:  Optional[str] = None
    model:    Optional[str] = None


class ModelDiscoveryRequest(BaseModel):
    base_url: str
    api_key: str = ""
    preset_name: Optional[str] = None
    use_base_model: bool = False
    api_protocol: Literal["chat_completions", "responses", "anthropic_messages", "systemone", "gemini_generate_content"] = "chat_completions"
    anthropic_auth_mode: Literal["x_api_key", "bearer"] = "x_api_key"


@router.post("/model-presets/discover", summary="查询连接可用模型（不保存配置）")
async def discover_models(body: ModelDiscoveryRequest, auth=Depends(require_scopes("admin"))):
    from core.model_discovery import catalogue_url, discover
    cfg = get_config()
    saved = {}
    name = body.preset_name
    if body.use_base_model:
        name = resolve_base_chat_preset_name(cfg)
        if name is None:
            saved = {}
    if name is not None:
        saved = cfg.get("model_presets", {}).get("presets", {}).get(name)
        if saved is None:
            raise HTTPException(404, "模型连接不存在")
    try:
        requested_url = catalogue_url(body.base_url, body.api_protocol)
        key = body.api_key.strip()
        if not key and saved.get("api_key"):
            # Editing the address must not forward the saved credential to a new destination.
            if requested_url != catalogue_url(saved.get("base_url", ""), saved.get("api_protocol", "chat_completions")):
                return {"status": "key_required", "models": []}
            key = saved["api_key"]
        return await discover(body.base_url, key, body.api_protocol, body.anthropic_auth_mode)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.put("/settings/base-model", summary="写入基础聊天模型连接并热重载（配置中心 §1 必填项）")
async def update_base_model(body: BaseModelUpdate, auth=Depends(require_scopes("admin"))):
    updates = {k: v.strip() for k, v in body.model_dump().items() if v is not None and v.strip() != ""}
    if not updates:
        raise HTTPException(status_code=422, detail="至少提供 base_url / api_key / model 之一")

    full_cfg = read_config_file(config_file())

    preset_name = resolve_base_chat_preset_name(full_cfg)
    if not preset_name:
        raise HTTPException(
            status_code=400,
            detail="当前配置缺少 model_presets 块，无法写入基础聊天模型。请先配置 model_presets。",
        )
    target = full_cfg.setdefault("model_presets", {}).setdefault("presets", {}).setdefault(preset_name, {})
    target.update(updates)

    write_config_file(config_file(), full_cfg)

    from core import config_loader, llm_client
    config_loader.reload_config()
    await llm_client.reload_client()
    return _base_model_view(get_config())


# ---------------------------------------------------------------------------
# /settings/embedding — 配置中心 §1「强烈建议」：语义 Embedding（长期记忆语义召回）
# 缺失时召回自动降级为关键词路径，fail-open 不崩，不属于必填项。
# ---------------------------------------------------------------------------

def _embedding_view(cfg: dict) -> dict:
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


def _embedding_catalog(cfg: dict) -> dict:
    current = cfg.get("embedding", {})
    presets = current.get("presets") or {}
    # Compare the live fields so onboarding and legacy writes cannot leave a stale label.
    active = next((name for name, row in presets.items()
                   if all(row.get(k) == current.get(k) for k in _EMBED_FIELDS)), None)
    return {
        **_embedding_view(cfg),
        "active_preset": active,
        "presets": {name: _embedding_view({"embedding": row}) for name, row in presets.items()},
    }


@router.get("/settings/embedding", summary="读取语义 Embedding 配置（配置中心 §1 强烈建议项）")
async def get_embedding_settings(auth=Depends(require_scopes("admin"))):
    return _embedding_catalog(get_config())


class EmbeddingSettingsUpdate(BaseModel):
    preset: Optional[str] = None
    activate: Optional[str] = None
    base_url: Optional[str] = None
    api_key:  Optional[str] = None
    model:    Optional[str] = None
    dim:      Optional[int] = None


@router.put("/settings/embedding", summary="写入语义 Embedding 配置并热重载（配置中心 §1 强烈建议项）")
async def update_embedding_settings(body: EmbeddingSettingsUpdate, auth=Depends(require_scopes("admin"))):
    if body.dim is not None and not (1 <= body.dim <= 8192):
        raise HTTPException(status_code=422, detail="dim 必须在 1~8192 之间（须与 model 实际输出维度一致）")

    updates: dict = {}
    for key in ("base_url", "api_key", "model"):
        v = getattr(body, key)
        if v is not None and v.strip() != "":
            updates[key] = v.strip()
    if body.dim is not None:
        updates["dim"] = body.dim
    full_cfg = read_config_file(config_file())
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
        if not _embedding_view({"embedding": row})["configured"]:
            raise HTTPException(422, "请填写地址、模型、维度和 API Key")
        if not presets and _embedding_view(full_cfg)["configured"]:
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
                and "api_key" not in updates and _embedding_view(full_cfg)["api_key_set"]):
            raise HTTPException(422, "更换地址时请填写 API Key")
        section.setdefault("provider_kind", "openai_compat")
        section.update(updates)

    write_config_file(config_file(), full_cfg)

    from core import config_loader
    config_loader.reload_config()
    return _embedding_catalog(get_config())


# ---------------------------------------------------------------------------
# /settings/setup-status — 配置中心整体状态：首启自动跳转 + 顶部缺项横幅判定
# ---------------------------------------------------------------------------

@router.get("/settings/setup-status", summary="配置中心整体状态（首启自动跳转 + 缺项横幅判定）")
async def get_setup_status(auth=Depends(require_scopes("admin"))):
    from core.owner_config import owner_status

    cfg = get_config()
    base = _base_model_view(cfg)
    embedding = _embedding_view(cfg)
    owner = owner_status(cfg)
    return {
        "base_chat": base,
        "embedding": embedding,
        "owner": owner,
        # owner_id 升为必填②（Brief 95 §1）：任一缺失都触发首启自动跳转 + 顶部横幅
        "needs_setup": not base["configured"] or not owner["configured"],
    }


