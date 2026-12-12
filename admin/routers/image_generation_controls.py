"""Admin-only image-generation discovery, routing and production-path probes."""
import time

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from admin.auth import require_scopes
from admin.config_control import read_config_file, write_config_file
from core import config_loader, image_gen, character_context
from core.image_protocol.errors import GenerationError
from core.image_protocol.routes import capabilities

router = APIRouter(dependencies=[Depends(require_scopes("admin"))])


class Discovery(BaseModel):
    base_url: str
    api_key: str = ""
    preset_name: str | None = None
    provider_kind: str = "auto"
    search: str = "FLUX"


@router.post("/image-gen-presets/discover")
async def discover_image_models(body: Discovery):
    from core.model_discovery import catalogue_url, discover
    saved = image_gen.catalog()["presets"].get(body.preset_name, {})
    if body.preset_name and not saved:
        raise HTTPException(404, "生图连接不存在")
    try:
        if body.provider_kind == "venice":
            from core.venice_images import api_root
            body.base_url = api_root(body.base_url)
        from urllib.parse import urlsplit
        if body.provider_kind == "async" or urlsplit(body.base_url).hostname == "queue.fal.run":
            return {"status": "unsupported", "models": []}
        native = body.provider_kind == "gemini" or (
            body.provider_kind == "auto" and urlsplit(body.base_url).hostname == "generativelanguage.googleapis.com"
            and not body.base_url.rstrip("/").endswith("/openai"))
        def root(value):
            return value.rstrip("/") + "/v1beta" if native and not urlsplit(value).path.rstrip("/") else value
        protocol = "gemini_generate_content" if native else "chat_completions"
        url = catalogue_url(root(body.base_url), protocol)
        key = body.api_key.strip()
        if not key and saved.get("api_key"):
            if url != catalogue_url(root(saved["base_url"]), protocol):
                return {"status": "key_required", "models": []}
            key = saved["api_key"]
        if body.provider_kind == "venice":
            from core.venice_images import discover as venice_discover
            return await venice_discover(body.base_url, key)
        if body.provider_kind == "runware":
            from core.runware_images import discover as runware_discover
            return await runware_discover(body.base_url, key, body.search)
        return await discover(root(body.base_url), key, protocol, "bearer")
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


class DefaultPreset(BaseModel):
    default_preset: str


class PromptConstraints(BaseModel):
    selected: str = ""
    custom: str = ""
    presets: dict[str, str]


@router.put("/image-gen-presets/prompt-constraints")
async def set_prompt_constraints(body: PromptConstraints):
    if len(body.presets) > 50 or any(not key.strip() or len(key) > 80 or key == "__custom__" or len(value) > 4000 for key, value in body.presets.items()) or len(body.custom) > 4000:
        raise HTTPException(422, "最多50个约束预设；名称1–80字符，内容最多4000字符")
    if body.selected and body.selected != "__custom__" and body.selected not in body.presets:
        raise HTTPException(422, "选中的约束预设不存在")
    path = config_loader.get_config_path()
    cfg = read_config_file(path)
    cfg.setdefault("image_gen", {})["prompt_constraints"] = body.model_dump()
    write_config_file(path, cfg)
    config_loader.reload_config()
    return body.model_dump()


@router.put("/image-gen-presets/default-preset")
async def set_image_default(body: DefaultPreset):
    path = config_loader.get_config_path()
    cfg = read_config_file(path)
    block = cfg.setdefault("image_gen", {})
    name = body.default_preset.strip()
    if name and name not in block.get("presets", {}):
        raise HTTPException(422, "默认生图连接不存在")
    block["default_preset"] = name
    write_config_file(path, cfg)
    config_loader.reload_config()
    return {"default_preset": name}


@router.post("/image-gen-presets/presets/{name}/test")
async def test_image_preset(name: str):
    """Explicit billable generation; discard image and never create a chat turn."""
    from core.tools.image_gen import request_image
    preset = image_gen.catalog()["presets"].get(name)
    if not preset:
        raise HTTPException(404, "生图连接不存在")
    if not image_gen.connection_ready(preset):
        raise HTTPException(422, "请先填写服务地址和模型")
    configured_model = preset["model"]
    if preset.get("test_model"):
        preset = {**preset, "model": preset["test_model"], "extra_params": preset.get("test_extra_params") or {}}
    tested_model = preset["model"]
    state = {"configured_model": configured_model, "tested_model": tested_model,
             "same_model": configured_model == tested_model}
    started = time.perf_counter()
    try:
        result = await request_image("A small blue circle on a white background.", {"name": name, **preset},
                                     char_id=character_context.configured_character_id(), batch=True)
        state.update(ok=True, bytes=sum(len(data) for data, _ in result.images), count=len(result.images),
                     protocol=result.protocol, fallback=result.fallback, cache_hit=result.cache_hit)
    except Exception as exc:
        error = exc if isinstance(exc, GenerationError) else GenerationError("upstream")
        state.update(ok=False, error_category=error.error_category, message=str(error),
                     protocol=error.protocol, fallback=error.fallback, cache_hit=error.cache_hit)
    return {**state, "duration_ms": int((time.perf_counter() - started) * 1000)}


@router.delete("/image-gen-presets/presets/{name}/capabilities")
async def clear_image_capabilities(name: str):
    preset = image_gen.catalog()["presets"].get(name)
    if not preset:
        raise HTTPException(404, "生图连接不存在")
    rows = capabilities({"name": name, **preset}, character_context.configured_character_id(), clear=True)
    return {"ok": True, "cleared": len(rows)}


def _reference_owner(char_id: str) -> str:
    from core.asset_registry import get_registry

    try:
        get_registry().resolve(char_id, "character")
    except ValueError as exc:
        raise HTTPException(404, "角色不存在") from exc
    return str(config_loader.get_config().get("scheduler", {}).get("owner_id", "owner"))


@router.get("/image-gen-presets/character-reference/{char_id}")
def character_reference_status(char_id: str):
    from core.character_image_reference import exists

    return {"configured": exists(_reference_owner(char_id), char_id)}


@router.get("/image-gen-presets/character-reference/{char_id}/preview")
def character_reference_preview(char_id: str):
    from core.character_image_reference import read

    raw = read(_reference_owner(char_id), char_id)
    if raw is None:
        raise HTTPException(404, "尚未固定参考图")
    return Response(raw, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.put("/image-gen-presets/character-reference/{char_id}")
async def upload_character_reference(char_id: str, file: UploadFile):
    from starlette.concurrency import run_in_threadpool
    from core.character_image_reference import MAX_UPLOAD_BYTES, save

    uid = _reference_owner(char_id)
    raw = await file.read(MAX_UPLOAD_BYTES + 1)
    try:
        await run_in_threadpool(save, uid, char_id, raw)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"configured": True}


@router.delete("/image-gen-presets/character-reference/{char_id}")
def delete_character_reference(char_id: str):
    from core.character_image_reference import remove

    remove(_reference_owner(char_id), char_id)
    return {"configured": False}
