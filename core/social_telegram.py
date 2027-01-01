"""Telegram Bot API message admission, original-topic delivery and offline replay."""
from __future__ import annotations

from dataclasses import dataclass, field
import re
import secrets

from core.social_channels import Grant, Interaction, actor_key
from core.social_inbox import Room, TextEvent


def positive(n):
    return type(n) is int and 0 < n < 2**52


@dataclass(frozen=True)
class Group:
    chat: int
    version: int
    audience: str
    ordinary: bool = False
    summaries: bool = False
    replies: bool = False
    administrator: bool = False
    can_send: bool = False
    live: bool = False
    topics: tuple[int, ...] = ()


@dataclass(frozen=True)
class Bot:
    account: int
    username: str
    token: str = field(repr=False)
    groups: tuple[Group, ...] = ()
    privacy: bool = True
    updates: frozenset[str] = frozenset({"message", "edited_message"})
    verified_owner: int | None = None

    def __post_init__(self):
        if (not positive(self.account) or not re.fullmatch(r"[a-zA-Z0-9_]{5,32}", self.username)
                or not re.fullmatch(str(self.account) + r":[A-Za-z0-9_-]+", self.token)
                or not self.updates <= {"message", "edited_message"}
                or type(self.privacy) is not bool or len({g.chat for g in self.groups}) != len(self.groups)
                or (self.verified_owner is not None and not positive(self.verified_owner))):
            raise ValueError("invalid telegram binding")
        for g in self.groups:
            if (type(g.chat) is not int or not -2**52 < g.chat < 0 or not positive(g.version)
                    or not g.audience or any(type(x) is not bool for x in
                    (g.ordinary, g.summaries, g.replies, g.administrator, g.can_send))):
                raise ValueError("invalid telegram group")


def mentions(text, entities, bot):
    encoded = text.encode("utf-16-le")
    for e in entities if isinstance(entities, list) else ():
        if not isinstance(e, dict):
            continue
        offset, length = e.get("offset"), e.get("length")
        if type(offset) is not int or offset < 0 or not positive(length) or (offset+length)*2 > len(encoded):
            continue
        try:
            part = encoded[offset*2:(offset+length)*2].decode("utf-16-le").lower()
        except UnicodeDecodeError:
            continue
        target = "@" + bot.username.lower()
        if e.get("type") == "mention" and part == target:
            return True
        if e.get("type") == "bot_command" and re.fullmatch(r"/[a-z0-9_]+" + target, part):
            return True
        if e.get("type") == "text_mention" and isinstance(e.get("user"), dict) and e["user"].get("id") == bot.account:
            return True
    return False


def sender(msg):
    user = msg.get("from")
    if ("sender_chat" not in msg and isinstance(user, dict) and positive(user.get("id"))
            and user.get("is_bot") is False):
        return str(user["id"])
    return None


class Telegram:
    """A trusted host supplies one verified bot session, subscriptions and webhook updates."""
    def __init__(self, channels, active_character, bot: Bot):
        # Reconnect on the same store while invalidating the old adapter's handles.
        if channels.telegram_session is not None:
            from core.social_channels import Channels
            channels = Channels(channels.box)
        self.channels, self.active_character, self.bot = channels, active_character, bot
        self.box = channels.box
        self.requests = []
        self.policy = None
        self.groups = {}
        self.session = secrets.token_hex(16)
        with self.box.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS tg_updates(
                bot TEXT, uid INTEGER, at REAL, PRIMARY KEY(bot,uid))""")
            db.execute("""CREATE TABLE IF NOT EXISTS tg_sessions(
                bot TEXT PRIMARY KEY, session TEXT, pause REAL DEFAULT 0)""")
            db.execute("""CREATE TABLE IF NOT EXISTS tg_closed(
                room TEXT, topic INTEGER, stamp INTEGER, closed INTEGER, PRIMARY KEY(room,topic))""")
            db.execute("UPDATE tg_sessions SET session=''")
            db.execute("""INSERT INTO tg_sessions(bot,session) VALUES(?,?)
                ON CONFLICT(bot) DO UPDATE SET session=excluded.session""", (str(bot.account), self.session))
        channels.telegram_session = self.session
        channels.telegram_rooms = set()
        for group in bot.groups:
            room = Room(self.box.character, "telegram", str(bot.account), str(group.chat))
            kinds = frozenset({"group_text"})
            self.channels.configure(room, Grant(group.version, group.audience, float("inf"),
                kinds, "partial", summarize=group.summaries, receipt=True,
                reply_kinds=kinds if group.replies and (group.live or group.can_send) else frozenset(),
                live_send=group.live and group.replies))
            self.groups[room] = group
            channels.telegram_rooms.add(room)

    def disconnect(self):
        with self.box.transaction() as db:
            db.execute("UPDATE tg_sessions SET session='' WHERE session=?", (self.session,))

    def _active(self, db, sending=False):
        row = db.execute("SELECT pause FROM tg_sessions WHERE bot=? AND session=?",
                         (str(self.bot.account), self.session)).fetchone()
        return bool(row and self.active_character() == self.box.character
                    and (not sending or self.box.clock() >= row[0]))

    def owner(self, room):
        if (room in self.groups and self.bot.verified_owner
                and self.channels.telegram_session == self.session):
            return actor_key(room, str(self.bot.verified_owner))
        return None

    def _ordinary(self, group):
        return group.ordinary and (group.administrator or not self.bot.privacy)

    def review_rooms(self):
        with self.box.transaction() as db:
            active = self._active(db)
            paused = not self._active(db, sending=True)
            migrated = {r[0] for r in db.execute("SELECT room FROM tg_closed WHERE topic=-1")}
        for room, group in self.groups.items():
            reason = ("disconnected" if not active else "disabled" if room.key in migrated
                      else "unsubscribed" if "message" not in self.bot.updates else "")
            yield room, dict(configured="text" if group.ordinary else "mentions",
                state=reason or ("live" if group.live and group.replies and group.can_send and not paused else
                                     "simulation" if group.replies and group.can_send and not paused
                                 and self.channels.controls[room].simulation else "receive_only"),
                visibility="none" if reason else "text" if self._ordinary(group) else "mentions",
                stops=["retry_after"] if paused and active else [])

    def webhook(self, session, update):
        """Return (acknowledge, local sequence) only after the receipt transaction commits."""
        uid = update.get("update_id") if isinstance(update, dict) else None
        if session != self.session or type(uid) is not int or not 0 <= uid < 2**31:
            return False, None
        with self.box.transaction() as db:
            if not self._active(db):
                return False, None
            now = self.box.clock()
            db.execute("DELETE FROM tg_updates WHERE at<?", (now-7*86400,))
            if not db.execute("INSERT OR IGNORE INTO tg_updates VALUES(?,?,?)",
                              (str(self.bot.account), uid, now)).rowcount:
                return True, None
            kind = "edited_message" if "edited_message" in update else "message"
            msg = update.get(kind)
            if kind not in self.bot.updates or not isinstance(msg, dict):
                return True, None
            return True, self._accept(db, msg, kind, uid)

    def _accept(self, db, msg, kind, uid):
        chat, topic = msg.get("chat"), msg.get("message_thread_id", 0)
        if (not isinstance(chat, dict) or chat.get("type") not in ("group", "supergroup")
                or type(chat.get("id")) is not int or type(topic) is not int or not 0 <= topic < 2**52):
            return None
        room = Room(self.box.character, "telegram", str(self.bot.account), str(chat["id"]))
        group = self.groups.get(room)
        stamp = msg.get("edit_date") if kind == "edited_message" else msg.get("date")
        if (not group or not self.channels.current(db, room) or not positive(msg.get("message_id"))
                or not positive(stamp) or stamp >= 2**32 or not positive(msg.get("date"))):
            return None
        version = stamp * 2**31 + uid
        if "migrate_to_chat_id" in msg or "forum_topic_closed" in msg or "forum_topic_reopened" in msg:
            key = -1 if "migrate_to_chat_id" in msg else topic
            db.execute("""INSERT INTO tg_closed VALUES(?,?,?,?) ON CONFLICT(room,topic)
                DO UPDATE SET stamp=excluded.stamp,closed=excluded.closed WHERE excluded.stamp>stamp""",
                (room.key, key, version, int(key == -1 or "forum_topic_closed" in msg)))
            return None
        if group.topics and topic not in group.topics:
            return None
        if "migrate_from_chat_id" in msg or self._closed(db, room, topic):
            return None
        text = msg.get("text")
        author = sender(msg)
        if (not isinstance(text, str) or not text.strip() or len(text) > 4096
                or any(0xD800 <= ord(c) <= 0xDFFF for c in text)
                or (not author and "sender_chat" not in msg) or author == room.account):
            return None
        direct = mentions(text, msg.get("entities"), self.bot)
        parent = msg.get("reply_to_message")
        reply, replied = None, None
        if (isinstance(parent, dict) and positive(parent.get("message_id"))
                and isinstance(parent.get("chat"), dict) and parent["chat"].get("id") == chat["id"]
                and parent.get("message_thread_id", 0) == topic):
            reply = f"{topic}:{parent['message_id']}"
            replied = sender(parent)
            user = parent.get("from")
            if "sender_chat" not in parent and isinstance(user, dict) and user.get("id") == self.bot.account:
                replied = room.account
        addressed = direct or replied == room.account
        mid = f"{topic}:{msg['message_id']}"
        if not self.channels.live(room) or (not addressed and not self._ordinary(group)):
            if kind == "edited_message":
                old = db.execute("SELECT max(rev) FROM receipts WHERE room=? AND mid=?", (room.key, mid)).fetchone()[0]
                if old and version > old:
                    self.box._retire(db, room.key, mid)
            return None
        user = msg.get("from") if author else {}
        name = user.get("first_name")
        event = TextEvent(room, mid, author, text, revision=version, timestamp=msg["date"],
                          name=name if isinstance(name, str) else None, topic=str(topic) if topic else None,
                          mentions=(room.account,) if direct else (), reply_to=reply,
                          forwarded_author="unverified" if "forward_origin" in msg else None)
        origin = msg.get("forward_origin")
        root = None
        if (isinstance(origin, dict) and origin.get("type") == "channel" and positive(origin.get("message_id"))
                and isinstance(origin.get("chat"), dict) and type(origin["chat"].get("id")) is int):
            root = f"telegram:{origin['chat']['id']}:{origin['message_id']}"
        seq = self.channels.receive_in(db, Interaction(event, "group_text", group.audience,
            addressed=addressed, replied_actor=replied, anonymous=not author, verified_root=root))
        if seq and self.policy:
            from core.social_disclosure import Rule
            uses = {"read"}
            if author and "forward_origin" not in msg:
                uses.add("retain")
            if group.summaries:
                uses.add("summary")
            if group.replies:
                uses.add("repeat")
            self.policy.authorize_in(db, room, seq, Rule(frozenset(uses), (author,) if author else (), float("inf")))
        return seq

    @staticmethod
    def _closed(db, room, topic):
        return db.execute("SELECT 1 FROM tg_closed WHERE room=? AND topic IN (-1,?) AND closed=1",
                          (room.key, topic)).fetchone()

    def target(self, room, meta):
        group = self.groups.get(room)
        if not group or not group.can_send or not group.replies:
            return None
        topic = int(meta["topic"] or 0)
        prefix, mid = meta["native_id"].split(":")
        if (group.topics and topic not in group.topics) or prefix != str(topic) or not positive(int(mid)):
            return None
        with self.box.transaction() as db:
            if not self._active(db, sending=True) or self._closed(db, room, topic):
                return None
            edge = db.execute("SELECT stamp FROM tg_closed WHERE room=? AND topic=?", (room.key, topic)).fetchone()
        return self.session, group.chat, topic, int(mid), edge[0] if edge else None

    def payload(self, destination, text):
        session, chat, topic, mid, edge = destination
        room = Room(self.box.character, "telegram", str(self.bot.account), str(chat))
        with self.box.transaction() as db:
            current = db.execute("SELECT stamp FROM tg_closed WHERE room=? AND topic=?", (room.key, topic)).fetchone()
            if (edge != (current[0] if current else None)
                    or session != self.session or not self._active(db, sending=True)
                    or not self.channels.current(db, room) or self._closed(db, room, topic)):
                return None
        payload = dict(chat_id=chat, text=text, reply_parameters=dict(message_id=mid, allow_sending_without_reply=False))
        if topic:
            payload["message_thread_id"] = topic
        return payload

    def simulate(self, destination, text, response):
        payload = self.payload(destination, text)
        if not payload:
            return "failed"
        self.requests.append(payload)
        return self.receipt(destination, response)

    def receipt(self, destination, response):
        session, chat, topic, mid, edge = destination
        room = Room(self.box.character, "telegram", str(self.bot.account), str(chat))
        if not isinstance(response, dict):
            return "unknown"
        if response.get("ok") is False:
            params = response.get("parameters")
            delay = params.get("retry_after") if isinstance(params, dict) else None
            if isinstance(params, dict) and "migrate_to_chat_id" in params:
                with self.box.transaction() as db:
                    db.execute("INSERT OR REPLACE INTO tg_closed VALUES(?,-1,?,1)", (room.key, 2**63-1))
            if response.get("error_code") == 429:
                with self.box.transaction() as db:
                    db.execute("UPDATE tg_sessions SET pause=max(pause,?) WHERE bot=?",
                               (self.box.clock()+(delay if positive(delay) else 60), str(self.bot.account)))
            return "failed"
        result = response.get("result")
        if (response.get("ok") is True and isinstance(result, dict) and positive(result.get("message_id"))
                and isinstance(result.get("chat"), dict) and result["chat"].get("id") == chat
                and result.get("message_thread_id", 0) == topic):
            return "confirmed"
        return "unknown"
