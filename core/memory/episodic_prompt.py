import json
import logging
import math
import re
import time
import uuid
from datetime import datetime
from pathlib import Path

from core.memory.scope import MemoryScope, require_character_id
from core.memory.path_resolver import resolve_path
from core.sandbox import safe_user_id
from core.safe_write import safe_write_json
from core.llm_output_validator import record_failure
from core.data_paths import DEFAULT_CHAR_ID

logger = logging.getLogger(__name__)

_OUTCOME_ZH = {
    "repaired": "已和好",
    "clarified": "已说清楚",
    "unresolved": "尚未解决",
    "paused": "暂时搁置",
}


def format_for_prompt(
    memories: list,
    char_name: str = None,
    current_emotion: str = "neutral",
    user_pronoun: str = "她",
) -> str:
    """把情景记忆列表格式化成prompt注入文本，带时间锚点和情绪染色。"""
    if char_name is None:
        from core.config_loader import _char_name
        char_name = _char_name()
    if not memories:
        return ""

    now = time.time()
    lines = [f"{char_name}脑海里浮现的片段："]

    for mem in memories:
        summary = mem.get("narrative_summary") or mem.get("summary", "")
        if not summary:
            continue
        summary = summary.replace("用户", user_pronoun)
        refs = [ref for ref in mem.get("source_refs", [])
                if isinstance(ref, str) and ref.startswith("activity:") and len(ref) <= 256]
        if refs:
            summary += "（原记录：" + "、".join(refs[:3]) + "；可用 query_activity_records 回读）"

        # P0-3: 用 occurred_at（事件真实时刻）渲染时间锚；旧数据回退 timestamp
        anchor_ts = mem.get("occurred_at")
        if not isinstance(anchor_ts, (int, float)):
            anchor_ts = mem.get("timestamp", now)
        elapsed = max(0.0, now - anchor_ts)
        days = elapsed / 86400
        local_now = datetime.fromtimestamp(now)
        local_then = datetime.fromtimestamp(anchor_ts)
        is_past = mem.get("temporal_ref") == "past"

        if is_past:
            # 回顾型：禁用刚刚/几小时前/今天，只给粗粒度
            if days < 1:
                time_str = "之前"
            elif days < 3:
                time_str = "前几天"
            elif days < 7:
                time_str = "上周"
            elif days < 30:
                time_str = f"大约{int(days)}天前"
            else:
                time_str = f"{int(days // 30)}个月前"
        else:
            if elapsed < 3600:
                time_str = "刚刚"
            elif elapsed < 6 * 3600:
                time_str = "几小时前"
            elif local_then.date() == local_now.date():
                time_str = "今天上午" if local_then.hour < 12 else "今天早些时候"
            elif days < 3:
                time_str = "前几天"
            elif days < 7:
                time_str = "上周"
            elif days < 30:
                time_str = f"大约{int(days)}天前"
            else:
                time_str = f"{int(days // 30)}个月前"

        texture = mem.get("emotion_texture", "")
        arc = mem.get("emotion_arc", "")
        if texture:
            feeling_str = f"，{texture}" if current_emotion not in ("sad", "gentle") else f"——{texture}"
        else:
            feeling_str = ""

        arc_str = f"（{arc}）" if arc else ""
        status = mem.get("status", "open")
        expires_at = mem.get("expires_at")
        is_elapsed = status == "elapsed" or (
            isinstance(expires_at, (int, float)) and now > expires_at
        )
        if status == "resolved":
            resolved_str = "（这件事已经结束了）"
        elif is_elapsed:
            summary = _render_elapsed_summary(summary)
            resolved_str = "（那时说要做的事应该已经发生了）"
        else:
            resolved_str = ""

        if mem.get("episode_kind") == "conflict" and mem.get("outcome") in _OUTCOME_ZH:
            note = (mem.get("repair_note") or "").strip()
            summary = (
                f"{summary} → 后来：{note}（{_OUTCOME_ZH[mem['outcome']]}）"
                if note else f"{summary}（{_OUTCOME_ZH[mem['outcome']]}）"
            )

        core_mark = "【重要】" if mem.get("is_core") else ""
        from core.memory.prompt_sources import evidence_hint
        sources = evidence_hint(mem.get("source_event_ids"))
        lines.append(f"- {core_mark}{time_str}，{summary}{resolved_str}{feeling_str}{arc_str}{sources}")

    return "\n".join(lines)


def _render_elapsed_summary(summary: str) -> str:
    """Replace relative future anchors only in prompt rendering, preserving stored facts."""
    rendered = re.sub(r"(?:明天|后天|\d{1,3}\s*天后)", "那天", summary)
    return re.sub(r"(?:这周|本周|下周)?周末|下周[一二三四五六日天]", "那天", rendered)
