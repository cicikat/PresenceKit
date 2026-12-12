"""Local optimistic editing keys. Never a substitute for endpoint authorization."""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets

from fastapi import HTTPException, Request, Response

# A settings draft is not transferable to another instance or process lifetime.
_INSTANCE = secrets.token_bytes(32)


def target(request: Request | None, query: str | None, body: dict, *, global_ok=False):
    supplied = [value for value in (query, body.get("char_id")) if value is not None]
    if request is not None and len(request.query_params.getlist("char_id")) > 1:
        raise HTTPException(422, "请只指定一个编辑角色")
    if any(not isinstance(value, str) or not value.strip() for value in supplied):
        raise HTTPException(422, "编辑角色无效")
    if len(supplied) == 2 and supplied[0] != supplied[1]:
        raise HTTPException(409, "编辑角色不一致，未保存")
    if supplied:
        return supplied[0]
    if request is not None and (not global_ok or "char_id" in body or "char_id" in request.query_params):
        raise HTTPException(428, "请重新打开设置，确认编辑角色")
    return None


def revision(kind: str, uid, char_id, snapshot) -> str:
    from core.config_loader import get_config_path
    payload = json.dumps([str(get_config_path().absolute()), kind, uid, char_id, snapshot],
                         sort_keys=True, separators=(",", ":"), default=str).encode()
    return '"' + hmac.new(_INSTANCE, payload, hashlib.sha256).hexdigest() + '"'


def publish(response: Response | None, tag: str):
    if response is not None:
        response.headers["ETag"] = tag
        response.headers["Cache-Control"] = "no-store"


def check(request: Request | None, tag: str, *, required=False, header="if-match"):
    if request is None:
        return
    expected = request.headers.get(header)
    if expected is None and not required:
        return  # Explicitly targeted legacy clients have no revision support.
    if not expected:
        raise HTTPException(428, "请先重新读取编辑对象")
    if expected != tag:
        raise HTTPException(412, "设置已有变化，未覆盖。请重新读取后核对")
