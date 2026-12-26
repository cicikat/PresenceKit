"""Owner admission and frozen identity with serialized generation and commit."""

import logging
import time

from fastapi import HTTPException
from core.owner_chat.models import OwnerChatTurn, PromptLayoutRoute

logger = logging.getLogger("admin.routers.chat")


from core.llm_reasoning_store import associate_owner_turn
from core.tool_activity import associate_owner_turn as associate_owner_tools


@associate_owner_turn
@associate_owner_tools
async def run_owner_chat_turn(
    message: str,
    provenance_channel: str,
    *,
    live_origin_channel: str | None = None,
    durable_mobile_mirror: bool = True,
    trusted_user_text: str | None = None,
    reply_to: dict | None = None,
    turn_context_texts: list[str] | tuple[str, ...] | None = None,
    allowed_tool_categories: frozenset[str] | None = None,
    allowed_tool_categories_path_c: frozenset[str] | None = None,
    allowed_tool_names: frozenset[str] | None = None,
    audit_extras: dict | None = None,
    pipeline_override=None,
    fixed_user_id: str | None = None,
    frozen_scope=None,
    tool_execution_enabled: bool = True,
    prompt_context_note: str = "",
    prompt_capture_origin: str | None = None,
    turn_source: str = "user_chat",
    trigger_name: str = "",
    envelope=None,
    fanout="all",
    provenance_source: str = "",
    schedule_slow: bool = True,
    media_refs: list[dict] | None = None,
    event_context=None,
    ingress_event_id: str = "",
    ingress_dedupe_key: str = "",
    request_id: str = "",
    prompt_layout_route: PromptLayoutRoute | None = None,
) -> dict:
    """
    手机/桌宠共用的 owner 对话入口。
    conversation_lock 串行化生成与提交。只读查询可临时让出锁，
    恢复后重新核对角色和可见历史。

    trusted_user_text: 媒体拼接前的原始用户文本，仅用于 probe；
      不传时退化为 message（纯文字消息两者相同）。
      media 端点须显式传入原始 message（在 full_message 拼接前捕获）。

    reply_to: 引用回复契约，可选 {text, ts, message_id?}。入口冻结 scope
      后由 core.reply_context.resolve_reply_context 核验为结构化上下文
      （verified / unverified / unavailable 三态），只经 Prompt 独立层
      注入并以 sidecar 落盘；message 本身恒为纯净 user_text，probe /
      fetch_context / capture_turn 都不再消费拼接前缀。非法/缺失时静默
      降级为普通消息。

    turn_context_texts: 本轮非用户正文的 Prompt 上下文（媒体观察、上传
      文档摘录、图片描述、ASR 护栏等），同样只经 Prompt 独立层注入，
      不进 user_text 落盘。
    """
    logger.debug("[owner_chat] stage=admission request_id=%s", request_id)
    from core.input_provenance import assert_production_allowed
    assert_production_allowed()
    live_origin_channel = live_origin_channel or provenance_channel
    from core.pipeline_registry import get as _get_pipeline
    pipeline = pipeline_override or _get_pipeline()
    if pipeline is None:
        raise HTTPException(status_code=503, detail="Bot pipeline 未初始化，请先启动主程序")

    from core.config_loader import get_config
    user_id = fixed_user_id or str(get_config().get("scheduler", {}).get("owner_id", "owner"))
    if not user_id:
        raise HTTPException(status_code=503, detail="owner_id 未配置")
    try:
        from core.conversation_activity import mark_user_active
        from core.scheduler.state_machine import notify_owner_turn

        mark_user_active()
        notify_owner_turn(user_id)
        from core.scheduler.proactive_ledger import record_user_message
        record_user_message(user_id)
    except Exception:
        logger.exception("[owner_chat] trigger state notify_owner_turn 失败")

    _probe_text = trusted_user_text if trusted_user_text is not None else message
    from core.conversation_execution import input_message
    input_message(_probe_text, media_refs)

    from core.conversation_gate import conversation_lock

    # ── N1: turn-level scope freeze ──────────────────────────────────────────
    # Resolve active character exactly once per owner turn; fetch_context /
    # build_prompt / post_process all consume this frozen scope so a mid-turn
    # character switch (admin panel) cannot split reads and writes across
    # two characters.
    try:
        _frozen_scope = frozen_scope or pipeline.character_state.reality_scope(user_id)
    except (ValueError, RuntimeError) as _scope_err:
        logger.error("[owner_chat] scope freeze 失败，本轮中止: %s", _scope_err)
        raise HTTPException(status_code=503, detail="active character 状态异常，本轮中止")

    # 引用核验在 scope 冻结后做一次：产物是结构化上下文，不是字符串前缀。
    # message 保持纯净，后续 probe / fetch / capture 全部只见 user_text。
    from core.reply_context import resolve_reply_context
    _reply_context = resolve_reply_context(
        reply_to, user_id=user_id, char_id=_frozen_scope.character_id)

    # Freeze ingress identity alongside the already-frozen memory scope. The
    # compatibility path is explicit and content-free; no active role lookup
    # occurs after this point.
    try:
        from core.event_context import EventContext
        if event_context is None:
            import uuid as _uuid
            ingress_id = str(ingress_event_id or _uuid.uuid4())
            dedupe_key = str(ingress_dedupe_key or ingress_id)
            event_context = EventContext.from_ingress(
                uid=user_id, char_id=_frozen_scope.character_id,
                ingress_event_id=ingress_id, dedupe_key=dedupe_key,
                source=provenance_source or turn_source, channel=provenance_channel,
                kind="user_message" if turn_source == "user_chat" else "trigger",
                actor="user" if turn_source == "user_chat" else "system",
            )
            from core.event_context_observer import record as _record_event_context
            _record_event_context(stage="ingress", disposition="accepted", context=event_context)
        elif event_context.scope != _frozen_scope:
            raise ValueError("event_context scope does not match owner chat scope")
    except Exception:
        logger.error("[owner_chat] EventContext construction failed", exc_info=True)
        raise HTTPException(status_code=503, detail="event context 状态异常，本轮中止")

    # Brief 28 · Path C 总闸：开关开 + owner（此端点固定 owner）+ chat preset 为
    # function_calling。为真时跳过探针，主生成走 run_agentic_loop。
    from core import tool_dispatcher as _td_loop
    _loop_active = tool_execution_enabled and _td_loop.tool_loop_active(user_id)
    from core.session_state import get as _get_loop_state
    _loop_session_state = _get_loop_state(f"user_{user_id}")

    _t_start = time.monotonic()
    from core.owner_chat.tool_continuation import owner_gate
    allow_yield = (tool_execution_enabled and turn_source == 'user_chat' and not provenance_source
                   and provenance_channel in ('mobile', 'desktop') and _frozen_scope.domain == 'reality')
    async with owner_gate(conversation_lock(user_id), _frozen_scope, allow_yield):
        from core.conversation_execution import started
        started()
        from core.tools.chat_artifacts import begin_turn_collection, drain_turn_artifacts
        from core.tools.web_image_attachment import owner_turn as bind_web_image_request
        begin_turn_collection()
        try:
            turn = OwnerChatTurn(
                message=message,
                provenance_channel=provenance_channel,
                live_origin_channel=live_origin_channel,
                prompt_layout_route=prompt_layout_route,
                durable_mobile_mirror=durable_mobile_mirror,
                _probe_text=_probe_text,
                allowed_tool_categories=allowed_tool_categories,
                allowed_tool_categories_path_c=allowed_tool_categories_path_c,
                allowed_tool_names=allowed_tool_names,
                audit_extras=audit_extras,
                pipeline=pipeline,
                user_id=user_id,
                frozen_scope=_frozen_scope,
                tool_execution_enabled=tool_execution_enabled,
                prompt_context_note=prompt_context_note,
                prompt_capture_origin=prompt_capture_origin,
                turn_source=turn_source,
                trigger_name=trigger_name,
                envelope=envelope,
                fanout=fanout,
                provenance_source=provenance_source,
                schedule_slow=schedule_slow,
                media_refs=media_refs,
                event_context=event_context,
                _loop_active=_loop_active,
                _loop_session_state=_loop_session_state,
                _t_start=_t_start,
                request_id=request_id,
                reply_context=_reply_context,
                turn_context_texts=tuple(turn_context_texts or ()),
            )
            from core.tools.dream_recall import bind as bind_recall
            from core.activity.minecraft_recall import bind as bind_minecraft_recall
            with bind_minecraft_recall(user_id, _frozen_scope.character_id), bind_recall(user_id, _frozen_scope.character_id, enabled=bool(
                _loop_active and turn_source == "user_chat" and not provenance_source
                and _frozen_scope.domain == "reality" and _frozen_scope.uid == user_id
                and provenance_channel in ("desktop", "mobile")
            )), bind_web_image_request(
                raw_text=_probe_text, scope=_frozen_scope, provenance=provenance_channel,
                live_channel=live_origin_channel, event_context=event_context,
                enabled=_loop_active and turn_source == "user_chat",
            ):
                return await _execute_owner_chat_turn_locked(turn)
        finally:
            drain_turn_artifacts()


async def _execute_owner_chat_turn_locked(turn: OwnerChatTurn):
    from core.owner_chat import prepare
    from core.owner_chat.generation import generate_turn
    from core.owner_chat.delivery import commit_and_deliver

    request_id = turn.request_id
    from core import chat_timing
    timing = chat_timing.begin(turn._t_start)
    prepared = generated = None
    stage = "prepare"
    try:
        logger.debug("[owner_chat] stage=%s request_id=%s", stage, request_id)
        prepared = await prepare.prepare_turn(turn)
        stage = "generate"
        logger.debug("[owner_chat] stage=%s request_id=%s", stage, request_id)
        from core.chat_images import replay_scope
        with replay_scope(turn):
            generated = await generate_turn(turn, prepared)
        stage = "commit/deliver"
        result = await commit_and_deliver(turn, prepared, generated)
        stage = "complete"
        return result
    except BaseException as exc:
        logger.debug("[owner_chat] stage=%s request_id=%s status=failed kind=%s",
                     stage, request_id, type(exc).__name__)
        raise
    finally:
        chat_timing.finish(timing, turn.provenance_channel, stage, prepared, generated)
