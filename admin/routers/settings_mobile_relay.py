"""Write-only managed relay control. No DNS, probes, credential minting or generic config writes."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from admin.auth import require_scopes, resolve_token
from core import character_context, mobile_relay as relay, mobile_relay_store as store

router = APIRouter(dependencies=[Depends(require_scopes("admin", strict=True))])
_HEADERS = {"Cache-Control": "no-store", "Vary": "Authorization"}
_FIELDS = {"base_url", "expires_at", "read_token", "publish_token"}
_STORAGE_ERRORS = (KeyError, OSError, ValueError, TypeError, RecursionError, RuntimeError, AttributeError)


def _guard(request):
    origin = request.headers.get("origin")
    if (request.url.scheme != "https" or (not origin and request.method != "GET")
            or (origin and origin != "https://" + request.url.netloc)
            or request.headers.get("sec-fetch-site", "same-origin") != "same-origin"):
        raise HTTPException(403, "secure_origin_required", headers=_HEADERS)


def _scope():
    cfg = relay.get_config()
    return {"instance_id": os.environ.get(store.INSTANCE_ENV, ""),
            "owner_id": str((cfg.get("scheduler") or {}).get("owner_id") or "").strip(),
            "char_id": character_context.configured_character_id() or ""}


def _matches(doc, scope):
    return all(doc.get(k) == v for k, v in scope.items())


def _version(db, scope):
    return hashlib.sha256(json.dumps([db.get("revision"), scope], sort_keys=True).encode()).hexdigest()


def _view(db, scope, source="panel"):
    active, draft = db.get("active", {}), db.get("pending", {})
    view = {"source": source, "character": scope["char_id"], "editable": False}
    if source == "legacy" or not all(scope.values()):
        return {**view, "state": "setup" if source == "legacy" else "scope_required"}
    owner, char = scope["owner_id"], scope["char_id"]
    if active and not _matches(active, scope):
        return {**view, "state": "different_scope"}
    if active:
        lease = relay.validate(active, owner, char, allow_expired=True)
        if not lease:
            return {**view, "state": "invalid"}
        view.update(state="active" if lease.expires_at > time.time() else "expired",
                    topic=lease.topic, base_url=lease.base_url, expires_at=lease.expires_at)
    else:
        view["state"] = "revoked" if db.get("revoked") else "empty"
    if source == "panel":
        view.update(editable=True, version=_version(db, scope))
        if draft and _matches(draft, scope):
            view["pending_topic"] = relay.topic_for(draft["topic_seed"], scope["instance_id"], owner, char)
    return view


def current_view():
    source = store.source()
    try:
        scope = _scope()
        db = {}
        if source == "operator":
            db = {"active": store.active()}
        elif source == "panel":
            db = store.read_panel(store.panel_path())
        state = _view(db, scope, source)
    except _STORAGE_ERRORS:
        state = {"state": "invalid", "editable": False, "source": source}
    return state


def diagnostic_state(request: Request) -> str:
    _guard(request)
    return current_view()["state"]


@router.get("/settings/relay/mobile")
async def status(request: Request):
    _guard(request)
    return JSONResponse(current_view(), headers=_HEADERS)


def _invalid(code="invalid_input"):
    raise HTTPException(422, code, headers=_HEADERS)


def _save(fields, scope, db):
    draft = db.get("pending", {})
    if set(fields) != _FIELDS or not _matches(draft, scope):
        _invalid()
    candidate = {**fields, **scope, "topic_seed": draft["topic_seed"]}
    lease = relay.validate(candidate, scope["owner_id"], scope["char_id"])
    if not lease:
        _invalid("invalid_credentials_or_origin")
    active = db.get("active", {})
    for value in (lease.read_token, lease.publish_token):
        if (value in (active.get("read_token"), active.get("publish_token"))
                or value.startswith("emt_") or resolve_token(value) is not None):
            _invalid("invalid_credentials_or_origin")
    return {**candidate, "base_url": lease.base_url}


def _change(db, scope, fields):
    view = _view(db, scope)
    if not view["editable"] or fields.pop("version", None) != view["version"]:
        raise HTTPException(409, "refresh", headers=_HEADERS)
    action = fields.pop("action", None)
    active, draft = db.get("active", {}), db.get("pending", {})
    revoked = db.get("revoked", False)
    if action == "prepare" and not fields and "pending_topic" not in view:
        draft = {**scope, "topic_seed": secrets.token_hex(32)}
    elif action == "cancel" and not fields and "pending_topic" in view:
        draft = {}
    elif action == "revoke" and not fields and active:
        active, draft, revoked = {}, {}, True
    elif action in ("save", "renew"):
        end = fields.get("expires_at")
        if type(end) is not int or not time.time() < end < 253402300800:
            _invalid("invalid_expiry")
        if action == "save":
            active, draft, revoked = _save(fields, scope, db), {}, False
        elif set(fields) == {"expires_at"} and active and not draft:
            active = {**active, **fields}
        else:
            _invalid()
    else:
        _invalid()
    return {"revision": secrets.token_hex(16), "instance_id": scope["instance_id"],
            "active": active, "pending": draft, "revoked": revoked}


@router.put("/settings/relay/mobile")
async def update(request: Request):
    _guard(request)
    if store.source() != "panel":
        raise HTTPException(409, "read_only", headers=_HEADERS)
    try:
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            _invalid()
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > 4096:
                _invalid()
            raw.extend(chunk)
        fields = json.loads(raw)
        if not isinstance(fields, dict):
            _invalid()
    except (ValueError, RecursionError):
        _invalid()
    try:
        path = store.panel_path()
        with store.transaction(path) as db:
            scope = _scope()
            next_db = _change(db, scope, fields)
            state = _view(next_db, scope)
            if store.source() != "panel" or _scope() != scope:
                raise HTTPException(409, "refresh", headers=_HEADERS)
            store.write(path, next_db)
    except _STORAGE_ERRORS:
        raise HTTPException(503, "private_store_unavailable", headers=_HEADERS) from None
    return JSONResponse(state, headers=_HEADERS)
