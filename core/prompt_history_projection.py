"""Project stored history once; timestamps and event keys stay internal."""

from core.memory.source_policy import HISTORY_EXCLUSIONS


def recent_message_times(messages):
    """Label only the tail of a private legacy turn, without changing stored text."""
    from core.reality_clock import evidence_time

    result = list(messages)
    tail = [i for i, row in enumerate(result)
            if row.get("_layer") == "9_history" and row.get("role") in {"user", "assistant"}]
    # A shared batch timestamp across several turns carries no timing
    # information within that batch. Keep the original date boundary.
    tail = tail[-12:]
    turns = {result[i].get("_turn_id") for i in tail} - {None}
    if len(turns) > 1 and len({result[i].get("_history_ts") for i in tail
                               if isinstance(result[i].get("_history_ts"), (float, int))}) == 1:
        return result
    for i in tail:
        row = result[i]
        moment = evidence_time(row.get("_history_ts"))
        text = row.get("content")
        if not moment or not isinstance(text, str) or not text:
            continue
        if row.get("_added_day"):
            text = text.removeprefix(f"[{row.get('_history_day')}] ")
        result[i] = dict(row, content=f"[{moment:%Y-%m-%d %H:%M}] {text}")
    return result


def history_messages(_history_for_prompt):
    from core.reality_clock import chat_time, evidence_time
    _day = chat_time().date()
    for _hm in _history_for_prompt:
        # 防御性：trigger_stub（系统触发锚点，含内部 trigger_name 明文）绝不投影进 prompt。
        # 主过滤在 short_term.load_for_prompt，此处为第二道闸，挡住其他历史来源。
        if _hm.get("_source") in HISTORY_EXCLUSIONS:
            continue
        # short_term 持久化 speaker_id/timestamp/turn_id；当前单聊 prompt 只投影
        # OpenAI 标准字段。Stage 会在 P2 用独立 transcript renderer 展示发言人。
        # _raw_content（若有）只供 pipeline 侧输出校验重试复原原始文本，同为内部字段一并投影。
        _hm_content = _hm.get("content", "")
        # 历史轮次的引用以结构化 sidecar 随 short_term 条目保存，渲染时才
        # 拼成文本投影；content 本身恒为纯净正文，不落任何引用护栏。
        if _hm.get("role", "user") == "user" and isinstance(_hm.get("reply_to"), dict):
            try:
                from core.reply_context import render_reply_context as _render_history_reply
                from core.reply_focus import in_recent_history
                _reply_rendered = _render_history_reply(_hm['reply_to'],
                    in_recent_history=in_recent_history(_hm['reply_to'], _history_for_prompt))
                if _reply_rendered:
                    _hm_content = _reply_rendered + "\n" + _hm_content
            except Exception:
                pass
        if _hm.get("_image_marker") and _hm.get("role") == "user":
            marker = "[历史附件·可用 reread_image 回看：" + _hm["_image_marker"] + "]"
            _hm_content = marker + (" " + _hm_content if _hm_content else "")
        # Mark day boundaries in the projection only. No turn-by-turn time boilerplate.
        moment = evidence_time(_hm.get("timestamp"))
        added_day = bool(moment and moment.date() != _day)
        if added_day:
            _day = moment.date()
            _hm_content = f"[{_day}] " + _hm_content
        _hm_out = {
            "role": _hm.get("role", "user"), "content": _hm_content, "_layer": "9_history",
            "_history_day": str(moment.date()) if moment else None, "_history_ts": _hm.get("timestamp"), "_added_day": added_day,
            "_event_key": _hm.get("event_id") or _hm.get("message_id"),
        }
        if isinstance(_hm.get("reply_to"), dict) and _hm_out["role"] == "user":
            _hm_out["_quoted_event"] = _hm["reply_to"].get("message_id")
        if "_raw_content" in _hm:
            _hm_out["_raw_content"] = _hm["_raw_content"]
        if _hm.get('_turn_id'):
            _hm_out['_turn_id'] = _hm['_turn_id']
        yield _hm_out
