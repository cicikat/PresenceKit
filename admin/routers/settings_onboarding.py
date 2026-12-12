"""Standalone onboarding questionnaire API (`GET /settings/onboarding`, `PUT /settings/onboarding`)."""
from __future__ import annotations

from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from admin.auth import require_scopes
from admin.config_control import read_config_file, write_config_file, applying_saved_config
from admin.permission_preview import Confirmation, Plan
from admin.routers.settings_llm_chat import _resolve_base_chat_preset_name
from admin.routers.settings_llm_shared import _sync_legacy_image_slot, looks_placeholder, mask_key
from admin.routers.settings_tools import apply_enable_all_internal_tools
from core.config_loader import get_config, get_config_path
from core.owner_config import OWNER_ID_RE, owner_status, valid_owner_birthday

router = APIRouter()
CONFIG_FILE: Path | None = None

_AUXILIARY_CATEGORIES = (
    "intent",
    "probe",
    "summary",
    "detect_emotion",
    "consolidation",
    "monologue",
    "sensor_judge",
    "scenario_reconcile",
    "perform",
    "ime_judge",
)


def _cfg_path() -> Path:
    return CONFIG_FILE if CONFIG_FILE is not None else get_config_path()


class ChatModelInput(BaseModel):
    provider_kind: Optional[Literal["openai", "deepseek", "gemini", "anthropic_compat", "local"]] = None
    api_protocol: Optional[Literal["chat_completions", "responses", "anthropic_messages", "gemini_generate_content"]] = None
    base_url: Optional[str] = None
    api_key: Optional[str] = None
    model: Optional[str] = None


class MultiRoutingInput(BaseModel):
    enabled: bool = False
    preset_name: str = Field(default="helper-fast", min_length=1, max_length=64)
    provider_kind: Optional[Literal["openai", "deepseek", "gemini", "anthropic_compat", "local"]] = None
    api_protocol: Optional[Literal["chat_completions", "responses", "anthropic_messages", "gemini_generate_content"]] = None
    base_url: Optional[str] = None
    api_key: Optional[str] = None
    model: Optional[str] = None


class TtsOnboardingInput(BaseModel):
    enabled: bool = False
    desktop_enabled: Optional[bool] = None
    provider: Literal["gsv", "openai_compatible"] = "gsv"
    api_url: Optional[str] = None
    api_key: Optional[str] = None
    model: Optional[str] = None
    voice: Optional[str] = None
    ref_audio: Optional[str] = None
    prompt_text: Optional[str] = None


class VisionOnboardingInput(BaseModel):
    enabled: bool = False
    provider: Optional[str] = None
    api_protocol: Optional[Literal["chat_completions", "responses", "anthropic_messages"]] = None
    base_url: Optional[str] = None
    api_key: Optional[str] = None
    model: Optional[str] = None
    is_local: Optional[bool] = None


class EmbeddingOnboardingInput(BaseModel):
    enabled: bool = False
    base_url: Optional[str] = None
    api_key: Optional[str] = None
    model: Optional[str] = None
    dim: Optional[int] = Field(default=None, ge=1, le=8192)


class OnboardingUpdate(BaseModel):
    user_display_name: Optional[str] = None
    owner_id: Optional[str] = None
    owner_birthday: Optional[str] = None
    chat_model: Optional[ChatModelInput] = None
    multi_routing: Optional[MultiRoutingInput] = None
    tts: Optional[TtsOnboardingInput] = None
    vision: Optional[VisionOnboardingInput] = None
    embedding: Optional[EmbeddingOnboardingInput] = None
    enable_all_internal_tools: Optional[bool] = None
    confirmation: Optional[Confirmation] = None


def _preset_summary(preset: dict, name: str | None) -> dict:
    base_url = str(preset.get("base_url") or "")
    api_key = str(preset.get("api_key") or "")
    model = str(preset.get("model") or "")
    configured = not (looks_placeholder(base_url) or looks_placeholder(api_key) or looks_placeholder(model))
    return {
        "preset_name": name or "",
        "provider_kind": str(preset.get("provider_kind") or "openai"),
        "api_protocol": str(preset.get("api_protocol") or "chat_completions"),
        "base_url": "" if looks_placeholder(base_url) else base_url,
        "model": "" if looks_placeholder(model) else model,
        "api_key_set": bool(api_key) and not looks_placeholder(api_key),
        "api_key_masked": mask_key(api_key) if api_key and not looks_placeholder(api_key) else "",
        "configured": configured,
    }


def _snapshot(cfg: dict) -> dict:
    owner = owner_status(cfg)
    mp = cfg.get("model_presets") or {}
    presets = mp.get("presets") or {}
    chat_name = _resolve_base_chat_preset_name(cfg)
    chat_preset = presets.get(chat_name, {}) if chat_name else {}

    active = mp.get("active_routing", "default")
    profile = (mp.get("routing_profiles") or {}).get(active) or {}
    aux_candidates = [
        str(profile.get(cat) or "").strip()
        for cat in _AUXILIARY_CATEGORIES
        if str(profile.get(cat) or "").strip() and str(profile.get(cat) or "").strip() != chat_name
    ]
    aux_name = aux_candidates[0] if aux_candidates else ("helper-fast" if "helper-fast" in presets else "")
    aux_preset = presets.get(aux_name, {}) if aux_name else {}
    multi_enabled = bool(aux_candidates and aux_name in presets)

    tts_cfg = cfg.get("tts") or {}
    tts_provider = str(tts_cfg.get("provider") or "gsv")
    oai_tts = (tts_cfg.get("providers") or {}).get("openai_compatible") or {}
    tts_key = str(oai_tts.get("api_key") or "")

    vision_cfg = cfg.get("vision") or {}
    vision_key = str(vision_cfg.get("api_key") or "")
    general_img = ((cfg.get("image_presets") or {}).get("presets") or {}).get("general") or {}

    emb_cfg = cfg.get("embedding") or {}
    emb_key = str(emb_cfg.get("api_key") or "")
    from core.memory.embedding import connection_configured
    emb_configured = emb_cfg.get("provider_kind") == "openai_compat" and connection_configured(emb_cfg) and bool(emb_cfg.get("dim"))

    tool_loop_on = bool((cfg.get("tool_loop") or {}).get("enabled", False))
    return {
        "user_display_name": owner.get("display_name", ""),
        "owner": owner,
        "chat_model": _preset_summary(chat_preset, chat_name),
        "multi_routing": {
            "enabled": multi_enabled,
            "bindings": {k: profile.get(k) or chat_name for k in _AUXILIARY_CATEGORIES},
            **_preset_summary(aux_preset, aux_name or "helper-fast"),
        },
        "tts": {
            "enabled": bool(tts_cfg.get("enabled", False)),
            "desktop_enabled": bool(tts_cfg.get("desktop_enabled", False)),
            "provider": tts_provider if tts_provider in {"gsv", "openai_compatible"} else "gsv",
            "api_url": str(oai_tts.get("api_url") or "") if tts_provider == "openai_compatible" else str(tts_cfg.get("api_url") or ""),
            "model": str(oai_tts.get("model") or ""),
            "voice": str(oai_tts.get("voice") or ""),
            "ref_audio": str(tts_cfg.get("ref_audio") or ""),
            "prompt_text": str(tts_cfg.get("prompt_text") or ""),
            "api_key_set": bool(tts_key) and not looks_placeholder(tts_key),
            "api_key_masked": mask_key(tts_key) if tts_key and not looks_placeholder(tts_key) else "",
        },
        "vision": {
            "enabled": bool(vision_cfg.get("enabled", False)),
            "provider": str(vision_cfg.get("provider") or "openai"),
            "api_protocol": str(vision_cfg.get("api_protocol") or "chat_completions"),
            "base_url": "" if looks_placeholder(str(vision_cfg.get("base_url") or "")) else str(vision_cfg.get("base_url") or ""),
            "model": "" if looks_placeholder(str(vision_cfg.get("model") or "")) else str(vision_cfg.get("model") or ""),
            "is_local": bool(general_img.get("is_local", False)),
            "api_key_set": bool(vision_key) and not looks_placeholder(vision_key),
            "api_key_masked": mask_key(vision_key) if vision_key and not looks_placeholder(vision_key) else "",
        },
        "embedding": {
            "enabled": emb_configured,
            "configured": emb_configured,
            "base_url": "" if looks_placeholder(str(emb_cfg.get("base_url") or "")) else str(emb_cfg.get("base_url") or ""),
            "model": "" if looks_placeholder(str(emb_cfg.get("model") or "")) else str(emb_cfg.get("model") or ""),
            "dim": emb_cfg.get("dim") or 1024,
            "api_key_set": bool(emb_key) and not looks_placeholder(emb_key),
            "api_key_masked": mask_key(emb_key) if emb_key and not looks_placeholder(emb_key) else "",
        },
        "internal_tools_enabled": tool_loop_on,
    }


@router.get("/settings/onboarding", summary="读取新用户问卷配置快照")
async def get_onboarding(auth=Depends(require_scopes("admin"))):
    return _snapshot(get_config())


def _apply_chat_model(full_cfg: dict, body: ChatModelInput, applied: list[str]) -> str:
    mp = full_cfg.setdefault("model_presets", {})
    if "active_routing" not in mp:
        mp["active_routing"] = "default"
    presets = mp.setdefault("presets", {})
    profiles = mp.setdefault("routing_profiles", {})
    active = mp.get("active_routing", "default")
    profile = profiles.setdefault(active, {})

    preset_name = _resolve_base_chat_preset_name(full_cfg) or "main-chat"
    if not mp.get("default_preset"):
        mp["default_preset"] = preset_name
    profile.setdefault("chat", preset_name)

    target = presets.setdefault(preset_name, {
        "provider_kind": "openai",
        "api_protocol": "chat_completions",
        "tool_call_mode": "function_calling",
    })
    changed = False
    for field in ("provider_kind", "api_protocol", "base_url", "model", "api_key"):
        val = getattr(body, field)
        if val is not None and str(val).strip() != "":
            target[field] = str(val).strip()
            changed = True
    if changed:
        applied.append("chat_model")
    return preset_name


def _apply_multi_routing(full_cfg: dict, body: MultiRoutingInput, chat_preset_name: str, applied: list[str]) -> None:
    mp = full_cfg.setdefault("model_presets", {})
    active = mp.get("active_routing", "default")
    profile = mp.setdefault("routing_profiles", {}).setdefault(active, {})
    presets = mp.setdefault("presets", {})
    if not body.enabled:
        for cat in _AUXILIARY_CATEGORIES:
            if profile.get(cat) and profile.get(cat) != chat_preset_name:
                profile[cat] = chat_preset_name
        applied.append("multi_routing_off")
        return

    aux_name = body.preset_name.strip()
    if not aux_name or aux_name == chat_preset_name:
        raise HTTPException(422, "辅助模型预设名须与聊天模型不同")
    existing = presets.get(aux_name) or {}
    base_url = (body.base_url or "").strip() or str(existing.get("base_url") or "")
    model = (body.model or "").strip() or str(existing.get("model") or "")
    api_key = (body.api_key or "").strip() or str(existing.get("api_key") or "")
    if not base_url or not model or not api_key or looks_placeholder(api_key):
        raise HTTPException(status_code=422, detail="开启多路由小模型时，请填写有效的 base_url、model 和 api_key")

    aux_preset = presets.setdefault(aux_name, {"tool_call_mode": "function_calling"})
    aux_preset["provider_kind"] = body.provider_kind or aux_preset.get("provider_kind") or "openai"
    aux_preset["api_protocol"] = body.api_protocol or aux_preset.get("api_protocol") or "chat_completions"
    aux_preset["base_url"] = base_url
    aux_preset["model"] = model
    aux_preset["api_key"] = api_key
    for cat in _AUXILIARY_CATEGORIES:
        profile[cat] = aux_name
    applied.append("multi_routing")


def _apply_tts(full_cfg: dict, body: TtsOnboardingInput, applied: list[str]) -> None:
    tts_cfg = full_cfg.setdefault("tts", {})
    tts_cfg["enabled"] = bool(body.enabled)
    if body.desktop_enabled is not None:
        tts_cfg["desktop_enabled"] = bool(body.desktop_enabled)
    if not body.enabled:
        applied.append("tts_off")
        return

    tts_cfg["provider"] = body.provider
    if body.provider == "gsv":
        if body.api_url is not None and body.api_url.strip():
            tts_cfg["api_url"] = body.api_url.strip()
        if body.ref_audio is not None and body.ref_audio.strip():
            tts_cfg["ref_audio"] = body.ref_audio.strip()
        if body.prompt_text is not None:
            tts_cfg["prompt_text"] = body.prompt_text.strip()
    else:
        oai = tts_cfg.setdefault("providers", {}).setdefault("openai_compatible", {})
        if body.api_url is not None and body.api_url.strip():
            oai["api_url"] = body.api_url.strip()
        if body.api_key is not None and body.api_key.strip():
            oai["api_key"] = body.api_key.strip()
        if body.model is not None and body.model.strip():
            oai["model"] = body.model.strip()
        if body.voice is not None and body.voice.strip():
            oai["voice"] = body.voice.strip()
    applied.append("tts")


def _apply_vision(full_cfg: dict, body: VisionOnboardingInput, applied: list[str]) -> None:
    vision_cfg = full_cfg.setdefault("vision", {})
    vision_cfg["enabled"] = bool(body.enabled)
    if body.enabled:
        for field in ("provider", "api_protocol", "base_url", "model", "api_key"):
            val = getattr(body, field)
            if val is not None and str(val).strip() != "":
                vision_cfg[field] = str(val).strip()
        full_cfg.setdefault("image_presets", {}).setdefault("presets", {})
        _sync_legacy_image_slot(full_cfg, "general")
        if body.is_local is not None:
            general = full_cfg.setdefault("image_presets", {}).setdefault("presets", {}).setdefault("general", {})
            general["is_local"] = bool(body.is_local)
        routes = full_cfg.setdefault("image_presets", {}).setdefault("routes", {})
        for purpose in ("chat_upload", "life_diet", "life_cart", "screen"):
            routes.setdefault(purpose, "general")
        applied.append("vision")
    else:
        _sync_legacy_image_slot(full_cfg, "general")
        applied.append("vision_off")


def _apply_embedding(full_cfg: dict, body: EmbeddingOnboardingInput, applied: list[str]) -> None:
    if not body.enabled:
        applied.append("embedding_skipped")
        return
    emb_cfg = full_cfg.setdefault("embedding", {})
    emb_cfg.setdefault("provider_kind", "openai_compat")
    for field in ("base_url", "model", "api_key"):
        val = getattr(body, field)
        if val is not None and str(val).strip() != "":
            emb_cfg[field] = str(val).strip()
    if body.dim is not None:
        emb_cfg["dim"] = int(body.dim)
    if not emb_cfg.get("base_url") or not emb_cfg.get("model") or not emb_cfg.get("api_key"):
        raise HTTPException(status_code=422, detail="开启向量模型时，请填写 base_url、model 和 api_key")
    applied.append("embedding")


def _prepare_onboarding(body: OnboardingUpdate, auth):
    full_cfg = read_config_file(_cfg_path())
    applied: list[str] = []

    if body.user_display_name is not None:
        full_cfg.setdefault("user", {})["display_name"] = body.user_display_name.strip()[:64]
        applied.append("user_display_name")

    if body.owner_id is not None:
        oid = body.owner_id.strip()
        if oid and not OWNER_ID_RE.match(oid):
            raise HTTPException(status_code=422, detail="用户 QQ 号（owner_id）只能包含字母、数字、下划线或短横线")
        full_cfg.setdefault("scheduler", {})["owner_id"] = oid
        applied.append("owner_id")

    if body.owner_birthday is not None:
        bday = body.owner_birthday.strip()
        if bday and not valid_owner_birthday(bday):
            raise HTTPException(status_code=422, detail="生日必须是合法的 MM-DD 格式，如 04-24")
        full_cfg.setdefault("scheduler", {})["owner_birthday"] = bday
        applied.append("owner_birthday")

    chat_preset_name = _resolve_base_chat_preset_name(full_cfg) or "main-chat"
    if body.chat_model is not None:
        chat_preset_name = _apply_chat_model(full_cfg, body.chat_model, applied)

    if body.multi_routing is not None:
        _apply_multi_routing(full_cfg, body.multi_routing, chat_preset_name, applied)

    if body.tts is not None:
        _apply_tts(full_cfg, body.tts, applied)

    if body.vision is not None:
        _apply_vision(full_cfg, body.vision, applied)

    if body.embedding is not None:
        _apply_embedding(full_cfg, body.embedding, applied)

    tools_summary = None
    if body.enable_all_internal_tools is True:
        tools_summary = apply_enable_all_internal_tools(full_cfg)
        applied.append("internal_tools")

    plan = None
    if tools_summary or body.multi_routing is not None:
        def bindings(cfg):
            mp = cfg.get("model_presets") or {}
            profile = (mp.get("routing_profiles") or {}).get(mp.get("active_routing", "default")) or {}
            return {k: profile.get(k) or _resolve_base_chat_preset_name(cfg) for k in _AUXILIARY_CATEGORIES}
        before, after = bindings(full_cfg.original), bindings(full_cfg)
        routes = [{"task": k, "before": before[k], "after": after[k]} for k in before if body.multi_routing]
        plan = Plan(full_cfg, auth, "onboarding", tools=tools_summary, routing=routes)
    return full_cfg, applied, tools_summary, plan


@router.post("/settings/onboarding/preview", summary="预览问卷权限与路由变更")
async def preview_onboarding(body: OnboardingUpdate, auth=Depends(require_scopes("admin"))):
    plan = _prepare_onboarding(body, auth)[-1]
    if not plan:
        raise HTTPException(422, "没有待预览的权限或路由变更")
    return plan.preview()


@router.put("/settings/onboarding", summary="保存并同步新用户问卷配置")
async def update_onboarding(body: OnboardingUpdate, auth=Depends(require_scopes("admin"))):
    from admin.audit import log_event
    from core import config_loader, llm_client

    full_cfg, applied, tools_summary, plan = _prepare_onboarding(body, auth)
    if plan:
        plan.verify(body.confirmation)
    if not applied:
        return {"ok": True, "applied": [], "tools_summary": None, "onboarding": _snapshot(get_config())}
    write_config_file(_cfg_path(), full_cfg)
    log_event("onboarding_saved", label=auth.label, path="onboarding")
    with applying_saved_config():
        config_loader.reload_config()
        role = plan.apply_role(body.confirmation) if plan else []
        if role:
            log_event("admin_role_tools_saved", label=auth.label, path="onboarding")
        if body.chat_model or body.multi_routing or body.embedding or body.vision or body.tts:
            await llm_client.reload_client()
        return {"ok": True, "applied": applied, "tools_summary": tools_summary,
                "autonomy_changed": role, "onboarding": _snapshot(get_config())}
