"""Opt-in replay of incoming OneBot private messages, never an outbound client."""
from dataclasses import dataclass
import json
import re

from core import qq_admission, qq_adapter
from core.social_channels import Grant, Interaction, Subject, actor_key
from core.social_delivery import SilentDelivery
from core.social_disclosure import Rule
from core.social_inbox import Room, TextEvent


@dataclass(frozen=True)
class Sender:
    room: Room
    uid: str
    kind: str
    connection: object
    scope: str


def numeric(value):
    return bool(re.fullmatch(r"[1-9][0-9]{0,31}", str(value)))


class Guests:
    """Selected private feed owns all non-owner frames. No fallback to legacy guest chat."""

    def __init__(self, delivery: SilentDelivery, connection):
        self.delivery = delivery
        self.api = delivery.api
        self.policy = delivery.policy
        self.connection = connection
        self.senders = {}
        self.delivery.guest_check = self._context
        self.handles = {}
        with self.api.box.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS social_letters(
                seq INTEGER PRIMARY KEY REFERENCES encounters(seq) ON DELETE CASCADE, state TEXT)""")

    def allow(self, uid, kind, version, expires, profile, *, reply=False, group=None, initiate=False, live_send=False):
        conn = self.connection()
        if (not numeric(uid) or not numeric(conn.account) or conn.platform != "onebot"
                or kind not in {"confirmed", "temporary", "stranger"}
                or (kind == "temporary" and not numeric(group)) or str(uid) == conn.account):
            raise ValueError("invalid guest scope")
        uid = str(uid)
        scope = "" if kind == "confirmed" else (f"temporary:{group}" if kind == "temporary" else "stranger")
        room = Room(self.api.box.character, conn.platform, conn.account, f"private:{uid}:{scope}")
        kinds = frozenset({"letter"})
        self.api.configure(room, Grant(version, room.place, expires, kinds, "partial",
                                       receipt=True, live_send=live_send, initiate=initiate is True and kind == "confirmed",
                                       reply_kinds=kinds if reply else frozenset()))
        self.senders[room] = Sender(room, uid, kind, conn, scope)
        if self.api.live(room):
            self.delivery.configure(room, profile, "join" if reply else "observe")
        return room

    def _eligible(self, sender):
        conn = self.connection()
        return (conn == sender.connection and conn.authorized and conn.connected and not conn.muted
                and "private" in conn.subscriptions and self.policy.active_character() == sender.room.character
                and self.api.live(sender.room) and qq_admission.route(sender.uid) == "guest"
                and not qq_adapter.is_blacklisted(sender.uid)
                and self.api.contact_allowed(actor_key(sender.room, sender.uid)))

    def handle(self, conn, raw):
        """True means no further routing, including malformed/unauthorized events."""
        if raw.get("message_type") != "private" and raw.get("notice_type") != "friend_recall":
            return False
        uid = str(raw.get("user_id") or "")
        if raw.get("sender") is not None and not isinstance(raw["sender"], dict):
            return True
        if (conn != self.connection() or not conn or str(raw.get("self_id")) != conn.account
                or not numeric(uid) or uid == conn.account or raw.get("anonymous")
                or str((raw.get("sender") or {}).get("user_id", uid)) != uid):
            return True
        if qq_admission.route(uid) == "owner":
            return raw.get("sub_type") != "friend" or bool(raw.get("group_id"))
        mid = str(raw.get("message_id") or "")
        if not re.fullmatch(r"-?[0-9]{1,32}", mid):
            return True
        for sender in self.senders.values():
            if sender.uid != uid or sender.room.account != conn.account:
                continue
            room = sender.room
            if raw.get("post_type") == "notice" and raw.get("notice_type") == "friend_recall":
                self.api.box.receive(TextEvent(room, mid, uid, "", withdrawn=True))
                continue
            if raw.get("post_type") != "message" or qq_adapter.automatic_event(raw) or not self._eligible(sender):
                continue
            subtype = raw.get("sub_type")
            if sender.kind == "temporary":
                if subtype != "group" or sender.scope != f"temporary:{raw.get('group_id')}":
                    continue
            elif raw.get("group_id") or subtype != ("friend" if sender.kind == "confirmed" else "other"):
                continue
            body = raw.get("message")
            if isinstance(body, list):
                body = "".join(p["data"]["text"] for p in body if isinstance(p, dict)
                               and p.get("type") == "text" and isinstance(p.get("data"), dict)
                               and isinstance(p["data"].get("text"), str))
            stamp = raw.get("time")
            if (not isinstance(body, str) or not body.strip() or "[CQ:" in body
                    or type(stamp) not in (float, int) or not 0 < stamp <= self.api.box.clock()+30):
                continue
            item = TextEvent(room, mid, uid, body, name=(raw.get("sender") or {}).get("nickname"),
                             timestamp=stamp, mentions=(conn.account,))
            seq = self.api.receive(Interaction(item, "letter", room.place, subject=Subject.PERSON,
                                                addressed=True, identity_scope=sender.scope))
            if seq:
                grant = self.api.live(room)
                uses = {"read", "repeat"} if grant.reply_kinds else {"read"}
                if sender.kind == "confirmed":
                    uses.add("retain")
                if self.policy.authorize(room, seq, Rule(frozenset(uses), (uid,), grant.expires)):
                    with self.api.box.transaction() as db:
                        db.execute("INSERT INTO social_letters VALUES(?, 'new')", (seq,))
        return True

    def listing(self, room):
        sender = self.senders.get(room)
        if not sender or not self._eligible(sender):
            return []
        with self.api.box.transaction() as db:
            rows = db.execute("""SELECT seq,state FROM social_letters JOIN receipts USING(seq)
                WHERE room=? AND state!='declined' ORDER BY seq DESC""", (room.key,))
            return [(seq, state, sender.kind) for seq, state in rows
                    if self.policy._source(db, room, seq, "read")]

    def act(self, room, seq, action):
        if action not in ("later", "read", "declined", "block", "stop_contact"):
            return None
        if not any(s == seq for s, _, _ in self.listing(room)):
            return None
        sender = self.senders[room]
        if action in ("block", "stop_contact"):
            self.api.stop_contact(actor_key(room, sender.uid))
        with self.api.box.transaction() as db:
            db.execute("UPDATE social_letters SET state=? WHERE seq=?", (action, seq))
        if action == "read":
            return self.api.contact(room, seq)
        return True

    def _context(self, room, seq):
        if not any(i == seq and status == "read" for i, status, _ in self.listing(room)):
            return None
        sender = self.senders[room]
        if sender.kind != "confirmed":
            return ()
        return tuple((i, value) for i, kind, value in self.api.visible_sources(room, actor_key(room, sender.uid))
                     if kind == "impression")

    def draft(self, room, seq, situation, choose, model):
        context = self._context(room, seq)
        if context is None or not self.api.live(room).reply_kinds:
            return None
        handle = self.delivery.role.choose(room, seq, situation, choose)
        if not handle or self.delivery.role.state(handle) != "ready":
            self.delivery.role.cancel(handle)
            return None

        def compose(messages):
            messages.append({"role": "user", "content": json.dumps(
                {"shared_context": [v for _, v in context]}, ensure_ascii=False)})
            return model(messages)

        key = self.delivery.generate(handle, compose)
        if not key or self._context(room, seq) != context:
            self.delivery.cancel(key)
            return None
        self.handles[key] = (room, seq, context)
        return key

    def simulate(self, key):
        draft = self.handles.pop(key, None)
        if not draft:
            return None
        room, seq, context = draft
        if self._context(room, seq) != context:
            self.delivery.cancel(key)
            return None
        return self.delivery.simulate(key)
