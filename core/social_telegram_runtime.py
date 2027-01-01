import asyncio
from types import SimpleNamespace

import aiohttp

from core.qq_social_cycle import read_inbox
from core.qq_social_memory import Memory
from core.social_attention import Attention
from core.social_channels import Channels
from core.social_delivery import SilentDelivery
from core.social_digest import Summaries
from core.social_disclosure import Disclosure
from core.social_history import History
from core.social_identity import Identities
from core.social_inbox import Inbox
from core.social_participation import Participation
from core.social_telegram import Bot, Group, Telegram
from core.social_topics import Topics


async def request(session, token, method, payload):
    from core.no_outbound import assert_outbound_allowed
    assert_outbound_allowed("telegram_" + method)
    async with session.post("https://api.telegram.org/bot" + token + "/" + method,
                            json=payload, allow_redirects=False) as response:
        return await response.json()


async def checked(session, token, method, **payload):
    response = await request(session, token, method, payload)
    if response.get("ok") is not True:
        delay = (response.get("parameters") or {}).get("retry_after")
        if response.get("error_code") == 429 and type(delay) is int and delay > 0:
            await asyncio.sleep(delay)
        raise ValueError("telegram_" + str(response.get("error_code", "unavailable")))
    return response["result"]


async def bind(session, cfg):
    token = cfg["token"]
    me = await checked(session, token, "getMe")
    account = me["id"]
    groups = []
    for row in cfg["groups"]:
        chat = row["chat"]
        try:
            role = await checked(session, token, "getChatMember", chat_id=chat, user_id=account)
            admin = role.get("status") in ("creator", "administrator")
            writable = admin or role.get("status") == "restricted" and role.get("can_send_messages") is True
            if role.get("status") == "member":
                info = await checked(session, token, "getChat", chat_id=chat)
                writable = info.get("permissions", {}).get("can_send_messages") is True
        except ValueError as exc:
            if str(exc) in ("telegram_400", "telegram_403"):
                continue
            raise
        if role.get("status") in ("left", "kicked"):
            continue
        groups.append(Group(chat, row["version"], "members", ordinary=row["ordinary"],
                            summaries=row["summary"], replies=row["reply"], administrator=admin,
                            can_send=writable, live=True, topics=tuple(row["topics"])))
    return Bot(account, me["username"], token, tuple(groups),
               privacy=not me.get("can_read_all_group_messages"), verified_owner=cfg.get("owner"))


class Session:
    def __init__(self, parent, session, bot, cfg):
        self.parent, self.session = parent, session
        self.character = parent.character
        self.owner = str(bot.verified_owner or "")
        self.profile, self.ask = parent.profile, parent.ask
        self.box = Inbox(self.character)
        self.api = Channels(self.box)
        active = parent.service.active_character
        self.inbox = Telegram(self.api, active, bot)
        self.policy = self.inbox.policy = Disclosure(self.api, active)
        self.attention = Attention(Identities(self.api, telegram=self.inbox), self.policy)
        self.summaries = Summaries(self.attention, self.summarize)
        self.topics = Topics(self.policy)
        self.history = History(self.topics)
        self.role = Participation(self.topics)
        self.memory = self.inbox.memory = Memory(self)
        self.role.relations = self.memory.relations
        self.attention.life = self.memory
        self.delivery = SilentDelivery(self.role, lambda: "reply_only", telegram=self.inbox, history=self.history)
        self.guests = SimpleNamespace(senders={})
        self.waiting = {}
        self.error = ""
        self.entries = self.inbox.entries = {}
        for room, group in self.inbox.groups.items():
            label = next(row["label"] for row in cfg["groups"] if row["chat"] == group.chat)
            mode = "live" if group.replies and group.can_send else "receive_only"
            self.entries[room] = dict(kind="group", delivery=mode, label=label, initiate=False)
            if self.api.live(room):
                self.delivery.configure(room, self.profile, "join")

    def current(self):
        return self.parent.current() and self.parent.telegram is self and not self.session.closed

    async def summarize(self, messages):
        return await self.ask("summary", messages)

    async def cycle(self):
        self.error = ""
        await read_inbox(self)
        return self.error or "connected"

    async def send(self, room, mid, text, valid, **kwargs):
        prefix, _ = mid.split(":")
        target = self.inbox.target(room, {"native_id": mid, "topic": prefix})
        if not target or not self.current() or not valid():
            return "cancelled"
        payload = self.inbox.payload(target, text)
        if not payload:
            return "cancelled"
        result = await request(self.session, self.inbox.bot.token, "sendMessage", payload)
        return self.inbox.receipt(target, result)


async def listen(parent, cfg):
    offset = None
    while parent.current() and parent.tasks.get("poll") is asyncio.current_task():
        current = None
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=45), trust_env=False) as client:
                bot = await bind(client, cfg)
                if not parent.current() or parent.tasks.get("poll") is not asyncio.current_task():
                    return
                current = parent.telegram = Session(parent, client, bot, cfg)
                parent.service.telegram_inbox = current.inbox
                parent.status["telegram"] = "connected"
                while current.current():
                    args = dict(timeout=25, allowed_updates=sorted(bot.updates))
                    if offset is not None:
                        args["offset"] = offset
                    updates = await checked(client, bot.token, "getUpdates", **args)
                    for update in updates:
                        if not current.current():
                            return
                        ack, _ = current.inbox.webhook(current.inbox.session, update)
                        if not ack:
                            raise ValueError("receipt_not_saved")
                        offset = update["update_id"] + 1
        except Exception as exc:
            code = str(exc) if isinstance(exc, ValueError) else ""
            parent.status["telegram"] = code if code.startswith("telegram_") and code[9:].isdigit() else type(exc).__name__
        finally:
            if current and parent.telegram is current:
                current.inbox.disconnect()
                parent.telegram = None
                parent.service.telegram_inbox = None
        if parent.current():
            await asyncio.sleep(3)
