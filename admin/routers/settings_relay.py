"""
中继唤醒配置接口
GET /settings/relay  — 读取 relay_base_url / relay_topic / relay_token（token 打码）
PUT /settings/relay  — 修改并热重载
"""

from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from admin.auth import require_scopes
from admin.config_control import read_config_file, write_config_file, reload_after_write
from core import mobile_relay
from core.config_loader import get_config
from admin.routers import settings_mobile_relay

router = APIRouter()
router.include_router(settings_mobile_relay.router)
CONFIG_FILE: Path | None = None


def _mask_token(token: str) -> str:
    return "***" if token else ""


def _legacy_state(cfg):
    base = str(cfg.get("relay_base_url") or "").strip().rstrip("/")
    topic = str(cfg.get("relay_topic") or "").strip().strip("/")
    if base and topic:
        return "configured"
    return "partial" if base or topic or str(cfg.get("relay_token") or "").strip() else "empty"


@router.get("/settings/relay/diagnostics", summary="手机通知与中继只读摘要")
async def diagnostics(request: Request, auth=Depends(require_scopes("admin", strict=True))):
    from core import character_context, mobile_delivery_trace, mobile_push_devices, mobile_realtime
    from core.mobile_relay_store import source

    origin = source()
    if origin == "legacy":
        relay_state = _legacy_state(get_config())
    else:
        settings_mobile_relay._guard(request)
        relay_state = settings_mobile_relay.current_view()["state"]
    try:
        char = character_context.configured_character_id() or ""
    except (OSError, ValueError, RuntimeError):
        char = ""
    registration = mobile_push_devices.registration_summary(mobile_push_devices.owner_id(), char)
    live = mobile_realtime.snapshot()
    connection = "disabled" if not live["enabled"] else (
        "connected" if live["active_connections"] else "disconnected"
    )
    return JSONResponse({
        "source": origin, "relay": relay_state, **registration,
        "connection": connection, "recent": mobile_delivery_trace.recent_summary(),
    }, headers={"Cache-Control": "no-store", "Vary": "Authorization"})


@router.get("/settings/relay", summary="获取中继唤醒配置（token 打码）")
async def get_relay_settings(auth=Depends(require_scopes("admin"))):
    cfg = get_config()
    return {
        **({"managed": True} if mobile_relay.managed() else {}),
        "relay_base_url": cfg.get("relay_base_url") or "",
        "relay_topic": cfg.get("relay_topic") or "",
        "relay_token": _mask_token(cfg.get("relay_token") or ""),
    }


class RelaySettingsUpdate(BaseModel):
    relay_base_url: Optional[str] = None
    relay_topic: Optional[str] = None
    relay_token: Optional[str] = None


@router.put("/settings/relay", summary="修改中继唤醒配置并热重载")
async def update_relay_settings(body: RelaySettingsUpdate, auth=Depends(require_scopes("admin"))):
    if mobile_relay.managed():
        raise HTTPException(409, "managed_relay_active")
    full_cfg = read_config_file(CONFIG_FILE)
    old = str(full_cfg.get("relay_base_url") or "").strip().rstrip("/")
    if (body.relay_base_url is not None and body.relay_base_url.strip().rstrip("/") != old
            and full_cfg.get("relay_token") and body.relay_token is None):
        raise HTTPException(409, "relay_address_requires_new_or_cleared_token")

    if body.relay_base_url is not None:
        full_cfg["relay_base_url"] = body.relay_base_url
    if body.relay_topic is not None:
        full_cfg["relay_topic"] = body.relay_topic
    if body.relay_token is not None:
        full_cfg["relay_token"] = body.relay_token

    write_config_file(CONFIG_FILE, full_cfg)

    from core import config_loader
    reload_after_write(config_loader.reload_config)

    return {
        "message": "中继唤醒配置已更新",
        "relay_base_url": full_cfg.get("relay_base_url") or "",
        "relay_topic": full_cfg.get("relay_topic") or "",
        "relay_token": _mask_token(full_cfg.get("relay_token") or ""),
    }
