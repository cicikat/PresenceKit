"""Credential Vault owner management API (PR-3 §1.1.4).

Owner-only surface behind the backend login (``admin`` scope): the panel,
desktop and mobile vault pages consume these endpoints.  Nothing here is
registered as an LLM tool.  Lists always mask the secret; plaintext leaves
only through the explicit reveal endpoint, which writes a metadata-only
``vault_revealed`` audit event.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from admin.auth import require_scopes

router = APIRouter()

_MASK = "••••••••"


def _vault_error(exc: Exception) -> HTTPException:
    code = getattr(exc, "code", "vault_error")
    if code in {"credential_not_found", "credential_request_not_found"}:
        return HTTPException(status_code=404, detail=code)
    if code == "vault_key_unavailable":
        return HTTPException(status_code=503, detail=code)
    return HTTPException(status_code=400, detail=code)


def _masked_view(item: dict) -> dict:
    """Metadata + full mask + a bounded tail preview; never the plaintext."""
    from core import credential_vault

    view = dict(item)
    try:
        secret = credential_vault.reveal_secret(str(item.get("credential_id") or ""))
        view["secret_preview"] = ("••••" + secret[-2:]) if len(secret) >= 4 else _MASK
    except credential_vault.VaultError:
        view["secret_preview"] = _MASK
    view["secret_value"] = _MASK
    return view


class CredentialCreateBody(BaseModel):
    label: str = Field(..., min_length=1, max_length=200)
    secret_value: str = Field(..., min_length=1, max_length=8192)
    kind: str = "password"
    site_name: str = ""
    url: str = ""
    username: str = ""
    notes: str = ""
    enabled: bool = True
    credential_request_id: str = ""


class CredentialPatchBody(BaseModel):
    label: str | None = None
    secret_value: str | None = None
    kind: str | None = None
    site_name: str | None = None
    url: str | None = None
    username: str | None = None
    notes: str | None = None
    enabled: bool | None = None


@router.get("/vault/credentials", summary="列出保险箱凭据（秘密全掩码）")
async def list_vault_credentials(_auth=Depends(require_scopes("admin"))):
    from core import credential_vault

    try:
        items = credential_vault.list_credentials()
    except credential_vault.VaultError as exc:
        raise _vault_error(exc) from exc
    return {"credentials": [_masked_view(item) for item in items]}


@router.post("/vault/credentials/{credential_id}/reveal", summary="显式解密查看一次凭据明文")
async def reveal_vault_credential(credential_id: str, _auth=Depends(require_scopes("admin"))):
    from core import credential_vault

    try:
        secret = credential_vault.reveal_secret(credential_id)
    except credential_vault.VaultError as exc:
        raise _vault_error(exc) from exc
    # Audit carries credential_id/time/source only — never the plaintext.
    credential_vault.record_audit(
        "vault_revealed", credential_id=credential_id, source="admin_api")
    return {"credential_id": credential_id, "secret_value": secret}


@router.post("/vault/credentials", summary="新增凭据，或提交一张凭据填写请求单")
async def create_vault_credential(body: CredentialCreateBody, _auth=Depends(require_scopes("admin"))):
    from core import credential_vault

    try:
        item = credential_vault.create_credential(
            label=body.label,
            secret_value=body.secret_value,
            kind=body.kind,
            site_name=body.site_name,
            url=body.url,
            username=body.username,
            notes=body.notes,
            enabled=body.enabled,
        )
    except credential_vault.VaultError as exc:
        raise _vault_error(exc) from exc
    result = {"credential": _masked_view(item)}
    if body.credential_request_id:
        try:
            request = credential_vault.mark_request_submitted(
                body.credential_request_id, str(item["credential_id"]))
        except credential_vault.VaultError as exc:
            raise _vault_error(exc) from exc
        result["credential_request"] = request
        # Linked sandbox task: wake the main brain via the Autonomy signal
        # queue; it resumes the task with reply_sandbox_task(credential_ids).
        if request.get("sandbox_task_id"):
            credential_vault.emit_request_signal(request, "submitted")
    return result


@router.patch("/vault/credentials/{credential_id}", summary="修改凭据元数据/秘密/启用开关")
async def patch_vault_credential(
    credential_id: str, body: CredentialPatchBody,
    _auth=Depends(require_scopes("admin")),
):
    from core import credential_vault

    fields = {key: value for key, value in body.model_dump().items() if value is not None}
    try:
        item = credential_vault.update_credential(credential_id, **fields)
    except credential_vault.VaultError as exc:
        raise _vault_error(exc) from exc
    return {"credential": _masked_view(item)}


@router.delete("/vault/credentials/{credential_id}", summary="物理删除凭据")
async def delete_vault_credential(credential_id: str, _auth=Depends(require_scopes("admin"))):
    from core import credential_vault

    if not credential_vault.delete_credential(credential_id):
        raise HTTPException(status_code=404, detail="credential_not_found")
    return {"deleted": True, "credential_id": credential_id}


@router.get("/vault/requests/pending", summary="待填写的凭据请求单")
async def list_pending_vault_requests(_auth=Depends(require_scopes("admin"))):
    from core import credential_vault

    try:
        return {"requests": credential_vault.list_pending_requests()}
    except credential_vault.VaultError as exc:
        raise _vault_error(exc) from exc


@router.post("/vault/requests/{request_id}/cancel", summary="取消凭据填写请求单")
async def cancel_vault_request(request_id: str, _auth=Depends(require_scopes("admin"))):
    from core import credential_vault

    try:
        request = credential_vault.cancel_request(request_id)
    except credential_vault.VaultError as exc:
        raise _vault_error(exc) from exc
    if request.get("sandbox_task_id"):
        # Notify the main brain so it can stop or re-dispatch the linked task.
        credential_vault.emit_request_signal(request, "cancelled")
    return {"request": request}
