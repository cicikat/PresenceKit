"""Admin controls for character-scoped Self Capability P0."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from admin.auth import require_scopes

router = APIRouter()


def _scope(char_id: str | None = None) -> tuple[str, str]:
    """Resolve the (uid, char_id) scope for a self-management request.

    Work order 02: callers may bind the target character explicitly
    (query ``char_id`` on GET, ``char_id`` field in POST bodies). An
    explicit target is validated against the character registry and
    never silently replaced by the live active character; without an
    explicit target the active character is parsed exactly once here at
    the inbound boundary (the historical behaviour).
    """
    from core.owner_config import configured_owner_id

    uid = configured_owner_id()
    if not uid:
        raise HTTPException(status_code=409, detail="owner or active character is not configured")
    if char_id is not None:
        from core.asset_registry import get_registry
        from core.data_paths import CharacterIdError, safe_character_id

        try:
            cid = safe_character_id(char_id)
            get_registry().resolve(cid, "character")
        except (CharacterIdError, ValueError):
            raise HTTPException(status_code=422, detail=f"unknown character id: {char_id!r}")
        return str(uid), cid
    from core.character_context import selected_character_id_or_none

    active = selected_character_id_or_none()
    if not active:
        raise HTTPException(status_code=409, detail="owner or active character is not configured")
    return str(uid), str(active)


def _result(result):
    if not result.ok:
        raise HTTPException(status_code=409 if result.code == "revision_conflict" else 422, detail={"code": result.code, "revision": result.revision})
    return {"ok": True, "code": result.code, "revision": result.revision, "value": result.value}


def _scope_for_body(body: dict) -> tuple[str, str]:
    raw = body.get("char_id")
    return _scope(raw) if raw is not None else _scope()


@router.get("/admin/self-management")
async def get_self_management(char_id: str | None = None, auth=Depends(require_scopes("state.read"))):
    from core.self_management.service import view
    uid, bound_char_id = _scope() if char_id is None else _scope(char_id)
    return view(uid, bound_char_id)


@router.get("/admin/self-management/policy")
async def get_self_management_policy(auth=Depends(require_scopes("state.read"))):
    from core.self_management.registry import policy_matrix
    return {"policy": policy_matrix()}


@router.post("/admin/self-management/grants")
async def set_grant(body: dict, auth=Depends(require_scopes("admin"))):
    from core.self_management.service import user_grant
    uid, char_id = _scope_for_body(body)
    return _result(user_grant(uid, char_id, capability_id=str(body.get("capability_id") or ""), allowed=body.get("allowed"), mutable_by_agent=body.get("mutable_by_agent"), constraints=body.get("constraints"), reason=str(body.get("reason") or "")))


@router.post("/admin/self-management/locks")
async def set_capability_lock(body: dict, auth=Depends(require_scopes("admin"))):
    from core.self_management.service import set_lock
    uid, char_id = _scope_for_body(body)
    return _result(set_lock(uid, char_id, capability_id=str(body.get("capability_id") or ""), locked=body.get("locked"), reason=str(body.get("reason") or "")))


@router.post("/admin/self-management/restore")
async def restore_self_management(body: dict, auth=Depends(require_scopes("admin"))):
    from core.self_management.service import restore_user_setting
    uid, char_id = _scope_for_body(body)
    return _result(restore_user_setting(uid, char_id, capability_id=str(body.get("capability_id") or ""), reason=str(body.get("reason") or "")))


@router.post("/admin/self-management/undo")
async def undo_self_management(body: dict, auth=Depends(require_scopes("admin"))):
    from core.self_management.service import undo_latest_agent_change
    uid, char_id = _scope_for_body(body)
    return _result(undo_latest_agent_change(uid, char_id, capability_id=str(body.get("capability_id") or ""), reason=str(body.get("reason") or "")))
