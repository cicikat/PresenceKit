"""Gmail message projections and durable send reservations."""

from __future__ import annotations

import asyncio
import base64
from email.headerregistry import Address
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import formatdate, parseaddr
from hashlib import sha256
from html.parser import HTMLParser
import json
import re
import time

from core.mail import gmail, gmail_pending

_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
_MESSAGE_ID = re.compile(r"<[^\s<>@]+@[^\s<>@]+>")
_HEADERS = ["Subject", "From", "To", "Date", "Reply-To", "Message-ID", "References", "Auto-Submitted",
            "In-Reply-To", "Cc", "Bcc", "Sender", "List-ID", "List-Unsubscribe", "Precedence",
            "X-Autoreply", "X-Autorespond", "Resent-From", "Return-Path"]
_TEXT_LIMIT = 1300


def message_id(raw: str) -> str:
    if not isinstance(raw, str) or not _ID.fullmatch(raw):
        raise gmail.GmailError("invalid_message_id")
    return raw


def headers(message: dict) -> dict[str, str]:
    return {
        str(item["name"]).casefold(): str(item.get("value", ""))
        for item in message.get("payload", {}).get("headers", [])
        if isinstance(item, dict) and "name" in item
    }


def summary(message: dict) -> dict:
    values = headers(message)
    return {
        "id": message.get("id", ""),
        "subject": values.get("subject", "")[:100],
        "from": values.get("from", "")[:100],
        "date": values.get("date", "")[:60],
    }


async def get(uid: str, char_id: str, mid: str, *, full: bool = False) -> dict:
    params = [("format", "full" if full else "metadata")]
    if not full:
        params.extend(("metadataHeaders", name) for name in _HEADERS)
    return await gmail.api(uid, char_id, "GET", f"messages/{message_id(mid)}", params=params)


async def get_pending_or_message(uid: str, char_id: str, identifier: str, *, full: bool = False) -> tuple[dict, str]:
    record = gmail.load()
    if not gmail.bound(record, uid, char_id):
        raise gmail.GmailError("gmail_not_connected")
    key = gmail_pending.mailbox_key(record)
    mid = gmail_pending.resolve_message_id(record, identifier)
    try:
        row = await get(uid, char_id, mid, full=full)
    except gmail.GmailError as exc:
        if str(exc) == "not_found":
            await gmail_pending.note_unavailable(uid, char_id, key, mid)
        raise
    if gmail_pending.mailbox_key(gmail.load()) != key:
        raise gmail.GmailError("connection_changed")
    if row.get("id") != mid:
        raise gmail.GmailError("invalid_gmail_response")
    if "labelIds" in row and "INBOX" not in row["labelIds"]:
        await gmail_pending.note_unavailable(uid, char_id, key, mid)
    return row, key


async def list_page(uid: str, char_id: str, *, query: str = "", page_token: str = "", limit: int = 5) -> dict:
    # Include the count so an empty page still has a JSON response.
    params: dict[str, str | int] = {
        "maxResults": limit, "fields": "messages(id),nextPageToken,resultSizeEstimate",
    }
    if query:
        params["q"] = query
    if page_token:
        params["pageToken"] = page_token
    return await gmail.api(uid, char_id, "GET", "messages", params=params)


class _PlainHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "head", "template"}:
            self.hidden += 1
        elif not self.hidden and tag in {"br", "p", "div", "tr", "li", "blockquote"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "head", "template"}:
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def body_text(payload: dict, *, complete=False) -> str:
    pending = [(payload, 0)]
    html = ""
    count = 0
    parts = []
    while pending and (complete or count < 40):
        count += 1
        part, depth = pending.pop()
        mime = str(part.get("mimeType", "")).lower()
        part_headers = headers({"payload": part})
        if part.get("filename") or "attachment" in part_headers.get("content-disposition", "").lower():
            continue
        if mime.startswith("multipart/") and (complete or depth < 6):
            pending.extend((child, depth + 1) for child in reversed(part.get("parts", [])[:None if complete else 40]))
        if mime not in {"text/plain", "text/html"}:
            continue
        data = part.get("body", {}).get("data", "")
        if not data:
            continue
        try:
            # A prefix whose length is divisible by four can be decoded independently.
            if not complete:
                data = data[:32768]
            decoded = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
        except ValueError:
            continue
        from email.message import Message
        mime_headers = Message()
        mime_headers["Content-Type"] = part_headers.get("content-type", mime)
        charset = mime_headers.get_content_charset() or "utf-8"
        try:
            text = decoded.decode(charset, errors="replace")
        except (LookupError, TypeError):
            text = decoded.decode("utf-8", errors="replace")
        if mime == "text/plain" and text.strip():
            if not complete:
                return text.strip()[:_TEXT_LIMIT]
            parts.append(text.strip())
        if mime == "text/html" and not html:
            parser = _PlainHTML()
            parser.feed(text)
            html = "".join(parser.parts).strip()[:None if complete else _TEXT_LIMIT]
    return "\n".join(parts) or html


def _fingerprint(*values: str) -> str:
    return sha256(json.dumps(values, ensure_ascii=False).encode("utf-8")).hexdigest()


async def send(uid: str, char_id: str, *, recipient: str, subject: str, body: str,
               delivery_key: str, parent: dict | None = None, from_name: str = "",
               expected_mailbox: str | None = None, replay=None) -> dict:
    """Persist an in-flight reservation before issuing the single POST."""
    recipient = gmail.normalize_address(recipient)
    if any(c in subject for c in "\r\n") or not body or (not replay and (len(subject) > 400 or len(body) > 100_000)):
        raise gmail.GmailError("invalid_message")
    if not delivery_key or (not replay and len(delivery_key) > 160):
        raise gmail.GmailError("invalid_delivery_key")
    scopes = (gmail.READ, gmail.SEND) if parent else (gmail.SEND,)
    token = await gmail.access_token(uid, char_id, *scopes)
    async with gmail.LOCK:
        record = gmail.load()
        if not gmail.bound(record, uid, char_id) or not record.get("refresh"):
            raise gmail.GmailError("gmail_not_connected")
        if not gmail.token_current(record, token):
            raise gmail.GmailError("connection_changed")
        if expected_mailbox is not None and gmail_pending.mailbox_key(record) != expected_mailbox:
            raise gmail.GmailError("connection_changed")
        sender = record["email"]
        if recipient.casefold() == sender:
            raise gmail.GmailError("self_delivery_blocked")
        key = _fingerprint(uid, char_id, sender, delivery_key)
        content = _fingerprint(uid, char_id, sender, recipient.casefold(), subject, body, str((parent or {}).get("id", "")))
        entries = record.setdefault("deliveries", {})
        root = _fingerprint(uid, char_id, sender, parent["id"]) if parent and parent.get("id") else None
        existing = entries.get(key)
        if root and not existing:
            # Unknown autonomous outcomes cannot be retried through a different tool key.
            existing = next((e for e in entries.values() if e.get("parent") == root and
                             (replay or e.get("social") or e["content"] == content)), None)
        scheduled = delivery_key.startswith("scheduled:")
        now = int(time.time())
        if not existing and not scheduled and not replay:
            # A model may invent a new request key when retrying a write.
            existing = next((row for row in entries.values() if row["content"] == content
                             and (row["state"] != "sent" or now - row["at"] < 3600)), None)
        if existing:
            if existing["content"] != content and not scheduled:
                raise gmail.GmailError("delivery_key_conflict")
            if existing["state"] != "sent":
                raise gmail.GmailError("outcome_unknown")
            return {"status": "already_sent", "receipt": existing["receipt"]}

        if replay:
            from core.sandbox import get_paths
            if not root or (replay.simulate_post is not None and get_paths().mode != "test"):
                raise gmail.GmailError("sandbox_required")
            budget = replay.validate(record, parent, recipient, now)
        if not replay and len(entries) >= 10000:
            raise gmail.GmailError("delivery_ledger_full")
        msg = EmailMessage(policy=SMTP)
        try:
            from_address = Address(addr_spec=sender)
            msg["From"] = Address(display_name=from_name, username=from_address.username, domain=from_address.domain)
            msg["To"] = recipient
            msg["Subject"] = subject
            msg["Message-ID"] = f"<{key}@{from_address.domain}>"
            msg["Date"] = formatdate(usegmt=True)
            if replay:
                msg["Auto-Submitted"] = "auto-replied"
            msg.set_content(body, charset="utf-8")
            payload = {}
            if parent:
                previous = headers(parent)
                reply_id = previous.get("message-id", "").strip()
                if not _MESSAGE_ID.fullmatch(reply_id) or not parent.get("threadId"):
                    raise gmail.GmailError("invalid_reply_thread")
                refs = _MESSAGE_ID.findall(previous.get("references", ""))[-12:]
                msg["In-Reply-To"] = reply_id
                msg["References"] = " ".join([*refs, reply_id])
                payload["threadId"] = message_id(parent["threadId"])
            payload["raw"] = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
        except (ValueError, TypeError, UnicodeError):
            raise gmail.GmailError("invalid_message") from None

        receipt = key[:24]
        entries[key] = {"state": "pending", "content": content, "receipt": receipt, "at": now,
                        "mailbox": _fingerprint(uid, char_id, sender)}
        if root:
            entries[key]["parent"] = root
        if replay:
            entries[key]["social"] = budget
        gmail.save(record)
        try:
            if replay and replay.simulate_post is not None:
                result = await replay.simulate_post(payload)
            else:
                result = await gmail.request("POST", gmail.API + "messages/send", token=token,
                                             sending=True, json=payload)
            if not result.get("id"):
                raise gmail.GmailError("outcome_unknown")
        except asyncio.CancelledError:
            raise gmail.GmailError("outcome_unknown") from None
        except gmail.GmailError as exc:
            gmail.note_api_error(token, exc)
            if str(exc) != "outcome_unknown" and not replay:
                del entries[key]
                gmail.save(record)
            raise
        entries[key]["state"] = "sent"
        try:
            if parent and parent.get("id"):
                gmail_pending.handle_verified_reply(record, parent["id"], receipt)
            gmail.save(record)
        except gmail.GmailError:
            raise gmail.GmailError("outcome_unknown") from None
        return {"status": "sent", "receipt": receipt}


async def reply(uid: str, char_id: str, *, mid: str, body: str, delivery_key: str) -> dict:
    parent, mailbox = await get_pending_or_message(uid, char_id, mid)
    if parent.get("id") is None:
        raise gmail.GmailError("invalid_reply_thread")
    original = headers(parent)
    if original.get("auto-submitted", "no").strip().lower() != "no":
        raise gmail.GmailError("automated_message_reply_blocked")
    recipient = parseaddr(original.get("reply-to") or original.get("from", ""))[1]
    return await send(uid, char_id, recipient=recipient, subject=original.get("subject", ""),
                      body=body, delivery_key=delivery_key, parent=parent, expected_mailbox=mailbox)
