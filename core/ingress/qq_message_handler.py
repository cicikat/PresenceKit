"""QQ / IM ingress message handling; runtime dependencies stay late-bound."""
import asyncio
import logging
import time
from contextlib import nullcontext
from functools import wraps
from core.ingress import qq_reality_reply_adapter as _reply_adapter
from core.qq_service import qq_reply_handler
logger = logging.getLogger("main")
_pipeline = None

async def handle_message(message: dict, *, ingress=None):
    """
    处理单条消息的完整流程（骨架）

    message 格式：{user_id, group_id, content, sender_name, timestamp}
    本函数由 message_queue 串行调用，同一会话不会并发。
    """
    # mark_user_active() 延迟到 owner 确认后调用（见下方），
    # 避免群聊路人或陌生私聊重置 owner 的 120s 主动消息窗口。
    user_id: str      = message["user_id"]
    # Protocol adapters normalize messages before admission. QQ callers retain
    # their existing defaults; other transports inject per-turn delivery.
    channel = ingress.channel if ingress is not None else "qq"

    if channel == "qq":
        from core.qq_admission import allowed
        if not allowed(user_id, message.get("group_id")):
            return

    # ── Dream guard: reject owner QQ messages when dream is active ──────────
    try:
        from core.config_loader import get_config as _get_config_dg
        _owner_id_dg = str(_get_config_dg().get("scheduler", {}).get("owner_id", "")).strip()
    except Exception:
        logger.exception("[handle_message] dream guard: 无法读取 owner_id")
        _owner_id_dg = ""

    if _owner_id_dg and str(user_id) == _owner_id_dg:
        _dg_result = None
        try:
            from core.dream.dream_state import get_reality_guard_status as _dg_fn, DreamGuardStatus as _DGS
            _dg_result = _dg_fn(user_id)
        except Exception:
            logger.error(
                "[handle_message] dream guard: guard 异常 uid=%s — fail closed", user_id, exc_info=True
            )
            try:
                from core.output import text_output as _to_dg
                _tgt_dg = message.get("group_id") or user_id
                await (ingress.send_segments if ingress else _to_dg.send)(ingress.reply_address if ingress else _tgt_dg, ["梦境状态暂时无法确认，已暂停现实对话。"], bool(message.get("group_id")))
            except Exception:
                pass
            return

        if _dg_result == _DGS.BLOCK_ACTIVE:
            logger.info(
                "[handle_message] dream guard: 拒绝 owner QQ 消息 uid=%s status=BLOCK_ACTIVE", user_id
            )
            try:
                from core.output import text_output as _to_dg
                _tgt_dg = message.get("group_id") or user_id
                await (ingress.send_segments if ingress else _to_dg.send)(ingress.reply_address if ingress else _tgt_dg, ["正在梦境中，请先退出梦境再回到现实聊天。"], bool(message.get("group_id")))
            except Exception:
                pass
            return
        elif _dg_result == _DGS.BLOCK_UNCERTAIN:
            logger.error(
                "[handle_message] dream guard: 梦境状态不可确认 uid=%s — fail closed", user_id
            )
            try:
                from core.output import text_output as _to_dg
                _tgt_dg = message.get("group_id") or user_id
                await (ingress.send_segments if ingress else _to_dg.send)(ingress.reply_address if ingress else _tgt_dg, ["梦境状态暂时无法确认，已暂停现实对话。"], bool(message.get("group_id")))
            except Exception:
                pass
            return

    try:
        from core.config_loader import get_config as _get_config
        from core.scheduler.state_machine import notify_owner_turn
        from core.conversation_activity import mark_user_active

        owner_id = str(_get_config().get("scheduler", {}).get("owner_id", "")).strip()
        if owner_id and str(user_id) == owner_id:
            notify_owner_turn(user_id)
            mark_user_active()  # 仅 owner 有效输入才重置主动消息窗口
            from core.scheduler.proactive_ledger import record_user_message
            record_user_message(user_id)
            # R2-D: DND 主入口接线 — 检测 owner 消息中的"别打扰/在忙"等关键词，
            # 匹配则设置 3 小时 DND；结束词（"下课/搞定了"等）则清除 DND。
            # 仅对 owner 消息生效，不影响快速路径（detect_and_set 是纯内存操作）。
            try:
                from core.scheduler.triggers.dnd import detect_and_set as _dnd_detect
                _dnd_detect(user_id, message.get("content", ""))
            except Exception:
                logger.exception("[handle_message] DND detect_and_set 失败")
    except Exception:
        logger.exception("[handle_message] trigger state notify_owner_turn 失败")

    from core.presence import update_last_message
    update_last_message(user_id)
    group_id: str | None = message.get("group_id")
    content: str      = message["content"]
    sender_name: str  = message.get("sender_name", user_id)

    session_key = f"group_{group_id}" if group_id else f"user_{user_id}"
    target_id   = group_id if group_id else user_id
    is_group    = bool(group_id)
    if ingress is not None:
        if is_group:
            raise ValueError("shared IM ingress currently accepts private messages only")
        session_key = f"im:{channel}:{ingress.conversation_id}:{user_id}"
        target_id = ingress.reply_address

    logger.info(
        f"[handle_message] 收到消息 | {'群' if is_group else '私'} "
        f"{target_id} | {sender_name}: {content[:50]}"
    )

    from core import (
        session_state as ss,
        tool_dispatcher,
        response_processor,
    )
    from core.memory import group_context
    from core.output import text_output
    from core.error_handler import log_error as _log_error

    # ── 步骤1：群聊记录群消息流 ─────────────────────────────────────────────
    if is_group:
        if _pipeline is None:
            return
        _pipeline.character_state.refresh()
        group_char_id = _pipeline.character_state.current_character_id()
        group_context.append(group_id, sender_name, content, char_id=group_char_id)
        # 群聊走隔离路径，不进 reality 主链
        await _handle_group_message(group_id, sender_name, content, target_id, char_id=group_char_id)
        return

    # ── 步骤2.5（N1）：现实轮级 scope freeze —————————————————————————————————
    # _current_reality_scope() 内部调用 _refresh_character_if_needed()，
    # 做一次性文件读取。本轮余下所有步骤使用这个冻结的 scope / char_id，
    # 避免管理面板在轮次中切换角色导致 fetch / build / post 读写不同角色桶。
    if _pipeline is None:
        logger.error("[handle_message] pipeline 未初始化，跳过本轮")
        return
    try:
        _frozen_scope = _pipeline.character_state.reality_scope(user_id)
    except (ValueError, RuntimeError) as _char_err:
        _log_error("main.handle_message.char_refresh", _char_err)
        return
    _char_id = _frozen_scope.character_id

    try:
        import uuid as _uuid
        from core.event_context import EventContext
        _qq_ingress_id = str(message.get("event_id") or _uuid.uuid4())
        _event_context = EventContext.from_ingress(
            uid=user_id,
            char_id=_char_id,
            ingress_event_id=_qq_ingress_id,
            dedupe_key=_qq_ingress_id,
            source=channel,
            channel=channel,
            kind="user_message",
            actor="user",
            occurred_at=float(message.get("timestamp") or time.time()),
        )
        from core.event_context_observer import record as _record_event_context
        _record_event_context(stage="ingress", disposition="accepted", context=_event_context)
    except Exception as _context_err:
        _log_error("main.handle_message.event_context", _context_err)
        return

    # ── 步骤2：会话状态由共用 pre-tool router 消费 ───────────────────────────
    state = ss.get(session_key)

    # ── 步骤2.6：处理图片和文件 ─────────────────────────────────────────────
    # trusted_user_text 必须在媒体拼接之前捕获：probe 只能消费原始用户输入，
    # 不得混入 media_context（媒体抽取文本只进 prompt，不进 probe）。
    _trusted_user_text = content

    image_urls = message.get("image_urls", [])
    file_info = message.get("file_info")
    media_context = ""
    media_refs: list[dict[str, str]] = []
    audio_result = None
    if message.get("audio_url"):
        from core.media_processor import process_audio_url
        audio_result = await process_audio_url(message["audio_url"])
        if audio_result:
            # 转写文本就是用户说的话本身：成为纯净 user_text，不再借
            # media_context 拼接；未听清护栏才是模型上下文（见下方分流）。
            content = audio_result["text"] + ("\n" + content if content else "")
        else:
            media_context = "（语音未能听清，不要猜测内容或语调）"
        media_refs.append({"kind": "audio", "availability": "available" if audio_result else "unavailable"})

    if file_info:
        try:
            from core.media_processor import process_file_with_evidence
            file_text, file_ref = await process_file_with_evidence(file_info, uid=user_id, char_id=_char_id)
            media_refs.append(file_ref)
            if file_text:
                fname = file_info.get("name", "文件")
                from core.media_processor import document_upload_context
                media_context = document_upload_context(file_text, fname, file_ref.get("sha256", ""), uid=user_id, char_id=_char_id)
                logger.info(f"[handle_message] 文件已读取: {fname} {len(file_text)}字")
            else:
                reason = file_ref.get("error", "file_unavailable")
                media_context = f"用户上传文件未能处理（{reason}）；没有可读正文，不能声称已看过。TXT/MD/DOCX 超过50万字符请分卷，旧 DOC 请转 DOCX。"
        except Exception as e:
            _log_error("handle_message.file", e)

    if image_urls and not media_context:
        try:
            from core.media_processor import process_image_with_evidence
            img_desc, image_ref = await process_image_with_evidence(image_urls[0], content, uid=user_id, char_id=_char_id)
            media_refs.append(image_ref)
            if img_desc:
                media_context = f"（你发来了一张图片，图片内容：{img_desc}，回应必须细腻且有分量）"
                logger.info(f"[handle_message] 图片已识别: {img_desc[:50]}")
        except Exception as e:
            _log_error("handle_message.image", e)

    # media_context（文档摘录 / 图片描述 / 文件失败说明 / ASR 护栏）是模型
    # 上下文而非用户正文：经 build_prompt 的 12_turn_context 独立层注入，
    # 不再拼进 content 落盘。content 至此恒为纯净 user_text（语音轮为转写）。
    turn_context_texts = [media_context] if media_context else []

    # ── 步骤3–9：conversation_lock 内串行执行（R1）──────────────────────────
    # conversation_lock 保证多端（QQ / desktop / mobile）不并行跑同一用户的 pipeline。
    # 同时保证 scope freeze 的一致性：同一把锁内 char_id 不会被另一轮入侵。
    from core.conversation_gate import conversation_lock
    # N2-B: qq envelope 提前构造，供 thinking helper 传入 envelope 参数
    from core.write_envelope import stamp_qq as _stamp_qq_early
    _qq_envelope = ingress.envelope if ingress else _stamp_qq_early()
    async with (nullcontext() if ingress and ingress.lock_owned else conversation_lock(user_id)):
        # ── 步骤3：统一 pre-tool routing ─────────────────────────────────────
        _loop_active = tool_dispatcher.tool_loop_active(user_id)

        from core.pretool_router import route_pretool
        _pretool = await route_pretool(
            trusted_user_text=_trusted_user_text,
            uid=user_id,
            char_id=_char_id,
            channel=channel,
            target_id=str(target_id),
            is_group=is_group,
            session_state=state,
            tool_loop_enabled=_loop_active,
            # Path A exposure is resolved centrally and is identical for QQ,
            # desktop, and mobile.  The transport no longer chooses categories.
            categories=None,
            before_execute=None,
            allowed_tool_names=ingress.allowed_tool_names if ingress else None,
        )
        if _pretool.should_stop_for_user_input:
            request = (
                _pretool.confirmation_request
                or _pretool.missing_parameter_request
                or _pretool.direct_response
            )
            if request:
                if ingress:
                    await ingress.send_segments(target_id, [request], is_group)
                else:
                    await text_output.send(target_id, [request], is_group)
            return
        tool_result_text = _pretool.prompt_tool_result
        _fast_path_exclude_tools = _pretool.exclude_tools
        if _pretool.selected_tool == "read_diary" and tool_result_text:
            _pipeline.character_state.write_author_note(_char_id, (
                "【日记回应规则】你刚刚读完了她的日记，这是她真实写下的内心世界。"
                "回应必须细腻且有分量：①摘取日记中具体的细节或句子来回应，不要泛泛而谈；"
                "②说出你读完之后真实的感受，可以是心疼、好奇、被击中、想多了解；"
                "③可以追问日记里没写完的事；"
                "④回应长度不少于150字，不要因为克制就缩短回应。"
            ))

        # ── 步骤4：拉取上下文（并发）────────────────────────────────────────
        logger.debug("[handle_message] 并发拉取上下文...")
        context = await _pipeline.context.fetch(user_id, content, group_id, frozen_scope=_frozen_scope)

        # ── 步骤5：组装 prompt ───────────────────────────────────────────────
        logger.debug("[handle_message] 组装 prompt...")
        messages, _meta = _pipeline.build_prompt(
            user_id,
            content,
            context,
            tool_result=tool_result_text,
            tool_result_status=_pretool.execution_status if _pretool.tool_results else None,
            tool_result_generated_at=_pretool.tool_result_generated_at,
            tool_call_required=_pretool.must_call_tool,
            required_tool_names=_pretool.required_tool_names,
            channel=channel,
            char_id=_char_id,
            turn_context_texts=turn_context_texts,
        )
        _cu_prompt = _pretool.computer_use_prompt()
        if _cu_prompt:
            messages.insert(max(0, len(messages) - 1), _cu_prompt)

        if audio_result:
            from core.audio_perception import impression, prompt_hint
            with impression(audio_result):
                messages.append(prompt_hint())

        # ── 步骤6：调用主 LLM ────────────────────────────────────────────────
        logger.debug("[handle_message] 调用主 LLM...")
        if _loop_active:
            from channels import desktop_ws as _desktop_ws
            raw_reply = await _pipeline.tools.run(
                messages, uid=user_id, char_id=_char_id, session_state=state, is_group=is_group,
                exclude_tools=_fast_path_exclude_tools,
                tool_call_required=_pretool.must_call_tool,
                required_tool_names=_pretool.required_tool_names,
                media_refs=media_refs,
                tool_event_observer=_desktop_ws.push_tool_status,
                **({"allowed_tool_names": ingress.allowed_tool_names} if ingress else {}),
            )
        else:
            raw_reply = await _pipeline.generation.run_llm(messages, char_id=_char_id)
        try:
            from core.observe.prompt_capture import update_llm_output as _upd_prompt_out
            _upd_prompt_out(user_id, raw_reply)
        except Exception:
            pass
        logger.debug("[handle_message] LLM 回复长度=%d", len(raw_reply) if raw_reply else 0)

        # ── 步骤7：后处理回复 ────────────────────────────────────────────────
        segments = response_processor.process(raw_reply, context["_scoped_character"].name)
        memory_segments = response_processor.process_memory_copy(
            raw_reply, context["_scoped_character"].name,
        )
        logger.debug(f"[handle_message] 后处理完成，共 {len(segments)} 段")
        if not segments:
            logger.warning("[handle_message] LLM 回复经处理后为空，本轮不发送")
            return

        # ── 步骤8+9：QQ reality reply adapter ──────────────────────────────
        # visible strip → send → memory pre-scrub → post_process → capture_turn (authority)
        from core.coplay.session import is_active as _coplay_is_active
        await _qq_reality_reply_adapter(
            segments, user_id, content, target_id, is_group,
            frozen_scope=_frozen_scope,
            pending_paths=_meta.get("pending_paths", []),
            memory_reply="\n".join(memory_segments),
            web_echo=bool(context.get("web_recall_result")),
            coplay_echo=_coplay_is_active(user_id, char_id=_char_id),
            loop_executed=_loop_active,
            raw_user_text=_trusted_user_text,
            media_refs=media_refs,
            event_context=_event_context,
            **({"ingress": ingress} if ingress else {}),
        )


async def _reply_with_tool_result(
    tool_result: str,
    user_id: str,
    target_id: str,
    is_group: bool,
    frozen_scope=None,
    event_context=None,
):
    """工具确认流程结束后，用完整 prompt 生成角色语气回复。

    frozen_scope: 本轮入口处已冻结的 MemoryScope（N1）。
      传入时跳过内部 char refresh，使用同一轮的 char_id。
      不传时退化到老行为（内部自行刷新，兼容直接调用场景）。
    """
    from core.memory import short_term, user_profile, group_context
    from core import user_relation, response_processor
    from core.error_handler import log_error
    from core.conversation_gate import conversation_lock

    group_id = target_id if is_group else None

    # P1-0A: use frozen_scope char_id if available (N1 scope freeze);
    # otherwise resolve active character — fail-loud if invalid.
    if frozen_scope is not None:
        _char_id = frozen_scope.character_id
    else:
        try:
            _pipeline.character_state.refresh()
        except (ValueError, RuntimeError) as _char_err:
            log_error("main._reply_with_tool_result.char_refresh", _char_err)
            return
        from core.memory.scope import MemoryScope
        _char_id = _pipeline.character_state.current_character_id()
        frozen_scope = MemoryScope.reality_scope(user_id, _char_id)

    from core.character_loader import load as load_character
    character_snapshot = _pipeline.character_state.context_snapshot()
    turn_character = (character_snapshot.character if character_snapshot.active_character_id == _char_id
                      else load_character(_char_id))
    context = {
        "_scoped_character": turn_character,
        "history":             short_term.load_for_prompt(user_id, char_id=_char_id),
        "profile":             user_profile.load(user_id, char_id=_char_id),
        "relation":            user_relation.get_relation(user_id, char_id=_char_id),
        "group_context":       group_context.get_recent(group_id, char_id=_char_id),
        "user_identity_text":  "",
        "event_search_result": "",
        "lore_entries":        [],
    }
    # Synthetic user-turn label; actual user input ("确认" / supplementary text)
    # is not forwarded here — build_prompt uses the same placeholder.
    _turn_content = "（工具已执行，请告知结果）"

    # R1: wrap pipeline steps in conversation_lock for serialisation consistency.
    async with conversation_lock(user_id):
        messages, _meta = _pipeline.build_prompt(
            user_id, _turn_content, context, tool_result=tool_result, channel="qq",
            char_id=_char_id,
        )
        try:
            raw_reply = await _pipeline.generation.run_llm(messages, char_id=_char_id)
        except Exception as e:
            log_error("main._reply_with_tool_result.llm", e)
            return

        segments = response_processor.process(raw_reply, context["_scoped_character"].name)
        memory_segments = response_processor.process_memory_copy(
            raw_reply, context["_scoped_character"].name,
        )
        if not segments:
            logger.warning("[_reply_with_tool_result] 处理后回复为空，不发送")
            return

        # QQ tool-reply: visible send + memory pre-scrub → post_process → capture_turn (authority)
        from core.coplay.session import is_active as _coplay_is_active
        await _qq_reality_reply_adapter(
            segments, user_id, _turn_content, target_id, is_group,
            frozen_scope=frozen_scope,
            pending_paths=_meta.get("pending_paths", []),
            memory_reply="\n".join(memory_segments),
            coplay_echo=_coplay_is_active(user_id, char_id=_char_id),
            event_context=event_context,
        )


async def _handle_group_message(
    group_id: str,
    sender_name: str,
    content: str,
    target_id: str,
    *, char_id: str | None = None,
) -> None:
    """
    群聊隔离路径：只读 group_context + 角色卡生成回复，直发后追加到 group_context。
    不触发 record_assistant_turn / capture_turn / fixation 等主记忆写入。
    """
    from core.memory import group_context as _gc
    from core.output import text_output
    from core import response_processor
    from core.response_processor import strip_render_tags as _strip_rt
    from core.conversation_gate import conversation_lock
    from core.error_handler import log_error as _log_error

    if _pipeline is None:
        logger.error("[group_message] pipeline 未初始化，跳过群消息 group=%s", group_id)
        return

    from core.character_loader import load as load_character
    snapshot = _pipeline.character_state.context_snapshot()
    char_id = char_id or snapshot.active_character_id
    char = snapshot.character if char_id == snapshot.active_character_id else load_character(char_id)

    # 组装最简 system prompt：角色卡 + 群聊定位
    parts: list[str] = []
    if char.system_prompt:
        parts.append(char.system_prompt)
    if char.description:
        parts.append(f"外貌与背景：{char.description}")
    if char.personality:
        parts.append(f"性格：{char.personality}")
    parts.append(
        "【群聊模式】你现在在QQ群聊里，以轻松自然的方式参与群聊。"
        "回复简短有趣为主，不要写独白或旁白动作描述。"
    )

    # 拼入最近群聊历史（不含刚追加的当前消息，那条作为 user turn）
    recent = _gc.get_recent(group_id, char_id=char_id)
    history = recent[:-1] if recent else []
    if history:
        ctx_lines = "\n".join(
            f"[{m.get('timestamp', '')}] {m.get('sender_name', '')}: {m.get('content', '')}"
            for m in history
        )
        parts.append(f"以下是最近的群聊记录（供参考）：\n{ctx_lines}")

    system_prompt = "\n\n".join(parts)
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"[{sender_name}] {content}"},
    ]

    async with conversation_lock(f"group_{group_id}"):
        try:
            raw_reply = await _pipeline.generation.run_llm(messages, char_id=char_id)
        except Exception as _e:
            _log_error("group_message.run_llm", _e)
            return

        if not raw_reply:
            logger.warning("[group_message] LLM 回复为空 group=%s", group_id)
            return

        segments = response_processor.process(raw_reply, char.name)
        if not segments:
            logger.warning("[group_message] 回复处理后为空 group=%s", group_id)
            return

        clean = [s for s in (_strip_rt(seg) for seg in segments) if s]
        if not clean:
            logger.warning("[group_message] strip 后为空 group=%s", group_id)
            return

        logger.info("[group_message] 发送群 %s 共 %d 段", group_id, len(clean))
        try:
            await text_output.send(target_id, clean, is_group=True)
        except Exception as _e:
            _log_error("group_message.send", _e)
            return

        # 把机器人回复追加进群上下文，供下轮参考（可丢弃，不写主记忆）
        _gc.append(group_id, char.name, "\n".join(clean), char_id=char_id)


@wraps(_reply_adapter._qq_reality_reply_adapter)
async def _qq_reality_reply_adapter(*args, **kwargs) -> None:
    # Preserve main/ingress monkeypatch seams while the implementation lives in
    # a small leaf module with late-bound runtime dependencies.
    _reply_adapter._pipeline = _pipeline
    _reply_adapter.logger = logger
    return await _reply_adapter._qq_reality_reply_adapter(*args, **kwargs)
