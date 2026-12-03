"""Recall the most recent followable topic from event_log."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from core import character_context
from core.error_handler import log_error
from core.memory.recall_recency import (
    CROSS_SOURCE_RELAX,
    FULL_RECOVER_SECONDS,
    MIN_FRESHNESS,
    RECALL_EVALUATION_WINDOW_SECONDS,
    RECALL_REFOLLOW_WINDOW_SECONDS,
    REPEAT_K,
    TOPIC_REFOLLOW_WINDOW_SECONDS,
    RECENT_TOPICS_MAX as MAX_RECENT_TOPICS,
    compute_topic_freshness,
    is_memory_recall_evaluated,
    is_recently_followed,
    is_recently_recalled,
    load_evaluated_memories,
    load_followed_topics,
    load_followed_topics_shadow,
    load_recalled_memories,
    load_recalled_memories_shadow,
    mark_memory_recall_evaluated,
    mark_memory_recalled,
    mark_memory_recalled_shadow,
    mark_recent_topic,
    mark_topic_followed,
    mark_topic_followed_shadow,
)


# TODO(policy.yaml): move the lookback window into scheduler policy.
RECENT_EVENT_LOG_DAYS = 3

# TODO(policy.yaml): move topic-level refollow suppression into scheduler policy.

# TODO(policy.yaml): move filler memory-level refollow suppression into scheduler policy.

# Autonomy evaluations use the same durable scheduler ledger as successful
# recalls, but keep a separate stage so a silent decision is not reported as a
# user-visible recollection.

# recent_topics soft-downweight parameters (Phase 1)

_USER_PREFIX = "**用户**："
_DATE_RE = re.compile(r"^#\s*(\d{4}-\d{2}-\d{2})\s*$")
_TIME_RE = re.compile(r"^##\s*(\d{2}:\d{2})\s*$")
_SPEAKER_RE = re.compile(r"^\*\*(.+?)\*\*：(.*)$")
_PUNCT_RE = re.compile(r"[\s\t\r\n，。！？!?、,.；;：:\"'“”‘’（）()\[\]【】<>《》…—-]+")
_FILLER_RE = re.compile(r"^(我|她|你|嗯|啊|唔|那个|就是|不是|然后|所以|但是|可是)+")

_FOLLOWABLE_HINTS = (
    "最近",
    "今天",
    "明天",
    "后天",
    "之后",
    "以后",
    "未来",
    "后来",
    "还没",
    "没定",
    "进展",
    "计划",
    "准备",
    "打算",
    "正在",
    "想",
    "要",
    "会",
    "等",
    "继续",
    "实习",
    "作业",
    "考试",
    "项目",
    "功能",
    "权限",
    "部署",
    "测试",
    "修",
    "写",
    "申请",
    "面试",
    "毕业",
)

_LOW_SIGNAL_PHRASES = (
    "不许再带动作描写",
    "只允许输出对话",
)


@dataclass(frozen=True)
class LastMentionedTopic:
    topic: str
    topic_key: str
    context: str
    user_text: str
    assistant_text: str
    mentioned_at: str
    age_seconds: float
    score: float


@dataclass(frozen=True)
class _Turn:
    date: str
    time_text: str
    ts: float
    order: int
    user_text: str
    assistant_text: str
    raw: str


def recall_last_mentioned(
    user_id: str,
    *,
    now: datetime | None = None,
    days: int = RECENT_EVENT_LOG_DAYS,
    dry_run: bool = False,
    char_id: str | None = None,
) -> LastMentionedTopic | None:
    """Return the best last-mentioned event_log topic, ranked by recency × freshness.

    char_id 未传时尝试读 active_prompt_assets.json；仍无则返回 None（不 fallback yexuan）。
    """
    resolved = char_id or character_context.selected_character_id_or_none()
    if not resolved:
        return None

    from core.character_name_provider import get_char_name
    char_name = get_char_name(resolved)

    now_dt = now or datetime.now()
    text = _read_recent_event_log(user_id, days=days, now=now_dt, char_id=resolved)
    if not text.strip():
        return None

    candidates = [
        topic
        for turn in _parse_event_log_turns(text)
        if (topic := _topic_from_turn(turn, now_dt, char_name)) is not None
    ]
    ordered = _rank_last_mentioned_candidates(candidates, now=now_dt, dry_run=dry_run)
    return ordered[0] if ordered else None












































def topic_key_for(topic: str) -> str:
    normalized = _PUNCT_RE.sub("", topic.strip().lower())
    normalized = _FILLER_RE.sub("", normalized)
    return normalized[:40]


def _rank_last_mentioned_candidates(
    candidates: list[LastMentionedTopic],
    *,
    now: datetime | None = None,
    dry_run: bool = False,
) -> list[LastMentionedTopic]:
    """Rank by recency × topic freshness (descending).

    Recency is the primary signal (newer = higher); topic freshness from
    recent_topics softly demotes topics that were spoken recently without
    fully excluding them. Specificity is not factored here to preserve
    the expected time-ordering when no recent_topics are marked.
    """
    if not candidates:
        return []
    now_dt = now or datetime.now()
    _ref = float(RECENT_EVENT_LOG_DAYS * 24 * 3600)

    def _weighted(item: LastMentionedTopic) -> float:
        recency = 1.0 - min(item.age_seconds / _ref, 1.0)
        freshness = compute_topic_freshness(item.topic_key, "followup", now=now_dt, dry_run=dry_run)
        return recency * freshness

    return sorted(candidates, key=_weighted, reverse=True)


def _read_recent_event_log(user_id: str, *, days: int, now: datetime, char_id: str) -> str:
    from core.memory.event_log import _day_file_read

    parts: list[str] = []
    for i in range(days):
        target_day = now - timedelta(days=i)
        path = _day_file_read(user_id, target_day, char_id=char_id)
        try:
            if path.exists():
                text = path.read_text(encoding="utf-8").strip()
                if text:
                    parts.append(f"# {target_day.strftime('%Y-%m-%d')}\n{text}")
        except Exception as e:
            log_error("scheduler.last_mentioned.read_event_log", e)
    parts.reverse()
    return "\n\n".join(parts)


def _parse_event_log_turns(text: str) -> list[_Turn]:
    turns: list[_Turn] = []
    current_date = ""
    current_time = ""
    current_lines: list[str] = []
    order = 0

    def flush() -> None:
        nonlocal order, current_lines
        if not current_lines:
            return
        turn = _turn_from_block(current_date, current_time, order, current_lines)
        order += 1
        current_lines = []
        if turn is not None:
            turns.append(turn)

    for line in text.splitlines():
        date_match = _DATE_RE.match(line)
        if date_match:
            flush()
            current_date = date_match.group(1)
            current_time = ""
            continue
        time_match = _TIME_RE.match(line)
        if time_match:
            flush()
            current_time = time_match.group(1)
            current_lines = [line]
            continue
        current_lines.append(line)
    flush()
    return turns


def _turn_from_block(date_text: str, time_text: str, order: int, lines: list[str]) -> _Turn | None:
    user_parts: list[str] = []
    assistant_parts: list[str] = []
    current_role = ""

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped == "---" or stripped.startswith(">") or _TIME_RE.match(stripped):
            continue
        speaker_match = _SPEAKER_RE.match(stripped)
        if speaker_match:
            speaker, content = speaker_match.groups()
            if speaker == "用户":
                current_role = "user"
                if content.strip():
                    user_parts.append(content.strip())
            else:
                current_role = "assistant"
                if content.strip():
                    assistant_parts.append(content.strip())
            continue
        if current_role == "user":
            user_parts.append(stripped)
        elif current_role == "assistant":
            assistant_parts.append(stripped)

    user_text = "\n".join(user_parts).strip()
    if not user_text:
        return None

    ts = _timestamp_for(date_text, time_text, order)
    return _Turn(
        date=date_text,
        time_text=time_text,
        ts=ts,
        order=order,
        user_text=user_text,
        assistant_text="\n".join(assistant_parts).strip(),
        raw="\n".join(lines).strip(),
    )


def _topic_from_turn(turn: _Turn, now: datetime, char_name: str) -> LastMentionedTopic | None:
    user_text = _clean_text(turn.user_text)
    if not _is_followable_user_text(user_text):
        return None
    topic = _extract_topic(user_text)
    topic_key = topic_key_for(topic)
    if not topic_key:
        return None
    age_seconds = max(0.0, now.timestamp() - turn.ts) if turn.ts > 0 else 0.0
    freshness = 1.0 - min(age_seconds / max(RECENT_EVENT_LOG_DAYS * 24 * 3600, 1), 1.0)
    specificity = min(len(topic_key) / 18, 1.0)
    score = round(max(0.0, min(1.0, 0.45 + freshness * 0.35 + specificity * 0.2)), 3)
    return LastMentionedTopic(
        topic=topic,
        topic_key=topic_key,
        context=_format_context(turn, char_name),
        user_text=user_text,
        assistant_text=_clean_text(turn.assistant_text),
        mentioned_at=f"{turn.date} {turn.time_text}".strip(),
        age_seconds=age_seconds,
        score=score,
    )


def _is_followable_user_text(text: str) -> bool:
    if len(text.strip()) < 6:
        return False
    if any(phrase in text for phrase in _LOW_SIGNAL_PHRASES):
        return False
    if any(hint in text for hint in _FOLLOWABLE_HINTS):
        return True
    return len(text) >= 14 and ("我" in text or "..." in text or "……" in text)


def _extract_topic(text: str) -> str:
    first_clause = re.split(r"[。！？!?；;\n]", text, maxsplit=1)[0].strip()
    first_clause = re.sub(r"^我(未来|最近|今天|明天|后天|之后|以后)?(不是)?(想|要|准备|打算|计划|正在)?", "", first_clause)
    first_clause = first_clause.strip(" ，。！？!?、：:；;…")
    if not first_clause:
        first_clause = text.strip()
    return first_clause[:30]


def _format_context(turn: _Turn, char_name: str) -> str:
    parts = [f"{turn.date} {turn.time_text}".strip(), f"用户：{_clean_text(turn.user_text)}"]
    assistant = _clean_text(turn.assistant_text)
    if assistant:
        parts.append(f"{char_name}：{assistant}")
    return "\n".join(part for part in parts if part)


def _clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _timestamp_for(date_text: str, time_text: str, order: int) -> float:
    try:
        return datetime.strptime(f"{date_text} {time_text}", "%Y-%m-%d %H:%M").timestamp() + order * 0.001
    except ValueError:
        return float(order)
