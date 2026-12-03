"""Episode source times, matching and conflict closure helpers."""

import re
import time
from datetime import datetime, timedelta
import logging

logger = logging.getLogger("core.memory.fixation_pipeline")


class _FacadeProxy:
    """惰性门面代理：fixation 家族内部互调一律经 fixation_pipeline 门面解析，
    保证 patch 在门面模块上的符号能穿透到每个子模块调用点（与 handler 转发同一契约）。"""

    def __getattr__(self, name):
        from core.memory import fixation_pipeline
        return getattr(fixation_pipeline, name)


_facade = _FacadeProxy()

from core.memory.fixation_state import _DATE_MDY_RE, _WEEKDAY_BY_CN


_CLOSURE_MATCH_WINDOW_SECONDS = 72 * 3600


_RESOLVED_STRENGTH_FLOOR = 0.2


_REPAIR_LOOKBACK_SECONDS = 72 * 3600

def _parse_turn_ms(turn_id: str) -> float | None:
    """turn_id 形如 {uid}_{ms}；取尾段毫秒→秒。"""
    try:
        return int(str(turn_id).rsplit("_", 1)[1]) / 1000.0
    except (IndexError, ValueError):
        return None




def _derive_occurred_at(to_process: list[dict], fallback: float) -> float:
    """取这批 mid_term 来源 turn 的最早真实时刻；都拿不到则回退（=反思时刻）。"""
    times = []
    for e in to_process:
        ms = _facade._parse_turn_ms(e.get("source_turn_id") or "")
        if ms is not None:
            times.append(ms)
        elif isinstance(e.get("ts"), (int, float)):
            times.append(float(e["ts"]))
    return min(times) if times else fallback




def _batch_occurred_at(to_process: list[dict], fallback: float) -> float:
    """优先读 mid_term entry 的 occurred_at 字段；旧数据无字段时回退 source_turn_id 解析。"""
    times = [e["occurred_at"] for e in to_process if isinstance(e.get("occurred_at"), (int, float))]
    if times:
        return min(times)
    return _facade._derive_occurred_at(to_process, fallback)




def _parse_event_time_hint(event_time_hint: str, *, now: float | None = None) -> float | None:
    """Conservatively parse a small set of Chinese date hints in local time."""
    if not isinstance(event_time_hint, str) or not event_time_hint.strip():
        return None

    hint = event_time_hint.strip()
    base = datetime.fromtimestamp(time.time() if now is None else now)
    target_date = None

    if "后天" in hint:
        target_date = base.date() + timedelta(days=2)
    elif "明天" in hint:
        target_date = base.date() + timedelta(days=1)
    else:
        days_match = re.search(r"(\d{1,3})\s*天后", hint)
        if days_match:
            target_date = base.date() + timedelta(days=int(days_match.group(1)))

    if target_date is None and "下周末" in hint:
        days_until_next_monday = 7 - base.weekday()
        target_date = base.date() + timedelta(days=days_until_next_monday + 5)

    if target_date is None and re.search(r"(?<!下)(?:这周|本周)?周末", hint):
        if base.weekday() == 6:
            target_date = base.date()
        else:
            days_until_saturday = (5 - base.weekday()) % 7
            target_date = base.date() + timedelta(days=days_until_saturday)

    if target_date is None:
        weekday_match = re.search(r"下周([一二三四五六日天])", hint)
        if weekday_match:
            target_weekday = _WEEKDAY_BY_CN[weekday_match.group(1)]
            days_until_next_monday = 7 - base.weekday()
            target_date = base.date() + timedelta(days=days_until_next_monday + target_weekday)

    if target_date is None:
        date_match = _DATE_MDY_RE.search(hint)
        if date_match:
            year = int(date_match.group(1) or base.year)
            try:
                target_date = base.replace(
                    year=year,
                    month=int(date_match.group(2)),
                    day=int(date_match.group(3)),
                ).date()
                if date_match.group(1) is None and target_date < base.date():
                    target_date = target_date.replace(year=year + 1)
            except ValueError:
                return None

    if target_date is None:
        return None
    return datetime.combine(target_date, datetime.min.time()).timestamp()




def _resolve_matching_open_episodes(
    uid: str,
    closure_keywords: list[str],
    new_ep_id: str,
    *,
    char_id: str,
    state_change: bool = False,
) -> list[str]:
    """在调用方持有 uid_lock 时，关闭匹配的非核心开放事件。

    默认只关闭近 72 小时内的匹配事件（一次性事件完结场景）。
    state_change=True（持久状态翻转，如搬家/离职/分手）时不受 72 小时窗口限制，
    全时段扫描——但仍不自动关闭 is_core 记忆，只在 provenance 里记一条
    "conflict_with_core" 观测日志，交由人工经 G2 删除 API 处理（Brief 45 §3 拍板）。
    """
    from core.memory import episodic_memory as _ep

    keywords = [
        keyword.strip()
        for keyword in closure_keywords
        if isinstance(keyword, str) and keyword.strip()
    ]
    if not keywords:
        return []

    now = time.time()
    memories = _ep._load_memories(uid, char_id=char_id)
    closed_ids: list[str] = []
    for mem in memories:
        if mem.get("status", "open") in ("resolved", "elapsed"):
            continue

        keywords_text = " ".join(
            str(value)
            for value in (mem.get("topic_keywords") or mem.get("tags", []))
        )
        facts_text = " ".join(str(value) for value in mem.get("raw_facts", []))
        haystack = f"{keywords_text} {facts_text}"
        if not any(keyword in haystack for keyword in keywords):
            continue

        if mem.get("is_core"):
            if state_change:
                from core.memory.provenance_log import append as _prov_append
                _prov_append(
                    uid, char_id,
                    artifact="episodic",
                    field=str(mem.get("id", "")),
                    before_gist=(mem.get("narrative_summary") or "")[:120],
                    trigger_signal="conflict_with_core",
                )
            continue

        timestamp = mem.get("timestamp", 0)
        if not isinstance(timestamp, (int, float)):
            continue
        age_seconds = now - timestamp
        if age_seconds < 0:
            continue
        if not state_change and age_seconds > _CLOSURE_MATCH_WINDOW_SECONDS:
            continue

        mem["status"] = "resolved"
        mem["resolved_at"] = now
        mem["resolved_by"] = new_ep_id
        try:
            strength = float(mem.get("strength", 0.5))
        except (TypeError, ValueError):
            strength = 0.5
        mem["strength"] = min(strength, _RESOLVED_STRENGTH_FLOOR)
        closed_ids.append(str(mem.get("id", "")))

    if closed_ids:
        _ep._save_memories(uid, memories, char_id=char_id)
        _ep._rebuild_index(uid, memories, char_id=char_id)
        logger.info("episodic_resolved uid=%s closed=%s by=%s", uid, closed_ids, new_ep_id)
    return closed_ids




def _find_core_duplicate(new_keywords: list[str], new_summary: str, existing_eps: list[dict]) -> dict | None:
    """Return the first is_core open episode that overlaps sufficiently with the new episode.

    Overlap is declared when:
    - keyword intersection ≥ 2, OR
    - keyword Jaccard ≥ 0.5, OR
    - narrative_summary character-overlap ≥ 0.7 (using episodic_memory._is_similar)

    Returns the matching episode dict, or None.
    """
    from core.memory.episodic_memory import _is_similar as _ep_similar
    new_kw = set(new_keywords)
    for ep in existing_eps:
        if not ep.get("is_core") or ep.get("status", "open") in ("resolved", "elapsed"):
            continue
        existing_kw = set(ep.get("topic_keywords", []))
        if existing_kw and new_kw:
            intersection = existing_kw & new_kw
            union = existing_kw | new_kw
            kw_jaccard = len(intersection) / len(union) if union else 0.0
            if len(intersection) >= 2 or kw_jaccard >= 0.5:
                return ep
        existing_summary = ep.get("narrative_summary") or ep.get("summary", "")
        if _ep_similar(new_summary, existing_summary, threshold=0.7):
            return ep
    return None




def _attach_repair_to_conflict(uid: str, char_id: str, new_ep: dict, repair_note: str = "") -> None:
    """新 episode 在为之前的争执收尾：把 72h 内最近一条 unresolved/paused 冲突标为 repaired。

    不设 status=resolved（resolved 会被召回排除），修复点与冲突都保持可召回。
    调用方持有 uid_lock。"""
    from core.memory import episodic_memory as _ep
    from core.memory.provenance_log import append as _prov_append

    try:
        memories = _ep._load_memories(uid, char_id=char_id)
    except Exception as exc:  # fail-open：挂回失败不影响新 episode
        logger.warning("[fixation] repair attach load failed uid=%s: %s", uid, exc)
        return
    now = time.time()
    candidates = [
        m for m in memories
        if m.get("id") != new_ep.get("id")
        and m.get("episode_kind") == "conflict"
        and m.get("outcome") in ("unresolved", "paused")
        and isinstance(m.get("timestamp"), (int, float))
        and 0 <= now - m["timestamp"] <= _REPAIR_LOOKBACK_SECONDS
    ]
    if not candidates:
        return
    target = max(candidates, key=lambda m: m["timestamp"])
    before = target.get("outcome")
    target["outcome"] = "repaired"
    target["repair_note"] = (
        repair_note
        or new_ep.get("repair_note")
        or (new_ep.get("narrative_summary") or "")
    )[:40]
    target["repaired_by"] = new_ep.get("id")
    target["repaired_at"] = now
    _ep._save_memories(uid, memories, char_id=char_id)
    _ep._rebuild_index(uid, memories, char_id=char_id)
    _prov_append(
        uid, char_id,
        artifact="episodic",
        field=str(target.get("id") or ""),
        before_gist=str(before),
        after_gist=f"repaired_by={new_ep.get('id')}: {target['repair_note']}"[:120],
        trigger_signal="conflict_repaired",
        source_event_ids=new_ep.get("source_event_ids"),
    )
