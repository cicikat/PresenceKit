"""Connection settings without local installation paths or credential exposure."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StrictInt
from typing import Literal
from admin.auth import require_scopes
from admin.config_control import read_config_file, write_config_file
from core.config_loader import get_config, get_config_path, reload_config

from admin.routers import social_review

router = APIRouter()
router.include_router(social_review.router)


BRIDGE_DEFAULTS = {"host": "127.0.0.1", "port": 3001, "scheme": "ws", "path": "/"}


@router.post("/settings/clients/qq-test")
async def test_qq_connection(auth=Depends(require_scopes("admin"))):
    from core.qq_adapter import probe_bridge
    return await probe_bridge(get_config().get("qq") or {})


class QQLimits(BaseModel, extra="forbid"):
    owner: StrictInt | None = Field(None, gt=0)
    group: StrictInt | None = Field(None, gt=0)
    groups: StrictInt | None = Field(None, gt=0)
    guest: StrictInt | None = Field(None, gt=0)


class PublicProfile(BaseModel, extra="forbid"):
    character: str
    traits: str = ""
    style: str = ""
    interests: str = ""
    stance: str = ""


class ClientSettings(BaseModel):
    qq_limits: QQLimits | None = None
    qq_profile: PublicProfile | None = None
    desktop: bool | None = None
    mobile: bool | None = None
    mobile_realtime: bool | None = None
    qq_expected_account: str | None = Field(None, pattern=r"^([1-9][0-9]*)?$")
    qq_bridge: Literal["napcat", "llbot", "onebot"] | None = None
    qq_scheme: Literal["ws", "wss"] | None = None
    qq_path: str | None = Field(None, pattern=r"^/[^?#\s]*$")
    qq_access_token: str | None = Field(None, pattern=r"^[^\r\n]*$")
    standalone_mode: bool | None = None
    qq_host: str | None = Field(default=None, min_length=1, max_length=253, pattern=r"^[a-zA-Z0-9._:-]+$")
    qq_port: int | None = Field(default=None, ge=1, le=65535)
    qq_outbound_mode: Literal['reply_only', 'muted', 'all'] | None = None


@router.get("/settings/clients")
async def get_settings(auth=Depends(require_scopes("admin"))):
    from channels import registry, desktop_ws
    cfg = get_config()
    from core.client_channels import enabled
    result = {}
    for name in ("desktop", "mobile"):
        channel = registry.get(name)
        connected = desktop_ws.is_connected() if name == "desktop" else bool(channel and channel.is_active)
        result[name] = {"enabled": enabled(name), "effective_state": "disabled" if not enabled(name) else "connected" if connected else "waiting_for_client"}
    from core.qq_service import operational_state, get_service
    social = getattr(get_service(), "social_inbox", None)
    result['qq'] = {'enabled': bool(cfg.get('qq', {}).get('enabled', False)), **operational_state()}
    from core.mobile_realtime import enabled as realtime_enabled
    from core import qq_adapter, qq_guard
    guard = qq_guard.snapshot(qq_adapter._self_id) if qq_adapter._self_id else None
    from core.character_context import configured_character_id
    character = configured_character_id()
    qq = cfg.get("qq") or {}
    profile = (qq.get("public_profiles") or {}).get(character) or {}
    return {"qq_limits": qq.get("limits") or {}, "qq_profile": {**profile, "character": character},
            "qq_guard": guard, "qq_social": social.rows() if social else [], "clients": result, "mobile_realtime": {"enabled": bool(cfg.get("mobile_realtime", {}).get("enabled", True)),
            "effective": realtime_enabled(), "mode": "final_only", "default": True},
            "qq_expected_account": str(qq.get("expected_account") or ""),
            "qq_bridge": qq.get("bridge", "napcat"),
            "qq_scheme": qq.get("scheme", "ws"),
            "qq_path": qq.get("path", "/"),
            "qq_token_set": bool(qq.get("access_token")),
            "qq_account": qq_adapter._self_id if result["qq"]["connected"] else "",
            "qq_host": cfg.get("qq", {}).get("host", "127.0.0.1"),
            "qq_port": cfg.get("qq", {}).get("port", 3001),
            "standalone_mode": bool(cfg.get("standalone_mode", False)),
            "admin_port": cfg.get("admin", {}).get("port", 8080), "apply_mode": "hot_reload",
            "qq_apply_mode": "hot_reload"}


@router.put("/settings/clients")
async def put_settings(body: ClientSettings, auth=Depends(require_scopes("admin"))):
    cfg = read_config_file(get_config_path())
    if body.qq_profile is not None:
        from core.character_context import configured_character_id
        char_id = body.qq_profile.character
        if not char_id or char_id != configured_character_id():
            raise HTTPException(409, "当前角色已变化，请刷新后再保存")
        fields = body.qq_profile.model_dump(exclude={"character"})
        profiles = cfg.setdefault("qq", {}).setdefault("public_profiles", {})
        if any(fields.values()):
            profiles[char_id] = fields
        else:
            profiles.pop(char_id, None)
    if body.qq_limits is not None:
        cfg.setdefault("qq", {})["limits"] = body.qq_limits.model_dump(exclude_none=True)
    if body.mobile_realtime is not None:
        cfg.setdefault("mobile_realtime", {})["enabled"] = body.mobile_realtime
    for name in ("desktop", "mobile"):
        value = getattr(body, name)
        if value is not None:
            cfg.setdefault("client_channels", {})[name] = value
    if body.standalone_mode is not None:
        cfg["standalone_mode"] = body.standalone_mode
    qq = cfg.setdefault("qq", {})
    previous = tuple(qq.get(k, d) for k, d in BRIDGE_DEFAULTS.items())
    for key in (*BRIDGE_DEFAULTS, "expected_account", "bridge", "outbound_mode"):
        value = getattr(body, "qq_" + key)
        if value is not None:
            cfg.setdefault("qq", {})[key] = value
    if body.qq_access_token is not None:
        qq["access_token"] = body.qq_access_token
    elif qq.get("access_token") and previous != tuple(qq.get(k, d) for k, d in BRIDGE_DEFAULTS.items()):
        raise HTTPException(400, "Re-enter or clear the OneBot token when changing the endpoint")
    write_config_file(get_config_path(), cfg)
    reload_config()
    from core.qq_service import get_service
    service = get_service()
    if service:
        await service.apply()
    return {**await get_settings(auth), "restart_required": False}


class QQGuardAction(BaseModel):
    account: str = Field(min_length=1, max_length=32)
    target: str = Field(default="", pattern=r"^([gp]:[0-9]{1,32})?$")
    action: Literal["pause", "resume"]
    verified: bool = False


@router.post("/settings/clients/qq-guard")
async def change_qq_guard(body: QQGuardAction, auth=Depends(require_scopes("admin"))):
    from core import qq_adapter, qq_guard
    if body.account != qq_adapter._self_id:
        raise HTTPException(409, "QQ account changed")
    resume = body.action == "resume"
    if resume and not body.verified:
        raise HTTPException(400, "Verification required")
    qq_guard.control(body.account, body.target, resume=resume)
    return qq_guard.snapshot(body.account)
