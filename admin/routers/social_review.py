"""Admin-only social settings and activity."""
import sqlite3
import time
from typing import Annotated
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from admin.auth import require_scopes
from admin.routers import social_external
from core import qq_service, qzone_service
from core.social_review import Review

router = APIRouter(prefix="/settings/social", dependencies=[Depends(require_scopes("admin", strict=True))])


router.include_router(social_external.router)


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    receiving: bool
    simulation: bool
    summaries: bool
    hours: int | None = Field(ge=1)
    memory: Literal["off", "cache", "durable"] = "cache"
    diary: bool = False
    share: bool = False


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    room: str = Field(pattern="^[0-9a-f]{24}$")
    action: Literal["settings", "alias", "link", "split", "forget", "correct", "purge", "refuse", "resume", "retract"]
    settings: Settings | None = None
    actor: str = Field(default="", max_length=24)
    peer: str = Field(default="", max_length=24)
    alias: str = Field(default="", pattern=r"^[^<>\x00-\x1f]*$")
    source: int | None = None


def adapters():
    service = qq_service.get_service()
    result = [a for name in ("social_inbox", "telegram_inbox") if (a := getattr(service, name, None))]
    app = getattr(service, "external", None)
    if app and app.current():
        result.append(app.directory)
    return result


@router.get("")
async def overview(response: Response):
    response.headers["Cache-Control"] = "no-store"
    zone = qzone_service.settings()
    service = qq_service.get_service()
    mailbox = getattr(service, "social_mailbox", None)
    if getattr(service, "external", None) and not (service.external.mail and service.external.mail.bound()):
        mailbox = None
    rooms = []
    from core import qq_guard
    for adapter in adapters():
        review = Review(adapter)
        for row in review.overview():
            room = review.rooms[row["id"]]
            if room.platform == "onebot":
                target = ("p:" + adapter.private_views[room]["target"]
                          if room in getattr(adapter, "private_views", {}) else "g:" + room.place)
                row["stops"] = [s["reason"] for s in qq_guard.snapshot(room.account)["stops"]
                                if s["target"] in ("", target)]
            rooms.append(row)
    return dict(rooms=rooms, gmail=mailbox.counts() if mailbox else None,
                zone_write=zone.enabled and zone.write_enabled)


@router.post("")
async def update(body: Change):
    for adapter in adapters():
        review = Review(adapter)
        try:
            review.overview()
            if body.room in review.rooms:
                affected = review.change(body, peers=adapters())
                service = qq_service.get_service()
                if getattr(service, "social", None) and adapter is service.social_inbox:
                    service.refresh_social(force=True)
                external = getattr(service, "external", None)
                if external and adapter is service.telegram_inbox and body.action == "settings":
                    external.configure(external.data, restart=("telegram",))
                return {"affected": affected}
        except (ValueError, KeyError, sqlite3.IntegrityError):
            break
    raise HTTPException(409, "social scope or evidence changed")

QQNumber = Annotated[str, Field(pattern=r"^[1-9][0-9]*$")]


class QQEntry(BaseModel, extra="forbid"):
    account: QQNumber
    kind: Literal["group", "private"]
    target: QQNumber
    label: str = ""
    visibility: Literal["text", "mentions"] = "text"
    delivery: Literal["receive_only", "simulation", "live"] = "receive_only"
    participation: Literal["mentions", "continue", "join"] = "join"
    watch: list[QQNumber] = Field(default_factory=list)
    summary: bool = False
    initiate: bool = False


class QQSettings(BaseModel, extra="forbid"):
    character: str
    revision: int
    routes: dict[Literal["decision", "summary", "reply"], str]
    entries: list[QQEntry]


def qq_view():
    from core import character_context, qq_adapter
    from core.qq_social_runtime import routes
    cfg = qq_service.get_config()
    char = character_context.configured_character_id()
    qq = cfg.get("qq") or {}
    settings = (qq.get("social") or {}).get(char) or {}
    service = qq_service.get_service()
    runtime = getattr(service, "social", None)
    views = {}
    if runtime and runtime.current():
        for room, view in runtime.inbox.review_rooms():
            item = runtime.entries[room]
            views[(item["kind"], item["target"])] = (room, view)
    effective = routes(char, settings) if char else {}
    from core import qq_guard
    stops = qq_guard.snapshot(qq_adapter._self_id)["stops"] if views else []
    rows = []
    for entry in settings.get("entries", []):
        private = entry["kind"] == "private"
        target = entry["target"]
        room, view = views.get((entry["kind"], target), (None, {}))
        if not qq_adapter.is_connected() or not qq_adapter._self_id:
            reason = qq_service.connection_settings()[0] or "disconnected"
        elif entry["account"] != qq_adapter._self_id:
            reason = "unbound"
        elif not qq.get("allow_other_users" if private else "group_enabled"):
            reason = "private_off" if private else "group_off"
        elif not room:
            reason = getattr(service, "social_error", "") or "inactive"
        elif private and not runtime.guests._eligible(runtime.guests.senders[room]):
            reason = "contact_unavailable"
        elif not runtime.api.live(room):
            reason = "disabled"
        elif any("error" in effective.get(k, {}) for k in ("decision", "reply") if k == "decision" or entry["delivery"] != "receive_only"):
            reason = "text_route_unavailable"
        else:
            reason = view["state"]
        if reason == "live" and any(s["target"] in ("", ("p:" if private else "g:")+target) for s in stops):
            reason = "paused"
        summary = bool(room and runtime.api.live(room) and runtime.api.live(room).summarize
                       and "error" not in effective.get("summary", {}))
        active = entry["initiate"] and reason in ("live", "simulation") and qq_service.outbound_mode() == "all"
        rows.append(dict(state=reason, summary=summary, initiate=active, last=view.get("last")))
    return dict(character=char, account=qq_adapter._self_id, revision=settings.get("revision", 0),
                profiles=list((cfg.get("model_presets") or {}).get("routing_profiles", {})),
                routes=settings.get("routes", {}), effective=effective, states=rows,
                error=getattr(runtime, "error", "") or getattr(service, "social_error", ""),
                entries=[{k:v for k,v in e.items() if k != "version"} for e in settings.get("entries", [])])


@router.get("/qq")
async def get_qq(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return qq_view()


@router.put("/qq")
async def save_qq(body: QQSettings):
    from admin.config_control import read_config_file, write_config_file
    from core.config_loader import get_config_path, reload_config
    from core.character_context import configured_character_id
    path = get_config_path()
    cfg = read_config_file(path)
    social = cfg.setdefault("qq", {}).setdefault("social", {})
    previous = social.get(body.character) or {}
    if (not body.character or body.character != configured_character_id()
            or previous.get("revision", 0) != body.revision):
        raise HTTPException(409, "角色或订阅已变化，请刷新")
    profiles = (cfg.get("model_presets") or {}).get("routing_profiles", {})
    if any(v and v not in profiles for v in body.routes.values()):
        raise HTTPException(422, "路由不存在")
    revision = max(body.revision + 1, int(time.time() * 1000))
    def identity(e):
        return e["account"], e["kind"], e["target"]
    prior = {identity(e): e for e in previous.get("entries", [])}
    entries = {}
    for item in body.entries:
        entry = item.model_dump()
        key = identity(entry)
        if key in entries:
            raise HTTPException(422, "同一账号和会话重复")
        if item.kind == "private":
            if item.target == item.account:
                raise HTTPException(422, "不能将桥账号添加为自己的好友")
            if item.target == str((cfg.get("scheduler") or {}).get("owner_id") or ""):
                raise HTTPException(422, "主用户私聊由原对话入口处理")
            entry.update(visibility="text", participation="join", summary=False, watch=[])
        if item.initiate and item.delivery == "receive_only":
            raise HTTPException(422, "只收不发不包含主动发送权限")
        old = prior.get(key)
        same = old and all(old.get(field) == entry[field] for field in
                           ("visibility", "delivery", "summary", "initiate"))
        entry["version"] = old["version"] if same else revision
        entries[key] = entry
    social[body.character] = dict(routes=body.routes, revision=revision, entries=list(entries.values()))
    write_config_file(path, cfg)
    reload_config()
    service = qq_service.get_service()
    if service:
        await service.apply()
    return qq_view()
