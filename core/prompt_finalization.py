"""Final turn layers, ablation, integrity and budget observations."""

import logging
from core.prompt_language import text as _pt
from core.prompt_ablation import ALWAYS_ON
from core.prompt_budget import CHARS_PER_TOKEN, HARD_LIMIT, SOFT_LIMIT, TRIM_TARGET, apply_budget
from core.prompt_context import PromptBuildResult

_prompt_logger = logging.getLogger("prompt_builder.token")


def finalize_prompt(state, *, budget_messages=apply_budget, text=_pt):
    ctx = state.ctx
    messages = state.messages
    continuity_messages = ctx.continuity_messages
    user_message = ctx.user_message
    _msg_gap_secs = state.msg_gap_secs
    _tags = state.tags
    _ab = state.ablation
    from core.presence import format_gap_text as _fmt_gap, _GAP_HINT_MIN_SECS

    # ─────────────────────────────────────────────────────────────────────────
    # 层 12：用户当前消息（最后一层）
    # 大间隔（>10分钟）时先注入时间提示，帮助模型感知消息时效性
    # ─────────────────────────────────────────────────────────────────────────
    messages.extend(continuity_messages or [])
    from core.prompt_turn_guidance import append_turn_guidance
    append_turn_guidance(state)
    if _msg_gap_secs is not None and _msg_gap_secs >= _GAP_HINT_MIN_SECS:
        messages.append({
            "role": "system",
            "content": (text('<时间提示>距上一条消息已过去') + f'{_fmt_gap(_msg_gap_secs)}' + text('</时间提示>')),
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
                    '_reply_context': ctx.reply_context,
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
    # 批次 06（D2）：事实层跨层去重——同一事实行不得被两个事实层重复
    # 注入（§19 禁止项）。保守整行精确去重，保留先出现者，被去重行
    # 记入组装记录。放在消融之后、token 估算之前，预算口径随之更新。
    # ─────────────────────────────────────────────────────────────────────────
    _deduped_fact_lines: list = []
    try:
        from core.prompt_assembly import dedupe_fact_lines
        messages, _deduped_fact_lines = dedupe_fact_lines(messages)
    except Exception:
        _deduped_fact_lines = []

    # Re-render against the selected history after ablation. History is not a
    # droppable budget layer, so these are the messages the model will receive.
    from core.reply_focus import in_recent_history
    from core.reply_context import render_reply_context
    selected_history = [m for m in messages if m.get('_layer') == '9_history']
    for message in messages:
        reply = message.pop('_reply_context', None)
        if reply:
            message["_quoted_target"] = reply
            message['content'] = render_reply_context(reply,
                in_recent_history=in_recent_history(reply, selected_history))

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
            len(_meta_message.get("content", "")) / CHARS_PER_TOKEN, 1
        )

    budget = budget_messages(messages)
    if budget.original_chars > HARD_LIMIT:
        _prompt_logger.warning(f"[prompt] 输入字符数超硬上限: {budget.original_chars}，触发层裁剪")
        if budget.removed_layers:
            _prompt_logger.info(f"[prompt] 裁剪层：{budget.removed_layers}，裁剪后估算：{budget.final_chars}")
        if budget.final_chars > TRIM_TARGET:
            _prompt_logger.warning(
                "[prompt] 裁完仍超预算: %d，全部可裁层已丢弃，无法继续压缩",
                budget.final_chars,
            )
    elif budget.original_chars > SOFT_LIMIT:
        _prompt_logger.warning(f"[prompt] 输入字符数超软警戒: {budget.original_chars}")

    from core.prompt_assembly import isolate_context_data
    messages = isolate_context_data(budget.messages)
    for _meta_message in messages:
        _meta_message["_estimated_tokens"] = round(len(_meta_message["content"]) / CHARS_PER_TOKEN, 1)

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
        "estimated_tokens": round(budget.final_chars / CHARS_PER_TOKEN, 1),
        "tags": list(_tags),
        "removed_layers": budget.removed_layers,
        "ablated_layers": _ablated_layers,
    }
    # 批次 06（D2）：可解释组装记录——最终（裁剪后）每条消息的类别/
    # 来源/理由/Token，未入选候选及原因，跨层去重记录。与 recall_trace
    # 同源衔接（rejected 来自召回诊断），不另建第二套 trace。
    try:
        from core.prompt_assembly import explain_assembly
        _debug_info["assembly"] = explain_assembly(
            messages,
            rejected=getattr(ctx, "assembly_rejected", None),
            deduped=_deduped_fact_lines,
        )
    except Exception:
        _debug_info["assembly"] = {"entries": [], "total_entries": 0,
                                   "totals_by_category": {},
                                   "total_estimated_tokens": 0.0,
                                   "rejected": [],
                                   "deduped_fact_lines": []}
    return PromptBuildResult(messages=messages, debug_info=_debug_info)
