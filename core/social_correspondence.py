import hashlib
import json
import re

from core import qzone_service
from core.mail import gmail, gmail_messages, gmail_pending
from core.mail.social_mailbox import Mailbox, addresses, fresh
from core.mail.social_replies import Replies
from core.qq_social_cycle import messages
from core.social_channels import Channels, Grant, Interaction, actor_key
from core.social_disclosure import Disclosure, Rule
from core.social_inbox import Inbox, Room, TextEvent
from core.social_qzone import Feed


def key(value):
    return hashlib.sha256(value.encode()).hexdigest()


class Directory:
    def __init__(self, app):
        self.app = app
        self.active_character = app.service.active_character
        self.channels = Channels(Inbox(app.character))
        self.policy = Disclosure(self.channels, self.active_character)

    def room(self, platform, account):
        room = Room(self.app.character, platform, account, "contacts")
        if room not in self.channels.grants:
            self.channels.configure(room, Grant(1, "contacts", float("inf"), frozenset({"contact"})))
        return room

    def review_rooms(self):
        for room in list(self.channels.grants):
            if room.platform == "gmail" and (not self.app.mail or self.app.mail.room != room or not self.app.mail.bound()):
                continue
            if room.platform == "qzone" and (not self.app.zone or self.app.zone.room != room or not self.app.zone.bound()):
                continue
            yield room, dict(state="contacts", visibility="metadata", configured="contacts")

    def permitted(self, room, peer):
        return self.channels.live(room) and self.channels.contact_allowed(actor_key(room, peer))

    def record(self, room, peer, mid, *, directed=False, topic=None):
        if not self.permitted(room, peer):
            return None
        seq = self.channels.receive(Interaction(TextEvent(room, key(mid), peer, ""),
                                                "contact", "contacts", addressed=directed))
        if seq:
            self.policy.authorize(room, seq, Rule(frozenset({"read", "retain"}), (peer,), float("inf")))
            self.channels.contact(room, seq)
        else:
            with self.channels.box.transaction() as db:
                row = db.execute("""SELECT seq FROM receipts JOIN encounters USING(seq)
                        WHERE room=? AND mid=? AND actor=? AND opened IS NOT NULL""",
                        (room.key, key(mid), actor_key(room, peer))).fetchone()
                seq = row[0] if row else None
        if seq and topic:
            with self.channels.box.transaction() as db:
                db.execute("""INSERT OR IGNORE INTO social_moments VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                           (seq, room.key, 1, actor_key(room, peer), self.channels.box.clock(), "original",
                            topic, "observed", "{}", "neutral", "normal", False, False, False))
                db.execute("INSERT OR IGNORE INTO moment_sources VALUES(?,?,?,?)", (seq, room.key, key(mid), seq))
                db.execute("INSERT OR IGNORE INTO moment_actors VALUES(?,?)", (seq, actor_key(room, peer)))
        return seq

    def topics(self, room, peer, author):
        with self.channels.box.transaction() as db:
            return [row[0] for row in db.execute("SELECT gist FROM social_moments JOIN space_sources USING(seq) "
                                                 "WHERE room=? AND actor=? AND audience=?",
                                                 (room.key, actor_key(room, peer), key(author)))]

    def exists(self, room, mid):
        with self.channels.box.transaction() as db:
            return db.execute("SELECT 1 FROM receipts WHERE room=? AND mid=?", (room.key, key(mid))).fetchone()


async def select(app, channel, entries, options):
    if not entries:
        return []
    answer = await app.ask("decision", messages(app, channel, "选择要看的条目或不选。返回 JSON 对象，choices "
        "为数组，逐项提供 slot 与 action。可选动作：" + options,
        {"entries": [dict(slot=i, **{k:v for k,v in item.items() if k != "handle"})
                     for i, item in enumerate(entries)]}))
    choices = answer.get("choices") if isinstance(answer, dict) else []
    if not isinstance(choices, list):
        return []
    return [(entries[c["slot"]]["handle"], c.get("action")) for c in choices
            if isinstance(c, dict) and type(c.get("slot")) is int and 0 <= c["slot"] < len(entries)]


class Correspondence:
    def __init__(self, app, cfg):
        self.app, self.cfg = app, cfg
        self.verified = {}
        self.room = app.directory.room("gmail", cfg["mailbox"])
        self.box = Mailbox(app.uid, app.character, app.service.active_character,
                           verified=lambda mid, address: self.verified.get((mid, address)),
                           memory_enabled=lambda: self.bound() and cfg["memory"],
                           summary_route=lambda: self.summary if self.bound() and cfg["summary"] else None)
        self.replies = Replies(self.box, can_draft=lambda: self.bound() and cfg["draft"],
            can_reply=lambda: self.bound() and cfg["reply"] and gmail.allowed(app.uid, app.character, gmail.SEND),
            human_input=lambda mid, peer: (mid, peer) in self.verified,
            contact_allowed=lambda peer: app.directory.permitted(self.room, peer))
        self.box.check_sender = self.verify
        self.saved = {}

    def bound(self):
        return self.app.mail is self and self.app.current() and gmail_pending.mailbox_key(gmail.load()) == self.cfg["mailbox"]

    async def summary(self, prompt):
        prompt[0]["content"] += "返回 JSON 对象，用 gist 字段给出摘要。"
        return (await self.app.ask("summary", prompt))["gist"]

    def verify(self, row):
        headers = gmail_messages.headers(row)
        senders = addresses(headers.get("from", ""))
        if len(senders) != 1:
            return
        address = senders[0]
        self.verified.pop((row["id"], address), None)
        checks = next((h.get("value", "") for h in row["payload"].get("headers", [])
                       if h.get("name", "").lower() == "authentication-results"), "")
        domain = address.rsplit("@", 1)[-1]
        if (address in self.cfg["contacts"] and re.match(r"(?i)^\s*mx\.google\.com\s*;", checks)
                and re.search(r"(?i)\bdmarc=pass\b[^;]*\bheader\.from=" + re.escape(domain) + r"(?=\s|;|$)", checks)):
            self.verified[(row["id"], address)] = address

    async def cycle(self):
        if not self.bound() or self.box.counts() is None:
            return "mailbox_unavailable"
        entries = self.box.menu(handled=True)
        for identity, key_id in list(self.saved.items()):
            if self.replies.drafts[key_id].handle not in self.box.handles:
                self.replies.drafts.pop(self.saved.pop(identity))
        for item in entries:
            selector = self.box.handles[item["handle"]]
            item["draft"] = selector.identity in self.saved
        selected = await select(self.app, "gmail", entries, "clear、later、envelope、new、original、summary、handled、reopen、discard、send_draft")
        result = "ready"
        for handle, action in selected:
            if not self.bound():
                return "mailbox_unavailable"
            selector = self.box.handles[handle]
            if action in ("clear", "later", "handled", "reopen"):
                await self.box.change([handle], action)
                continue
            if action in ("send_draft", "discard"):
                draft = self.saved.pop(selector.identity, None)
                if draft and action == "send_draft" and self.replies.can_reply():
                    result = await self.send(draft, selector.identity)
                elif draft:
                    self.replies.drafts.pop(draft, None)
                continue
            if action in ("envelope", "new", "original", "summary"):
                try:
                    result = await self.read(handle, action)
                except gmail.GmailError as exc:
                    result = str(exc) if str(exc) in {"outcome_unknown", "thread_changed", "manual_review_required",
                                                       "reply_revoked", "correspondence_paused"} else "mail_unavailable"
        return result

    async def read(self, handle, mode):
        row, env = await self.box.fetch(handle, full=mode != "envelope")
        answer = {}
        earlier = []
        if mode not in ("summary", "envelope") and env.peer and self.cfg["memory"] and self.app.directory.permitted(self.room, env.peer):
            for previous in await self.box.prior(handle):
                prior = self.box.handles[previous]
                if not self.app.directory.exists(self.room, prior.identity):
                    continue
                prev, _ = await self.box.fetch(previous, full=True)
                if self.verified.get((prev["id"], env.peer)):
                    earlier.append(await self.box.impressions(previous))

        async def choose(view):
            nonlocal answer
            answer = await self.app.ask("decision", messages(self.app, "letter",
                "阅读邮件，自行决定。返回 JSON 对象。expand 可选展开原文，remember 可选新内容中要记住的原文片段，"
                "action 为 silent、draft 或 reply。不要回复自动邮件或扩展收件人。",
                dict(letter=view, prior=earlier, draft=self.cfg["draft"], reply=self.cfg["reply"])))
            return isinstance(answer, dict) and self.bound()

        if not await self.box.read(handle, mode, choose, limit=None):
            return "unavailable"
        if mode in ("summary", "envelope"):
            return await self.read(handle, "original") if answer.get("expand") is True else "read"
        selector = self.box.handles[handle]
        seq = self.app.directory.record(self.room, env.peer, selector.identity, directed=True) if env.peer else None
        content = fresh(gmail_messages.body_text(row["payload"], complete=True))
        part = answer.get("remember")
        if seq and isinstance(part, str) and part and part in content and self.cfg["memory"]:
            start = content.index(part)
            await self.box.remember(handle, "topic", start, start+len(part))
        if answer.get("action") not in ("draft", "reply") or not self.replies.can_draft():
            return "read"
        reply = await self.app.ask("reply", messages(self.app, "mail_reply",
            "可以只保留草稿或不写。返回 JSON 对象，正文放在 text 字段。只写给当前发件人。",
            dict(content=content, prior=earlier)))
        draft = await self.replies.prepare(handle, reply.get("text"))
        if not draft:
            return "read"
        if answer["action"] != "reply" or not self.replies.can_reply() or not seq:
            self.replies.drafts.pop(self.saved.get(selector.identity), None)
            self.saved[selector.identity] = draft
            return "draft"
        return await self.send(draft, selector.identity)

    async def send(self, draft, identity):
        peer = self.replies.drafts[draft].peer
        if not peer or not self.app.directory.exists(self.room, identity):
            self.replies.drafts.pop(draft, None)
            return "reply_unavailable"
        result = await self.replies.deliver(draft)
        if result and result["status"] == "sent" and self.bound():
            seq = self.app.directory.record(self.room, peer, identity, directed=True)
            if seq:
                self.app.directory.channels.finish(seq, "confirmed")
        return result["status"] if result else "unconfirmed"


class Space:
    def __init__(self, app, cfg):
        self.app, self.cfg = app, cfg
        self.feed = Feed(app.uid, app.character, app.service.active_character)
        self.room = app.directory.room("qzone", cfg["account"])
        self.feed.on_withdraw = self.withdraw
        with self.app.directory.channels.box.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS space_sources(
                seq INTEGER PRIMARY KEY REFERENCES receipts(seq) ON DELETE CASCADE, post TEXT, audience TEXT)""")

    def bound(self):
        cfg = qzone_service.settings()
        return (self.app.zone is self and self.app.current() and cfg.account_id == self.cfg["account"] and cfg.events_enabled
                and qzone_service.allowed(self.app.uid, self.app.character))

    def withdraw(self, author, post):
        box = self.app.directory.channels.box
        with box.transaction() as db:
            rows = db.execute("""SELECT mid FROM receipts JOIN space_sources USING(seq)
                                 WHERE room=? AND post=?""", (self.room.key, key(json.dumps([author, post])))).fetchall()
            for mid, in rows:
                box._retire(db, self.room.key, mid)

    @staticmethod
    def source(fact):
        return json.dumps([fact["author_id"], fact["post_id"], fact.get("comment_id"), fact["kind"]])

    async def cycle(self):
        if not self.bound():
            return "space_unavailable"
        selected = await select(self.app, "qzone", self.feed.menu(), "read、dismiss")
        result = "ready"
        for handle, action in selected:
            if action == "dismiss":
                self.feed.dismiss(handle)
                continue
            if action != "read" or not self.bound():
                continue
            self.feed._refresh()
            item = self.feed.items.get(handle)
            if not item:
                continue
            fact = dict(item.fact)
            peer = fact.get("sender_id", fact["author_id"])
            directory = self.app.directory
            if not directory.permitted(self.room, peer):
                continue
            data = dict(fact=fact, prior=directory.topics(self.room, peer, fact["author_id"]) if self.cfg["memory"] else [],
                        like=self.cfg["like"], comment=self.cfg["comment"])
            decision = await self.app.ask("decision", messages(self.app, "post",
                "阅读动态，返回 JSON 对象。可以选择 like 或 comment（布尔值），remember 可选概述。也可以沉默。", data))
            if (not isinstance(decision, dict) or not self.bound() or not directory.permitted(self.room, peer)
                    or not self.feed.read(handle, lambda latest: latest == fact)):
                continue
            note = decision.get("remember")
            seq = directory.record(self.room, peer, self.source(fact), directed=fact["kind"] == "reply",
                                   topic=note if self.cfg["memory"] and isinstance(note, str) else None)
            if seq:
                with directory.channels.box.transaction() as db:
                    db.execute("INSERT OR IGNORE INTO space_sources VALUES(?,?,?)",
                               (seq, key(json.dumps([fact["author_id"], fact["post_id"]])), key(fact["author_id"])))
            result = "read"
            for kind in ("like", "comment"):
                if not seq or decision.get(kind) is not True or not self.cfg[kind]:
                    continue
                text = ""
                if kind == "comment":
                    reply = await self.app.ask("reply", messages(self.app, "comment",
                        "为这条动态写评论或沉默，返回 JSON 对象，文字放在 text。", data))
                    text = reply.get("text", "")
                draft = self.feed.draft(handle, kind, text)
                if draft:
                    result = await self.feed.deliver(draft, lambda: self.bound() and directory.permitted(self.room, peer))
                    if kind == "comment" and result == "confirmed":
                        directory.channels.finish(seq, "confirmed")
        return result
