"""Desktop polling and scoped JPEG grounding."""
import asyncio
import time
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import Field
from starlette.requests import ClientDisconnect

from admin.auth import require_scopes
from admin.config_control import read_config_file, write_config_file
from admin.device_identity import require_device_identity
from core import config_loader
from core.agent_runtime import agent_sessions
from core.agent_runtime import computer_use as service
from core.agent_runtime import computer_use_vision as vision
from core.agent_runtime.computer_use_contract import Poll, Result, Strict, VisionRequest

_no_store = {"Cache-Control": "no-store"}


class _NoStoreRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def with_no_store(request: Request) -> Response:
            try:
                response = await handle(request)
            except HTTPException as exc:
                if self.name == "locate":
                    return JSONResponse({"error": "vision_device_denied"}, status_code=exc.status_code,
                                        headers={**(exc.headers or {}), **_no_store})
                exc.headers = {**(exc.headers or {}), **_no_store}
                raise
            response.headers.update(_no_store)
            return response

        return with_no_store


router = APIRouter(prefix="/computer-use", tags=["Computer Use"], route_class=_NoStoreRoute)
_desktop = require_scopes("ws.desktop", "sensor.write", strict=True)


class VisionSettings(Strict):
    local_vision_timeout_s: int = Field(ge=1, le=service.VISION_TIMEOUT_DEFAULTS["local"])
    cloud_vision_timeout_s: int = Field(ge=1, le=service.VISION_TIMEOUT_DEFAULTS["cloud"])


class SessionControl(Strict):
    session_id: str = Field(min_length=32, max_length=32)
    action: Literal["steer", "pause", "resume", "cancel"]
    instruction: str = Field(default="", max_length=1200)
    request_id: str = Field(min_length=1, max_length=128)


@router.get("/agent-session")
async def agent_session_status(session_id: str = "", auth=Depends(require_scopes("state.read", strict=True))):
    actor = service.principal()
    return agent_sessions.status(actor, session_id) if actor else {"status": "unavailable"}


@router.post("/agent-session/control")
async def agent_session_control(body: SessionControl, request: Request, auth=Depends(_desktop)):
    actor = service.principal()
    device = service.bound_device(actor.uid, actor.char_id) if actor else None
    if device is None or device.identity != require_device_identity(request, auth, "desktop"):
        raise HTTPException(403, "agent_session_device_denied")
    return agent_sessions.control(actor, body.session_id, body.action, instruction=body.instruction,
                                  request_id=body.request_id)


@router.post("/poll")
async def poll(body: Poll, request: Request, auth=Depends(_desktop)):
    return service.poll(require_device_identity(request, auth, "desktop"), body)


@router.post("/result")
async def result(body: Result, request: Request, auth=Depends(_desktop)):
    if not service.accept(require_device_identity(request, auth, "desktop"), body):
        raise HTTPException(409, "stale_step")
    return {"accepted": True}


@router.put("/vision/settings")
async def update_vision_settings(body: VisionSettings, auth=Depends(require_scopes("admin", strict=True))):
    path = config_loader.get_config_path()
    config = read_config_file(path)
    block = config.get("computer_use")
    config["computer_use"] = {**(block if isinstance(block, dict) else {}), **body.model_dump()}
    write_config_file(path, config)
    config_loader.reload_config()
    return service.vision_timeouts()


def _vision_error(code: str, status: int) -> JSONResponse:
    return JSONResponse({"error": code}, status_code=status)


async def _read_jpeg(request: Request) -> bytes:
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > vision.MAX_JPEG:
            raise vision.VisionError("vision_image_too_large", 413)
        data.extend(chunk)
    return bytes(data)


@router.post("/vision/locate", responses={
    200: {"description": "Normalized location, verification status, or uncertain according to the leased action"},
    409: {"description": "Missing, revoked, expired or already claimed delivery target"},
}, openapi_extra={"requestBody": {"required": True, "content": {
    "image/jpeg": {"schema": {"type": "string", "format": "binary"}},
}}, "parameters": [{"in": "header", "name": "X-Computer-Use-Lease", "required": True,
                    "schema": {"type": "string", "maxLength": 768},
                    "description": "JSON VisionRequest containing the delivery reference, frame version and target index"}]})
async def locate(request: Request, auth=Depends(_desktop)):
    try:
        device_identity = require_device_identity(request, auth, "desktop")
    except HTTPException:
        return _vision_error("vision_device_denied", 403)
    try:
        lease = request.headers.get("X-Computer-Use-Lease", "")
        if len(lease) > 768:
            raise ValueError
        body = VisionRequest.model_validate_json(lease)
    except ValueError:
        return _vision_error("vision_invalid_lease", 422)
    if request.headers.get("Content-Type") != "image/jpeg":
        return _vision_error("vision_invalid_image", 415)
    match = service.vision_lease(device_identity, body)
    if match is None:
        return _vision_error("vision_stale_step", 409)
    run, delivery, description = match
    # Claim before reading any bytes so concurrent replays cannot buffer images.
    delivery.vision_claims.add(body.target_index)
    # Leave time for the client to receive the answer, recheck the frame and send its receipt.
    deadline = min(delivery.expires - 2, run.device.expires, run.deadline)
    try:
        budget = deadline - time.monotonic()
        if budget <= 0:
            return _vision_error("vision_stale_step", 409)
        jpeg = await asyncio.wait_for(_read_jpeg(request), timeout=min(budget, 5))
        vision.validate_jpeg(jpeg, delivery.frame_size)
    except vision.VisionError as exc:
        return _vision_error(exc.code, exc.status)
    except (TimeoutError, asyncio.TimeoutError):
        return _vision_error("vision_timeout", 504)
    except ClientDisconnect:
        return _vision_error("vision_stale_step", 409)

    timeout = min(delivery.vision_timeout_ms / 1000, deadline - time.monotonic())
    if timeout <= 0 or not service.vision_active(run, delivery):
        return _vision_error("vision_stale_step", 409)
    if run.reserve_plan is not None and not run.reserve_plan():
        return _vision_error("session_model_budget", 429)
    preset = run.device.cloud_route["config"]
    verifying = delivery.step["action"]["kind"] == "verify_visual"
    request_model = vision.verify if verifying else vision.locate
    usage = {}
    category = None
    started = time.monotonic()
    call = asyncio.create_task(request_model(preset, jpeg, description, timeout, usage=usage))
    outcome = "vision_stale_step"
    try:
        while service.vision_active(run, delivery):
            if await request.is_disconnected():
                break
            done, _ = await asyncio.wait((call,), timeout=0.1)
            if done:
                if not service.vision_active(run, delivery):
                    break
                result = call.result()
                outcome = "vision_uncertain" if result["status"] == "uncertain" else result["status"]
                if verifying and outcome == "verified":
                    delivery.visual_evidence = {"kind": "visual", "frame_version": body.frame_version,
                                                "verification_seq": delivery.seq, "observed": result["observed"],
                                                "action_receipt": run.last_input, "revision": run.revision}
                    return JSONResponse({"status": "verified"})
                return JSONResponse(result)
        return _vision_error(outcome, 409)
    except vision.VisionError as exc:
        outcome = exc.code
        category = exc.category
        return _vision_error(exc.code, exc.status)
    finally:
        call.cancel()
        await asyncio.gather(call, return_exceptions=True)
        host = urlsplit(preset["base_url"]).hostname or ""
        region = ("beijing" if host == "dashscope.aliyuncs.com" or host.endswith(".cn-beijing.maas.aliyuncs.com") else
                  "singapore" if host == "dashscope-intl.aliyuncs.com" or host.endswith(".ap-southeast-1.maas.aliyuncs.com") else
                  "configured")
        service.record_vision(run, outcome, round((time.monotonic() - started) * 1000), delivery.frame_size,
                              mode="verify" if verifying else "locate", model=preset["model"], region=region,
                              error_category=category, **usage)


@router.get("/status")
async def status(auth=Depends(require_scopes("state.read", strict=True))):
    return service.snapshot()
