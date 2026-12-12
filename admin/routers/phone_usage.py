"""Only a scoped Android credential may grant, pause or refresh a phone summary."""
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import ValidationError

from admin.auth import require_scopes
from admin.session_requests import session_grant
from admin.token_registry import hash_token
from core.perception.phone_usage import view
from core.perception.phone_usage_contract import Change, Update

router = APIRouter()


def _scope(request: Request, session_id: str = Header(alias="X-Presence-Session"),
           auth=Depends(require_scopes("sensor.write", "chat"))):
    if auth.profile != "mobile":
        raise HTTPException(403, "mobile_profile_required")
    grant = session_grant(session_id, auth.label)
    digest = hash_token(request.headers["Authorization"].split(None, 1)[1])
    return grant, digest


def _apply(scope, kind=None, body=None):
    try:
        return view(*scope, kind.model_validate(body) if kind else None)
    except PermissionError:
        raise HTTPException(403, "phone_usage_not_authorized") from None
    except LookupError:
        raise HTTPException(409, "phone_usage_conflict") from None
    except (ValueError, ValidationError):
        raise HTTPException(422, "invalid_phone_usage") from None


@router.get("/sensor/phone-usage")
async def status(scope=Depends(_scope)):
    return _apply(scope)


@router.patch("/sensor/phone-usage")
async def consent(body: dict, scope=Depends(_scope)):
    return _apply(scope, Change, body)


@router.post("/sensor/phone-usage")
async def publish(body: dict, scope=Depends(_scope)):
    return _apply(scope, Update, body)
