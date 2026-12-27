"""
消息处理流水线
把 handle_message 的核心步骤封装成独立方法，main.py 只保留骨架调用。

Pipeline 实例持有角色卡和世界书引擎的引用，在 main.py 中初始化后全程复用。
"""

import logging

from core.memory import pending_perception as _pending_perception
from core.memory.scope import MemoryScope

logger = logging.getLogger(__name__)


class Pipeline:
    """
    Reality 会话的组合与 prompt 实现：

    角色/世界书由 CharacterSession 持有，模型算法由 ReplyGeneration 执行。
    context / tools / effects 是实际领域实现，不经本类转发。
    """

    def __init__(self, character, lore_engine, active_character_id: str = ""):
        from core.character_session import CharacterSession
        from core.memory.reality_context import RealityContextReader
        from core.owner_chat.reply_generation import ReplyGeneration
        from core.owner_chat.tool_loop import ToolTurnRunner
        from core.post_process.turn_effects import TurnEffects

        self.character_state = CharacterSession(character, lore_engine, active_character_id)
        self.generation = ReplyGeneration(
            resolve_active_character_id=self.character_state.current_character_id,
        )
        self._last_channel: str | None = None
        self.context = RealityContextReader(
            resolve_scope=self.character_state.reality_scope,
            read_snapshot=self.character_state.context_snapshot,
        )
        self.tools = ToolTurnRunner(
            run_llm=self.generation.run_llm,
            run_llm_stream=self.generation.run_llm_stream,
            guard_tool_meta_leak=self.generation._guard_tool_meta_leak,
            guard_unverified_claim=self.generation._guard_unverified_claim,
            anti_collapse_prefix_retry=self.generation._anti_collapse_prefix_retry,
        )
        self.effects = TurnEffects(
            resolve_scope=self.character_state.reality_scope,
            is_active_character=self.character_state.is_active_character,
        )


    # ──────────────────────────────────────────────────────────────────────────
    # 步骤 2：组装 prompt
    # ──────────────────────────────────────────────────────────────────────────

    def build_prompt(
        self,
        user_id: str,
        content: str,
        context: dict,
        tool_result: str | None = None,
        tags: set[str] | None = None,
        channel: str | None = None,
        char_id: "str | None" = None,
        consume_pending_perception: bool = True,
        tool_result_status: str | None = None,
        tool_result_generated_at: float | None = None,
        tool_call_required: bool = False,
        required_tool_names: list[str] | set[str] | tuple[str, ...] = (),
        hardware_jobs_text: str | None = None,
        reply_context: dict | None = None,
        turn_context_texts: list[str] | tuple[str, ...] | None = None,
    ) -> tuple[list[dict], dict]:
        """
        调用 prompt_builder 组装完整消息列表。
        根据 chat.mode 在 system prompt 末尾追加风格提示。
        author_note_extra 用完后立即清空（只影响本轮）。

        char_id: 如果传入，使用该值作为 _char_id，跳过 character_state.refresh()。
          入口处已做一次性 scope freeze 时必须传入（N1）。
        """
        if char_id is not None:
            _char_id = char_id
        else:
            self.character_state.refresh()
            _char_id = self.character_state.current_character_id()
        from core import prompt_builder
        from core.reality_clock import current_time
        _current_time = current_time()

        from core.tag_rules import get_tags
        _tags = tags if tags is not None else get_tags(content)
        # 批次 01（§5.4）：调用方未显式给标签时，并入 reality_context
        # 已合并的引用/主线标签，避免上一轮主题层因本轮未命中而消失；
        # 当前消息标签始终保留（并集，当前消息优先级体现在来源记录）。
        if tags is None and context.get("merged_tags"):
            _tags = set(context["merged_tags"]) | set(_tags)

        _perception = ""
        _pending_paths: list[str] = []
        if consume_pending_perception:
            _pending, _pending_paths = _pending_perception.read_and_mark()
            if _pending:
                _perception = _pending.strip()

        # 跨通道接续感知
        if channel and self._last_channel and channel != self._last_channel:
            _switch_hint = "（你感觉她像是换了个地方继续跟你说话，但这还是同一段对话的延续。）"
            _perception = (_perception + "；" + _switch_hint) if _perception else _switch_hint
        if channel:
            self._last_channel = channel

        scoped_character = context.get("_scoped_character", self.character_state.character)
        scoped_author_note = self.character_state.author_note_extra if self.character_state.is_active_character(_char_id) else ""
        from core.prompt_context import PromptContext
        from dataclasses import replace

        prompt_context = PromptContext(
            character=scoped_character,
            user_id=user_id,
            user_message=content,
            history=context["history"],
            relation=context["relation"],
            profile=context["profile"],
            group_context=context["group_context"],
            user_identity_text=context["user_identity_text"],
            user_facts_text=context.get("user_facts_text", ""),
            fact_text=context.get("fact_text", ""),
            event_search_result=context["event_search_result"],
            lore_entries=context["lore_entries"],
            character_reference_notes=context.get("character_reference_notes"),
            tool_result=tool_result,
            perception_block=_perception,
            author_note_extra=scoped_author_note,
            current_time=_current_time,
            reminders=context.get("reminders", []),
            diary_context=context.get("diary_context", ""),
            episodic_result=context.get("episodic_result", ""),
            episodic_fallback_result=context.get("episodic_fallback_result", ""),
            episodic_top_bucket=context.get("episodic_top_bucket", ""),
            relationship_span_text=context.get("relationship_span_text", ""),
            memory_dossier_context=context.get("memory_dossier_context", ""),
            mid_term_context=context.get("mid_term", ""),
            thread_anchor_text=context.get("thread_anchor_text", ""),
            reading_continuation=context.get("reading_continuation", ""),
            turn_interpretation=context.get("turn_interpretation"),
            assembly_rejected=context.get("assembly_rejected"),
            typed_evidence=context.get("typed_evidence"),
            tags=_tags,
            dream_impression_text=context.get("dream_impression_text", ""),
            coplay_context_text=context.get("coplay_context_text", ""),
            coplay_residue_text=context.get("coplay_residue_text", ""),
            coplay_recall_text=context.get("coplay_recall_text", ""),
            char_id=_char_id,
            stage_presence=context.get("stage_presence", ""),
            stage_transcript=context.get("stage_transcript", ""),
            stage_transcript_private=context.get("stage_transcript_private", False),
            suppress_emotional_recall=context.get("suppress_emotional_recall", False),
            web_recall_result=context.get("web_recall_result", ""),
            web_recall_hits=context.get("web_recall_hits", []),
            action_trace_entries=context.get("action_trace_entries", []),
            tool_result_status=tool_result_status,
            tool_result_generated_at=tool_result_generated_at,
            tool_call_required=tool_call_required,
            required_tool_names=required_tool_names,
            reply_context=reply_context,
            turn_context_texts=list(turn_context_texts or ()),
            curator_context=context.get("curator_context"),
            voice_private=channel in {"desktop", "mobile"} and not (
                context.get("stage_presence") or context.get("stage_transcript") or context.get("is_group")),
        )
        _hardware_jobs_for_prompt = context.get("hardware_jobs_text", "") if hardware_jobs_text is None else hardware_jobs_text
        from core.tool_result_pins import reset_projection
        reset_projection(user_id, _char_id)
        if (channel in {'qq', 'wechat', 'desktop', 'mobile'} and context.get('_continuity_private')
                and not context.get('stage_presence') and not context.get('stage_transcript')):
            from core.context_continuity import messages as continuity_messages
            prompt_context = replace(prompt_context, continuity_messages=continuity_messages(user_id, _char_id))
        if _hardware_jobs_for_prompt:
            prompt_context = replace(prompt_context, hardware_jobs_text=_hardware_jobs_for_prompt)
        try:
            from core.character_self import load_agent_md_snapshot
            prompt_context = replace(prompt_context, self_agent_md_snapshot=load_agent_md_snapshot(user_id, _char_id))
        except Exception:
            pass
        messages, debug_info = prompt_builder.build_from_context(prompt_context)
        # Freeze the result after ablation, pruning and section grouping.
        curator = context.get("curator_context") or {}
        hint = curator.get("rumination_cues_text")
        context["_shown_cues"] = tuple(curator.get("rumination_cue_ids") or ()) if hint and any(
            hint in str(message.get("content") or "") for message in messages
        ) else ()
        impression = context.get("dream_impression_text")
        context["_dream_injected"] = bool(impression and any(
            impression in str(message.get("content") or "") for message in messages
        ))
        if self.character_state.is_active_character(_char_id):
            self.character_state.author_note_extra = ""
        debug_info["pending_paths"] = _pending_paths

        try:
            from core.observe.prompt_capture import capture as _capture_prompt
            _capture_prompt(user_id, messages, debug_info)
        except Exception:
            pass

        try:
            from core.state_composer import record_shadow_packet as _record_state_packet
            _record_state_packet(user_id, _char_id, context, messages, debug_info, query=content)
        except Exception:
            pass

        return messages, debug_info

    def build_from_context(self, ctx) -> tuple[list[dict], dict]:
        """以 PromptContext 直接组装 prompt（拆分工单 Phase 2 新增入口）。

        与 build_prompt 共用 core.prompt_builder 的同一条组装路径，
        只是入参已由调用方打包为 PromptContext；不做 context 抓取、
        capture 与 shadow 记录。现有调用行为不变。
        """
        from core import prompt_builder

        result = prompt_builder.build_from_context(ctx)
        return result.messages, result.debug_info

    # ──────────────────────────────────────────────────────────────────────────
    # 步骤 3：调用 LLM（含重试）
    # ──────────────────────────────────────────────────────────────────────────
