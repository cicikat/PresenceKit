"""Credential Vault owner management API (PR-3 §1.1.4).

Owner-only surface behind the backend login (``admin`` scope): the panel,
desktop and mobile vault pages consume these endpoints.  Nothing here is
registered as an LLM tool.  Lists always mask the secret; plaintext leaves
only through the explicit reveal endpoint, which writes a metadata-only
``vault_revealed`` audit event.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field

from admin.auth import require_scopes


class _VaultRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def respond(request: Request):
            from core import credential_vault

            try:
                response = await handle(request)
            except RequestValidationError:
                # Do not reflect invalid input (including nested secrets).
                credential_vault.record_audit("vault_validation_failed", source="admin_api", result="failed")
                raise HTTPException(status_code=422, detail="validation.invalid_request") from None
            except credential_vault.VaultError as exc:
                credential_vault.record_audit(
                    "vault_" + self.endpoint.__name__ + "_failed", source="admin_api", result="failed",
                    credential_id=request.path_params.get("credential_id", ""),
                    request_id=request.path_params.get("request_id", ""),
                )
                raise _vault_error(exc) from None
            response.headers["Cache-Control"] = "no-store"
            return response

        return respond


router = APIRouter(route_class=_VaultRoute)

_MASK = "••••••••"


def _vault_error(exc: Exception) -> HTTPException:
    code = getattr(exc, "code", "vault_error")
    if code in {"credential_not_found", "credential_request_not_found"}:
        return HTTPException(status_code=404, detail=code)
    if code == "request_conflict":
        return HTTPException(status_code=409, detail=code)
    if code in {"vault_key_unavailable", "vault_store_write_failed"}:
        return HTTPException(status_code=503, detail=code)
    return HTTPException(status_code=400, detail=code)


def _masked_view(item: dict) -> dict:
    # Older clients expect both mask fields. Neither depends on plaintext.
    return dict(item, secret_set=item.get("secret_set", True), secret_preview=_MASK, secret_value=_MASK)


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

    items = credential_vault.list_credentials(include_presence=True)
    return {"credentials": [_masked_view(item) for item in items], "readiness": credential_vault.readiness()}


@router.post("/vault/credentials/{credential_id}/reveal", summary="显式解密查看一次凭据明文")
async def reveal_vault_credential(credential_id: str, _auth=Depends(require_scopes("admin"))):
    from core import credential_vault

    secret = credential_vault.reveal_secret(credential_id)
    # Audit carries credential_id/time/source only — never the plaintext.
    credential_vault.record_audit(
        "vault_revealed", credential_id=credential_id, source="admin_api")
    return {"credential_id": credential_id, "secret_value": secret}


@router.post("/vault/credentials", summary="新增凭据，或提交一张凭据填写请求单")
async def create_vault_credential(body: CredentialCreateBody, _auth=Depends(require_scopes("admin"))):
    from core import credential_vault

    fields = body.model_dump(exclude_unset=True, exclude={"credential_request_id"})
    request_id = body.credential_request_id
    if not request_id:
        item = credential_vault.create_credential(**fields)
        credential_vault.record_audit("vault_created", credential_id=item["credential_id"], source="admin_api")
        return {"credential": _masked_view(item)}

    item, request, created = credential_vault.submit_request(request_id, **fields)
    credential_vault.record_audit(
        "vault_submitted" if created else "vault_replayed", credential_id=item["credential_id"],
        request_id=request_id, source="admin_api",
    )
    if created and request.get("sandbox_task_id"):
        credential_vault.emit_request_signal(request, "submitted")
    return {"credential": _masked_view(item), "credential_request": request}


@router.patch("/vault/credentials/{credential_id}", summary="修改凭据元数据/秘密/启用开关")
async def patch_vault_credential(
    credential_id: str, body: CredentialPatchBody,
    _auth=Depends(require_scopes("admin")),
):
    from core import credential_vault

    fields = {key: value for key, value in body.model_dump().items() if value is not None}
    item = credential_vault.update_credential(credential_id, **fields)
    credential_vault.record_audit("vault_updated", credential_id=credential_id, source="admin_api")
    return {"credential": _masked_view(item)}


@router.delete("/vault/credentials/{credential_id}", summary="物理删除凭据")
async def delete_vault_credential(credential_id: str, _auth=Depends(require_scopes("admin"))):
    from core import credential_vault

    if not credential_vault.delete_credential(credential_id):
        raise credential_vault.VaultError("credential_not_found")
    credential_vault.record_audit("vault_deleted", credential_id=credential_id, source="admin_api")
    return {"deleted": True, "credential_id": credential_id}


@router.get("/vault/requests/pending", summary="待填写的凭据请求单")
async def list_pending_vault_requests(_auth=Depends(require_scopes("admin"))):
    from core import credential_vault

    return {"requests": credential_vault.list_pending_requests()}


@router.post("/vault/requests/{request_id}/cancel", summary="取消凭据填写请求单")
async def cancel_vault_request(request_id: str, _auth=Depends(require_scopes("admin"))):
    from core import credential_vault

    request = credential_vault.cancel_request(request_id)
    credential_vault.record_audit("vault_request_cancelled", request_id=request_id, source="admin_api")
    if request.get("sandbox_task_id"):
        # Notify the main brain so it can stop or re-dispatch the linked task.
        credential_vault.emit_request_signal(request, "cancelled")
    return {"request": request}
