import time
from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from core import qq_service, qzone_service, social_external
from core.character_context import configured_character_id
from core.mail import gmail, gmail_pending
from core.safe_write import safe_write_json

router = APIRouter()
Kind = Literal["gmail", "telegram", "zone"]


class Setting(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool = False


class Letter(Setting):
    contacts: list[str] = Field(default_factory=list)
    memory: bool = False
    summary: bool = False
    draft: bool = False
    reply: bool = False


class Space(Setting):
    memory: bool = False
    like: bool = False
    comment: bool = False


class Group(BaseModel, extra="forbid", strict=True):
    chat: int = Field(lt=0, gt=-(2**52))
    label: str = ""
    ordinary: bool = False
    summary: bool = False
    reply: bool = False
    topics: list[int] = Field(default_factory=list)


class Telegram(Setting):
    owner: int | None = Field(default=None, gt=0, lt=2**52)
    token: SecretStr | None = None
    clear_token: bool = False
    groups: list[Group] = Field(default_factory=list)


class Change(BaseModel, extra="forbid", strict=True):
    character: str
    revision: int
    settings: dict


def view(kind):
    char = configured_character_id()
    data = social_external.load(char) if char else {}
    cfg = data.get(kind, {})
    service = qq_service.get_service()
    app = getattr(service, "external", None)
    if app and (not app.current() or app.character != char):
        app = None
    result = dict(character=char, revision=cfg.get("revision", 0),
                  state=app.status.get(kind, "disabled") if app else "inactive" if cfg.get("enabled") else "disabled")
    public = {k:v for k,v in cfg.items() if k not in ("token", "mailbox", "account", "revision")}
    uid = str((qq_service.get_config().get("scheduler") or {}).get("owner_id") or "")
    if kind == "gmail":
        record = gmail.load()
        active = bool(app and app.mail and app.mail.bound() and app.mail.box.counts())
        result.update(read=active, send=bool(active and app.mail.replies.can_reply() and cfg["draft"]),
                      connected=gmail.allowed(uid, char, gmail.READ), drafts=len(app.mail.saved) if active else 0,
                      replied=sum(bool(row.get("reply_receipt")) for row in gmail_pending._ledger(record).values()
                                  if row["mailbox"] == gmail_pending.mailbox_key(record)) if active else 0)
        if cfg.get("enabled") and not active:
            result["state"] = "check_mailbox_sync"
    elif kind == "zone":
        zone = qzone_service.settings()
        active = bool(app and app.zone and app.zone.bound())
        result.update(account=zone.account_id, watch=qzone_service.watched_users(zone), read=active,
                      bridge=qzone_service.snapshot()["effective_state"],
                      like=bool(active and cfg["like"] and qzone_service.autonomy_tool_allowed("qzone_set_like", uid, char)),
                      comment=bool(active and cfg["comment"] and qzone_service.autonomy_tool_allowed("qzone_comment", uid, char)))
        if cfg.get("enabled") and not active:
            result["state"] = "check_space_binding"
    else:
        tg = getattr(app, "telegram", None)
        public["groups"] = [{k:v for k,v in g.items() if k != "version"} for g in cfg.get("groups", ())]
        result.update(token_configured=bool(cfg.get("token")), account=tg.inbox.bot.account if tg else None,
                      privacy=tg.inbox.bot.privacy if tg else None,
                      rooms={r.place:v for r,v in tg.inbox.review_rooms()} if tg else {})
    return {**result, "settings": public}


@router.get("/external/{kind}")
async def get_external(kind: Kind, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return view(kind)


@router.put("/external/{kind}")
async def save_external(kind: Kind, body: Change):
    char = configured_character_id()
    if not char or char != body.character:
        raise HTTPException(409, "角色已切换")
    data = social_external.load(char)
    old = data.get(kind, {})
    if body.revision != old.get("revision", 0):
        raise HTTPException(409, "配置已更新，请刷新")
    revision = max(data.get("revision", 0)+1, int(time.time()*1000))
    try:
        form = {"gmail": Letter, "telegram": Telegram, "zone": Space}[kind].model_validate(body.settings)
        cfg = form.model_dump()
        if kind == "telegram":
            import re
            cfg.pop("clear_token")
            token = form.token.get_secret_value().strip() if form.token else ""
            cfg["token"] = "" if form.clear_token else token or old.get("token", "")
            if (cfg["token"] or form.enabled) and not re.fullmatch(r"[1-9][0-9]*:[A-Za-z0-9_-]+", cfg["token"]):
                raise HTTPException(422, "请检查 Bot Token")
            if len({g.chat for g in form.groups}) != len(form.groups):
                raise HTTPException(422, "群号重复")
            for g in cfg["groups"]:
                if any(not 0 <= n < 2**52 for n in g["topics"]):
                    raise HTTPException(422, "话题编号无效")
                previous = next((item for item in old.get("groups", ()) if item["chat"] == g["chat"]), None)
                same = previous and all(previous[k] == g[k] for k in ("reply","ordinary","summary","topics"))
                g["version"] = previous["version"] if same else revision
        if kind == "gmail":
            cfg["contacts"] = list(dict.fromkeys(gmail.normalize_address(c).casefold() for c in form.contacts))
            if form.reply and not form.draft:
                raise HTTPException(422, "原线程回信需允许起草")
            record = gmail.load()
            cfg["mailbox"] = gmail_pending.mailbox_key(record)
            if form.enabled and (not record.get("email") or record.get("char_id") != char):
                raise HTTPException(422, "请先连接当前角色邮箱")
        if kind == "zone":
            cfg["account"] = qzone_service.settings().account_id
            if form.enabled and not cfg["account"]:
                raise HTTPException(422, "请先绑定空间账号")
    except (ValueError, gmail.GmailError):
        raise HTTPException(422, "请检查渠道各项配置") from None
    cfg["revision"] = revision
    data.update({kind:cfg, "revision":revision})
    if not safe_write_json(social_external.path(char), data, keep_bak=False):
        raise HTTPException(503, "保存失败")
    service = qq_service.get_service()
    if service and service.running:
        await service.apply()
    return view(kind)
