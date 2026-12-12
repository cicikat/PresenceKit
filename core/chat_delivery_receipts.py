"""Short-lived, session-bound proof of receipt for a canonical Reality reply.

The process-local signing key shares the lifetime of Reality grants. No proof
is persisted, and a client-supplied request ID can never mint a proof.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import re
import secrets
import time

from core.agent_runtime import commitments
from core.conversation_control import lookup
from core.response_processor import strip_render_tags

_LOG = logging.getLogger(__name__)
_SIGNING_KEY = secrets.token_bytes(32)
_LIFETIME = 300
_FIELDS = {"v", "channel", "char_id", "request_id", "turn_id", "expires_at", "proof"}


def _signature(grant, receipt, digest):
    material = json.dumps([
        "presencekit.chat.received.v1", grant.token_label, grant.session_id,
        grant.owner_id, grant.char_id, grant.domain, receipt["channel"],
        receipt["request_id"], receipt["turn_id"], receipt["expires_at"], digest,
    ], ensure_ascii=False, separators=(",", ":")).encode()
    return hmac.new(_SIGNING_KEY, material, hashlib.sha256).hexdigest()


def _authority(grant, receipt):
    uid, char_id = grant.owner_id, grant.char_id
    if grant.domain != "reality" or not commitments.eligible(uid, char_id):
        return None
    turn = receipt["turn_id"]
    row = commitments.source_event(uid, char_id, f"{turn}:assistant")
    if not row or row["channel"] != receipt["channel"]:
        return None
    execution = lookup(grant.memory_scope, label=grant.token_label, request_id=receipt["request_id"])
    if execution["state"] != "completed" or execution["turn_id"] != turn:
        return None
    return row


def _pending_share(uid, char_id, turn, state):
    if not any(i.get("share_required") and i.get("status") not in commitments.TERMINAL
               for i in state.get("commitments", {}).values()):
        return False
    from core.tools.chat_artifacts import artifacts_for_turns
    return bool(artifacts_for_turns([turn], uid=uid, char_id=char_id).get(turn))


def _offer(grant, result, channel):
    from core.agent_runtime import self_wake
    turn, request = result["turn_id"], result["request_id"]
    uid, char_id = grant.owner_id, grant.char_id
    state = self_wake._load_store(uid, char_id)
    expected = state.get("commitment_pending", {}).get(turn)
    if not expected and not _pending_share(uid, char_id, turn, state):
        return result
    expiry = int(min(grant.expires_at, time.time() + _LIFETIME))
    receipt = dict(v=1, channel=channel, char_id=char_id, turn_id=turn, request_id=request,
                   expires_at=expiry)
    row = _authority(grant, receipt)
    if not row or expiry <= time.time():
        return result
    text = row["visible_text"]
    if result["reply"].strip() != (strip_render_tags(text) or text).strip():
        return result
    digest = commitments.digest(text)
    if expected and digest != expected:
        return result
    receipt["proof"] = _signature(grant, receipt, digest)
    # Never modify an in-memory replay result or store a session-bound proof
    # alongside a durable desktop request. Every replay needs its own grant.
    return {**result, "char_id": char_id, "domain": "reality", "delivery_receipt": receipt}


async def final_response(grant, result, channel):
    """Optional additive projection after commit and execution completion."""
    if (channel not in ("desktop", "mobile") or not isinstance(result, dict)
            or result.get("critical_written") is not True
            or result.get("state", "completed") != "completed"
            or result.get("status", "completed") != "completed"
            or not result.get("turn_id") or not result.get("request_id")
            or not isinstance(result.get("reply"), str) or not result["reply"].strip()
            or result.get("char_id", grant.char_id) != grant.char_id
            or result.get("domain", "reality") != "reality"
            or not commitments.eligible(grant.owner_id, grant.char_id)):
        return result
    try:
        return await asyncio.to_thread(_offer, grant, result, channel)
    except Exception:
        _LOG.warning("Final response proof unavailable; preserving normal delivery")
        return result


def _valid_shape(receipt):
    return (isinstance(receipt, dict) and set(receipt) == _FIELDS
            and type(receipt["v"]) is int and receipt["v"] == 1
            and receipt["channel"] in ("desktop", "mobile")
            and type(receipt["expires_at"]) is int
            and all(isinstance(receipt[k], str) and re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", receipt[k])
                    for k in ("turn_id", "request_id"))
            and isinstance(receipt["proof"], str)
            and re.fullmatch(r"[a-f0-9]{64}", receipt["proof"]) is not None)


def acknowledge(grant, receipt):
    """A wrong, revoked, stale or deleted receipt never changes an item."""
    from core.agent_runtime import self_wake
    from core.agent_runtime.commitment_links import confirm_share
    if (not _valid_shape(receipt) or receipt["char_id"] != grant.char_id
            or not time.time() < receipt["expires_at"] <= grant.expires_at):
        return False
    row = _authority(grant, receipt)
    if not row:
        return False
    digest = commitments.digest(row["visible_text"])
    if not hmac.compare_digest(receipt["proof"], _signature(grant, receipt, digest)):
        return False
    uid, char_id, turn = grant.owner_id, grant.char_id, receipt["turn_id"]
    commitments.accept(uid, char_id, [turn], "scoped_client_receipt")
    state = self_wake._load_store(uid, char_id)
    if _pending_share(uid, char_id, turn, state):
        confirm_share(uid, char_id, turn)
    return True
