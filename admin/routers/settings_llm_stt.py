"""Speech-to-text presets, routes and vocabulary settings.

Split from settings_llm: /stt-presets and /stt-vocabulary.
"""

from typing import Optional

from pydantic import BaseModel

from fastapi import APIRouter, Depends, HTTPException
from admin.auth import require_scopes
from admin.routers.settings_llm_shared import (
    config_file, get_config, read_config_file, write_config_file,
)

router = APIRouter()


class SttConnection(BaseModel):
    base_url: str
    model: str
    api_key: str = ""
    timeout_seconds: Optional[float] = None
    direct: Optional[bool] = None
    verbose_json: Optional[bool] = None


class SttPurpose(BaseModel):
    enabled: bool = False
    voice_message: str = ""
    fallback_voice_message: Optional[str] = None


class SttVocabularyEntry(BaseModel):
    heard: str
    canonical: str


class SttVocabularyUpdate(BaseModel):
    enabled: bool = False
    entries: list[SttVocabularyEntry] = []


@router.get("/stt-vocabulary", summary="语音识别自定义词")
async def get_stt_vocabulary(_auth=Depends(require_scopes("admin"))):
    from core.stt_vocabulary import settings
    return settings()


@router.put("/stt-vocabulary", summary="保存语音识别自定义词")
async def save_stt_vocabulary(body: SttVocabularyUpdate, _auth=Depends(require_scopes("admin"))):
    from core.stt_vocabulary import validate
    try:
        block = validate(body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    cfg = read_config_file(config_file())
    cfg["stt_vocabulary"] = block
    write_config_file(config_file(), cfg)
    from core.config_loader import reload_config
    reload_config()
    return block


@router.get("/stt-presets", summary="语音识别命名连接与有效状态")
async def get_stt_presets(auth=Depends(require_scopes("admin"))):
    from core.audio_perception import snapshot
    return snapshot()


@router.put("/stt-presets/presets/{name}", summary="保存语音识别连接")
async def save_stt_preset(name: str, body: SttConnection, auth=Depends(require_scopes("admin"))):
    from core.image_presets import validate_name
    from core.audio_perception import validate_preset, snapshot
    cfg = read_config_file(config_file())
    block = cfg.setdefault("stt_presets", {"enabled": False, "presets": {}, "routes": {}})
    presets = block.setdefault("presets", {})
    data = {**(presets.get(name) or {}), **body.model_dump(exclude_none=True)}
    if not data["api_key"]:
        data["api_key"] = (presets.get(name) or {}).get("api_key", "")
    try:
        name = validate_name(name)
        presets[name] = validate_preset(data)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    write_config_file(config_file(), cfg)
    from core.config_loader import reload_config
    reload_config()
    return snapshot()


@router.put("/stt-presets/routes", summary="保存语音识别用途与开关")
async def save_stt_route(body: SttPurpose, auth=Depends(require_scopes("admin"))):
    cfg = read_config_file(config_file())
    block = cfg.setdefault("stt_presets", {"enabled": False, "presets": {}, "routes": {}})
    if body.voice_message and body.voice_message not in block.get("presets", {}):
        raise HTTPException(status_code=422, detail="Unknown STT connection")
    if body.enabled and not body.voice_message:
        raise HTTPException(status_code=422, detail="Select an STT connection first")
    fallback = body.fallback_voice_message
    if fallback is not None:
        if fallback and (not body.voice_message or fallback == body.voice_message or fallback not in block.get("presets", {})):
            raise HTTPException(status_code=422, detail="Select a different saved backup STT connection")
        block["fallbacks"] = {"voice_message": fallback} if fallback else {}
    elif (block.get("fallbacks") or {}).get("voice_message") == body.voice_message:
        block["fallbacks"] = {}
    block["enabled"] = body.enabled
    block["routes"] = {"voice_message": body.voice_message}
    write_config_file(config_file(), cfg)
    from core.config_loader import reload_config
    from core.audio_perception import snapshot
    reload_config()
    return snapshot()
