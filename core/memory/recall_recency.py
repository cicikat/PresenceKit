"""Shared, scheduler-independent memory recall identity and recency state."""
from __future__ import annotations
import hashlib
import json
import re
import time
from datetime import datetime
from core.safe_write import safe_write_json
from core.sandbox import get_paths

RECALL_REFOLLOW_WINDOW_SECONDS = 12 * 60 * 60
RECALL_EVALUATION_WINDOW_SECONDS = 12 * 60 * 60
RECENT_TOPICS_MAX = 200
_MEMORY_TEXT_SEPARATORS = re.compile(r"[\s\t\r\n，。！？!?、,.；;：:\"'“”‘’（）()\[\]【】<>《》…—-]+")


def memory_key_for_recall(memory: dict) -> str:
    """Return the stable identifier used by scheduler and autonomy recall paths."""
    raw_id = str(memory.get("id") or "").strip()
    if raw_id:
        return f"episode:{raw_id}"
    basis = str(memory.get("narrative_summary") or "").strip()
    if not basis:
        basis = str(memory.get("summary") or "").strip()
    if not basis:
        facts = memory.get("raw_facts")
        if isinstance(facts, list):
            basis = "；".join(str(item).strip() for item in facts if str(item).strip())[:80]
    if not basis:
        facts = memory.get("raw_facts")
        if isinstance(facts, list):
            basis = " ".join(str(item).strip() for item in facts if str(item).strip())
    normalized = _MEMORY_TEXT_SEPARATORS.sub("", basis.lower())
    return f"content:{hashlib.sha1(normalized.encode('utf-8')).hexdigest()[:16]}" if normalized else ""


def _read_state() -> dict:
    path = get_paths().scheduler_user_state()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _load_map(state_key: str) -> dict[str, float]:
    raw = _read_state().get(state_key, {})
    if not isinstance(raw, dict):
        return {}
    result: dict[str, float] = {}
    for key, value in raw.items():
        try:
            result[str(key)] = float(value)
        except (TypeError, ValueError):
            continue
    return result


def _mark_map(state_key: str, key: str, *, now_ts: float | None, window_seconds: int) -> None:
    if not key:
        return
    ts = float(time.time() if now_ts is None else now_ts)
    state = _read_state()
    raw = state.get(state_key)
    marked = dict(raw) if isinstance(raw, dict) else {}
    marked[str(key)] = ts
    max_age = window_seconds * 4
    pruned = {}
    for item_key, value in marked.items():
        try:
            value_ts = float(value)
        except (TypeError, ValueError):
            continue
        if ts - value_ts <= max_age:
            pruned[str(item_key)] = value_ts
    state[state_key] = pruned
    safe_write_json(get_paths().scheduler_user_state(), state)


def _is_recent(state_key: str, key: str, *, now_ts: float | None, window_seconds: int) -> bool:
    if not key:
        return False
    marked = _load_map(state_key).get(key)
    if marked is None:
        return False
    current = time.time() if now_ts is None else float(now_ts)
    return current - marked < window_seconds


def is_recently_recalled(
    memory_key: str,
    *,
    now_ts: float | None = None,
    window_seconds: int = RECALL_REFOLLOW_WINDOW_SECONDS,
    shadow: bool = False,
) -> bool:
    return _is_recent("recalled_memories_shadow" if shadow else "recalled_memories", memory_key,
                      now_ts=now_ts, window_seconds=window_seconds)


def mark_memory_recalled(memory_key: str, *, now_ts: float | None = None) -> None:
    _mark_map("recalled_memories", memory_key, now_ts=now_ts,
              window_seconds=RECALL_REFOLLOW_WINDOW_SECONDS)


def mark_memory_recalled_shadow(memory_key: str, *, now_ts: float | None = None) -> None:
    _mark_map("recalled_memories_shadow", memory_key, now_ts=now_ts,
              window_seconds=RECALL_REFOLLOW_WINDOW_SECONDS)


def is_memory_recall_evaluated(
    memory_key: str,
    *,
    now_ts: float | None = None,
    window_seconds: int = RECALL_EVALUATION_WINDOW_SECONDS,
) -> bool:
    return _is_recent("evaluated_memories", memory_key, now_ts=now_ts,
                      window_seconds=window_seconds)


def mark_memory_recall_evaluated(memory_key: str, *, now_ts: float | None = None) -> None:
    _mark_map("evaluated_memories", memory_key, now_ts=now_ts,
              window_seconds=RECALL_EVALUATION_WINDOW_SECONDS)


def mark_recent_topic(
    topic_key: str,
    source: str,
    *,
    now: datetime | None = None,
    dry_run: bool = False,
) -> None:
    if not topic_key:
        return
    state = _read_state()
    state_key = "recent_topics_shadow" if dry_run else "recent_topics"
    recent = state.get(state_key)
    recent = dict(recent) if isinstance(recent, dict) else {}
    entry = recent.get(topic_key)
    entry = dict(entry) if isinstance(entry, dict) else {}
    try:
        speak_count = max(0, int(entry.get("speak_count", 0)))
    except (TypeError, ValueError):
        speak_count = 0
    now_dt = now or datetime.now()
    entry.update({
        "last_spoken_at": now_dt.isoformat(timespec="seconds"),
        "speak_count": speak_count + 1,
        "last_source": source,
    })
    recent[str(topic_key)] = entry
    state[state_key] = _prune_recent_topics(recent)
    safe_write_json(get_paths().scheduler_user_state(), state)


def _prune_recent_topics(recent: dict) -> dict:
    """Keep the most recently spoken topics; malformed timestamps sort oldest."""
    if len(recent) <= RECENT_TOPICS_MAX:
        return recent

    def timestamp(entry: object) -> float:
        try:
            return datetime.fromisoformat(str(entry.get("last_spoken_at", ""))).timestamp()
        except (ValueError, TypeError, AttributeError):
            return 0.0

    return dict(sorted(recent.items(), key=lambda item: timestamp(item[1]), reverse=True)[:RECENT_TOPICS_MAX])


TOPIC_REFOLLOW_WINDOW_SECONDS = 3 * 24 * 3600
FULL_RECOVER_SECONDS = 6 * 3600
REPEAT_K = 0.3
CROSS_SOURCE_RELAX = 1.3
MIN_FRESHNESS = 0.05


def is_recently_followed(
    topic_key: str,
    *,
    now_ts: float | None = None,
    window_seconds: int = TOPIC_REFOLLOW_WINDOW_SECONDS,
    shadow: bool = False,
) -> bool:
    return _is_recent("followed_topics_shadow" if shadow else "followed_topics", topic_key,
                      now_ts=now_ts, window_seconds=window_seconds)


def mark_topic_followed(topic_key: str, *, now_ts: float | None = None) -> None:
    _mark_map("followed_topics", topic_key, now_ts=now_ts,
              window_seconds=TOPIC_REFOLLOW_WINDOW_SECONDS)
    mark_recent_topic(topic_key, "followup",
                      now=datetime.fromtimestamp(now_ts) if now_ts is not None else None)


def mark_topic_followed_shadow(topic_key: str, *, now_ts: float | None = None) -> None:
    _mark_map("followed_topics_shadow", topic_key, now_ts=now_ts,
              window_seconds=TOPIC_REFOLLOW_WINDOW_SECONDS)
    mark_recent_topic(topic_key, "followup",
                      now=datetime.fromtimestamp(now_ts) if now_ts is not None else None,
                      dry_run=True)


def load_followed_topics() -> dict[str, float]:
    return _load_map("followed_topics")


def load_followed_topics_shadow() -> dict[str, float]:
    return _load_map("followed_topics_shadow")


def load_recalled_memories() -> dict[str, float]:
    return _load_map("recalled_memories")


def load_recalled_memories_shadow() -> dict[str, float]:
    return _load_map("recalled_memories_shadow")


def load_evaluated_memories() -> dict[str, float]:
    return _load_map("evaluated_memories")


def compute_topic_freshness(
    topic_key: str,
    source: str,
    *,
    now: datetime | None = None,
    dry_run: bool = False,
) -> float:
    if not topic_key:
        return 1.0
    now_dt = now or datetime.now()
    recent = _read_state().get("recent_topics_shadow" if dry_run else "recent_topics", {})
    if not isinstance(recent, dict):
        return 1.0
    entry = recent.get(topic_key)
    if not isinstance(entry, dict):
        return 1.0
    try:
        last_spoken_at = datetime.fromisoformat(str(entry["last_spoken_at"])).timestamp()
        speak_count = max(0, int(entry.get("speak_count", 0)))
        last_source = str(entry.get("last_source", ""))
    except (KeyError, ValueError, TypeError):
        return 1.0
    elapsed = now_dt.timestamp() - last_spoken_at
    base_decay = min(1.0, max(0.0, elapsed / FULL_RECOVER_SECONDS))
    repeat_penalty = 1.0 / (1.0 + REPEAT_K * speak_count)
    freshness = max(MIN_FRESHNESS, base_decay * repeat_penalty)
    if last_source and last_source != source:
        freshness = min(1.0, freshness * CROSS_SOURCE_RELAX)
    return freshness
