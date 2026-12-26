"""Image connection presets / routes and image-generation presets.

Split from settings_llm: /image-presets, /inference-gpu-limits and
/image-gen-presets, plus the legacy image slot/route sync helpers shared
with the vision routes.
"""

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict

from fastapi import APIRouter, Depends, HTTPException
from admin.auth import require_scopes
from admin.config_control import applying_saved_config
from admin.routers.settings_llm_shared import (
    _image_presets_block, _sync_legacy_image_route, _sync_legacy_image_slot,
    config_file, get_config, read_config_file, write_config_file,
)

router = APIRouter()


class ImagePresetUpsert(BaseModel):
    kind: Optional[Literal["vision", "ocr"]] = None
    enabled: Optional[bool] = None
    provider: Optional[str] = None
    api_protocol: Optional[str] = None
    model: Optional[str] = None
    base_url: Optional[str] = None
    endpoint_url: Optional[str] = None
    api_key: Optional[str] = None
    is_local: Optional[bool] = None
    camera_private_endpoint: Optional[str] = None


class ImageRoutesUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    artifact_vision: Optional[str] = None
    chat_upload: Optional[str] = None
    chat_native: Optional[bool] = None
    chat_index: Optional[bool] = None
    life_diet: Optional[str] = None
    life_cart: Optional[str] = None
    life_bill: Optional[str] = None
    phone_automation: Optional[str] = None
    video_call: Optional[str] = None
    video_call_tool: Optional[str] = None
    screen: Optional[str] = None
    computer_use: Optional[str] = None
    # purpose -> fallback connection name; "" clears it. Screen and chat uploads accept one.
    fallbacks: Optional[dict[str, str]] = None


@router.get("/image-presets", summary="命名图像连接与用途路由")
async def get_image_presets(auth=Depends(require_scopes("admin"))):
    from core.image_presets import snapshot
    from core.video_call import connection_state, TOOL_PURPOSE
    cfg = get_config()
    return {**snapshot(cfg), "camera_states": [connection_state(cfg, purpose)
            for purpose in ("video_call", TOOL_PURPOSE)]}


@router.get("/inference-gpu-limits", summary="读取 GPU 并发组和已占用名额")
async def get_inference_gpu_limits(auth=Depends(require_scopes("admin"))):
    from core.inference_resources import snapshot
    return snapshot(get_config())


@router.put("/inference-gpu-limits", summary="更新 GPU 并发组")
async def update_inference_gpu_limits(body: dict, auth=Depends(require_scopes("admin"))):
    from core.inference_resources import snapshot, validate_limits
    try:
        groups = validate_limits(body.get("groups"))
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    if snapshot(get_config())["active"]:
        raise HTTPException(409, "Wait for active GPU requests to finish before changing group limits")
    cfg = read_config_file(config_file())
    cfg["inference_gpu_limits"] = groups
    write_config_file(config_file(), cfg)
    from core.config_loader import reload_config
    return snapshot(reload_config())


@router.put("/image-presets/presets/{name}", summary="新增或更新一个图像连接")
async def upsert_image_preset(name: str, body: ImagePresetUpsert, auth=Depends(require_scopes("admin"))):
    from core.image_presets import validate_name, validate_preset, snapshot
    try:
        name = validate_name(name)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    full_cfg = read_config_file(config_file())
    block = _image_presets_block(full_cfg)
    presets = block.setdefault("presets", {})
    existing = dict(presets.get(name) or {})
    update = body.model_dump(exclude_none=True)
    if "api_key" in update and not str(update["api_key"]).strip():
        update.pop("api_key")
        if existing.get("api_key"):
            update["api_key"] = existing["api_key"]
    merged = {**existing, **update}
    if "camera_private_endpoint" not in update and any(
            key in update and update[key] != existing.get(key) for key in ("base_url", "api_protocol")):
        merged.pop("camera_private_endpoint", None)
    if "kind" not in merged:
        merged["kind"] = "vision"
    try:
        presets[name] = validate_preset(merged)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    write_config_file(config_file(), full_cfg)
    from core import config_loader, llm_client
    config_loader.reload_config()
    await llm_client.reload_client()
    return {"message": f"image connection {name!r} saved", "name": name, **snapshot(full_cfg)}


@router.delete("/image-presets/presets/{name}", summary="删除一个图像连接")
async def delete_image_preset(name: str, auth=Depends(require_scopes("admin"))):
    from core.image_presets import snapshot, referencing_purposes
    full_cfg = read_config_file(config_file())
    block = _image_presets_block(full_cfg)
    if name not in (block.get("presets") or {}):
        raise HTTPException(status_code=404, detail=f"image connection {name!r} 不存在")
    refs = referencing_purposes(name, full_cfg)
    if refs:
        raise HTTPException(status_code=409, detail=f"仍被用途引用: {refs}")
    if len(block["presets"]) <= 1:
        raise HTTPException(status_code=409, detail="不能删除唯一的图像连接")
    del block["presets"][name]
    write_config_file(config_file(), full_cfg)
    from core import config_loader, llm_client
    config_loader.reload_config()
    await llm_client.reload_client()
    return {"message": f"image connection {name!r} deleted", **snapshot(full_cfg)}


class ImageGenPresetUpsert(BaseModel):
    test_model: Optional[str] = None
    test_extra_params: Optional[dict] = None
    description: Optional[str] = None
    show_to_llm: Optional[bool] = None
    supports_edits: Optional[bool] = None
    provider_kind: Optional[str] = None
    base_url: Optional[str] = None
    api_key: Optional[str] = None
    model: Optional[str] = None
    extra_params: Optional[dict] = None
    is_local: Optional[bool] = None


@router.get("/image-gen-presets", summary="图像生成预设快照")
async def get_image_gen_presets(auth=Depends(require_scopes("admin"))):
    from core import image_gen
    from core import character_context
    from core.image_protocol.routes import capabilities
    char_id = character_context.configured_character_id()
    cat = image_gen.catalog(get_config())
    presets = {}
    for name, preset in cat["presets"].items():
        view = dict(preset)
        key = view.pop("api_key", "")
        view["has_api_key"] = bool(key)
        view["ready"] = image_gen.connection_ready(preset)
        view["capabilities"] = capabilities({"name": name, **preset}, char_id)
        presets[name] = view
    return {"enabled": cat["enabled"], "presets": presets, "default_preset": cat["default_preset"],
            "prompt_constraints": cat["prompt_constraints"]}


@router.put("/image-gen-presets/presets/{name}", summary="新增或更新一个图像生成预设")
async def upsert_image_gen_preset(name: str, body: ImageGenPresetUpsert, auth=Depends(require_scopes("admin"))):
    from core.image_gen import validate_name
    try:
        name = validate_name(name)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    full_cfg = read_config_file(config_file())
    block = full_cfg.setdefault("image_gen", {})
    presets = block.setdefault("presets", {})
    existing = dict(presets.get(name) or {})
    update = body.model_dump(exclude_none=True)
    if "api_key" in update and not str(update["api_key"]).strip():
        update.pop("api_key")
        if existing.get("api_key"):
            update["api_key"] = existing["api_key"]
    merged = {**existing, **update}
    if merged.get("provider_kind") == "venice":
        from core.venice_images import api_root
        merged["base_url"] = api_root(str(merged.get("base_url") or ""))
    from urllib.parse import urlsplit
    url = urlsplit(str(merged.get("base_url") or ""))
    if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password or url.query or url.fragment:
        raise HTTPException(422, "请填写有效的 HTTP(S) 生图 API 根地址")
    if not str(merged.get("model") or "").strip():
        raise HTTPException(422, "请填写模型 ID")
    if existing.get("api_key") and existing.get("base_url", "").rstrip("/") != merged["base_url"].rstrip("/") and not str(body.api_key or "").strip():
        raise HTTPException(422, "更换服务地址时请重新输入密钥")
    from core.image_protocol.routes import KINDS
    if merged.setdefault("provider_kind", "auto") not in KINDS:
        raise HTTPException(422, "不支持的生图协议")
    presets[name] = merged
    write_config_file(config_file(), full_cfg)
    from core import config_loader
    config_loader.reload_config()
    return {"message": f"image generation preset {name!r} saved", "name": name}


@router.delete("/image-gen-presets/presets/{name}", summary="删除一个图像生成预设")
async def delete_image_gen_preset(name: str, auth=Depends(require_scopes("admin"))):
    full_cfg = read_config_file(config_file())
    block = full_cfg.get("image_gen") or {}
    presets = block.get("presets") or {}
    if name not in presets:
        raise HTTPException(status_code=404, detail=f"image generation preset {name!r} 不存在")
    if block.get("default_preset") == name:
        raise HTTPException(409, "请先更换默认生图连接")
    del presets[name]
    write_config_file(config_file(), full_cfg)
    from core import config_loader
    config_loader.reload_config()
    return {"message": f"image generation preset {name!r} deleted"}


@router.put("/image-gen-presets/enabled", summary="开关图像生成总闸")
async def set_image_gen_enabled(body: dict, auth=Depends(require_scopes("admin"))):
    full_cfg = read_config_file(config_file())
    block = full_cfg.setdefault("image_gen", {})
    block["enabled"] = bool(body.get("enabled"))
    write_config_file(config_file(), full_cfg)
    from core import config_loader
    config_loader.reload_config()
    return {"enabled": bool(block["enabled"])}


@router.put("/image-presets/routes", summary="保存图像用途到连接的映射")
async def update_image_routes(body: ImageRoutesUpdate, auth=Depends(require_scopes("admin"))):
    from core.image_presets import (FALLBACK_PURPOSES, CAMERA_PURPOSES, PURPOSES,
                                    SCREEN_PURPOSES, computer_use_ready, snapshot, video_call_ready)
    full_cfg = read_config_file(config_file())
    block = _image_presets_block(full_cfg)
    presets = block.get("presets") or {}
    routes = dict(block.get("routes") or {})
    updates = body.model_dump(exclude_none=True)
    fallback_updates = updates.pop("fallbacks", {})
    for option in ("chat_native", "chat_index"):
        if option in updates:
            block[option] = updates.pop(option)
    for purpose, name in updates.items():
        if purpose not in PURPOSES:
            raise HTTPException(status_code=422, detail=f"未知用途 {purpose}")
        if purpose == "artifact_vision" and not name:
            routes.pop(purpose, None)
            continue
        if (purpose in CAMERA_PURPOSES or purpose == "computer_use") and not name:
            routes[purpose] = ""
            continue
        if purpose in SCREEN_PURPOSES and not name:
            # An explicit empty route stays off; popping it would let the legacy
            # phone_automation inheritance switch the screen chain back on.
            routes[purpose] = ""
            continue
        if name not in presets:
            raise HTTPException(status_code=422, detail=f"未知图像连接 {name}")
        if purpose in CAMERA_PURPOSES:
            ready, reason = video_call_ready(presets[name])
            if not ready:
                raise HTTPException(status_code=422, detail=f"视频电话需要本机或已授权私网视觉连接 ({reason})")
        if purpose == "computer_use" and not computer_use_ready(presets[name]):
            raise HTTPException(status_code=422, detail="Computer Use 需要已启用的 Chat Completions 视觉连接，支持已标记本地的本机/私网地址或公网 HTTPS")
        if purpose == "artifact_vision" and presets[name].get("kind", "vision") != "vision":
            raise HTTPException(status_code=422, detail="产物截图检查需要视觉连接")
        if purpose in SCREEN_PURPOSES and presets[name].get("kind") != "vision":
            raise HTTPException(status_code=422, detail="屏幕用途需要 vision 类型连接")
        routes[purpose] = name
    block["routes"] = routes
    if fallback_updates:
        fallbacks = dict(block.get("fallbacks") or {})
        for purpose, name in fallback_updates.items():
            if purpose not in FALLBACK_PURPOSES:
                raise HTTPException(status_code=422, detail=f"用途 {purpose} 不支持备用连接")
            if not name:
                fallbacks.pop(purpose, None)
                continue
            if name not in presets:
                raise HTTPException(status_code=422, detail=f"未知图像连接 {name}")
            if presets[name].get("kind") != "vision":
                raise HTTPException(status_code=422, detail="备用连接需要 vision 类型")
            if name == routes.get(purpose):
                raise HTTPException(status_code=422, detail="备用连接不能与主连接相同")
            if purpose == "chat_upload":
                from core.image_presets import local_only
                if not local_only(presets[name]) or presets.get(routes.get(purpose), {}).get("kind") != "vision":
                    raise HTTPException(status_code=422, detail="普通识图备用仅支持本地视觉连接，OCR 不启用备用")
            fallbacks[purpose] = name
        block["fallbacks"] = fallbacks
    write_config_file(config_file(), full_cfg)
    from core import config_loader, llm_client
    with applying_saved_config():
        config_loader.reload_config()
        await llm_client.reload_client()
    return {"message": "图像用途已保存", **snapshot(full_cfg)}


