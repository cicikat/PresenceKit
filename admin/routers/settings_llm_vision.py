"""Vision / image-recognition settings routes split from settings_llm.

Covers /vision-params, /image-recognition/test/{connection} and
/image-recognition.  Legacy-slot sync helpers live in
settings_llm_shared.
"""

from typing import Literal, Optional

from pydantic import BaseModel

from admin.routers.settings_llm_shared import (
    _sync_legacy_image_route, _sync_legacy_image_slot,
)

from fastapi import APIRouter, Depends, HTTPException
from admin.auth import require_scopes
from admin.routers.settings_llm_shared import (
    config_file, get_config, read_config_file, write_config_file,
)

router = APIRouter()


# ---------------------------------------------------------------------------
# /vision-params
# ---------------------------------------------------------------------------

class VisionParamsUpdate(BaseModel):
    api_protocol: Optional[Literal["chat_completions", "responses", "anthropic_messages"]] = None
    enabled:  Optional[bool]  = None
    provider: Optional[str]   = None
    api_key:  Optional[str]   = None
    model:    Optional[str]   = None
    base_url: Optional[str]   = None


@router.get("/vision-params", summary="获取 Vision 配置")
async def get_vision_params(auth=Depends(require_scopes("admin"))):
    cfg = get_config().get("vision", {})
    return {
        "enabled":  cfg.get("enabled",  False),
        "provider": cfg.get("provider", ""),
        "api_key":  "",
        "has_api_key": bool(cfg.get("api_key")),
        "model":    cfg.get("model",    ""),
        "base_url": cfg.get("base_url", ""),
        "api_protocol": cfg.get("api_protocol", "chat_completions"),
    }


@router.post("/image-recognition/test/{connection}", summary="测试已保存的图像连接")
async def test_image_connection(
    connection: str,
    auth=Depends(require_scopes("admin")),
):
    """One synthetic image, no user media or automation, no config mutation."""
    import asyncio
    import base64
    import io
    import time
    from PIL import Image, ImageDraw
    from core import image_recognition, api_call_log, image_presets
    from core.llm_client import _make_http_client, _get_proxy_url, _is_loopback_base_url
    from openai import AsyncOpenAI

    cfg = get_config()
    try:
        resolved = image_presets.resolve_connection(connection, cfg)
    except KeyError:
        raise HTTPException(404, f"unknown image connection {connection!r}") from None
    kind = resolved.get("kind") or "vision"
    vision = dict(resolved)
    if kind == "ocr":
        if not image_presets.connection_ready(resolved):
            raise HTTPException(422, "OCR connection is incomplete")
    elif not image_presets.connection_ready(resolved):
        raise HTTPException(422, "Vision connection is disabled or incomplete")
    image = Image.new("RGB", (80, 25), "white")
    ImageDraw.Draw(image).text((8, 6), "TEST 123", fill="black")
    image = image.resize((320, 100))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    uri = "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()
    started = time.monotonic()
    ok, error = False, ""
    truncated = False
    # Reasoning models share the output budget with visible text.
    output_budget = 1024
    try:
        async def probe():
            nonlocal truncated
            if kind == "ocr":
                return await image_recognition.recognize_ocr(uri, resolved)
            async with AsyncOpenAI(api_key=vision.get("api_key") or "none", base_url=vision["base_url"],
                http_client=_make_http_client(None if _is_loopback_base_url(vision["base_url"])
                    or image_presets.camera_endpoint_type(vision) == "trusted_private" else _get_proxy_url()),
                timeout=20, max_retries=0) as client:
                if vision.get("api_protocol", "chat_completions") == "responses":
                    response = await client.responses.create(model=vision["model"], max_output_tokens=output_budget,
                        input=[{"role": "user", "content": [{"type": "input_text", "text": "Read the text in this image. Return only that text."}, {"type": "input_image", "image_url": uri}]}])
                    truncated = getattr(response, "status", None) == "incomplete"
                    return getattr(response, "output_text", "") or ""
                if vision.get("api_protocol") == "anthropic_messages":
                    import httpx
                    headers = {"x-api-key": vision.get("api_key") or "", "anthropic-version": "2023-06-01"}
                    async with httpx.AsyncClient(timeout=20) as hc:
                        rr = await hc.post(vision["base_url"].rstrip("/") + "/v1/messages", headers=headers, json={"model": vision["model"], "max_tokens": output_budget, "messages": [{"role": "user", "content": [{"type": "text", "text": "Read the text in this image. Return only that text."}, {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": uri.split(",", 1)[1]}}]}]})
                        rr.raise_for_status()
                        body = rr.json()
                        truncated = body.get("stop_reason") == "max_tokens"
                        return "".join(x.get("text", "") for x in body.get("content", []) if x.get("type") == "text")
                response = await client.chat.completions.create(model=vision["model"], max_tokens=output_budget,
                    messages=[{"role": "user", "content": [
                        {"type": "text", "text": "Read the text in this image. Return only that text."},
                        {"type": "image_url", "image_url": {"url": uri}},
                    ]}])
                truncated = bool(response.choices and response.choices[0].finish_reason == "length")
                return response.choices[0].message.content if response.choices else ""
        from core.conversation_stats import exclude_diagnostic
        from core.image_observability import suppress_nested_trace
        from core.inference_resources import reserve
        with exclude_diagnostic(), suppress_nested_trace():
            with reserve(str(vision.get("base_url") or "") if kind == "vision" else "") as slot:
                answer = await asyncio.wait_for(slot.run(probe()), timeout=25)
        ok = bool(not truncated and answer and answer.strip() and answer.strip() != "[OCR: no text detected]")
        error = "output_truncated" if truncated else ("" if ok else "empty_response")
    except Exception as exc:
        error = type(exc).__name__
    duration = int((time.monotonic() - started) * 1000)
    from core.image_observability import append as record_image
    record_image(source="admin_image_test", result=answer if ok else "", error=error,
                 model=str(vision.get("model") or ""), provider="image_test")
    api_call_log.append(caller="admin_image_test", purpose=connection, provider="image_test",
                        model=str(vision.get("model") or ""),
                        duration_ms=duration, ok=ok, error_category=error)
    return {"ok": ok, "connection": connection, "duration_ms": duration, "error_category": error}


@router.put("/vision-params", summary="修改 Vision 配置并热重载")
async def update_vision_params(body: VisionParamsUpdate, auth=Depends(require_scopes("admin"))):
    full_cfg = read_config_file(config_file())

    vision_cfg = full_cfg.setdefault("vision", {})
    if body.enabled  is not None: vision_cfg["enabled"]  = body.enabled
    if body.provider is not None: vision_cfg["provider"] = body.provider
    if body.api_key and body.api_key.strip(): vision_cfg["api_key"] = body.api_key.strip()
    if body.model    is not None: vision_cfg["model"]    = body.model
    if body.base_url is not None: vision_cfg["base_url"] = body.base_url
    if body.api_protocol is not None: vision_cfg["api_protocol"] = body.api_protocol
    _sync_legacy_image_slot(full_cfg, "general")

    write_config_file(config_file(), full_cfg)

    from core import config_loader, llm_client
    config_loader.reload_config()
    await llm_client.reload_client()
    return {"message": "Vision 配置已更新", "vision": await get_vision_params(auth)}


class ImageRecognitionUpdate(BaseModel):
    mode: Optional[Literal["vision", "ocr"]] = None
    provider: Optional[str] = None
    api_protocol: Optional[Literal["chat_completions", "glm_layout_parsing"]] = None
    model: Optional[str] = None
    base_url: Optional[str] = None
    endpoint_url: Optional[str] = None
    api_key: Optional[str] = None


@router.get("/image-recognition", summary="Image upload routing and OCR connection")
async def get_image_recognition(auth=Depends(require_scopes("admin"))):
    from core.image_recognition import view
    return view(get_config())


@router.put("/image-recognition", summary="Update image upload routing and OCR connection")
async def update_image_recognition(body: ImageRecognitionUpdate, auth=Depends(require_scopes("admin"))):
    from core.image_recognition import endpoint, settings, view
    full_cfg = read_config_file(config_file())
    cfg = settings(full_cfg)
    for key, value in body.model_dump(exclude_none=True).items():
        value = value.strip()
        if key == "api_key" and not value:
            continue
        cfg[key] = value
    try:
        endpoint(cfg)
        if cfg["mode"] == "ocr" and not cfg["model"]:
            raise ValueError("OCR model is required")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    full_cfg["image_recognition"] = cfg
    _sync_legacy_image_route(full_cfg)
    write_config_file(config_file(), full_cfg)
    from core import config_loader
    config_loader.reload_config()
    return view(full_cfg)


