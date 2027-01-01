from dataclasses import dataclass, field
import secrets
import time

from core import qzone_events as events, qzone_service as service
from core.social_channels import actor_key
from core.social_inbox import Room


@dataclass
class Entry:
    room: Room
    epoch: str
    revision: str
    expires: float
    fact: dict = field(repr=False)
    unread: bool = True
    opened: bool = False
    outcomes: dict = field(default_factory=dict)


class Feed:
    def __init__(self, uid, character, active):
        self.uid, self.character, self.active = uid, character, active
        self.items = {}
        self.drafts = {}
        self.frames = []
        self.sent = {}

    def clear(self):
        self.items.clear()
        self.drafts.clear()
        self.sent.clear()
        self.frames.clear()

    def withdraw(self, author, post):
        if getattr(self, "on_withdraw", None):
            self.on_withdraw(author, post)
        for handle, item in list(self.items.items()):
            if item.fact["author_id"] == author and item.fact["post_id"] == post:
                self.items.pop(handle)
        self.drafts = {k: d for k, d in self.drafts.items() if d[0] in self.items}

    def _refresh(self):
        cfg = service.settings()
        if (self.character != self.active() or not cfg.events_enabled
                or not service.allowed(self.uid, self.character)):
            self.clear()
            return None
        revision = events.revision(cfg)
        epoch = events._load(self.uid, self.character).get("epoch")
        now = time.time()
        self.sent = {k: t for k, t in self.sent.items() if t > now}
        for handle, item in list(self.items.items()):
            if (now >= item.expires or item.revision != revision or item.epoch != epoch
                    or item.room.account != cfg.account_id):
                self.items.pop(handle)
        self.drafts = {k: d for k, d in self.drafts.items() if d[0] in self.items}
        return cfg

    def receive(self, fact, state, now):
        cfg = self._refresh()
        if not cfg or fact["author_id"] not in service.watched_users(cfg):
            return False
        sender = fact.get("sender_id", fact["author_id"])
        if not sender or sender == cfg.account_id:
            return False
        room = Room(self.character, "qzone", cfg.account_id, fact["author_id"])
        self.items[secrets.token_urlsafe()] = Entry(room, state["epoch"], state["revision"],
                                                   now+events.TTL, dict(fact))
        return True

    def menu(self):
        self._refresh()
        return [dict(handle=handle, unread=item.unread, kind=item.fact["kind"],
                     owner=item.fact.get("sender_id", item.fact["author_id"]) == self.uid)
                for handle, item in self.items.items()]

    def choices(self):
        entries = [row for row in self.menu() if row["unread"]]
        return dict(unread=len(entries), entries=entries)

    def read(self, handle, display):
        self._refresh()
        item = self.items.get(handle)
        if not item or not display(dict(item.fact)):
            return False
        self._refresh()
        if self.items.get(handle) is not item:
            return False
        item.unread, item.opened = False, True
        return True

    def dismiss(self, handle):
        self._refresh()
        if handle in self.items:
            self.items[handle].unread = False

    def evidence(self, handle):
        self._refresh()
        item = self.items.get(handle)
        if not item or not item.opened:
            return None
        fact = item.fact
        sender = fact.get("sender_id", fact["author_id"])
        level = {"post": "following", "reply": "addressed", "comment": "observed"}[fact["kind"]]
        if item.outcomes.get("comment") == "confirmed" and level == "addressed":
            level = "exchange"
        return actor_key(item.room, sender), level

    def _allowed(self, item, action):
        return (item and item.opened
                and service.autonomy_tool_allowed("qzone_comment" if action == "comment" else "qzone_set_like",
                                                  self.uid, self.character))

    def draft(self, handle, action, text=""):
        self._refresh()
        item = self.items.get(handle)
        if action not in ("comment", "like") or not self._allowed(item, action):
            return None
        fact = item.fact
        if action == "comment":
            if not isinstance(text, str) or not text.strip():
                return None
            params = dict(target_uin=fact["author_id"], target_tid=fact["post_id"], content=text)
            if fact["kind"] != "post":
                if not fact.get("comment_id"):
                    return None
                params.update(reply_comment_id=fact["comment_id"], reply_uin=fact["sender_id"])
        else:
            params = dict(user_id=fact["author_id"], tid=fact["post_id"], abstime=fact.get("abstime", 0))
        identity = events._hash((item.room.key, action, params))
        if identity in self.sent:
            return None
        key = secrets.token_urlsafe()
        self.drafts[key] = (handle, action, params, service.risk_state(item.room.account)[1], identity)
        return key

    async def deliver(self, key, current):
        self._refresh()
        draft = self.drafts.pop(key, None)
        if not draft:
            return None
        handle, action, params, generation, identity = draft
        item = self.items.get(handle)
        def valid():
            return (current() and self._allowed(item, action) and self.items.get(handle) is item
                    and self._refresh() and self.items.get(handle) is item
                    and service.risk_state(item.room.account) == (False, generation))
        if identity in self.sent or not valid():
            return None
        self.sent[identity] = item.expires
        response = await service.call("send_comment" if action == "comment" else "send_like",
                                      params, uid=self.uid, char_id=self.character, recheck=valid)
        result = "confirmed" if response.get("ok") else "failed" if response.get("code") else "unknown"
        if self.items.get(handle) is item:
            item.outcomes[action] = result
        return result

    def simulate(self, key, *, outcome="unknown"):
        self._refresh()
        draft = self.drafts.pop(key, None)
        if not draft:
            return None
        handle, action, params, generation, identity = draft
        item = self.items.get(handle)
        if identity in self.sent or not self._allowed(item, action):
            return None
        if service.risk_state(item.room.account) != (False, generation):
            return None
        self.sent[identity] = item.expires
        self.frames.append((action, params))
        result = outcome if outcome in ("confirmed", "failed") else "unknown"
        if item.outcomes.get(action) != "confirmed":
            item.outcomes[action] = result
        return result
