"""OneBot social subscriptions owned by the live QQ connection."""
import asyncio
import json
import logging
import time

from core import qq_adapter, qq_service
from core.social_channels import Channels, actor_key
from core.social_attention import Attention
from core.social_delivery import PublicView, SilentDelivery
from core.social_digest import Summaries
from core.social_disclosure import Disclosure
from core.social_guests import Guests
from core.social_history import History
from core.social_identity import Identities
from core.social_inbox import Inbox, Room
from core.social_initiative import Initiative
from core.social_participation import Participation
from core.social_qq import Connection, QQInbox, Subscription
from core.social_topics import Topics

log = logging.getLogger(__name__)
CATEGORIES = {"decision": "intent", "summary": "summary", "reply": "chat"}


def routes(character, settings):
    from core.model_registry import resolve_category_info
    mp = qq_service.get_config().get("model_presets") or {}
    profiles = mp.get("routing_profiles") or {}
    result = {}
    for kind, category in CATEGORIES.items():
        selected = (settings.get("routes") or {}).get(kind)
        try:
            if selected and selected not in profiles:
                raise ValueError("profile_missing")
            info = resolve_category_info(category, char_id=character, profile_name=selected or None)
            if not info["effective_preset"] or info["api_protocol"] == "systemone":
                raise ValueError("text_route_unavailable")
            result[kind] = {k: info[k] for k in ("effective_profile", "effective_preset", "source", "model")}
        except (ValueError, KeyError):
            result[kind] = {"error": "text_route_unavailable"}
    return result


def binding(service):
    cfg = qq_service.get_config()
    qq = cfg.get("qq") or {}
    if not qq.get("social") or not qq_adapter._self_id:
        return None
    char = service.active_character()
    account = qq_adapter._self_id
    settings = qq["social"].get(char) or {}
    entries = [e for e in settings.get("entries", ()) if e["account"] == account]
    if not entries:
        return None
    return (char, account, qq_adapter._generation, json.dumps([
        settings, (qq.get("public_profiles") or {}).get(char), qq.get("group_enabled"),
        qq.get("allow_other_users"), qq_service.outbound_mode(),
        str((cfg.get("scheduler") or {}).get("owner_id") or "")], sort_keys=True))


def selected(service, raw):
    cfg = qq_service.get_config()
    entries = ((cfg.get("qq") or {}).get("social") or {}).get(service.active_character(), {}).get("entries", ())
    private = raw.get("message_type") == "private" or raw.get("notice_type") == "friend_recall"
    if not private and raw.get("message_type") != "group" and raw.get("notice_type") != "group_recall":
        return False
    target = str(raw.get("user_id" if private else "group_id") or "")
    if private and str((cfg.get("scheduler") or {}).get("owner_id") or "") == target:
        return False
    return any(e["account"] == qq_adapter._self_id and e["target"] == target
               and e["kind"] == ("private" if private else "group") for e in entries)


class Runtime:
    def __init__(self, service, signature):
        self.service, self.signature = service, signature
        self.character, account, generation, _ = signature
        cfg = qq_service.get_config()
        qq = cfg["qq"]
        self.settings = qq["social"][self.character]
        self.owner = str((cfg.get("scheduler") or {}).get("owner_id") or "")
        self.connection = Connection("onebot", account, generation,
                                     frozenset({"group", "ordinary", "private"}), True, True)
        self.box = Inbox(self.character)
        self.api = Channels(self.box)
        self.inbox = QQInbox(self.api, service.active_character, lambda: self.connection)
        self.policy = self.inbox.policy = Disclosure(self.api, service.active_character)
        self.attention = Attention(Identities(self.api, onebot_account=account), self.policy)
        self.summaries = Summaries(self.attention, self.summarize)
        self.topics = Topics(self.policy)
        self.role = Participation(self.topics)
        self.history = History(self.topics)
        from core.qq_social_memory import Memory
        self.memory = Memory(self)
        self.role.relations = self.memory.relations
        self.attention.life = self.memory
        self.inbox.memory = self.memory
        self.delivery = SilentDelivery(self.role, qq_service.outbound_mode, history=self.history)
        self.guests = self.inbox.guests = Guests(self.delivery, lambda: self.connection)
        self.inbox.reply_lookup = self.reply_lookup
        self.initiative = Initiative(self.history, self.inbox, available=self.current,
            quiet=lambda room: False, willing=lambda room, actor: True,
            outbound=qq_service.outbound_mode, participation=self.role, summaries=self.summaries, life=self.memory)
        with self.box.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS qq_sent_ids(
                room TEXT, mid TEXT, at REAL, PRIMARY KEY(room,mid))""")
        if service.character_state:
            card = service.character_state.context_snapshot().character
        else:
            from core.character_loader import load
            card = load(self.character)
        self.profile = PublicView.for_character(card, self.character)
        self.entries = {}
        self.waiting = {}
        self.error = ""
        for entry in self.settings["entries"]:
            if entry["account"] != account:
                continue
            uid = entry["target"]
            private = entry["kind"] == "private"
            if private and uid == self.owner:
                continue
            if not qq.get("allow_other_users" if private else "group_enabled"):
                continue
            delivery = entry["delivery"]
            if private:
                room = self.guests.allow(uid, "confirmed", entry["version"], float("inf"), self.profile,
                    reply=delivery != "receive_only", initiate=entry["initiate"], live_send=delivery == "live")
                self.inbox.private_views[room] = entry
            else:
                room = Room(self.character, "onebot", account, uid)
                self.inbox.configure(Subscription(room, entry["visibility"], entry["version"],
                    "members", True, entry["summary"], entry["initiate"], delivery))
                if self.api.live(room):
                    self.delivery.configure(room, self.profile, entry["participation"])
                self.attention.watch[room] = {actor_key(room, peer) for peer in entry["watch"]}
            self.entries[room] = entry
        self.inbox.entries = self.entries
        self.worker = asyncio.create_task(self.consume(), name="qq-social-inbox")
        self.activity = None

    def current(self):
        return (self.service.social is self and self.service.accepts() and qq_adapter.is_connected()
                and self.signature == binding(self.service))

    def stop(self):
        tasks = [t for t in (self.worker, self.activity) if t and t is not asyncio.current_task() and not t.done()]
        for task in tasks:
            task.cancel()
        return tasks

    def receive(self, raw):
        if not selected(self.service, raw):
            return False
        if not self.current() or str(raw.get("self_id")) != self.connection.account:
            return True
        if not self.guests.handle(self.connection, raw):
            self.inbox.enqueue(self.connection, raw)
        return True

    async def consume(self):
        while True:
            try:
                await self.inbox.drain_one()
            except Exception as exc:
                self.error = "receipt_" + type(exc).__name__
                log.warning("QQ social receipt: %s", self.error)

    def reply_lookup(self, room, mid):
        with self.box.transaction() as db:
            if db.execute("SELECT 1 FROM qq_sent_ids WHERE room=? AND mid=? AND at>?",
                          (room.key, mid, time.time()-self.box.retention(db, room.key))).fetchone():
                return room.account
        return None

    def schedule(self, uid):
        from core.conversation_gate import locked_conversation_uids
        if not self.current() or uid in locked_conversation_uids() or (self.activity and not self.activity.done()):
            return
        self.activity = asyncio.create_task(self.run_cycle(), name="qq-social-reading")

    async def run_cycle(self):
        from core.qq_social_cycle import read_inbox
        try:
            await self.inbox.queue.join()
            if self.current():
                self.error = ""
                await read_inbox(self)
        except Exception as exc:
            self.error = "cycle_" + type(exc).__name__
            log.warning("QQ social activity: %s", self.error)

    async def ask(self, kind, messages):
        from core.llm_client import chat
        if not self.current():
            raise RuntimeError("session_changed")
        preset = routes(self.character, self.settings)[kind].get("effective_preset")
        if not preset:
            raise ValueError("text_route_unavailable")
        answer = await chat(messages, call_category=getattr(self, "category", "qq_social_")+kind, char_id=self.character, preset_name=preset)
        if not self.current():
            raise RuntimeError("session_changed")
        text = answer.strip()
        if text.startswith("```"):
            text = text.partition("\n")[2].removesuffix("```").strip()
        return json.loads(text)

    async def summarize(self, messages):
        return await self.ask("summary", messages)

    async def send(self, room, mid, text, valid, *, initiated=False, created=None):
        await self.inbox.queue.join()
        entry = self.entries[room]
        group = entry["kind"] == "group"
        target = entry["target"]
        def allowed():
            grant = self.api.live(room)
            return (self.current() and grant and self.api.current_for_send(room)
                    and (group or not qq_adapter.is_blacklisted(target))
                    and (not initiated or (grant.initiate and qq_service.outbound_mode() == "all"))
                    and valid())
        if not allowed():
            return "cancelled"
        if entry["delivery"] == "simulation":
            return "simulated" if self.api.controls[room].simulation else "cancelled"
        if entry["delivery"] != "live":
            return "cancelled"
        source = ("start:" if initiated else "qq:") + mid
        with qq_service.reply_scope(target, group, source=source, recheck=allowed,
                                    generation=self.connection.generation, created=created):
            result = await qq_adapter.ws_call("send_group_msg" if group else "send_private_msg",
                {("group_id" if group else "user_id"): int(target), "message": text}, report_blocked=True)
        if not result:
            return "unknown"
        if result.get("status") == "blocked":
            return "cancelled"
        if result.get("status") != "ok" or result.get("retcode") != 0:
            return "failed"
        if group:
            with self.box.transaction() as db:
                db.execute("DELETE FROM qq_sent_ids WHERE room=? AND at<=?",
                           (room.key, time.time()-self.box.retention(db, room.key)))
                db.execute("INSERT OR REPLACE INTO qq_sent_ids VALUES(?,?,?)",
                           (room.key, str(result["data"]["message_id"]), time.time()))
        return "confirmed"
