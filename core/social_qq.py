"""QQ text subscriptions bound to a verified connection."""
from __future__ import annotations

import asyncio
import copy
from dataclasses import dataclass
from datetime import datetime

from core.qq_adapter import receive_group_text
from core.social_channels import Channels, Grant, Interaction
from core.social_inbox import Room, TextEvent

AT = "GROUP_AT_MESSAGE_CREATE"


@dataclass(frozen=True)
class Connection:
    platform: str
    account: str
    generation: int
    subscriptions: frozenset[str]
    authorized: bool = False
    connected: bool = False
    muted: bool = False


@dataclass(frozen=True)
class OfficialReply:
    """Verified delivery metadata supplied by the sandbox transport, never the model."""
    connection: Connection
    room: Room
    message_id: str
    expires: float
    remaining: int

    def permits(self, room, message_id, now):
        conn = self.connection
        return (self.room == room and conn.platform == room.platform == "qq_official"
                and conn.account == room.account and conn.authorized and conn.connected
                and not conn.muted and AT in conn.subscriptions and message_id == self.message_id
                and bool(message_id) and now < self.expires and self.remaining > 0)


@dataclass(frozen=True)
class Subscription:
    room: Room
    mode: str
    version: int
    audience: str
    bound: bool = False
    summarize: bool = False
    initiate: bool = False
    delivery: str = "receive_only"


def status(connection, sub, last=None):
    reason = ""
    room = sub.room
    official = room.platform == "qq_official"
    if sub.mode == "off":
        reason = "disabled"
    elif (room.platform not in ("onebot", "qq_official") or connection.platform != room.platform
          or connection.account != room.account or not sub.bound):
        reason = "unbound"
    elif not connection.authorized:
        reason = "unauthorized"
    elif connection.muted:
        reason = "muted"
    elif not connection.connected:
        reason = "disconnected"
    elif (AT if official else "group") not in connection.subscriptions:
        reason = "unsubscribed"
    elif sub.mode not in ("mentions", "text"):
        reason = "invalid"
    only_at = official or sub.mode == "mentions" or "ordinary" not in connection.subscriptions
    return dict(platform=room.platform, account=room.account, group=room.place,
                configured=sub.mode, bound=sub.bound and connection.account == room.account
                and connection.platform == room.platform, last=last,
                state=reason or "receive_only", visibility="none" if reason else
                ("mentions" if only_at else "text"), gap=bool(reason or only_at))


class QQInbox:
    """No outgoing callback, no shared private queue, no implicit bridge fallback."""
    def __init__(self, channels: Channels, active_character, current_connection):
        self.channels = channels
        self.active_character = active_character
        self.current_connection = current_connection
        self.guests = None  # Optional isolated private replay, never enabled by group configuration.
        self.subs = {}
        self.last = {}
        self.queue = asyncio.Queue()
        self.policy = None
        self.reply_lookup = None
        self.private_views = {}

    def configure(self, sub):
        reply = sub.bound and sub.mode != "off" and sub.delivery in ("simulation", "live")
        self.channels.configure(sub.room, Grant(
            sub.version, sub.audience, float("inf"),
            frozenset({"group_text"}) if sub.bound and sub.mode in ("text", "mentions") else frozenset(),
            "partial", summarize=sub.summarize, initiate=sub.initiate is True and sub.room.platform == "onebot",
            receipt=reply, reply_kinds=frozenset({"group_text"}) if reply else frozenset(),
            live_send=reply and sub.delivery == "live"))
        self.subs[sub.room] = sub

    def review_rooms(self):
        for room, sub in self.subs.items():
            if room.character != self.active_character():
                continue
            view = status(self.current_connection(), sub, self.last.get(room))
            grant = self.channels.live(room)
            if grant and grant.reply_kinds and view["state"] == "receive_only":
                view["state"] = sub.delivery
            if not grant:
                view.update(state="disabled", visibility="none", gap=True)
            yield room, view

        for room, config in self.private_views.items():
            if room.character == self.active_character():
                grant = self.channels.live(room)
                yield room, dict(platform=room.platform, account=room.account, group=config["target"],
                                 bound=True, configured="private", visibility="private", last=None, gap=False,
                                 state=config["delivery"] if grant and grant.reply_kinds else "receive_only")

    def rows(self):
        return [view for _, view in self.review_rooms()]

    def enqueue(self, connection, frame):
        if connection is not self.current_connection() or not isinstance(frame, dict):
            return False
        if connection.platform == "qq_official":
            if frame.get("t") != AT or not isinstance(frame.get("d"), dict):
                return False
            group = frame["d"].get("group_openid")
        elif connection.platform == "onebot":
            group = str(frame.get("group_id") or "")
        else:
            return False
        if not isinstance(group, str) or not group.strip() or len(group) > 160:
            return False
        room = Room(self.active_character(), connection.platform, connection.account, group)
        sub = self.subs.get(room)
        if not sub or not self.channels.live(room) or status(connection, sub)["state"] != "receive_only" or self.queue.full():
            return False
        self.queue.put_nowait((connection, sub, copy.deepcopy(frame), self.channels.controls[room].revision))
        return True

    async def drain_one(self):
        connection, sub, raw, revision = await self.queue.get()
        try:
            room = sub.room
            if (self.channels.controls[room].revision != revision or connection is not self.current_connection() or self.subs.get(room) != sub
                    or room.character != self.active_character()
                    or status(connection, sub)["state"] != "receive_only"):
                return None
            if room.platform == "onebot":
                seq = receive_group_text(raw, character=room.character, account=room.account, ingress=self)
            else:
                data = raw["d"]
                author = data.get("author")
                member = author.get("member_openid") if isinstance(author, dict) else None
                mid, text = data.get("id"), data.get("content")
                if not all(isinstance(v, str) and v.strip() for v in (member, mid, text)) or len(mid) > 256:
                    return None
                try:
                    stamp = datetime.fromisoformat(data["timestamp"].replace("Z", "+00:00"))
                    if stamp.tzinfo is None:
                        return None
                except (KeyError, AttributeError, ValueError, TypeError):
                    return None
                seq = self.accept(TextEvent(room, mid, member, text,
                                            timestamp=stamp.timestamp(), mentions=(room.account,)))
            if seq is not None:
                self.last[room] = self.channels.box.clock()
            return seq
        finally:
            self.queue.task_done()

    def accept(self, event):
        room = event.room
        sub = self.subs.get(room)
        if not sub or room.character != self.active_character():
            return None
        view = status(self.current_connection(), sub)["visibility"]
        direct = room.account in event.mentions
        if view == "none" or (view == "mentions" and not direct and not event.withdrawn):
            return None
        replied = self.reply_lookup(room, event.reply_to) if event.reply_to and self.reply_lookup else None
        seq = self.channels.receive(Interaction(
            event, "group_text", sub.audience, addressed=direct or replied == room.account, replied_actor=replied,
            identity_scope=room.place if room.platform == "qq_official" else ""))
        if seq and self.policy:
            from core.social_disclosure import Rule
            uses = {"read"}
            if sub.summarize:
                uses.add("summary")
            if sub.delivery != "receive_only":
                uses.add("repeat")
            self.policy.authorize(room, seq, Rule(frozenset(uses), (event.sender,), float("inf")))
        return seq
