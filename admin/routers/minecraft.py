"""Owner-only Minecraft control plane and activity ingress."""
from pathlib import Path
from typing import Literal

from admin.activity_dialogue import reality_dialogue
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from admin.auth import require_scopes
from admin.game_art_upload import PRIVATE, parse_art, read_files
from admin.routers.game_art import router as art_router
from admin.config_control import read_config_file, write_config_file
from core.activity import minecraft_wardrobe as wardrobe
from core.activity.minecraft import MinecraftError, get_service, public_receipt
from core.activity.minecraft_bridge import BridgeError
from core.activity.minecraft_settings import MinecraftSettings, readiness, settings, bridge_token, initialize_token
from core.config_loader import get_config, get_config_path

router = APIRouter()
control_router = APIRouter()
control_router.include_router(art_router)
CONFIG_FILE = get_config_path()


def service():
    try:
        return get_service()
    except MinecraftError as exc:
        raise HTTPException(503, detail=str(exc)) from None


def view():
    from core.activity.minecraft_routing import route_view
    cfg = settings(get_config())
    try:
        observed = get_service().observation()
    except MinecraftError:
        observed = {"worker_alive": False, "active": False, "connection_state": "unavailable"}
    from core.activity import minecraft_world
    try:
        uid, char_id = get_service().principal()
        world = minecraft_world.summary(uid, char_id, cfg)
    except (MinecraftError, OSError, ValueError, KeyError):
        world = {}
    profiles = dict(get_config().get("minecraft_world_profiles", {}))
    profiles[cfg.world_id] = cfg.world_options()
    return {"world_profiles": profiles, "world_apply_mode": "private_launcher",
            "progress": world, "configured": cfg.model_dump(), "effective_state": readiness(cfg) if observed["worker_alive"] else "worker_offline",
            "apply_mode": "hot_reload", "runtime": observed, "bridge_key_ready": bool(bridge_token()),
            "defaults": MinecraftSettings().model_dump(), "routing": route_view()}


class ReactionRouting(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    profile: str = Field(min_length=1, max_length=128)
    preset: str = Field(max_length=128)


class MinecraftSettingsUpdate(MinecraftSettings):
    reaction_route: ReactionRouting | None = None


def apply_reaction_route(full: dict, body: ReactionRouting):
    from core.activity.minecraft_routing import route_view
    current = route_view()
    if body.profile != current["profile"]:
        raise HTTPException(409, detail="routing_profile_changed_refresh_required")
    mp = full.get("model_presets", {})
    if body.profile not in mp.get("routing_profiles", {}) or body.preset and body.preset not in mp.get("presets", {}):
        raise HTTPException(422, detail="unknown_model_route")
    route = mp["routing_profiles"][body.profile]
    if body.preset:
        route["minecraft_reaction"] = body.preset
    else:
        route.pop("minecraft_reaction", None)


@control_router.put("/settings/minecraft/routing")
async def set_reaction_routing(body: ReactionRouting, auth=Depends(require_scopes("admin"))):
    from core.activity.minecraft_routing import route_view
    full = read_config_file(CONFIG_FILE)
    apply_reaction_route(full, body)
    await service().close("routing_changed")
    write_config_file(CONFIG_FILE, full)
    from core.config_loader import reload_config
    from core import llm_client
    reload_config()
    await llm_client.reload_client()
    return route_view()


@control_router.post("/settings/minecraft/bridge-key")
async def create_bridge_key(auth=Depends(require_scopes("admin", strict=True))):
    try:
        return {"created": initialize_token(), "ready": bool(bridge_token())}
    except (OSError, ValueError):
        raise HTTPException(409, "bridge_key_file_unavailable") from None


@control_router.get("/settings/minecraft/guide")
async def handbook(q: str = Query(min_length=1, max_length=200), auth=Depends(require_scopes("admin"))):
    from core.activity.minecraft_guide import search
    return {"items": search(q)}


@control_router.get("/settings/minecraft/check")
async def check_bridge(auth=Depends(require_scopes("admin"))):
    from core.activity.minecraft_bridge import HttpBridge
    cfg = settings(get_config())
    if not bridge_token():
        return {"status": "missing_bridge_token"}
    try:
        result = await HttpBridge(cfg.bridge_url, bridge_token()).request("GET", "/v1/state")
    except BridgeError as exc:
        return {"status": "bridge_unavailable" if exc.code == "bridge_unavailable" else "bridge_rejected"}
    if result.get("protocol_version") != 1:
        return {"status": "incompatible_bridge"}
    fields = result.get("connect_fields")
    if not isinstance(fields, list):
        return {"status": "unconfirmed_fields"}
    required = {"allow_defend"}
    if cfg.allow_survival:
        required.update(("allow_survival", "recover_drops", "protected_sites"))
    return {"status": "verified" if all(k in fields for k in required) else "incompatible_bridge"}


@control_router.get("/settings/minecraft/wardrobe")
async def wardrobe_view(auth=Depends(require_scopes("admin"))):
    return wardrobe.view(*service().principal())


@control_router.get("/settings/minecraft/wardrobe/preview/{key}")
async def preview_outfit(key: str, auth=Depends(require_scopes("admin"))):
    import asyncio
    from core.activity.minecraft_preview import preview
    try:
        return await asyncio.to_thread(preview, key)
    except LookupError:
        raise HTTPException(404, detail="unknown_wardrobe_item") from None
    except (ValueError, TypeError, OSError, ArithmeticError, RecursionError, AttributeError):
        raise HTTPException(422, detail="unsupported_model") from None


@control_router.post("/settings/minecraft/wardrobe/scan")
async def import_wardrobe(auth=Depends(require_scopes("admin"))):
    import asyncio
    return await asyncio.to_thread(wardrobe.scan)


@control_router.put("/settings/minecraft/wardrobe")
async def save_wardrobe(body: wardrobe.Choice, auth=Depends(require_scopes("admin"))):
    runtime = service()
    async with runtime.lock:
        uid, char_id = runtime.principal()
        try:
            wardrobe.save(uid, char_id, body)
        except ValueError:
            raise HTTPException(422, detail="unknown_wardrobe_item") from None
        if runtime.binding and runtime.valid(runtime.binding):
            runtime.binding.revision += 1
            runtime.sync_appearance()
        return wardrobe.view(uid, char_id)


@control_router.get("/settings/minecraft")
async def get_settings(auth=Depends(require_scopes("admin"))):
    return view()


@control_router.put("/settings/minecraft")
async def put_settings(body: MinecraftSettingsUpdate, auth=Depends(require_scopes("admin"))):
    old = settings(get_config())
    updated = body.model_dump(exclude={"reaction_route"})
    full = read_config_file(CONFIG_FILE)
    if body.reaction_route:
        apply_reaction_route(full, body.reaction_route)
    if body.reaction_route or updated != old.model_dump():
        try:
            await get_service().close("settings_changed")
        except MinecraftError:
            pass
    profiles = full.setdefault("minecraft_world_profiles", {})
    profiles[old.world_id] = old.world_options()
    profiles[body.world_id] = body.world_options()
    full["minecraft"] = updated
    write_config_file(CONFIG_FILE, full)
    from core.config_loader import reload_config
    reload_config()
    if body.reaction_route:
        from core import llm_client
        await llm_client.reload_client()
    return view()


@control_router.get("/observability/minecraft")
async def observation(session_id: str | None = Query(default=None, pattern=r"^[a-f0-9]{32}$"), auth=Depends(require_scopes("state.read"))):
    runtime = service()
    if session_id:
        from core.activity import store
        from core.character_context import ActiveCharacterError
        try:
            uid, char_id = runtime.principal()
        except ActiveCharacterError as exc:
            raise HTTPException(exc.status_code, detail=exc.detail) from None
        saved = store.load_session(char_id, uid, "minecraft", session_id)
        if not saved:
            raise HTTPException(404, detail="session_not_found")
        state = dict(saved.state)
        state["receipts"] = [public_receipt(r) for r in state.get("receipts", [])]
        return {"session_id": saved.session_id, "status": saved.status, "state": state}
    return runtime.observation()


async def execute(call):
    try:
        return await call
    except (MinecraftError, BridgeError) as exc:
        raise HTTPException(409, detail=str(exc)) from None
    except ValidationError:
        raise HTTPException(422, detail="invalid_minecraft_settings") from None
    except Exception:
        raise HTTPException(503, detail="minecraft_operation_failed") from None


@router.post("/minecraft/start")
async def start(auth=Depends(require_scopes("activity"))):
    return await execute(service().start())


@router.post("/minecraft/close")
async def close(auth=Depends(require_scopes("activity"))):
    await execute(service().close())
    return {"closed": True}


@router.get("/minecraft/state")
async def state(auth=Depends(require_scopes("activity"))):
    runtime = service()
    return {"session_id": runtime.binding.session_id if runtime.binding else None,
            "observation": runtime.observation(), "state": runtime.snapshot}


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["follow", "stop", "return", "pickup", "retrieve_chest", "defend", "collect_iron", "approach", "accompany", "protect", "build_house", "chop_tree", "craft", "smelt_iron", "explore", "find_village", "plan_home"]
    params: dict = Field(default_factory=dict)
    command_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")


@router.post("/minecraft/command")
async def command(body: Command, auth=Depends(require_scopes("activity"))):
    return await execute(service().command(body.action, body.params, command_id=body.command_id))


class Chat(BaseModel):
    request_id: str = ""
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(min_length=1, max_length=500)


def _session_id(uid, char_id):
    binding = get_service().binding
    if binding is None or binding.uid != uid or binding.char_id != char_id:
        raise HTTPException(409, "Minecraft session scope unavailable")
    return binding.session_id


@control_router.post("/settings/minecraft/wardrobe/upload", dependencies=[Depends(require_scopes("admin", strict=True))])
async def import_outfit(request: Request, response: Response):
    from core.activity.minecraft_art import import_outfit as parse
    response.headers.update(PRIVATE)
    return await parse_art(parse, await read_files(request))


@router.post("/minecraft/chat")
@reality_dialogue("minecraft", local_session=_session_id)
async def chat(body: Chat, auth=Depends(require_scopes("activity"))):
    return await execute(service().chat(body.text))
