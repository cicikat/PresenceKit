"""Reviewed Gmail reply replay. No production POST capability or new-mail action."""
from dataclasses import dataclass, field
import secrets
import time

from core.mail import gmail, gmail_messages as messages, gmail_pending
from core.mail.social_mailbox import addresses, classify, fresh
from core.sandbox import get_paths


@dataclass(frozen=True)
class Draft:
    handle: str
    fingerprint: str
    body: str = field(repr=False)
    peer: str | None = field(repr=False)
    expires: float


def fingerprint(parent):
    h = messages.headers(parent)
    return messages._fingerprint(parent["id"], parent.get("threadId", ""),
                                 *[h.get(k, "") for k in ("message-id", "in-reply-to", "references",
                                    "subject", "from", "reply-to", "sender", "to", "cc", "bcc")],
                                 messages.body_text(parent.get("payload", {})))


def destination(parent, env, sender):
    h = env.fields
    recipients = addresses(h.get("from", ""))
    reply_to = addresses(h.get("reply-to", h.get("from", "")))
    refs = h.get("references", "").split()
    mid = h.get("message-id", "").strip()
    prior = h.get("in-reply-to", "").strip()
    if (env.kind != "direct" or not env.peer or len(recipients) != 1 or recipients != reply_to
            or recipients[0] == sender.casefold() or not parent.get("threadId")
            or not h.get("subject", "").strip() or not messages._MESSAGE_ID.fullmatch(mid)
            or any(not messages._MESSAGE_ID.fullmatch(r) for r in refs)
            or len(set(refs)) != len(refs) or mid in refs or mid == prior
            or (prior and (not messages._MESSAGE_ID.fullmatch(prior) or not refs or prior != refs[-1]))
            or not fresh(messages.body_text(parent["payload"]))):
        raise gmail.GmailError("manual_review_required")
    return recipients[0]


@dataclass
class Replay:
    service: object
    draft: Draft
    simulate_post: object

    def validate(self, record, parent, recipient, now):
        box = self.service.box
        item, entry = box.resolve(self.draft.handle, record)
        env = classify(parent, record["email"], box.verified)
        if (entry["status"] != "pending" or entry["message_id"] != parent["id"]
                or self.draft.expires <= time.time() or not self.service.can_draft()
                or not self.service.can_reply() or self.draft.peer != env.peer
                or fingerprint(parent) != self.draft.fingerprint
                or destination(parent, env, record["email"]) != recipient
                or not self.service.human_input(parent["id"], env.peer)
                or not self.service.contact_allowed(env.peer)):
            raise gmail.GmailError("reply_revoked")
        mailbox = gmail_pending.mailbox_key(record)
        peer = messages._fingerprint(mailbox, env.peer)
        thread = messages._fingerprint(mailbox, parent["threadId"])
        text = messages._fingerprint(mailbox, fresh(messages.body_text(parent["payload"])))
        recent = [r["social"] for r in record.get("deliveries", {}).values()
                  if r.get("social") and r["mailbox"] == mailbox and r["at"] > now-86400]
        if (len(recent)>=8 or sum(r["peer"] == peer for r in recent)>=3
                or sum(r["thread"] == thread for r in recent)>=2
                or any(r["text"] == text for r in recent)):
            raise gmail.GmailError("correspondence_paused")
        return dict(peer=peer, thread=thread, text=text)


class Replies:
    def __init__(self, box, *, can_draft=lambda:False, can_reply=lambda:False,
                 human_input=lambda *_:False, contact_allowed=lambda _:False):
        self.box = box
        self.can_draft = can_draft
        self.can_reply = can_reply
        self.human_input = human_input
        self.contact_allowed = contact_allowed
        self.drafts = {}

    async def prepare(self, handle, body):
        if not self.can_draft() or not isinstance(body, str) or not 0 < len(body.strip()) <= 4000:
            return None
        row, env = await self.box.fetch(handle, full=True)
        item, entry = self.box.resolve(handle, gmail.load())
        state = entry.get("social", {})
        if (not self.can_draft() or state.get("binding") != item.binding
                or state.get("contact") != "original" or entry["status"] != "pending"):
            return None
        key = secrets.token_urlsafe()
        if len(self.drafts)>=32:
            self.drafts.pop(next(iter(self.drafts)))
        self.drafts[key] = Draft(handle, fingerprint(row), body, env.peer, time.time()+300)
        return key

    async def simulate(self, key, simulate_post):
        if get_paths().mode != "test":
            raise gmail.GmailError("sandbox_required")
        draft = self.drafts.pop(key, None)
        if not draft or not self.can_reply() or not self.can_draft() or draft.expires <= time.time():
            return None
        box = self.box
        parent, env = await box.fetch(draft.handle, full=True)
        record = gmail.load()
        recipient = destination(parent, env, record["email"])
        if draft.peer != env.peer or draft.fingerprint != fingerprint(parent):
            raise gmail.GmailError("reply_revoked")
        thread = messages.message_id(parent["threadId"])
        result = await gmail.api(box.uid, box.character, "GET", "threads/"+thread,
                                 params={"format":"minimal"})
        rows = result.get("messages", [])
        if (result.get("id") != thread or not rows or rows[-1].get("id") != parent["id"]
                or rows[-1].get("threadId") != thread):
            raise gmail.GmailError("thread_changed")
        return await messages.send(box.uid, box.character, recipient=recipient, subject=env.fields["subject"],
                                   body=draft.body, delivery_key="social-reply:"+parent["id"], parent=parent,
                                   expected_mailbox=gmail_pending.mailbox_key(record),
                                   replay=Replay(self, draft, simulate_post))
