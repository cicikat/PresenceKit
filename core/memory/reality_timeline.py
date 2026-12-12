"""Compact 7-day Reality timeline projection (P2 Memory Curator).

Zero per-turn LLM calls. Strictly read-only and scoped to one (uid, char_id)
Reality scope. Never mixes dream_echo / web / coplay sources or exposes raw
hidden-state scalar numbers.
"""
from __future__ import annotations

import logging
import math
import time
from datetime import date, datetime, timezone
from typing import Any

from core.memory.scope import MemoryScope
from core.reality_clock import chat_time

logger = logging.getLogger(__name__)

_WEEKDAYS = ("一", "二", "三", "四", "五", "六", "日")
_TIMELINE_DAYS = 7
_DEFAULT_MAX_CHARS = 350


def _fmt_md_wd(dt: date | datetime) -> str:
    return f"{dt:%m-%d}(周{_WEEKDAYS[dt.weekday()]})"


def _parse_seg_date(seg: dict[str, Any]) -> date | None:
    raw = seg.get("date") or seg.get("time") or ""
    if not raw:
        return None
    try:
        return date.fromisoformat(str(raw)[:10])
    except ValueError:
        return None


def _seg_hours(seg: dict[str, Any]) -> float:
    if seg.get("duration_hours") is not None:
        try:
            val = float(seg["duration_hours"])
            return val if math.isfinite(val) and val > 0 else 0.0
        except (TypeError, ValueError):
            return 0.0
    if seg.get("duration_minutes") is not None:
        try:
            val = float(seg["duration_minutes"]) / 60.0
            return val if math.isfinite(val) and val > 0 else 0.0
        except (TypeError, ValueError):
            return 0.0
    return 0.0


def _health_timeline_items(scope: MemoryScope, *, today: date, now_ts: float) -> list[tuple[float, str]]:
    items: list[tuple[float, str]] = []
    try:
        from core.memory.health_state import load as load_health

        health = load_health(scope.uid, char_id=scope.character_id)
    except Exception:
        return items

    last_period = health.get("last_period_date")
    if isinstance(last_period, str) and last_period:
        try:
            days = (today - date.fromisoformat(last_period)).days
            if 0 <= days <= 7:
                items.append((now_ts, f"周期状态：生理期第{days + 1}天"))
            elif 23 <= days <= 33:
                items.append((now_ts, f"周期状态：生理周期第{days + 1}天（临近经期窗口）"))
        except ValueError:
            pass

    recent_sleep: list[tuple[date, float]] = []
    for seg in health.get("sleep_segments") or []:
        if not isinstance(seg, dict):
            continue
        seg_date = _parse_seg_date(seg)
        hours = _seg_hours(seg)
        if seg_date is None or hours <= 0:
            continue
        age_days = (today - seg_date).days
        if 0 <= age_days <= 4:
            recent_sleep.append((seg_date, hours))

    if recent_sleep:
        recent_sleep.sort(key=lambda pair: pair[0])
        latest_date, latest_h = recent_sleep[-1]
        short_nights = sum(1 for _d, h in recent_sleep if h < 6.0)
        ts = datetime.combine(latest_date, datetime.min.time()).timestamp()
        if len(recent_sleep) >= 2 and short_nights >= 2:
            items.append((ts, f"睡眠趋势：近{len(recent_sleep)}天{short_nights}次睡眠不足6h（最近{_fmt_md_wd(latest_date)} {latest_h:.1f}h）"))
        else:
            items.append((ts, f"{_fmt_md_wd(latest_date)} 睡眠{latest_h:.1f}h"))

    return items


def _hidden_state_timeline_items(scope: MemoryScope, *, now_ts: float) -> list[tuple[float, str]]:
    """Extract qualitative-only body/stress signals from user_hidden_state (never raw scalars)."""
    items: list[tuple[float, str]] = []
    try:
        from core.memory.user_hidden_state_store import load_hidden_state

        hs = load_hidden_state(scope.uid, char_id=scope.character_id)
    except Exception:
        return items

    cutoff_ts = now_ts - _TIMELINE_DAYS * 86400

    def _recent_iso(iso_val: str | None) -> bool:
        if not iso_val:
            return False
        try:
            dt = datetime.fromisoformat(str(iso_val))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp() >= cutoff_ts
        except ValueError:
            return False

    cues: list[str] = []
    if _recent_iso(hs.sensitivity.current.last_confirmed_at) and hs.sensitivity.current.value >= 65.0:
        cues.append("体感偏敏感")
    if _recent_iso(hs.touch_need.deficit.last_confirmed_at) and hs.touch_need.deficit.value >= 65.0:
        cues.append("陪伴渴求偏高")
    if _recent_iso(hs.embodied_ease.last_confirmed_at) and hs.embodied_ease.value <= 35.0:
        cues.append("身体状态偏紧绷")
    if cues:
        items.append((now_ts - 1.0, "隐性状态趋势：" + "、".join(cues)))
    return items


def _life_event_timeline_items(scope: MemoryScope, *, now_ts: float) -> list[tuple[float, str]]:
    items: list[tuple[float, str]] = []
    try:
        from core.memory import life_events

        rows = life_events.search_life_events(
            scope, occurred_after=now_ts - _TIMELINE_DAYS * 86400,
            min_importance=3, limit=5, now=now_ts,
        )
        for row in rows:
            ts = float(row.get("occurred_at") or 0)
            if ts <= 0:
                continue
            md = _fmt_md_wd(chat_time(ts))
            summary = str(row.get("summary") or "").strip()[:48]
            if summary:
                items.append((ts, f"{md} {summary}"))
    except Exception:
        pass
    return items


def _episodic_timeline_items(scope: MemoryScope, *, now_ts: float) -> list[tuple[float, str]]:
    items: list[tuple[float, str]] = []
    try:
        from core.memory import episodic_memory, event_query
        from core.memory.source_policy import role_source_allowed

        withdrawn = event_query.recall_withdrawn_turns(scope)
        memories = episodic_memory._load_memories(
            scope.uid, char_id=scope.character_id or "", withdrawn_turns=withdrawn,
        )
        cutoff = now_ts - _TIMELINE_DAYS * 86400
        candidates = []
        needed_ids: set[str] = set()
        for mem in memories:
            if (
                mem.get("invalidated")
                or mem.get("status", "open") != "open"
                or mem.get("unknown_time")
                or mem.get("unknown_source")
                or not role_source_allowed(mem.get("source"))
            ):
                continue
            ts = float(mem.get("occurred_at") or mem.get("timestamp") or 0)
            if ts < cutoff or ts > now_ts + 86400:
                continue
            ev_ids = [eid for eid in (mem.get("source_event_ids") or []) if isinstance(eid, str) and eid]
            if not ev_ids:
                continue
            needed_ids.update(ev_ids)
            candidates.append((ts, mem, ev_ids))
        if not candidates:
            return items
        live = event_query.visible_evidence_ids(scope, needed_ids)
        candidates.sort(key=lambda c: (float(c[1].get("strength") or 0), c[0]), reverse=True)
        for ts, mem, ev_ids in candidates[:4]:
            if not all(eid in live for eid in ev_ids):
                continue
            summary = str(mem.get("narrative_summary") or mem.get("summary") or "").strip()[:48]
            if summary:
                md = _fmt_md_wd(chat_time(ts))
                items.append((ts, f"{md} {summary}"))
    except Exception:
        pass
    return items


def build_reality_timeline(
    scope: MemoryScope,
    *,
    now: float | None = None,
    today: date | None = None,
    max_chars: int = _DEFAULT_MAX_CHARS,
) -> str:
    """Build a bounded (<350 char) 7-day Reality timeline projection."""
    if not isinstance(scope, MemoryScope) or scope.domain != "reality" or not scope.character_id:
        return ""
    now_ts = time.time() if now is None else float(now)
    cur_today = today or chat_time(now_ts).date()
    max_chars = min(600, max(100, int(max_chars)))

    raw_items: list[tuple[float, str]] = []
    raw_items.extend(_health_timeline_items(scope, today=cur_today, now_ts=now_ts))
    raw_items.extend(_hidden_state_timeline_items(scope, now_ts=now_ts))
    raw_items.extend(_life_event_timeline_items(scope, now_ts=now_ts))
    raw_items.extend(_episodic_timeline_items(scope, now_ts=now_ts))

    if not raw_items:
        return ""

    raw_items.sort(key=lambda pair: pair[0], reverse=True)
    lines: list[str] = []
    seen: set[str] = set()
    used = 0
    for _ts, text in raw_items:
        clean = text.strip()
        if not clean or clean in seen:
            continue
        seen.add(clean)
        line = f"- {clean}"
        cost = len(line) + (1 if lines else 0)
        if used + cost > max_chars:
            if not lines:
                lines.append(line[:max_chars])
            break
        lines.append(line)
        used += cost
    return "\n".join(lines)
