"""
前端对话接口（该功能已冻结）
角色与管理员（你）的直接对话窗口。

POST /chat — 接收消息，走完整 Pipeline，返回回复 + 好感度
"""

import asyncio
import hashlib
import io
import logging
import math
import re
import time
from pathlib import Path

from fastapi import APIRouter, Body, Depends, File, Form, Header, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse

from admin.auth import require_scopes
from core.llm_reasoning_store import associate_owner_turn
from core.tool_activity import associate_owner_turn as associate_owner_tools
from core.audio_perception import voice_context
from core.tool_grounding import ToolProtocolStreamFilter, tool_protocol_offset

router = APIRouter()
logger = logging.getLogger(__name__)


# 打破第四面墙的提示——追加到 Author's Note 层


from core.owner_chat import service as owner_chat_service
from admin import session_requests, reality_admission
from core.agent_runtime import chat_tasks



@router.post("/chat", summary="与角色对话（管理面板专用）[v0.1 已禁用]")
async def frontend_chat(body: dict, auth=Depends(require_scopes("chat"))):
    """
    v0.1 禁用：该通道使用 frontend_owner 作为幽灵 uid，会产生假历史与调试分叉。
    v0.1 只保留 /desktop/chat 单通道。v0.2 再决定此通道去留。
    """
    raise HTTPException(
        status_code=410,
        detail="v0.1 禁用 legacy /chat，请使用 /desktop/chat。",
    )






def _artifact_record_or_404(artifact_id: str, grant):
    from core.tools.chat_artifacts import (
        ArtifactError,
        get_artifact_record,
        is_owner_visible,
    )

    try:
        record = get_artifact_record(artifact_id, uid=grant.owner_id, char_id=grant.char_id,
                                     credential=grant.token_label)
    except ArtifactError:
        raise HTTPException(status_code=404, detail="产物不存在") from None
    if record is None or not is_owner_visible(record):
        raise HTTPException(status_code=404, detail="产物不存在")
    return record








@router.post("/v1/sessions", status_code=201, summary="签发固定 Reality 会话 scope")
async def create_scoped_session(body: dict, _auth=Depends(require_scopes("chat"))):
    from core.session_scope import SessionScopeError, create_session

    if not isinstance(body, dict) or set(body) - {"char_id", "domain"}:
        raise HTTPException(status_code=422, detail="invalid_session_request")
    try:
        grant = create_session(
            token_label=getattr(_auth, "label", "legacy-admin"),
            char_id=body.get("char_id"),
            domain=str(body.get("domain") or "reality"),
        )
    except SessionScopeError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.code) from None
    return grant.projection()


@router.get("/v1/chat/tasks", summary="读取当前角色的任务与完成回信")
async def read_chat_tasks(response: Response, x_presence_session: str | None = Header(None, alias="X-Presence-Session"),
                          _auth=Depends(require_scopes("chat"))):
    grant = session_requests.session_grant(x_presence_session, _auth.label)
    response.headers["Cache-Control"] = "no-store"
    return {"tasks": await asyncio.to_thread(chat_tasks.list_cards, grant)}


@router.post("/v1/chat/tasks/ack", summary="确认接收任务回信")
async def acknowledge_chat_task(body: dict, x_presence_session: str | None = Header(None, alias="X-Presence-Session"),
                                _auth=Depends(require_scopes("chat"))):
    grant = session_requests.session_grant(x_presence_session, _auth.label)
    if not await asyncio.to_thread(chat_tasks.acknowledge, grant, body):
        raise HTTPException(409, "task_receipt_rejected")
    return {"ok": True}


@router.post("/v1/chat/delivery-receipts", summary="确认当前会话已接纳正式回复")
async def acknowledge_chat_delivery(
    body: dict, x_presence_session: str | None = Header(None, alias="X-Presence-Session"),
    _auth=Depends(require_scopes("chat")),
):
    from core.chat_delivery_receipts import acknowledge
    grant = session_requests.session_grant(x_presence_session, getattr(_auth, "label", "legacy-admin"))
    try:
        accepted = await asyncio.to_thread(acknowledge, grant, body)
    except Exception:
        raise HTTPException(503, "delivery_receipt_unavailable") from None
    if not accepted:
        raise HTTPException(409, "delivery_receipt_rejected")
    return {"ok": True}


@router.get("/chat/media/{sha256}", summary="下载聊天原图或原文件")
async def download_chat_media(
    sha256: str,
    x_presence_session: str | None = Header(None, alias="X-Presence-Session"),
    _auth=Depends(require_scopes("chat")),
):
    from core.chat_media import ChatMediaError, resolve_chat_media

    grant = session_requests.session_grant(x_presence_session, getattr(_auth, "label", "legacy-admin"))
    uid, char_id = grant.owner_id, grant.char_id
    try:
        record = resolve_chat_media(sha256, uid=uid, char_id=char_id)
    except ChatMediaError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from None
    if not record.path.exists() or not record.path.is_file():
        raise HTTPException(status_code=410, detail="媒体文件已不可恢复")
    return FileResponse(
        record.path,
        media_type=record.mime.split(";")[0].strip() or "application/octet-stream",
        filename=record.filename,
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"},
    )


@router.get("/chat/artifacts/{artifact_id}", summary="下载聊天产物文件")
async def download_chat_artifact(artifact_id: str, x_presence_session: str | None = Header(None, alias="X-Presence-Session"), _auth=Depends(require_scopes("chat"))):
    from core.tools.chat_artifacts import artifact_file_path

    grant = session_requests.session_grant(x_presence_session, getattr(_auth, "label", "legacy-admin"))
    record = _artifact_record_or_404(artifact_id, grant)
    path = artifact_file_path(record)
    if not path.exists() or not path.is_file():
        raise HTTPException(status_code=404, detail="产物文件已不存在")
    filename = str(record.get("filename") or "artifact.txt")
    mime = str(record.get("mime") or "application/octet-stream")
    return FileResponse(
        path,
        media_type=mime.split(";")[0].strip() or "application/octet-stream",
        filename=filename,
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"},
    )


@router.get("/chat/artifacts/{artifact_id}/preview", summary="只读预览聊天产物")
async def preview_chat_artifact(artifact_id: str, x_presence_session: str | None = Header(None, alias="X-Presence-Session"), _auth=Depends(require_scopes("chat"))):
    from html import escape
    from pathlib import Path as _Path

    from core.tools.chat_artifacts import (
        PREVIEW_CSP,
        PREVIEWABLE_EXTENSIONS,
        ArtifactError,
        read_artifact_text,
    )

    grant = session_requests.session_grant(x_presence_session, getattr(_auth, "label", "legacy-admin"))
    record = _artifact_record_or_404(artifact_id, grant)
    filename = str(record.get("filename") or "")
    ext = _Path(filename).suffix.lower()
    if record.get("kind") == "image":
        from core.tools.chat_artifacts import artifact_file_path

        path = artifact_file_path(record)
        if not path.exists() or not path.is_file():
            raise HTTPException(status_code=404, detail="产物文件已不存在")
        return FileResponse(
            path,
            media_type=str(record.get("mime") or "image/png"),
            headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store", "Content-Security-Policy": PREVIEW_CSP},
        )
    if ext not in PREVIEWABLE_EXTENSIONS:
        raise HTTPException(status_code=415, detail="该文件类型不支持预览")
    try:
        body = read_artifact_text(record)
    except ArtifactError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    headers = {
        "Content-Security-Policy": PREVIEW_CSP,
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
        "Referrer-Policy": "no-referrer",
    }
    if ext in {".html", ".htm"}:
        return HTMLResponse(content=f'<meta http-equiv="Content-Security-Policy" content="{escape(PREVIEW_CSP, quote=True)}">' + body, headers=headers)
    escaped = escape(body)
    html = (
        "<!DOCTYPE html><html><head><meta charset=\"utf-8\">"
        f"<title>{escape(filename)}</title>"
        "<style>body{margin:16px;font:14px/1.5 ui-monospace,Consolas,monospace;"
        "white-space:pre-wrap;word-break:break-word;color:#111}</style></head>"
        f"<body>{escaped}</body></html>"
    )
    return HTMLResponse(content=html, headers=headers)


_DESKTOP_REQUEST_RE = re.compile(r"dc-([0-9]{13})-[0-9a-f]{32}")


def _desktop_request_key(request_id: str, owner_id: str, char_id: str, *, admitting: bool = False) -> str:
    from core.owner_turn_receipts import DESKTOP_ADMISSION_SECONDS, DESKTOP_FUTURE_SKEW_SECONDS

    match = _DESKTOP_REQUEST_RE.fullmatch(request_id)
    if match is None:
        raise HTTPException(422, "invalid_desktop_request_id")
    age = time.time() - int(match[1]) / 1000
    if admitting and not -DESKTOP_FUTURE_SKEW_SECONDS <= age <= DESKTOP_ADMISSION_SECONDS:
        raise HTTPException(409, "desktop_request_id_outside_window")
    owner_hash = hashlib.sha256((owner_id + "\0" + char_id + "\0reality").encode()).hexdigest()
    return f"~desktop:{owner_hash}:{request_id}"


def _check_desktop_chat_preflight(owner_id: str, request_id: str) -> None:
    try:
        reality_admission.require_reality_turn(owner_id)
    except HTTPException as exc:
        if request_id:
            exc.headers = {**(exc.headers or {}), "X-Presence-Chat-Rejected": "1"}
        raise


async def _execute_desktop_request(request_id, *, auth, grant, payload, execute):
    from core.owner_turn_service import execute_receipted_turn
    from core.session_scope import request_digest

    async def execute_in_scope():
        from core.conversation_execution import execute as controlled_execute
        result = await controlled_execute(grant=grant, request_id=request_id, payload=payload, executor=execute)
        if result.get("char_id", grant.char_id) != grant.char_id:
            raise HTTPException(503, "execution_outcome_unknown")
        return {**result, "char_id": grant.char_id, "domain": grant.domain}

    status, reply = await execute_receipted_turn(
        caller_label=auth.label, client_turn_id=_desktop_request_key(request_id, grant.owner_id, grant.char_id, admitting=True),
        request_digest=request_digest(payload), execute=execute_in_scope,
        preflight=lambda: _check_desktop_chat_preflight(grant.owner_id, request_id),
    )
    if status in {"completed", "completed_replay"}:
        from core.conversation_recovery import hidden
        if hidden(grant.memory_scope, reply.get("turn_id")):
            raise HTTPException(410, "turn_deleted")
        if tool_protocol_offset(reply.get("reply") or "") is not None:
            raise HTTPException(502, "invalid_assistant_tool_protocol")
        from core.chat_delivery_receipts import final_response
        return await final_response(grant, {**reply, "request_id": request_id}, "desktop",
                                    recover_artifacts=status == "completed_replay")
    headers = {"X-Presence-Chat-Rejected": "1"} if status == "not_executed" else None
    raise HTTPException(409, status, headers=headers)


@router.get("/desktop/chat/requests/{request_id}", summary="查询本客户端聊天请求结果")
async def desktop_chat_request(request_id: str, response: Response, x_presence_session: str | None = Header(None, alias="X-Presence-Session"), _auth=Depends(require_scopes("chat"))):
    from core.llm_failover import UpstreamQuotaExhausted
    from core.owner_turn_service import project_receipted_reply, read_owner_turn_receipt

    grant = session_requests.session_grant(x_presence_session, _auth.label)
    key = _desktop_request_key(request_id, grant.owner_id, grant.char_id)
    row = await read_owner_turn_receipt(_auth.label, key)
    response.headers["Cache-Control"] = "no-store"
    # Absence does not prove non-execution: the POST could still arrive, or the
    # receipt could have expired. It never authorizes a replacement request.
    result = {"request_id": request_id, "status": row["status"] if row else "unknown"}
    from core.conversation_control import lookup
    controlled = lookup(grant.memory_scope, label=_auth.label, request_id=request_id)
    if controlled['state'] in {'stopped', 'stop_requested', 'interrupted'}:
        return {**controlled, "status": controlled['state']}
    if row and row.get("error_code") == "not_executed":
        result["status"] = "not_executed"
    if row and row["status"] == "failed" and row.get("error_code") == UpstreamQuotaExhausted.__name__:
        result["error_code"] = UpstreamQuotaExhausted.code
    if row and row["status"] == "completed":
        from core.conversation_recovery import hidden
        if hidden(grant.memory_scope, row["canonical_turn_id"]):
            return {"request_id": request_id, "status": "deleted", "turn_id": row["canonical_turn_id"]}
        reply = project_receipted_reply(row)
        result.update(turn_id=row["canonical_turn_id"], msg_id=row.get("transport_msg_id"))
        if reply and tool_protocol_offset(reply["reply"]) is None:
            from core.chat_delivery_receipts import final_response
            result["result"] = await final_response(grant, {**reply, "request_id": request_id}, "desktop",
                                                    recover_artifacts=True)
    return result


@router.post("/desktop/chat", summary="桌宠对话（Bearer 鉴权）")
@voice_context("desktop", scope_resolver=session_requests.voice_scope)
@chat_tasks.negotiated
async def desktop_chat(
    body: dict,
    x_presence_session: str | None = Header(None, alias="X-Presence-Session"),
    _auth=Depends(require_scopes("chat")),
    desktop_request_id: str | None = Header(None, alias="X-Presence-Chat-Request"),
    x_presence_tasks: str | None = Header(None, alias="X-Presence-Tasks"),
):
    """
    桌宠端对话入口，需 Bearer token 鉴权（Authorization: Bearer <YEXUAN_ADMIN_SECRET>）。
    user_id 从配置的 scheduler.owner_id 读取，正常走 pipeline，不注入第四面墙提示。
    """
    message = (body.get("message") or "").strip()
    if not message:
        raise HTTPException(status_code=422, detail="message 不能为空")
    reply_to = body.get("reply_to")
    grant = session_requests.session_grant(x_presence_session, getattr(_auth, "label", "legacy-admin"))
    rid = desktop_request_id if isinstance(desktop_request_id, str) else ""
    if rid and "request_id" in body:
        raise HTTPException(422, "conflicting_chat_request_identity")
    if any(key in body for key in ("char_id", "session_id")):
        raise HTTPException(422, "invalid_session_request")

    from core.config_loader import get_config as _cfg
    _uid = str(_cfg().get("scheduler", {}).get("owner_id", "owner"))
    if not rid:
        reality_admission.require_reality_turn(_uid)

    camera_hint = body.get("video_call_camera_context", False)
    if not isinstance(camera_hint, bool):
        raise HTTPException(422, "invalid_video_call_camera_context")
    video_observation_id = body.get("video_observation_id")
    if video_observation_id is not None and (not isinstance(video_observation_id, str) or len(video_observation_id) > 128):
        raise HTTPException(status_code=422, detail="invalid_video_observation_id")

    from core.owner_turn_service import legacy_desktop_context
    from core.audio_perception import current_voice_extras
    voice_extras = current_voice_extras()  # A3：有语音回执时打 input_modality / asr_low_confidence
    from core.owner_chat.prompt_cache_layout import authenticated_desktop_layout_options
    context = legacy_desktop_context(getattr(_auth, "label", "legacy-admin"))
    try:
        async def _execute():
            # 摄像头观察是模型上下文而非用户正文：走 turn 上下文层，
            # message 保持纯净 user_text（trusted_user_text 本就如此）。
            turn_context_texts = None
            if video_observation_id and not camera_hint:
                from core.video_call import consume
                char_id = grant.char_id
                consumed = consume(
                    video_observation_id, uid=_uid, char_id=char_id,
                    token_label=getattr(_auth, "label", "legacy-admin"),
                )
                if consumed:
                    from core.video_call import observation_prefix
                    turn_context_texts = [observation_prefix(*consumed)]
            if camera_hint:
                from core.video_call import current_camera_context, note_turn_camera_context, observation_prefix
                observation = current_camera_context(_uid, grant.char_id, getattr(_auth, "label", "legacy-admin"), grant.session_id)
                note_turn_camera_context(attached=observation is not None)
                if observation:
                    turn_context_texts = [observation_prefix(*observation)]
            return await owner_chat_service.run_owner_chat_turn(
                message, context.provenance_channel, reply_to=reply_to,
                **authenticated_desktop_layout_options(),
                turn_context_texts=turn_context_texts,
                trusted_user_text=message, audit_extras=voice_extras,
                frozen_scope=grant.memory_scope, request_id=rid or str(body.get("request_id") or ""),
            )

        if rid:
            result = await _execute_desktop_request(
                rid, auth=_auth, grant=grant, execute=_execute,
                payload={"kind": "desktop_chat", "body": body},
            )
        else:
            result = await session_requests.run_session_request(
                grant=grant,
                request_id=body.get("request_id"),
                payload={"kind": "desktop_chat", "message": message, "reply_to": reply_to,
                         "video_observation_id": video_observation_id, **({"video_call_camera_context": True} if camera_hint else {})},
                executor=_execute,
            )
    except Exception as exc:
        from core.llm_failover import UpstreamQuotaExhausted
        from core.llm_client import UpstreamResponseFormatError

        if isinstance(exc, UpstreamQuotaExhausted):
            raise HTTPException(503, UpstreamQuotaExhausted.code) from None
        from core.errors import PresenceKitError, to_public_dict

        if isinstance(exc, PresenceKitError):
            # E0-02: Chat API failure returns a structured system error;
            # no assistant turn is appended for a failed generation.
            raise HTTPException(502, to_public_dict(exc.info)) from None
        if not isinstance(exc, UpstreamResponseFormatError):
            raise
        upstream_status = exc.http_status
        category = exc.category
        logger.warning(
            "[desktop_chat] model gateway failure category=%s upstream_status=%s: %s",
            category, upstream_status if upstream_status is not None else "-", exc,
        )
        if upstream_status == 404:
            status_code = 404
            detail = "当前模型未在中转站账号组中开通，或 preset 的模型/端点名称不存在。"
        elif upstream_status == 429:
            status_code = 429
            detail = "模型中转站当前限流，请稍后重试或切换模型。"
        elif upstream_status in (408, 504):
            status_code = 504
            detail = "模型中转站响应超时，请稍后重试。"
        else:
            status_code = 502
            detail = (
                "模型服务返回的格式与当前 preset 声明的 API 协议不兼容，"
                "或中转站拒绝了该请求。请检查 api_protocol、网关能力与模型配置。"
            )
        raise HTTPException(
            status_code=status_code,
            detail=detail,
        ) from exc

    from core.scheduler.sensor_events import notify_chat_happened
    notify_chat_happened()

    return result


def _parse_reply_to_form(raw: str) -> dict | None:
    """multipart 文本字段 reply_to（JSON 字符串）→ 结构化 dict。

    桌面带附件回复与普通聊天共用同一契约：{text, ts, message_id?}。
    空字段 = 无引用；非空但不是合法 JSON 对象 = 客户端契约错误，422。
    """
    if not isinstance(raw, str) or not raw:
        return None
    import json as _json
    try:
        value = _json.loads(raw)
    except (ValueError, TypeError):
        raise HTTPException(status_code=422, detail="reply_to must be a JSON object")
    if not isinstance(value, dict):
        raise HTTPException(status_code=422, detail="reply_to must be a JSON object")
    return value


@router.post("/upload/ingest", summary="三端统一文件上传入口")
@chat_tasks.negotiated
async def upload_ingest(
    file: UploadFile | None = File(None),
    files: list[UploadFile] | None = File(None),
    message: str = Form(""),
    channel: str = Form("desktop"),
    request_id: str = Form(""),
    reply_to: str = Form(""),
    x_presence_session: str | None = Header(None, alias="X-Presence-Session"),
    _auth=Depends(require_scopes("chat")),
    desktop_request_id: str | None = Header(None, alias="X-Presence-Chat-Request"),
    x_presence_tasks: str | None = Header(None, alias="X-Presence-Tasks"),

):
    """
    multipart 上传 + 可选用户附言 + channel 标记。
    reply_to 为可选 multipart 文本字段（JSON 字符串，形状 {text, ts,
    message_id?}），与普通聊天走同一套三态核验 + sidecar 落盘。
    """
    grant = session_requests.session_grant(x_presence_session, getattr(_auth, "label", "legacy-admin"))
    from core.owner_chat.prompt_cache_layout import authenticated_desktop_layout_options
    # This endpoint is shared; multipart channel alone is not a desktop identity.
    layout_options = (authenticated_desktop_layout_options()
                      if channel == "desktop" and getattr(_auth, "profile", None) == "desktop" else {})
    parsed_reply_to = _parse_reply_to_form(reply_to)

    upload_files = [file] if file else (files or [])
    if not upload_files:
        raise HTTPException(status_code=422, detail="文件不能为空")
    rid = desktop_request_id if isinstance(desktop_request_id, str) else ""
    if not rid:
        return await _ingest_chat_upload(upload_files, message, channel, grant, request_id,
                                         reply_to=parsed_reply_to, **layout_options)
    if channel != "desktop" or request_id:
        raise HTTPException(422, "conflicting_chat_request_identity")
    if len(upload_files) > 10:
        raise HTTPException(413, "too_many_chat_attachments")
    # The detached turn owns its snapshot; FastAPI may close request-scoped
    # spooled files as soon as the HTTP waiter disconnects.
    snapshots = []
    descriptors = []
    from core import media_processor

    for upload in upload_files:
        suffix = Path(upload.filename or "").suffix.lower()
        if suffix in media_processor.SUPPORTED_IMAGE_SUFFIXES:
            limit = media_processor.MAX_IMAGE_SIZE
        elif len(upload_files) == 1 and suffix in media_processor.SUPPORTED_AUDIO_SUFFIXES:
            limit = 25 * 1024 * 1024
        else:
            limit = 5 * 1024 * 1024
        data = await upload.read(limit + 1)
        if len(data) > limit:
            raise HTTPException(413, "chat_attachment_too_large")
        snapshots.append(UploadFile(io.BytesIO(data), filename=upload.filename))
        descriptors.append({"filename": upload.filename, "sha256": hashlib.sha256(data).hexdigest()})
    return await _execute_desktop_request(
        rid, auth=_auth, grant=grant,
        payload={"kind": "desktop_upload", "message": message, "files": descriptors,
                 "reply_to": parsed_reply_to},
        execute=lambda: _ingest_chat_upload(snapshots, message, channel, grant, rid,
                                            receipted=True, reply_to=parsed_reply_to, **layout_options),
    )


async def _ingest_chat_upload(upload_files, message, channel, grant, request_id, *,
                              receipted=False, reply_to: dict | None = None, prompt_layout_route=None):
    from core import media_processor
    from core.config_loader import get_config as _cfg

    async def _turn(text, *, trusted, refs, digest_payload, turn_context_texts=None,
                    vision_failed=False):
        async def _execute():
            return await owner_chat_service.run_owner_chat_turn(
                text, channel, trusted_user_text=trusted, media_refs=refs,
                **({"tool_execution_enabled": False} if vision_failed else {}),
                **({"prompt_layout_route": prompt_layout_route} if prompt_layout_route is not None else {}),
                reply_to=reply_to, turn_context_texts=turn_context_texts,
                frozen_scope=grant.memory_scope,
                request_id=request_id,
            )
        if receipted:
            return await _execute()
        return await session_requests.run_session_request(
            grant=grant, request_id=request_id,
            payload={"kind": "upload", "channel": channel, "message": message, **digest_payload},
            executor=_execute,
        )

    suffixes = [Path(item.filename or "").suffix.lower() for item in upload_files]
    is_docs = [suffix in media_processor.SUPPORTED_SUFFIXES for suffix in suffixes]
    is_images = [suffix in media_processor.SUPPORTED_IMAGE_SUFFIXES for suffix in suffixes]

    if any(is_docs) and any(is_images):
        raise HTTPException(status_code=422, detail="不支持文档和图片混合上传")

    if len(upload_files) == 1 and suffixes[0] in media_processor.SUPPORTED_AUDIO_SUFFIXES:
        data = await upload_files[0].read(25 * 1024 * 1024 + 1)
        if len(data) > 25 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="音频超过 25MB 上限")
        result = await media_processor.ingest_audio_bytes(data, upload_files[0].filename or "voice.wav")
        from core.audio_perception import impression
        with impression(result):
            if result:
                # 转写文本就是用户说的话本身，作为纯净 user_text。
                return await _turn(
                    result["text"] + ("\n" + message if message else ""), trusted=message,
                    refs=[{"kind": "audio", "availability": "available"}],
                    digest_payload={"sha256": hashlib.sha256(data).hexdigest()},
                )
            # 未听清护栏是给模型的提示，不是用户说的话：走 turn 上下文层，
            # 不再拼进 user_text 落盘。
            return await _turn(
                message, trusted=message,
                refs=[{"kind": "audio", "availability": "unavailable"}],
                digest_payload={"sha256": hashlib.sha256(data).hexdigest()},
                turn_context_texts=["（语音未能听清，不要猜测内容或语调）"],
            )

    if all(is_docs):
        if len(upload_files) > 1:
            raise HTTPException(status_code=422, detail="文档只支持单个上传")

        one_file = upload_files[0]
        data = await one_file.read()
        fname = one_file.filename or "文件"
        if len(data) > 5 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="文件超过 5MB 上限")

        owner_uid = grant.owner_id
        active_char = grant.char_id
        try:
            result = await media_processor.ingest_file_bytes(data, fname, uid=owner_uid, char_id=active_char)
        except media_processor.MediaIngestError as e:
            raise HTTPException(status_code=422, detail={"code": e.code, "message": e.message}) from e
        if result is None:
            raise HTTPException(status_code=422, detail={"code": "file_read_failed", "message": "文件读取失败"})

        text, stored_path = result

        digest = hashlib.sha256(data).hexdigest()
        media_context = media_processor.document_upload_context(text, fname, digest, uid=owner_uid, char_id=active_char)
        # 文档摘录是模型上下文而非用户正文：走 turn 上下文层，user_text
        # 只保留用户附言。trusted_user_text 同为附言，probe 不见文档内容，
        # 防上传文档注入（原注释语义不变）。
        digest = hashlib.sha256(data).hexdigest()
        response = await _turn(
            message, trusted=message, turn_context_texts=[media_context], refs=[{
                "kind": "file",
                "filename": Path(fname).name,
                "sha256": digest,
                "availability": "available",
            }], digest_payload={"sha256": digest},
        )
        response["media_refs"] = [{
            "kind": "file",
            "filename": Path(fname).name,
            "sha256": digest,
            "availability": "available",
        }]
        return response

    if all(is_images):
        items = []
        for item in upload_files:
            data = await item.read()
            if len(data) > media_processor.MAX_IMAGE_SIZE:
                raise HTTPException(status_code=413, detail="图片超过 10MB 上限")
            items.append((data, item.filename or "image"))

        media_refs = [
            {
                "kind": "image",
                "filename": Path(filename).name,
                "sha256": hashlib.sha256(data).hexdigest(),
                "availability": "available",
            }
            for data, filename in items
        ]
        owner_uid = grant.owner_id
        active_char = grant.char_id
        try:
            from core.chat_images import ingest
            descriptions = await ingest(items, media_refs, uid=owner_uid, char_id=active_char)
        except media_processor.MediaIngestError as e:
            if e.code != "vision_failed":
                raise HTTPException(status_code=422, detail={"code": e.code, "message": e.message}) from e
            descriptions = None

        # 工单 B 防串图：每张图带指纹短码标明是本轮新图，历史里的旧图
        # 描述属于过去轮次，不得当作本轮图片内容（与 main.py 图片分支同口径）。
        if not descriptions or len(descriptions) != len(items):
            descriptions = [""] * len(items)
        missing = [i for i, d in enumerate(descriptions) if not isinstance(d, str) or not d.strip()]
        if missing:
            logger.warning("[upload] vision_failed count=%d total=%d", len(missing), len(items))
            for i in missing:
                ref = media_refs[i]
                data, filename = items[i]
                if not await asyncio.to_thread(media_processor.retain_unrecognized_image, data, filename):
                    ref["availability"] = "unavailable"
                descriptions[i] = "未能识别，请说明没看清这张图，不要猜测内容"
        if len(missing) == len(items):
            media_context = (
                f"（用户本轮发送了{len(items)}张图片，但未能识别图片内容。"
                "请直接告诉用户你没能看清，回应附言，必要时请对方重发。"
                "不要猜测画面，也不要把历史图片当成本轮图片。）"
            )
        elif len(descriptions) == 1:
            _fp = (media_refs[0].get("sha256") or "")[:8] or "unknown"
            media_context = (
                f"(你看到了用户发来的一张图[本轮新图·指纹 {_fp}],内容:{descriptions[0]}；"
                "历史对话中对其他图片的描述属于过去轮次,不要当作这张图的内容)"
            )
        else:
            lines = "\n".join(
                f"图{i + 1}[指纹 {(media_refs[i].get('sha256') or '')[:8] or 'unknown'}]:{desc}"
                for i, desc in enumerate(descriptions)
            )
            media_context = (
                f"(你看到了用户发来的{len(descriptions)}张图,均为本轮新图,内容如下:\n{lines}\n"
                "历史对话中对其他图片的描述属于过去轮次,不要当作这些图的内容)"
            )
        # 图片描述是模型上下文而非用户正文：走 turn 上下文层，user_text
        # 只保留用户附言。trusted_user_text 同为附言，probe 不见图片描述，
        # 防图片描述注入（原注释语义不变）。
        response = await _turn(
            message, trusted=message, turn_context_texts=[media_context], refs=media_refs,
            # Let the main model explain the missing evidence. A direct tool
            # response or rereading the failed route would bypass that reply.
            vision_failed=bool(missing),
            digest_payload={"sha256": [item["sha256"] for item in media_refs]},
        )
        response["media_refs"] = media_refs
        return response

    raise HTTPException(status_code=415, detail="不支持的文件格式")


@router.post("/desktop/activate", summary="桌宠上线激活desktop通道")
async def desktop_activate(_auth=Depends(require_scopes("chat"))):
    from channels.registry import get as _get_channel
    channel = _get_channel("desktop")
    if channel and hasattr(channel, "set_active"):
        channel.set_active(True)
    return {"status": "ok"}


@router.post("/desktop/wake", summary="桌宠重开（回放历史消息或排队 autonomy signal）")
async def desktop_wake(
    body: dict = Body(default={}),
    x_presence_session: str | None = Header(None, alias="X-Presence-Session"),
    _auth=Depends(require_scopes("chat")),
):
    """
    桌宠重开时调用；HTTP 请求本身绝不生成新的 assistant turn。

    Path A（优先）: last_seen 之后若有未回放的 assistant trigger turn，返回最新一条。
    Path B（兜底）: 无 pending turn 则排队一个有时效的 desktop_wake signal，
                   由 scheduler tick 下的 autonomy runner 决定静默、工具或发言。
    """
    from core.config_loader import get_config as _cfg
    body = body if isinstance(body, dict) else {}
    grant = session_requests.session_grant(x_presence_session, getattr(_auth, "label", "legacy-admin"))
    if any(key in body for key in ("char_id", "session_id")):
        raise HTTPException(422, "invalid_session_request")
    uid = grant.owner_id
    request_id = str(body.get("request_id") or "")
    raw_last_seen = body.get("last_seen")
    last_seen: float | None = None
    if isinstance(raw_last_seen, (int, float)) and not isinstance(raw_last_seen, bool):
        candidate = float(raw_last_seen)
        if math.isfinite(candidate):
            last_seen = candidate

    # ── Path A: pending trigger turns ──────────────────────────────────────
    if last_seen is not None:
        from core.wake_delivery_ledger import WakeDeliveryLedgerError
        try:
            from core.memory.short_term import load as _load_st
            from core.memory.locks import uid_lock as _uid_lock
            from core.wake_delivery_ledger import load_delivered, mark_delivered
            from channels import desktop_ws as _dws_pa
            _active_cid = grant.char_id
            async with _uid_lock(uid):
                delivered = load_delivered(uid)
                history = _load_st(uid, char_id=_active_cid)
                user_turn_ids = {
                    e["_turn_id"] for e in history
                    if e.get("role") == "user" and e.get("_turn_id")
                }
                # If WS is currently connected, exclude turns that were generated *after*
                # this WS session was accepted: those were already fanout-pushed to the
                # client and replaying them via HTTP would show the same reply twice.
                ws_connect_time = _dws_pa.get_connect_time()
                eligible = [
                    e for e in history
                    if (
                        e.get("role") == "assistant"
                        and e.get("timestamp", 0) > last_seen
                        and e.get("_turn_id")
                        and e["_turn_id"] not in user_turn_ids
                        and (not ws_connect_time or e.get("timestamp", 0) <= ws_connect_time)
                    )
                ]
                pending = [e for e in eligible if e["_turn_id"] not in delivered]
                if pending:
                    latest = max(pending, key=lambda e: e.get("timestamp", 0))
                    turn_id = latest["_turn_id"]
                    mark_delivered(uid, delivered, turn_id, latest.get("timestamp", 0))
                    return {
                        "reply": latest["content"],
                        "source": "pending_trigger",
                        "turn_id": turn_id,
                        "msg_id": turn_id,
                        **({"request_id": request_id} if request_id else {}),
                        "char_id": _active_cid,
                        "domain": "reality",
                    }
                if eligible:
                    return {"reply": None, "source": "wake_already_delivered"}
        except WakeDeliveryLedgerError:
            logger.exception("[desktop_wake] delivery ledger 不可用 — fail-closed")
            return {"reply": None, "source": "wake_delivery_error"}
        except Exception:
            logger.exception("[desktop_wake] Path A 失败，降级到 Path B")

    # ── Path B gate: perceive_event dedup + Dream Guard ───────────────────
    # receive_perceive_event is the single choke point: it rejects duplicate
    # wakes (rapid reconnects, concurrent HTTP calls) and blocks during dream.
    # Dream Guard is now delegated to receive_perceive_event (fail-closed).
    try:
        from core.perceive_event import (
            PerceiveEvent,
            PerceiveStatus,
            receive_perceive_event as _rpe,
            record_perceive_result as _audit_perceive_result,
        )
        _pe = PerceiveEvent(
            source="desktop_wake",
            uid=uid,
            channel="desktop",
            kind="wake",
            # payload={} — do NOT include last_seen or any per-request dynamic field;
            # wake identity is fully encoded by source+uid+char+channel+kind+bucket.
            payload={},
            char_id=grant.char_id,
        )
        _pe_result = await _rpe(_pe)
        _audit_perceive_result(_pe, _pe_result)
    except Exception:
        logger.error("[desktop_wake] perceive_event gate 异常 — fail-closed uid=%s", uid, exc_info=True)
        return {"reply": None, "source": "perceive_error"}

    if _pe_result.status != PerceiveStatus.ACCEPTED:
        logger.info(
            "[desktop_wake] Path B not accepted: status=%s reason=%s event_id=%s",
            _pe_result.status, _pe_result.reason, _pe_result.event_id,
        )
        source_tag = {
            PerceiveStatus.DUPLICATE: "duplicate_wake",
            PerceiveStatus.BLOCKED_DREAM: "dream_guard_blocked",
        }.get(_pe_result.status, f"perceive_{_pe_result.status.value}")
        return {"reply": None, "source": source_tag}

    # ── Path B: persist one bounded reopen fact ─────────────────────────────
    # The role scope is the exact value used by perceive_event to construct its
    # dedupe key. No second active-character lookup is allowed between gate and
    # persistence.
    char_id = str(getattr(_pe_result, "char_id", None) or "")
    if not char_id:
        logger.error(
            "[desktop_wake] accepted event has no character scope uid=%s event_id=%s",
            uid,
            _pe_result.event_id,
        )
        return {"reply": None, "source": "wake_scope_unavailable"}

    try:
        from core.autonomy.signal_adapters import enqueue_desktop_wake_signal

        queued, status, signal = enqueue_desktop_wake_signal(
            uid,
            char_id,
            last_seen=last_seen,
            event_id=_pe_result.event_id,
            dedupe_key=_pe_result.dedupe_key,
        )
    except Exception:
        logger.exception("[desktop_wake] autonomy signal enqueue failed")
        return {"reply": None, "source": "autonomy_queue_error"}

    if not queued:
        source_tag = {
            "autonomy_disabled": "autonomy_disabled",
            "duplicate": "duplicate_wake",
        }.get(status, "autonomy_queue_error")
        logger.info(
            "[desktop_wake] signal not queued uid=%s char_id=%s status=%s event_id=%s",
            uid,
            char_id,
            status,
            _pe_result.event_id,
        )
        return {"reply": None, "source": source_tag}

    logger.info(
        "[desktop_wake] queued autonomy signal uid=%s char_id=%s signal_id=%s event_id=%s",
        uid,
        char_id,
        signal.signal_id,
        _pe_result.event_id,
    )
    return {
        "reply": None,
        "source": "queued_autonomy_signal",
        "correlation_id": signal.signal_id,
        "expires_at": signal.expires_at,
        **({"request_id": request_id} if request_id else {}),
        "char_id": char_id,
        "domain": "reality",
    }


@router.post("/v1/chat/moods")
async def bubble_moods(body: dict, response: Response,
                       x_presence_session: str | None = Header(None, alias="X-Presence-Session"),
                       auth=Depends(require_scopes("chat"))):
    from core import chat_moods, conversation_control
    grant = session_requests.session_grant(x_presence_session, auth.label)
    response.headers["Cache-Control"] = "no-store"
    try:
        if set(body) == {"turns"}:
            turns = body["turns"]
            if not isinstance(turns, list) or len(turns) > 64 or not all(
                    isinstance(t, str) and 0 < len(t) <= 160 for t in turns):
                raise HTTPException(422, "invalid_turns")
            rows = await asyncio.to_thread(chat_moods.snapshot, grant.memory_scope, turns)
            return {"rows": rows, "palette": chat_moods.PALETTE}
        return await chat_moods.commit(grant.memory_scope, body)
    except conversation_control.ControlError as exc:
        raise HTTPException(exc.status, exc.code) from exc
