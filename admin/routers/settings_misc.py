"""
杂项设置接口：工具开关、上下文轮数、破限预设、TTS 配置
"""
from core.data_paths import safe_character_id

import base64
from typing import Literal, Optional

import yaml
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile

from admin import voice_settings
from pydantic import BaseModel

from admin.auth import require_scopes
from admin.config_control import read_config_file, write_config_file
from core.config_loader import get_config, get_config_path
from core.data_paths import DEFAULT_CHAR_ID

router = APIRouter()
CONFIG_FILE = get_config_path()

# ─── 工具注册表（只读诊断） ─────────────────────────────────────────────────────

@router.get("/tools/registry", summary="获取已注册工具列表（来自 _TOOL_REGISTRY，非 config 列表）")
async def get_tool_registry(auth=Depends(require_scopes("admin"))):
    from core.tool_dispatcher import _TOOL_REGISTRY
    tools = [
        {"name": name, "description": (info.get("description") or info.get("desc") or "").strip()}
        for name, info in _TOOL_REGISTRY.items()
    ]
    return {"tools": tools}


# ─── 上下文轮数 ────────────────────────────────────────────────────────────────

class ContextConfigUpdate(BaseModel):
    max_turns: int


@router.get("/context-config", summary="获取上下文轮数配置")
async def get_context_config(auth=Depends(require_scopes("admin"))):
    cfg = get_config()
    max_turns = cfg.get("memory", {}).get("short_term_rounds") or 20
    return {"max_turns": max_turns}


@router.put("/context-config", summary="修改上下文轮数并热重载")
async def update_context_config(body: ContextConfigUpdate, auth=Depends(require_scopes("admin"))):
    if not (1 <= body.max_turns <= 200):
        raise HTTPException(status_code=422, detail="max_turns 必须在 1~200 之间")

    full_cfg = read_config_file(CONFIG_FILE)

    # 写 memory.short_term_rounds（唯一真值 owner）
    full_cfg.setdefault("memory", {})["short_term_rounds"] = body.max_turns

    write_config_file(CONFIG_FILE, full_cfg)

    from core import config_loader
    config_loader.reload_config()
    return {"message": "上下文轮数已更新", "max_turns": body.max_turns}


# ─── TTS 配置 ──────────────────────────────────────────────────────────────────

class TtsConfigUpdate(BaseModel):
    inherit:        bool = False
    char_id:        Optional[str]   = None
    enabled:         Optional[bool]  = None
    desktop_enabled: Optional[bool]  = None
    api_url:         Optional[str]   = None
    ref_audio:       Optional[str]   = None
    prompt_text:     Optional[str]   = None
    reference_texts: Optional[dict[str, str]] = None
    speed:           Optional[float] = None
    emotion_enabled: Optional[bool]  = None
    emotions:        Optional[dict]  = None
    provider:        Optional[str]   = None
    provider_params: Optional[dict]  = None


class TtsTestRequest(BaseModel):
    text: str = "这是一段 TTS 配置试听。"
    emotion: str = "neutral"
    char_id: Optional[str] = None


class StickerConfigUpdate(BaseModel):
    smart: Optional[bool] = None
    enabled: Optional[bool] = None
    trigger_prob: Optional[float] = None


@router.get("/sticker-config", summary="获取表情包配置")
async def get_sticker_config(auth=Depends(require_scopes("admin"))):
    cfg = get_config().get("sticker", {})
    return {
        "enabled": bool(cfg.get("enabled", True)),
        "trigger_prob": float(cfg.get("trigger_prob", 0.06)),
        **({"smart": cfg["smart"] is True} if "smart" in cfg else {}),
    }


@router.put("/sticker-config", summary="修改表情包配置并热重载")
async def update_sticker_config(body: StickerConfigUpdate, auth=Depends(require_scopes("admin"))):
    if body.trigger_prob is not None and not (0.0 <= body.trigger_prob <= 1.0):
        raise HTTPException(status_code=422, detail="trigger_prob 必须在 0~1 之间")

    full_cfg = read_config_file(CONFIG_FILE)

    sticker_cfg = full_cfg.setdefault("sticker", {})
    if body.enabled is not None:
        sticker_cfg["enabled"] = body.enabled
    if body.smart is not None:
        sticker_cfg["smart"] = body.smart
    if body.trigger_prob is not None:
        sticker_cfg["trigger_prob"] = body.trigger_prob

    write_config_file(CONFIG_FILE, full_cfg)

    from core import config_loader
    config_loader.reload_config()
    return {
        "message": "表情包配置已更新",
        "enabled": bool(sticker_cfg.get("enabled", True)),
        "trigger_prob": float(sticker_cfg.get("trigger_prob", 0.06)),
        **({"smart": sticker_cfg["smart"] is True} if "smart" in sticker_cfg else {}),
    }


@router.get("/tts-config", summary="获取 TTS 配置")
async def get_tts_config(char_id: Optional[str] = None, auth=Depends(require_scopes("admin")),
                         preview_card: Optional[str] = None):
    cfg = get_config().get("tts", {})
    from core.output.voice_adapter import get_provider_status, get_safe_provider_params, get_tts_runtime_status, describe_tts
    from core.output.voice_policy import playback
    binding = _tts_character_binding(char_id) if char_id else None
    card = (binding or {}).get("card_tts_preset")
    resolved_cfg, decision = describe_tts(cfg, char_id, card)
    candidate = card if preview_card is None else (preview_card.strip() or None)
    inheritance = describe_tts(cfg, char_id, candidate, inherit=True)[1] if char_id else None
    if char_id and not binding:
        decision.update(available=False, blocked_by="character_unavailable")
    params = get_safe_provider_params(resolved_cfg)
    provider_blocks = resolved_cfg.get("providers") if isinstance(resolved_cfg.get("providers"), dict) else {}
    safe_provider_blocks = {
        str(name): {key: value for key, value in dict(params or {}).items() if key != "api_key"}
        for name, params in provider_blocks.items()
        if isinstance(params, dict)
    }
    if decision["provider"] == "gsv":
        resolved_cfg = {**resolved_cfg, **{k: params[k] for k in voice_settings.GSV_CONTROLS if k in params}}
    return {
        "enabled":         resolved_cfg.get("enabled",         False),
        "desktop_enabled": cfg.get("desktop_enabled", False),
        "voice_decision": decision,
        "inheritance": inheritance,
        "playback": playback(cfg),
        "api_url":         resolved_cfg.get("api_url",         "http://127.0.0.1:9880"),
        "ref_audio":       resolved_cfg.get("ref_audio",       ""),
        "prompt_text":     resolved_cfg.get("prompt_text",     ""),
        "reference_texts": resolved_cfg.get("reference_texts", {}),
        "speed":           float(resolved_cfg.get("speed",     1.0)),
        "emotion_enabled": resolved_cfg.get("emotion_enabled", False),
        "emotions":        resolved_cfg.get("emotions",        {}),
        "provider":        get_provider_status(resolved_cfg)["provider"],
        "provider_params": params,
        "provider_params_by_provider": safe_provider_blocks,
        "provider_status": get_provider_status(resolved_cfg),
        "runtime_status": get_tts_runtime_status(),
        "char_id": char_id,
        "character_binding": binding,
        "voice_presets": sorted(
            name for name in (cfg.get("presets") or {})
            if isinstance(name, str) and name not in (cfg.get("role_routes") or {}).values()
        ),
        "resource_options": _tts_resource_options(char_id or _current_tts_character_id()),
        "available_providers": [
            {"id": "gsv", "label": "GPT-SoVITS / GSV", "active": True},
            {"id": "openai_compatible", "label": "OpenAI-compatible / cloud", "active": False},
        ],
    }


def _current_tts_character_id() -> str:
    from core import character_context
    return character_context.configured_character_id() or DEFAULT_CHAR_ID


def _tts_resource_options(char_id: str) -> dict:
    from core.userdata_assets import list_assets, validate_character_id
    try:
        validate_character_id(char_id)
    except ValueError:
        # TTS configuration and existing external reference audio remain readable
        # even when a legacy character ID cannot index authored assets.
        return {"reference_audio": [], "gpt_model": [], "sovits_model": [],
                "blocking_reason": "character_id_not_supported_for_assets"}
    return {
        category: [row for row in list_assets(category=category, char_id=char_id) if row["valid"]]
        for category in ("reference_audio", "gpt_model", "sovits_model")
    }


def _tts_character_binding(char_id: str) -> dict | None:
    try:
        from core import character_loader
        char = character_loader.load(char_id)
        ext = getattr(char, "presence_ext", {}) or {}
        from core.output.voice_adapter import role_tts_preset_name
        preset = role_tts_preset_name(char_id)
        presets = get_config().get("tts", {}).get("presets", {})
        return {
            "char_id": char_id,
            "name": getattr(char, "name", char_id),
            "tts_preset": preset,
            "card_tts_preset": ext.get("tts_preset") or None,
            "preset_exists": bool(preset and isinstance(presets, dict) and preset in presets),
        }
    except Exception:
        return None


@router.get("/tts-resources", summary="列出 TTS 可选择的 authored 资源")
async def get_tts_resources(char_id: str = DEFAULT_CHAR_ID, auth=Depends(require_scopes("persona"))):
    return {
        "char_id": char_id,
        "resources": _tts_resource_options(char_id),
        "character": _tts_character_binding(char_id),
    }


@router.put("/tts-config", summary="修改 TTS 配置并热重载")
async def update_tts_config(body: TtsConfigUpdate, auth=Depends(require_scopes("admin"))):
    if body.speed is not None and not (0.5 <= body.speed <= 2.0):
        raise HTTPException(status_code=422, detail="speed 必须在 0.5~2.0 之间")
    if body.reference_texts is not None:
        if len(body.reference_texts) > 64 or any(
            not key or len(key) > 255 or any(ord(ch) < 32 for ch in key)
            or len(value) > 500 for key, value in body.reference_texts.items()
        ):
            raise HTTPException(status_code=422, detail="参考音频文本映射最多 64 项；音频名和文本长度超限")
    if body.provider_params is not None:
        from core.output.gsv_node import RESOURCE_ID_PATTERN, node_url_allowed
        import re
        node_url = body.provider_params.get("node_url", "")
        if not isinstance(node_url, str) or (node_url and not node_url_allowed(node_url)):
            raise HTTPException(status_code=422, detail="GPT-SoVITS 节点 URL 需要私网 IP 或 loopback")
        mapping = body.provider_params.get("node_resources", {})
        if (not isinstance(mapping, dict) or set(mapping) - {"reference", "gpt", "sovits"}
                or any(not isinstance(entries, dict) or len(entries) > 128 or any(
                    not isinstance(resource, str) or not re.fullmatch(RESOURCE_ID_PATTERN, resource)
                    for resource in entries.values()) for entries in mapping.values())):
            raise HTTPException(status_code=422, detail="GPT-SoVITS 节点资源映射无效")
        version = body.provider_params.get("gsv_version", "auto")
        routes = body.provider_params.get("version_models", {})
        if version not in {"auto", "v2", "v3", "v2Pro", "v2ProPlus"}:
            raise HTTPException(status_code=422, detail="不支持的 GPT-SoVITS 版本")
        if not isinstance(routes, dict) or any(
            name not in {"v2", "v3", "v2Pro", "v2ProPlus"}
            or not isinstance(pair, dict)
            or any(key not in {"gpt_model_path", "sovits_model_path"} or not isinstance(value, str) or len(value) > 255
                   for key, value in pair.items())
            for name, pair in routes.items()
        ):
            raise HTTPException(status_code=422, detail="GPT-SoVITS 版本模型路由无效")

    full_cfg = read_config_file(CONFIG_FILE)

    tts_root = full_cfg.setdefault("tts", {})
    tts_cfg = voice_settings.update_target(tts_root, body)
    if body.enabled is not None:
        tts_cfg["enabled"] = body.enabled
    if body.desktop_enabled is not None and not body.char_id:
        voice_settings.set_bar(tts_cfg, body.desktop_enabled)
    if body.api_url is not None:
        tts_cfg["api_url"] = body.api_url
    if body.ref_audio is not None:
        tts_cfg["ref_audio"] = body.ref_audio
    if body.prompt_text is not None:
        tts_cfg["prompt_text"] = body.prompt_text
    if body.reference_texts is not None:
        tts_cfg["reference_texts"] = body.reference_texts
    if body.speed is not None:
        tts_cfg["speed"] = body.speed
    if body.emotion_enabled is not None:
        tts_cfg["emotion_enabled"] = body.emotion_enabled
    if body.emotions is not None:
        tts_cfg["emotions"] = body.emotions
    if body.provider is not None:
        normalized_provider = body.provider.strip().lower()
        if normalized_provider == "gpt_sovits":
            normalized_provider = "gsv"
        if normalized_provider not in {"gsv", "openai_compatible"}:
            raise HTTPException(status_code=422, detail="不支持的 TTS provider")
        tts_cfg["provider"] = normalized_provider
    voice_settings.sync_legacy_controls(tts_cfg, body)
    if body.provider_params is not None:
        provider = str(tts_cfg.get("provider") or tts_root.get("provider") or "gsv")
        provider_blocks = tts_cfg.setdefault("providers", {})
        current = dict(provider_blocks.get(provider) or {})
        for key, value in body.provider_params.items():
            # Empty secret input means keep an already configured credential.
            if key == "api_key" and value == "":
                continue
            current[key] = value
        provider_blocks[provider] = current

    write_config_file(CONFIG_FILE, full_cfg)

    from core import config_loader
    config_loader.reload_config()
    from core.output.voice_adapter import get_provider_status, get_safe_provider_params, resolve_tts_config
    tts_cfg = resolve_tts_config(body.char_id, base=tts_root)
    return {
        "message": "TTS 配置已更新",
        "tts": {
            "provider": get_provider_status(tts_cfg)["provider"],
            "provider_params": get_safe_provider_params(tts_cfg),
            "provider_status": get_provider_status(tts_cfg),
        },
    }


@router.post("/tts-config/test", summary="试听当前 TTS provider")
async def test_tts_config(body: TtsTestRequest, auth=Depends(require_scopes("admin"))):
    text = body.text.strip()
    if not text:
        raise HTTPException(status_code=422, detail="text 不能为空")
    if len(text) > 500:
        raise HTTPException(status_code=422, detail="试听文本不能超过 500 字")
    from core.output.voice_adapter import get_provider_status, synthesize, resolve_tts_config
    if body.char_id is not None:
        voice_settings.validate_role(body.char_id)
    resolved = resolve_tts_config(body.char_id, base=get_config().get("tts", {}))
    if not resolved.get("enabled"):
        raise HTTPException(status_code=409, detail="语音合成未开启")
    status = get_provider_status(resolved)
    if not status["ready"]:
        raise HTTPException(status_code=409, detail=status["reason"])
    if status["transport"] == "private_node":
        from core.output.gsv_node import GsvNodeError
        try:
            audio = await synthesize(text, body.emotion, char_id=body.char_id, raise_node_error=True)
        except GsvNodeError as error:
            status_code = {"node_timeout": 504, "node_busy": 429, "node_offline": 503,
                           "resource_missing": 409, "node_config_invalid": 409, "unsupported_if_freeze": 422,
                           "reference_text_required": 422, "unsupported_super_sampling": 422}.get(error.code, 502)
            raise HTTPException(status_code, detail=error.code) from None
    else:
        audio = await synthesize(text, body.emotion, char_id=body.char_id)
    if not audio:
        raise HTTPException(status_code=502, detail="TTS 未返回音频；请查看最近合成记录")
    return {"audio_b64": base64.b64encode(audio).decode("ascii"), "mime": "audio/wav", "provider": status["provider"]}


class DesktopTtsUpdate(BaseModel):
    enabled: bool


class DesktopTtsSynthesize(BaseModel):
    text: str
    emotion: str = "neutral"
    char_id: Optional[str] = None
    # Old desktop clients omit this. New clients should name their playback
    # surface so the contract can evolve without desktop-only assumptions.
    scene: Literal["chat", "dream", "video_call", "desktop_pet", "mobile"] = "desktop_pet"


@router.get("/settings/tts-desktop", summary="读取桌面语音播放开关")
async def get_desktop_tts(auth=Depends(require_scopes("persona"))):
    cfg = get_config().get("tts", {})
    return {"enabled": bool(cfg.get("desktop_enabled", False))}


@router.post("/settings/tts-desktop", summary="切换桌面语音播放")
async def update_desktop_tts(body: DesktopTtsUpdate, auth=Depends(require_scopes("persona"))):
    full_cfg = read_config_file(CONFIG_FILE)
    tts_cfg = full_cfg.setdefault("tts", {})
    voice_settings.set_bar(tts_cfg, body.enabled)
    write_config_file(CONFIG_FILE, full_cfg)
    from core import config_loader
    config_loader.reload_config()
    return {"message": "桌面语音播放开关已更新", "enabled": body.enabled}


@router.post("/tts/synthesize", summary="为客户端消息按需合成语音")
async def synthesize_desktop_tts(body: DesktopTtsSynthesize, request: Request, auth=Depends(require_scopes("persona"))):
    from core.output.voice_adapter import resolve_tts_config
    session = request.headers.get("X-Presence-Session")
    char_id = voice_settings.voice_target(body.char_id, session, auth.label)
    cfg = resolve_tts_config(char_id, base=get_config().get("tts", {}))
    if not cfg.get("enabled", False):
        raise HTTPException(status_code=409, detail="TTS 服务未开启")
    from core.output.voice_adapter import clean_tts_text, synthesize
    text = clean_tts_text(body.text)
    if not text:
        raise HTTPException(status_code=422, detail="text 不能为空")
    if len(text) > 4000:
        raise HTTPException(status_code=422, detail="单条语音文本不能超过 4000 字")
    audio = await synthesize(text, body.emotion, char_id=char_id)
    if char_id != voice_settings.voice_target(body.char_id, session, auth.label):
        raise HTTPException(409, "voice_target_changed")
    current = resolve_tts_config(char_id, base=get_config().get("tts", {}))
    from core.output.voice_adapter import get_provider_config
    if not current.get("enabled") or get_provider_config(current) != get_provider_config(cfg):
        raise HTTPException(409, "voice_config_changed")
    if not audio:
        raise HTTPException(status_code=502, detail="TTS 未返回音频，请检查 API 与参考音频配置")
    return {"audio_b64": base64.b64encode(audio).decode("ascii"), "mime": "audio/wav"}


# ─── 自动播放语音开关（五场景） ────────────────────────────────────────────────

class TtsAutoPlayUpdate(BaseModel):
    chat: Optional[bool] = None
    dream: Optional[bool] = None
    video_call: Optional[bool] = None
    desktop_pet: Optional[bool] = None
    mobile: Optional[bool] = None


@router.get("/settings/tts-auto-play", summary="读取五个场景的自动播放语音开关")
async def get_tts_auto_play(auth=Depends(require_scopes("persona"))):
    from core.output.voice_policy import playback
    return playback(get_config().get("tts", {}))


@router.post("/settings/tts-auto-play", summary="修改五个场景的自动播放语音开关")
async def update_tts_auto_play(body: TtsAutoPlayUpdate, auth=Depends(require_scopes("persona"))):
    full_cfg = read_config_file(CONFIG_FILE)

    tts_cfg = full_cfg.setdefault("tts", {})
    auto_play_cfg = tts_cfg.setdefault("auto_play", {})

    updates = body.model_dump(exclude_none=True)
    auto_play_cfg.update(updates)

    write_config_file(CONFIG_FILE, full_cfg)

    from core import config_loader
    config_loader.reload_config()

    from core.output.voice_policy import playback
    return {"message": "自动播放语音开关已更新", **playback(get_config().get("tts", {}))}


# ─── 聊天模式 ──────────────────────────────────────────────────────────────────

_VALID_MODES = {"chat", "roleplay"}


class ChatModeUpdate(BaseModel):
    mode: str


@router.get("/chat-mode", summary="获取当前聊天模式")
async def get_chat_mode(auth=Depends(require_scopes("persona"))):
    mode = get_config().get("chat", {}).get("mode", "chat")
    return {"mode": mode}


@router.put("/chat-mode", summary="切换聊天模式（chat / roleplay）")
async def update_chat_mode(body: ChatModeUpdate, auth=Depends(require_scopes("persona"))):
    if body.mode not in _VALID_MODES:
        raise HTTPException(status_code=422, detail="mode 只接受 'chat' 或 'roleplay'")

    full_cfg = read_config_file(CONFIG_FILE)

    full_cfg.setdefault("chat", {})["mode"] = body.mode

    write_config_file(CONFIG_FILE, full_cfg)

    from core import config_loader
    config_loader.reload_config()
    return {"message": f"聊天模式已切换为 {body.mode}", "mode": body.mode}


# ─── 对话风格（chat.style）────────────────────────────────────────────────────

_VALID_STYLES = {"chat", "roleplay"}


class ChatStyleUpdate(BaseModel):
    style: str


@router.get("/chat-style", summary="获取当前对话风格")
async def get_chat_style(auth=Depends(require_scopes("persona"))):
    style = get_config().get("chat", {}).get("style", "roleplay")
    return {"style": style}


@router.put("/chat-style", summary="切换对话风格（chat=沉浸式对话 / roleplay=沉浸式角色扮演）")
async def update_chat_style(body: ChatStyleUpdate, auth=Depends(require_scopes("persona"))):
    if body.style not in _VALID_STYLES:
        raise HTTPException(status_code=422, detail="style 只接受 'chat' 或 'roleplay'")

    full_cfg = read_config_file(CONFIG_FILE)

    full_cfg.setdefault("chat", {})["style"] = body.style

    write_config_file(CONFIG_FILE, full_cfg)

    from core import config_loader
    config_loader.reload_config()
    return {"message": f"对话风格已切换为 {body.style}", "style": body.style}


# ─── 分条发送开关 ──────────────────────────────────────────────────────────────

@router.get("/chat-multi-message", summary="获取分条发送开关状态")
async def get_multi_message(auth=Depends(require_scopes("persona"))):
    enabled = get_config().get("chat", {}).get("multi_message", False)
    return {"multi_message": enabled}


@router.put("/chat-multi-message", summary="切换分条发送开关")
async def update_multi_message(body: dict, auth=Depends(require_scopes("persona"))):
    enabled = bool(body.get("enabled", False))
    full_cfg = read_config_file(CONFIG_FILE)

    full_cfg.setdefault("chat", {})["multi_message"] = enabled

    write_config_file(CONFIG_FILE, full_cfg)

    from core import config_loader
    config_loader.reload_config()
    return {"message": f"分条发送已{'启用' if enabled else '禁用'}", "multi_message": enabled}


# ─── 生成后段落兜底（Brief 72） ───────────────────────────────────────────────

class OutputSegmentEnforceUpdate(BaseModel):
    enabled: bool
    min_len: Optional[int] = None


@router.get("/output-segment-enforce", summary="获取生成后段落兜底配置")
async def get_output_segment_enforce(auth=Depends(require_scopes("persona"))):
    from core.output.segment_enforcer import get_segment_enforce_settings

    enabled, min_len = get_segment_enforce_settings()
    return {"enabled": enabled, "min_len": min_len}


@router.put("/output-segment-enforce", summary="修改生成后段落兜底配置（热生效）")
async def update_output_segment_enforce(
    body: OutputSegmentEnforceUpdate,
    auth=Depends(require_scopes("persona")),
):
    if body.min_len is not None and not (1 <= body.min_len <= 5000):
        raise HTTPException(status_code=422, detail="min_len 必须在 1~5000 之间")

    full_cfg = read_config_file(CONFIG_FILE)

    segment_cfg = full_cfg.setdefault("output", {}).setdefault("segment_enforce", {})
    segment_cfg["enabled"] = body.enabled
    if body.min_len is not None:
        segment_cfg["min_len"] = body.min_len

    write_config_file(CONFIG_FILE, full_cfg)

    from core import config_loader
    config_loader.reload_config()
    from core.output.segment_enforcer import get_segment_enforce_settings

    enabled, min_len = get_segment_enforce_settings()
    return {
        "message": "生成后段落兜底配置已更新，下一轮对话起作用",
        "enabled": enabled,
        "min_len": min_len,
    }


# ─── Prompt 层级消融开关（CC 任务 23 · B6） ─────────────────────────────────────

class PromptAblationUpdate(BaseModel):
    disabled_layers: list[str]
    perception_block_disabled: bool


@router.get("/prompt-ablation", summary="获取 Prompt 层级消融开关状态")
async def get_prompt_ablation(auth=Depends(require_scopes("admin"))):
    from core.prompt_ablation import get_state, ALWAYS_ON
    from core.prompt_builder import KNOWN_LAYERS

    state = get_state()
    return {
        "known_layers": [{"layer": name, "desc": desc} for name, desc in KNOWN_LAYERS],
        "always_on": sorted(ALWAYS_ON),
        "disabled_layers": sorted(state["disabled_layers"]),
        "perception_block_disabled": state["perception_block_disabled"],
    }


@router.put("/prompt-ablation", summary="修改 Prompt 层级消融开关（进程内热生效）")
async def update_prompt_ablation(body: PromptAblationUpdate, auth=Depends(require_scopes("admin"))):
    from core.prompt_ablation import set_state, ALWAYS_ON
    from core.prompt_builder import KNOWN_LAYERS

    known_names = {name for name, _ in KNOWN_LAYERS}
    unknown = [l for l in body.disabled_layers if l not in known_names]
    if unknown:
        raise HTTPException(status_code=422, detail=f"未知层名: {unknown}")

    always_on_hit = set(body.disabled_layers) & ALWAYS_ON
    if always_on_hit:
        raise HTTPException(status_code=422, detail=f"不可消融层: {sorted(always_on_hit)}")

    try:
        state = set_state(body.disabled_layers, body.perception_block_disabled)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    return {
        "message": "层级消融开关已更新，下一轮对话起作用",
        "disabled_layers": sorted(state["disabled_layers"]),
        "perception_block_disabled": state["perception_block_disabled"],
    }


# ─── Dream Prompt 层级消融开关（与 Reality 完全分离）──────────────────────────

class DreamPromptAblationUpdate(BaseModel):
    disabled_layers: list[str]


@router.get("/dream-prompt-ablation", summary="获取 Dream Prompt 层级消融状态")
async def get_dream_prompt_ablation(auth=Depends(require_scopes("admin"))):
    from core.dream.dream_prompt_ablation import ALWAYS_ON, KNOWN_LAYERS, get_state

    state = get_state()
    return {
        "known_layers": [{"layer": name, "desc": desc} for name, desc in KNOWN_LAYERS],
        "always_on": sorted(ALWAYS_ON),
        "disabled_layers": sorted(state["disabled_layers"]),
    }


@router.put("/dream-prompt-ablation", summary="修改 Dream Prompt 层级消融状态")
async def update_dream_prompt_ablation(
    body: DreamPromptAblationUpdate,
    auth=Depends(require_scopes("admin")),
):
    from core.dream.dream_prompt_ablation import set_state

    try:
        state = set_state(body.disabled_layers)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {
        "message": "Dream 层级消融开关已更新，下一轮梦境对话起作用",
        "disabled_layers": sorted(state["disabled_layers"]),
    }


# ---------------------------------------------------------------------------
# /settings/mail — 配置中心「可选」层：邮件通道完整配置（用户反馈补遗）
# enabled 总开关已经过 /settings/feature-flags 暴露；这里补齐 smtp 明细字段，
# 不然用户只能手改 config.yaml。占位符/掩码处理复用 settings_llm 的既有约定。
# ---------------------------------------------------------------------------

class MailSettingsUpdate(BaseModel):
    backend:        Optional[Literal["smtp", "gmail_api"]] = None
    enabled:        Optional[bool] = None
    connection_mode: Optional[Literal["auto", "direct", "proxy"]] = None
    smtp_host:      Optional[str]  = None
    smtp_port:      Optional[int]  = None
    proxy_url:      Optional[str]  = None
    smtp_user:      Optional[str]  = None
    smtp_password:  Optional[str]  = None
    from_addr:      Optional[str]  = None
    from_name:      Optional[str]  = None
    to_addr:        Optional[str]  = None
    subject_prefix: Optional[str]  = None


def _mail_view(cfg: dict) -> dict:
    from admin.secret_display import looks_placeholder, mask_key

    target = cfg.get("mail", {})
    backend = target.get("backend", "smtp")
    password = str(target.get("smtp_password") or "")
    required_filled = not any(
        looks_placeholder(target.get(k, ""))
        for k in ("smtp_host", "smtp_user", "smtp_password", "to_addr")
    )
    configured = required_filled
    if backend == "gmail_api":
        from core.mail import gmail

        from core import character_context

        configured = bool(not looks_placeholder(target.get("to_addr", ""))
                          and gmail.allowed(gmail.owner(), character_context.configured_character_id(), gmail.SEND))
    return {
        "enabled":         bool(target.get("enabled", False)),
        "connection_mode": target.get("connection_mode", "auto"),
        "smtp_host":       "" if looks_placeholder(target.get("smtp_host", "")) else target.get("smtp_host", ""),
        "smtp_port":       int(target.get("smtp_port", 587) or 587),
        "proxy_url":       "" if looks_placeholder(target.get("proxy_url", "")) else target.get("proxy_url", ""),
        "smtp_user":       "" if looks_placeholder(target.get("smtp_user", "")) else target.get("smtp_user", ""),
        "smtp_password_masked": mask_key(password) if password and not looks_placeholder(password) else "",
        "smtp_password_set":    bool(password) and not looks_placeholder(password),
        "from_addr":       "" if looks_placeholder(target.get("from_addr", "")) else target.get("from_addr", ""),
        "from_name":       target.get("from_name", ""),
        "to_addr":         "" if looks_placeholder(target.get("to_addr", "")) else target.get("to_addr", ""),
        "subject_prefix":  target.get("subject_prefix", ""),
        "backend":         backend,
        "configured":      configured,
    }


@router.get("/settings/mail", summary="读取邮件通道完整配置（配置中心可选层）")
async def get_mail_settings(auth=Depends(require_scopes("admin"))):
    return _mail_view(get_config())


@router.put("/settings/mail", summary="写入邮件通道完整配置并热重载（配置中心可选层）")
async def update_mail_settings(body: MailSettingsUpdate, auth=Depends(require_scopes("admin"))):
    if body.smtp_port is not None and not (1 <= body.smtp_port <= 65535):
        raise HTTPException(status_code=422, detail="smtp_port 必须在 1~65535 之间")
    backend = body.backend or get_config().get("mail", {}).get("backend", "smtp")
    if backend == "smtp" and body.connection_mode == "proxy" and not (body.proxy_url or get_config().get("mail", {}).get("proxy_url")):
        raise HTTPException(status_code=422, detail="代理模式需要 proxy_url")

    full_cfg = read_config_file(CONFIG_FILE)

    mail_cfg = full_cfg.setdefault("mail", {})
    updates: dict = {}
    for key, value in body.model_dump(exclude_none=True).items():
        if isinstance(value, str):
            value = value.strip()
            if value == "":
                continue  # 留空 = 不修改已有值，与 base-model/embedding 约定一致
        updates[key] = value
    if not updates:
        raise HTTPException(status_code=422, detail="至少提供一个要修改的字段")
    mail_cfg.update(updates)

    write_config_file(CONFIG_FILE, full_cfg)

    from core import config_loader
    config_loader.reload_config()
    return _mail_view(get_config())


# ---------------------------------------------------------------------------
# /settings/anniversaries — 配置中心「可选」层：自定义纪念日 CRUD（用户反馈补遗）
# 顶层 anniversaries: 列表此前只有 letter_writer/festival 消费，config.example.yaml
# 完全未文档化，面板也没有入口——只能手改 yaml。整体替换语义与 /scheduler/config 的
# signatures 字段一致。
# ---------------------------------------------------------------------------

class AnniversaryItem(BaseModel):
    key:          str
    month:        int
    day:          int
    year_start:   Optional[int] = None  # 起算年份；留空 = 每年都当作"当年"（不计年数，只年年重复 prompt_zero）
    prompt_zero:  str = ""              # years==0 时使用（year_start 留空时恒定使用这条）
    prompt_years: str = ""              # years>0 时使用，可用 {char}/{years} 占位符


class AnniversariesUpdate(BaseModel):
    anniversaries: list[AnniversaryItem]


@router.get("/settings/anniversaries", summary="读取自定义纪念日列表（配置中心可选层）")
async def get_anniversaries(auth=Depends(require_scopes("admin"))):
    return {"anniversaries": get_config().get("anniversaries", [])}


@router.put("/settings/anniversaries", summary="整体替换自定义纪念日列表并热重载（配置中心可选层）")
async def update_anniversaries(body: AnniversariesUpdate, auth=Depends(require_scopes("admin"))):
    from datetime import date as _date

    for item in body.anniversaries:
        if not item.key.strip():
            raise HTTPException(status_code=422, detail="纪念日 key 不能为空")
        try:
            _date(2000, item.month, item.day)  # 2000 闰年，允许 02-29
        except ValueError:
            raise HTTPException(status_code=422, detail=f"日期非法: {item.month:02d}-{item.day:02d}")

    full_cfg = read_config_file(CONFIG_FILE)

    saved = []
    for item in body.anniversaries:
        entry = {"key": item.key.strip(), "month": item.month, "day": item.day}
        if item.year_start is not None:
            entry["year_start"] = item.year_start
        if item.prompt_zero.strip():
            entry["prompt_zero"] = item.prompt_zero.strip()
        if item.prompt_years.strip():
            entry["prompt_years"] = item.prompt_years.strip()
        saved.append(entry)
    full_cfg["anniversaries"] = saved

    write_config_file(CONFIG_FILE, full_cfg)

    from core import config_loader
    config_loader.reload_config()
    return {"anniversaries": saved}


# ---------------------------------------------------------------------------
# /settings/diary — 配置中心「可选」层：Obsidian 日记读取路径（用户反馈补遗）
# core/tools/diary_reader.py 读 diary.obsidian_path，此前只能手改 config.yaml。
# 只暴露路径本身；diary.characters 白名单不在本页编辑，写入时原样保留。
# ---------------------------------------------------------------------------

class DiarySettingsUpdate(BaseModel):
    obsidian_path: str


@router.get("/settings/diary", summary="读取 Obsidian 日记读取路径（配置中心可选层）")
async def get_diary_settings(char_id: str | None = None, auth=Depends(require_scopes("admin"))):
    from core.prompt_asset_selection import active_character
    from core.data_paths import safe_user_id
    char_id = safe_character_id(char_id) if char_id else active_character()
    path = str(get_config().get("diary", {}).get("by_character", {}).get(char_id, {}).get("obsidian_path") or "")
    return {"obsidian_path": path, "configured": bool(path.strip()), "char_id": char_id}


@router.put("/settings/diary", summary="写入 Obsidian 日记读取路径并热重载（配置中心可选层）")
async def update_diary_settings(body: DiarySettingsUpdate, char_id: str | None = None, auth=Depends(require_scopes("admin"))):
    from core.prompt_asset_selection import active_character
    from core.data_paths import safe_user_id
    char_id = safe_character_id(char_id) if char_id else active_character()
    path = body.obsidian_path.strip()
    if not path:
        raise HTTPException(status_code=422, detail="obsidian_path 不能为空")

    full_cfg = read_config_file(CONFIG_FILE)

    full_cfg.setdefault("diary", {}).setdefault("by_character", {}).setdefault(char_id, {})["obsidian_path"] = path

    write_config_file(CONFIG_FILE, full_cfg)

    from core import config_loader
    config_loader.reload_config()
    return {"obsidian_path": path, "configured": True, "char_id": char_id}


# ---------------------------------------------------------------------------
# /settings/coplay-games — 配置中心「可选」层：coplay 后台游戏进程检测白名单
# core/coplay/watcher.py 靠 config.coplay.game_whitelist（[{name, process_name,
# save_dir?}, ...]）做非 Steam 游戏的 psutil 进程名匹配；此前只能手改 config.yaml。
# 整体替换语义与 /settings/anniversaries 一致。
# ---------------------------------------------------------------------------

class GameWhitelistEntry(BaseModel):
    name:         str
    process_name: str
    save_dir:     Optional[str] = None  # 可选：存档目录，供 coplay 存档变化检测用


class CoplayGamesUpdate(BaseModel):
    game_whitelist: list[GameWhitelistEntry]


@router.get("/settings/coplay-games", summary="读取 coplay 后台游戏进程检测白名单（配置中心可选层）")
async def get_coplay_games(auth=Depends(require_scopes("admin"))):
    return {"game_whitelist": get_config().get("coplay", {}).get("game_whitelist", []) or []}


@router.put("/settings/coplay-games", summary="整体替换 coplay 后台游戏进程检测白名单并热重载（配置中心可选层）")
async def update_coplay_games(body: CoplayGamesUpdate, auth=Depends(require_scopes("admin"))):
    saved: list[dict] = []
    seen_proc: set[str] = set()
    for item in body.game_whitelist:
        name = item.name.strip()
        proc = item.process_name.strip()
        if not name or not proc:
            raise HTTPException(status_code=422, detail="name 和 process_name 均不能为空")
        proc_key = proc.lower()
        if proc_key.endswith(".exe"):
            proc_key = proc_key[:-4]
        if proc_key in seen_proc:
            raise HTTPException(status_code=422, detail=f"process_name 重复（去掉 .exe 后）: {proc}")
        seen_proc.add(proc_key)
        entry: dict = {"name": name, "process_name": proc}
        if item.save_dir and item.save_dir.strip():
            entry["save_dir"] = item.save_dir.strip()
        saved.append(entry)

    full_cfg = read_config_file(CONFIG_FILE)

    full_cfg.setdefault("coplay", {})["game_whitelist"] = saved

    write_config_file(CONFIG_FILE, full_cfg)

    from core import config_loader
    config_loader.reload_config()
    return {"game_whitelist": saved}
