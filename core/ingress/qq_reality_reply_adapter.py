"""Unified QQ/IM assistant reply delivery and memory adapter."""
import logging

logger = logging.getLogger("main")
_pipeline = None


async def _qq_reality_reply_adapter(
    segments: list[str],
    user_id: str,
    user_content: str,
    target_id: str,
    is_group: bool,
    frozen_scope,
    pending_paths: list | None = None,
    web_echo: bool = False,
    coplay_echo: bool = False,
    loop_executed: bool = False,
    memory_reply: str | None = None,
    raw_user_text: str | None = None,
    media_refs: list[dict] | None = None,
    event_context=None,
    ingress=None,
) -> None:
    """
    QQ LLM_ASSISTANT_REPLY 统一出口（R1-D: turn_sink 统一链路）。

    handle_message（普通 LLM 回复）和 _reply_with_tool_result（工具确认 LLM 回复）
    共用此 adapter：

      record_assistant_turn（turn_sink 统一链路）
        → scrub + post_process → capture_turn（REALITY_MEMORY 权威 scrub 点）
      → REALITY_VISIBLE strip → QQ send（text_output.send）

    顺序拍板（审计§四/裁定 2026-07-08）：轮次完整性 > 投递确认，先写记忆后发送。
    宁可"她没看到但角色记得"（发送失败，记忆已写入，下一轮语境自洽），
    不可"她看到了但我忘了"（原顺序下 send 失败会直接 return，记忆完全不写）。
    record 失败仍 fail-open（不做补偿删除、不做重发队列），之后照常尝试 send。

    只处理 LLM_ASSISTANT_REPLY。Dream guard / SYSTEM_SHORT_TEXT /
    TOOL_CONFIRMATION_PROMPT 等系统短文本继续直发，不经此 adapter，不写 memory。

    fanout=[]: visible send 由本函数自己调用 text_output.send，turn_sink 不重复发送。
    bypass_gate=True: adapter 调用方已在 conversation_lock 内，无需重入。
    loop_executed（Brief 28）：本轮是否走了 tool loop，透传给 record_assistant_turn。
    """
    from core.response_processor import strip_render_tags as _strip_rt
    from core.output import text_output
    from core.turn_sink import record_assistant_turn as _record_turn, TurnSource
    from core.write_envelope import stamp_qq
    from core.error_handler import log_error as _log_error

    # REALITY_VISIBLE: strip render/NMP tags for QQ visible output; preserve
    # action descriptions for chat texture (heavy scrub only on memory path below).
    clean = [s for s in (_strip_rt(seg) for seg in segments) if s]
    if not clean:
        logger.warning("[qq_reality_reply_adapter] 回复 strip 后为空，不发送 uid=%s", user_id)
        return

    # Route memory write through turn_sink unified chain — BEFORE visible send.
    # scrub_reality_output_text + capture_turn (authority scrub) live inside
    # record_assistant_turn → pipeline.post_process → capture_turn.
    # fanout=[] avoids double-send (visible send happens below via text_output.send).
    # bypass_gate=True: already inside conversation_lock from the call site.
    try:
        await _record_turn(
            assistant_text=memory_reply if memory_reply is not None else "\n".join(segments),
            uid=user_id,
            source=TurnSource.USER_CHAT,
            user_text=user_content,
            fanout=[],
            bypass_gate=True,
            envelope=ingress.envelope if ingress else stamp_qq(),
            # target_id in post_process is a QQ media destination, not a
            # general reply address. Keep other transport addresses out.
            target_id=target_id if ingress is None else "",
            is_group=is_group,
            pending_paths=pending_paths,
            frozen_scope=frozen_scope,
            effects=_pipeline.effects,
            web_echo=web_echo,
            coplay_echo=coplay_echo,
            loop_executed=loop_executed,
            event_channel=ingress.channel if ingress else "qq",
            visible_assistant_text="\n".join(clean),
            raw_user_text=raw_user_text,
            media_refs=media_refs,
            event_context=event_context,
        )
    except Exception as _ts_err:
        _log_error("qq_reality_reply_adapter.turn_sink", _ts_err)
        from core import silent_failure
        silent_failure.note("turn_sink.record_assistant_turn", _ts_err)
        logger.error(
            "[qq_reality_reply_adapter] turn_sink 异常（记忆写入可能丢失）uid=%s: %s",
            user_id, _ts_err,
        )

    logger.debug(
        "[qq_reality_reply_adapter] 发送到 %s%s 共 %d 段",
        "群" if is_group else "私聊", target_id, len(clean),
    )
    try:
        if ingress:
            await ingress.send_segments(target_id, clean, is_group)
        else:
            await text_output.send(target_id, clean, is_group)
    except Exception as e:
        _log_error("qq_reality_reply_adapter.send", e)
        logger.error(
            "[qq_reality_reply_adapter] 发送异常 uid=%s: %s: %s",
            user_id, type(e).__name__, e,
        )
        return
