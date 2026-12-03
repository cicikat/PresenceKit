"""
Prompt 构建模块（薄协调入口 + 兼容层）

分层顺序组装完整的消息列表；每一层都有清晰的注释说明其来源和作用。
三大巨型模块拆分工单 Phase 2 起，组装实现按职责拆分到：
- core/prompt_context.py    —— PromptContext / PromptLayer / KNOWN_LAYERS / 结果与组装状态
- core/prompt_persona.py    —— 人设、系统、Author's Note 层与 jailbreak/style/mes_example 解析
- core/prompt_memory_layers.py —— 群聊、画像、记忆召回、历史层
- core/prompt_signal_layers.py —— 健康/感知信号、梦境余韵、陪玩、工具层
本模块保留 build() 完整原签名与全部既有被引符号的 re-export，
外部导入与测试 monkeypatch 目标不变。
"""

from core.prompt_language import text as _pt, choose as _pc

import logging
import re

from core.character_loader import Character
from core.error_handler import log_error
from core.prompt_ablation import ALWAYS_ON
from core.data_paths import DEFAULT_CHAR_ID
from core.prompt_budget import HARD_LIMIT, SOFT_LIMIT, TRIM_TARGET, apply_budget
from core.prompt_sections import (
    _dedupe_filler_prefix_history,
    _project_inner_diary_excerpt,
    _recent_openings,
    _split_inner_diary_layers,
    character_description,
)
from core.prompt_context import (
    KNOWN_LAYERS,
    PromptAssembly,
    PromptBuildResult,
    PromptContext,
    PromptLayer,
)
from core.prompt_persona import (
    _load_jailbreak,
    _load_style_hint,
    _parse_mes_example,
    build_author_note,
    build_mes_example_layer,
    build_persona_head,
)
from core.prompt_memory_layers import (
    build_context_layers,
    build_history_layers,
    build_profile_layers,
    build_recall_layers,
    build_storyline_layer,
)
from core.prompt_signal_layers import (
    _AG_TONE_DESC,
    _WATCH_FRESH_DAYS,
    _WATCH_TRIGGERS,
    _format_afterglow_soft_hint,
    _format_dream_afterglow_detail,
    _format_realtime_awareness,
    _watch_segment_is_fresh,
    build_afterglow_layers,
    build_coplay_layers,
    build_health_layers,
    build_tool_layers,
)

logger = logging.getLogger(__name__)
_prompt_logger = logging.getLogger("prompt_builder.token")


def build(
    character: Character,
    user_id: str,
    user_message: str,
    history: list[dict],
    relation: dict,
    profile: dict,
    group_context: list[dict],
    user_identity_text: str = "",
    event_search_result: str = "",
    lore_entries: list[str] = None,
    tool_result: str | None = None,
    perception_block: str = "",
    author_note_extra: str = "",
    current_time: str = "",
    reminders: list = None,
    diary_context: str = "",
    episodic_result: str = "",
    episodic_fallback_result: str = "",
    episodic_top_bucket: str = "",
    relationship_span_text: str = "",
    memory_dossier_context: str = "",
    mid_term_context: str = "",
    tags: set[str] | None = None,
    dream_impression_text: str = "",
    char_id: str = DEFAULT_CHAR_ID,
    user_facts_text: str = "",
    stage_presence: str = "",
    stage_transcript: str = "",
    stage_transcript_private: bool = False,
    suppress_emotional_recall: bool = False,
    web_recall_result: str = "",
    web_recall_hits: list | None = None,
    action_trace_entries: list[dict] | None = None,
    coplay_context_text: str = "",
    coplay_residue_text: str = "",
    coplay_recall_text: str = "",
    tool_result_status: str | None = None,
    tool_result_generated_at: float | None = None,
    tool_call_required: bool = False,
    required_tool_names: list[str] | set[str] | tuple[str, ...] = (),
    hardware_jobs_text: str = "",
    continuity_messages: list[dict] | None = None,
    self_agent_md_snapshot: dict | None = None,
    reply_context: dict | None = None,
    turn_context_texts: list[str] | tuple[str, ...] | None = None,
) -> tuple[list[dict], dict]:
    """
    组装完整的 prompt 消息列表

    返回 OpenAI 格式的消息列表，直接传给 llm_client.chat()

    参数说明：
        character:           当前角色卡
        user_id:             用户QQ号
        user_message:        本轮用户消息内容
        history:             短期对话历史 [{role, content}, ...]
        relation:            user_relation.get_relation() 的返回值
        profile:             user_profile.load() 的返回值
        group_context:       group_context.get_recent() 的返回值
        user_identity_text:  user_identity.format_for_prompt() 的返回值（用户稳定行为模式）
        event_search_result: event_log.search() 的返回值（相关往事摘要）
        lore_entries:        lore_engine.match() 的返回值
        tool_result:         本轮工具执行结果（有则注入）
        action_trace_entries: action_trace.recent() 返回的最近工具动作痕迹（层 10.5，跨轮回忆）
        hardware_jobs_text: 当前硬件后台任务的系统计算状态（只读）
        author_note_extra:   consistency_check 发现问题时的纠偏提示
    """
    result = build_from_context(PromptContext(
        character=character,
        user_id=user_id,
        user_message=user_message,
        history=history,
        relation=relation,
        profile=profile,
        group_context=group_context,
        user_identity_text=user_identity_text,
        event_search_result=event_search_result,
        lore_entries=[] if lore_entries is None else lore_entries,
        tool_result=tool_result,
        perception_block=perception_block,
        author_note_extra=author_note_extra,
        current_time=current_time,
        reminders=reminders,
        diary_context=diary_context,
        episodic_result=episodic_result,
        episodic_fallback_result=episodic_fallback_result,
        episodic_top_bucket=episodic_top_bucket,
        relationship_span_text=relationship_span_text,
        memory_dossier_context=memory_dossier_context,
        mid_term_context=mid_term_context,
        tags=tags,
        dream_impression_text=dream_impression_text,
        char_id=char_id,
        user_facts_text=user_facts_text,
        stage_presence=stage_presence,
        stage_transcript=stage_transcript,
        stage_transcript_private=stage_transcript_private,
        suppress_emotional_recall=suppress_emotional_recall,
        web_recall_result=web_recall_result,
        web_recall_hits=web_recall_hits,
        action_trace_entries=action_trace_entries,
        coplay_context_text=coplay_context_text,
        coplay_residue_text=coplay_residue_text,
        coplay_recall_text=coplay_recall_text,
        tool_result_status=tool_result_status,
        tool_result_generated_at=tool_result_generated_at,
        tool_call_required=tool_call_required,
        required_tool_names=required_tool_names,
        hardware_jobs_text=hardware_jobs_text,
        continuity_messages=continuity_messages,
        self_agent_md_snapshot=self_agent_md_snapshot,
        reply_context=reply_context,
        turn_context_texts=turn_context_texts,
    ))
    return result.messages, result.debug_info



def build_from_context(ctx: PromptContext) -> PromptBuildResult:
    """以 PromptContext 为输入组装 prompt，返回结构化结果。

    与 build() 共用同一条组装路径；build() 只是把散落参数打包为
    PromptContext 后转发到这里。组装顺序与拆分前 build() 逐层一致。
    """
    character = ctx.character
    user_id = ctx.user_id
    user_message = ctx.user_message
    history = ctx.history
    lore_entries = ctx.lore_entries
    tags = ctx.tags
    char_id = ctx.char_id
    continuity_messages = ctx.continuity_messages
    if lore_entries is None:
        lore_entries = []
    _tags: set[str] = tags or set()
    messages: list[dict] = []
    from core.config_loader import get_user_display_name
    from core.memory.user_facts import get_user_pronoun
    user_pronoun = _pc(get_user_pronoun(user_id, char_id=char_id), 'the user')
    user_name = get_user_display_name() or user_pronoun

    # 层级消融开关（CC 任务 23 · B）：一次性读取，B3 统一过滤点复用同一结果。
    from core.prompt_ablation import get_state as _ablation_state
    _ab = _ablation_state()

    # 预计算本轮消息间隔（基于 short_term history timestamp，问题3用）
    from core.presence import (
        get_gap_from_history as _get_gap,
        format_gap_text as _fmt_gap,
        _LAST_SEEN_MIN_SECS,
        _GAP_HINT_MIN_SECS,
    )
    _msg_gap_secs: float | None = _get_gap(history)

    # S2 检测：近场 assistant 回复是否连续以同一前缀开头（问题7）。
    # 只检测一次，供层9历史投影去同质 (a) 与层11软提示文案 (b) 复用同一份结果。
    _s2_prefix: str | None = None
    try:
        from core.memory.short_term import detect_reply_homogeneity_prefix as _detect_s2_prefix
        _s2_prefix = _detect_s2_prefix(history)
    except Exception:
        _s2_prefix = None

    state = PromptAssembly(
        ctx=ctx,
        messages=messages,
        tags=_tags,
        user_name=user_name,
        user_pronoun=user_pronoun,
        ablation=_ab,
        msg_gap_secs=_msg_gap_secs,
        s2_prefix=_s2_prefix,
        load_jailbreak=_load_jailbreak,
        load_style_hint=_load_style_hint,
        format_realtime_awareness=_format_realtime_awareness,
        format_afterglow_soft_hint=_format_afterglow_soft_hint,
    )
    build_persona_head(state)
    build_health_layers(state)
    build_context_layers(state)
    build_profile_layers(state)
    build_recall_layers(state)
    build_afterglow_layers(state)
    build_storyline_layer(state)
    build_coplay_layers(state)
    build_mes_example_layer(state)
    build_history_layers(state)
    build_tool_layers(state)
    build_author_note(state)
    messages = state.messages

    # ─────────────────────────────────────────────────────────────────────────
    # 层 12：用户当前消息（最后一层）
    # 大间隔（>10分钟）时先注入时间提示，帮助模型感知消息时效性
    # ─────────────────────────────────────────────────────────────────────────
    messages.extend(continuity_messages or [])
    if _msg_gap_secs is not None and _msg_gap_secs >= _GAP_HINT_MIN_SECS:
        messages.append({
            "role": "system",
            "content": (_pt('<时间提示>距上一条消息已过去') + f'{_fmt_gap(_msg_gap_secs)}' + _pt('</时间提示>')),
            "_layer": "12_time_hint",
        })
    # ─────────────────────────────────────────────────────────────────────────
    # 层 12_turn_context：本轮结构化上下文（引用回复核验渲染、媒体观察、
    # 上传摘录、ASR 护栏等非用户正文内容）。只活在本层，绝不拼进
    # 12_user_message，也绝不落盘为用户正文。
    # ─────────────────────────────────────────────────────────────────────────
    if ctx.reply_context:
        try:
            from core.reply_context import render_reply_context as _render_turn_reply
            _reply_rendered = _render_turn_reply(ctx.reply_context)
            if _reply_rendered:
                messages.append({
                    "role": "system",
                    "content": _reply_rendered,
                    "_layer": "12_turn_context",
                })
        except Exception:
            pass
    for _turn_context_text in (ctx.turn_context_texts or ()):
        if isinstance(_turn_context_text, str) and _turn_context_text.strip():
            messages.append({
                "role": "system",
                "content": _turn_context_text,
                "_layer": "12_turn_context",
            })
    messages.append({
        "role": "user",
        "content": user_message,
        "_layer": "12_user_message",
    })

    # ─────────────────────────────────────────────────────────────────────────
    # 层级消融开关（CC 任务 23 · B3）：组装完成后、token 估算与裁剪之前统一过滤。
    # 只过滤注入，检索层（fetch_context）不受影响——已在任务决策中确认。
    # ─────────────────────────────────────────────────────────────────────────
    _ablated_layers: list[str] = []
    if _ab["disabled_layers"]:
        _keep = []
        for _m in messages:
            _lyr = _m.get("_layer", "")
            if _lyr in _ab["disabled_layers"] and _lyr not in ALWAYS_ON:
                _ablated_layers.append(_lyr)
            else:
                _keep.append(_m)
        messages = _keep

    # ─────────────────────────────────────────────────────────────────────────
    # 定界标签配平检查（轻量 integrity，不配平打 WARNING）
    # 仅检查 content 以 < 非斜线开头的层（已包裹的外部内容层），防止漏闭合。
    # ─────────────────────────────────────────────────────────────────────────
    import re as _re_ic
    for _ic_m in messages:
        _ic_c = _ic_m.get("content", "")
        # 只检查 content 里同时含有开标签和对应闭标签的消息（单独 <tag> 占一条消息的框架标记跳过）
        if "</" not in _ic_c:
            continue
        _ic_mo = _re_ic.match(r'^<([^/>\s"]+)', _ic_c)
        if _ic_mo:
            _ic_tag = _ic_mo.group(1)
            if not _ic_c.rstrip().endswith(f"</{_ic_tag}>"):
                _prompt_logger.warning(
                    "[prompt_integrity] layer=%s tag=<%s> not closed",
                    _ic_m.get("_layer", "?"), _ic_tag,
                )

    # ─────────────────────────────────────────────────────────────────────────
    # token 估算警戒 + 强制裁剪
    # 估算基于字符数（1 token ≈ 1.5~2 汉字，此处保守用字符数做硬上限）
    # ─────────────────────────────────────────────────────────────────────────
    # Every final message carries a uniform observation envelope.  Builders that
    # know their selection details supply richer _provenance above; legacy
    # layers retain the established always-mode default.  This metadata stays
    # internal and is stripped at the LLM API boundary.
    for _meta_message in messages:
        _meta_message.setdefault("_provenance", {"mode": "always"})
        _meta_message["_estimated_tokens"] = round(
            len(_meta_message.get("content", "")) / 1.7, 1
        )

    budget = apply_budget(messages)
    if budget.original_chars > HARD_LIMIT:
        _prompt_logger.warning(f"[prompt] token估算超硬上限: {budget.original_chars}，触发层裁剪")
        if budget.removed_layers:
            _prompt_logger.info(f"[prompt] 裁剪层：{budget.removed_layers}，裁剪后估算：{budget.final_chars}")
        if budget.final_chars > TRIM_TARGET:
            _prompt_logger.warning(
                "[prompt] 裁完仍超预算: %d，全部可裁层已丢弃，无法继续压缩",
                budget.final_chars,
            )
    elif budget.original_chars > SOFT_LIMIT:
        _prompt_logger.warning(f"[prompt] token估算超软警戒: {budget.original_chars}")

    messages = budget.messages
    for _meta_message in messages:
        _meta_message["_estimated_tokens"] = round(len(_meta_message["content"]) / 1.7, 1)

    import logging
    _tlog = logging.getLogger("prompt_builder.debug")
    for m in messages:
        layer = m.get("_layer", "unknown")
        size = len(m.get("content", ""))
        if size > 200:
            _tlog.info(f"[layer_size] {layer}: {size} chars")
            
    _debug_info = {
        "layers_activated": [
            m.get("_report_layer") or m.get("_layer", "unknown") for m in messages
        ],
        "layers_before_trim": budget.original_layers,
        "token_estimate": budget.final_chars,
        # token_estimate is a historical character-count field used by the
        # trimmer thresholds.  Keep it compatible, and expose unambiguous
        # character/token estimates for the observability surface.
        "char_estimate": budget.final_chars,
        "estimated_tokens": round(budget.final_chars / 1.7, 1),
        "tags": list(_tags),
        "removed_layers": budget.removed_layers,
        "ablated_layers": _ablated_layers,
    }
    return PromptBuildResult(messages=messages, debug_info=_debug_info)
