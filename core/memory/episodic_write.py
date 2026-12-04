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

def write_episode(user_id: str, episode: dict, *, char_id: str = DEFAULT_CHAR_ID) -> None:
    """
    写入一条情景记忆。
    episode格式（新字段）：
    {
      "id": "ep_timestamp",
      "timestamp": float,
      "raw_facts": ["用户说了什么", "用了什么词"],       # 事实层，用于召回
      "topic_keywords": ["关键词1", "关键词2"],           # 话题关键词，用于索引
      "emotion_peak": "gentle",
      "emotion_texture": "情绪质感描述",
      "emotion_arc": "情绪流动方向",
      "user_state": "stressed_about_work",
      "narrative_summary": "角色回忆时用的自然语言摘要", # 叙事层，用于注入
      "strength": 0.8,
      "status": "open",
      "resolved_at": null,
      "resolved_by": null,
      "temporal_ref": "none",
      "event_time": null,
      "expires_at": null,
      "retrieval_count": 0,
      "last_retrieved": null,
      "summary": "...",       # 旧，兼容保留
      "yexuan_feeling": "...", # 旧，兼容保留
      "tags": [...]            # 旧，兼容保留
    }
    """
    memories = _load_memories(user_id, char_id=char_id)

    if not isinstance(episode, dict):
        record_failure("episodic_memory", str(episode), user_id)
        return

    # 血缘 exact-dup：新 episode 的 source_mid_ids 与任意存量重叠 → 跳过
    from core.memory.lineage import normalize_source_event_ids
    episode["source_event_ids"] = normalize_source_event_ids(episode.get("source_event_ids"))
    new_events = set(episode.get("source_event_ids") or [])
    new_mids = set(episode.get("source_mid_ids") or [])
    if new_events or new_mids:
        for existing in memories:
            existing_events = set(existing.get("source_event_ids") or [])
            duplicate = bool(new_events & existing_events) if new_events and existing_events else bool(
                new_mids & set(existing.get("source_mid_ids") or [])
            )
            if duplicate:
                logger.info(f"[episodic] 血缘重复跳过: {episode.get('id')} ∩ {existing.get('id')}")
                return

    # 去重：与最近10条做narrative_summary相似度检查，兼容旧记忆
    new_summary = episode.get("narrative_summary") or episode.get("summary", "")
    for existing in memories[-10:]:
        existing_summary = existing.get("narrative_summary") or existing.get("summary", "")
        if _is_similar(new_summary, existing_summary):
            logger.info(f"[episodic] 重复记忆跳过: {new_summary}")
            return

    # 上限控制：超过200条时只从非核心记忆里删掉 strength 最低的20条。
    # 核心记忆宁可让总数暂时超过上限，也不能因自动 cap 被删除。
    MAX_MEMORIES = 200
    if len(memories) >= MAX_MEMORIES:
        core_count = sum(1 for m in memories if m.get("is_core"))
        normal = [m for m in memories if not m.get("is_core")]
        normal.sort(key=lambda m: m.get("strength", 0))
        remove_count = min(20, len(normal))
        evicted = normal[:remove_count]
        remove_ids = {id(m) for m in evicted}
        memories[:] = [m for m in memories if id(m) not in remove_ids]
        logger.info(
            f"[episodic] 记忆库裁剪至{len(memories)}条，保留核心{core_count}条"
        )
        if evicted:
            # 遗忘=降级而非删除（Brief 46 §1，Brief 80 §3 起改走 storyline inbox）：
            # 被裁条目先入队暂存进 storyline_inbox，等周频聚合统一消费，
            # 再从 episodic.json 删除（上面已完成删除，入队携带全文快照）。
            from core.post_process import slow_queue
            slow_queue.enqueue("storyline_evicted_input", {
                "uid": user_id,
                "char_id": char_id,
                "episodes": evicted,
                "scope": MemoryScope.reality_scope(str(user_id), char_id).to_payload(),
            })

    # strength 只表示"对理解长期关系的代表性"，不再因情绪/冲突标签加成（M1）；
    # 情绪激烈程度另存 emotional_intensity。
    s = episode.get("strength", 0.5)
    tags = episode.get("topic_keywords") or episode.get("tags", [])

    if len(tags) >= 4:
        s = min(1.0, s + 0.05)
    first_tags = {"第一次", "初次", "第一回", "生日", "纪念"}
    if any(t in first_tags for t in tags):
        s = min(1.0, s + 0.15)
        episode["is_core"] = True

    episode["strength"] = round(s, 3)

    # 字段校验与默认填充
    if not episode.get("id") or not isinstance(episode.get("id"), str):
        record_failure("episodic_memory", str(episode), user_id)
        return
    if not isinstance(episode.get("timestamp"), (int, float)):
        episode["timestamp"] = time.time()
    if not isinstance(episode.get("summary"), str):
        episode["summary"] = ""
    _KNOWN_EMOTIONS = {
        "neutral", "gentle", "thinking", "happy", "sad",
        "surprised", "angry", "sleepy", "yandere",
    }
    if not isinstance(episode.get("emotion_peak"), str):
        episode["emotion_peak"] = "neutral"
    elif episode["emotion_peak"] not in _KNOWN_EMOTIONS:
        logger.info(f"[episodic] 未知 emotion_peak 新值: {episode['emotion_peak']}，放行")
    episode["strength"] = max(0.0, min(1.0, episode["strength"]))
    logger.info(f"episodic_strength_init uid={user_id} strength={episode['strength']:.3f}")
    if not isinstance(episode.get("tags"), list):
        episode["tags"] = []
    if not isinstance(episode.get("retrieval_count"), int):
        episode["retrieval_count"] = 0
    if episode.get("status") not in ("open", "resolved", "elapsed", "forgotten", "invalidated"):
        episode["status"] = "open"
    if not isinstance(episode.get("resolved_at"), (int, float)):
        episode["resolved_at"] = None
    if not isinstance(episode.get("resolved_by"), str):
        episode["resolved_by"] = None
    if episode.get("temporal_ref") not in ("future", "past", "none"):
        episode["temporal_ref"] = "none"
    if not isinstance(episode.get("event_time"), (int, float)):
        episode["event_time"] = None
    if not isinstance(episode.get("expires_at"), (int, float)):
        episode["expires_at"] = None
    if not isinstance(episode.get("occurred_at"), (int, float)):
        episode["occurred_at"] = episode.get("timestamp", time.time())

    memories.append(episode)
    _save_memories(user_id, memories, char_id=char_id)
    _rebuild_index(user_id, memories, char_id=char_id)
    logger.info(f"[episodic] 写入情景记忆: {episode['id']}")



def delete_episode(user_id: str, ep_id: str, *, char_id: str = DEFAULT_CHAR_ID) -> bool:
    """Delete one episodic entry by id and cascade-delete its vector.

    Returns True if the entry was found and removed, False otherwise.
    Never raises — caller can treat False as 'not found'.
    """
    try:
        memories = _load_memories(user_id, char_id=char_id)
    except EpisodicCorruptError:
        logger.error("[episodic] delete_episode: file corrupt uid=%s", user_id)
        return False

    original_len = len(memories)
    before_gist = ""
    memories_new = []
    for m in memories:
        if m.get("id") == ep_id:
            before_gist = (m.get("narrative_summary") or m.get("summary", ""))[:120]
        else:
            memories_new.append(m)

    if len(memories_new) == original_len:
        return False  # not found

    _save_memories(user_id, memories_new, char_id=char_id)
    _rebuild_index(user_id, memories_new, char_id=char_id)

    # cascade: remove from vector store (fail-open)
    try:
        from core.memory import vector_store as _vs
        from core.sandbox import safe_user_id as _safe_uid
        _vs.delete(_safe_uid(user_id), char_id, "episodic", ep_id)
    except Exception as e:
        logger.warning("[episodic] vector cascade delete failed ep_id=%s: %s", ep_id, e)
        from core import silent_failure
        silent_failure.note("episodic.vector_cascade_delete", e)

    # provenance
    try:
        from core.memory import provenance_log
        provenance_log.append(
            user_id, char_id,
            artifact="episodic",
            field=ep_id,
            before_gist=before_gist,
            after_gist="",
            trigger_signal="explicit_forget",
            origin={"source": "admin"},
        )
    except Exception:
        pass

    logger.info("[episodic] deleted episode ep_id=%s uid=%s", ep_id, user_id)
    return True


def forget_episodes(
    user_id: str,
    *,
    episode_id: str = "",
    topic: str = "",
    char_id: str = DEFAULT_CHAR_ID,
    origin: dict | None = None,
) -> list[str]:
    """Downgrade explicitly forgotten episodic memories without erasing them."""
    episode_id = str(episode_id or "").strip()
    topic = str(topic or "").strip()
    if not episode_id and not topic:
        return []

    try:
        memories = _load_memories(user_id, char_id=char_id)
    except EpisodicCorruptError:
        logger.error("[episodic] forget_episodes: file corrupt uid=%s", user_id)
        return []

    topic_key = topic.casefold()
    forgotten: list[dict] = []
    now = time.time()
    for memory in memories:
        if episode_id:
            matches = memory.get("id") == episode_id
        else:
            searchable = " ".join([
                str(memory.get("narrative_summary") or memory.get("summary") or ""),
                *[str(item) for item in memory.get("tags") or []],
                *[str(item) for item in memory.get("topic_keywords") or []],
                *[str(item) for item in memory.get("raw_facts") or []],
            ]).casefold()
            matches = topic_key in searchable
        if not matches:
            continue

        before_gist = str(memory.get("narrative_summary") or memory.get("summary") or "")[:120]
        memory["strength"] = min(float(memory.get("strength", 0.5)), 0.1)
        memory["status"] = "forgotten"
        memory["forgotten_at"] = now
        memory["forgotten_by"] = "user_request"
        memory["was_core_before_forget"] = bool(memory.get("is_core"))
        memory["is_core"] = False
        forgotten.append({"memory": memory, "before_gist": before_gist})

    if not forgotten:
        return []

    _save_memories(user_id, memories, char_id=char_id)
    _rebuild_index(user_id, memories, char_id=char_id)

    # 用户要求遗忘 != 容量淘汰：不送 storyline_evicted_input，
    # 否则周频聚合会把被遗忘内容重新写成叙事弧。

    try:
        from core.memory import provenance_log
        audit_origin = origin or {"source": "assistant_tool", "tool": "forget_episodic"}
        for item in forgotten:
            provenance_log.append(
                user_id, char_id,
                artifact="episodic",
                field=item["memory"]["id"],
                before_gist=item["before_gist"],
                after_gist="",
                trigger_signal="explicit_forget",
                origin=audit_origin,
            )
    except Exception:
        pass

    ids = [item["memory"]["id"] for item in forgotten]
    logger.info("[episodic] downgraded forgotten entries uid=%s count=%s", user_id, len(ids))
    return ids


def revise_episode(
    user_id: str,
    ep_id: str,
    correction: str,
    *,
    char_id: str = DEFAULT_CHAR_ID,
) -> str | None:
    """Supersede an episodic memory without physically erasing its history.

    The old entry is weakened and marked as corrected; a separate correction
    entry preserves the updated fact for normal recall and auditability.
    """
    correction = str(correction or "").strip()
    if not correction:
        return None
    try:
        memories = _load_memories(user_id, char_id=char_id)
    except EpisodicCorruptError:
        logger.error("[episodic] revise_episode: file corrupt uid=%s", user_id)
        return None
    original = next((item for item in memories if item.get("id") == ep_id), None)
    if original is None:
        return None

    before_gist = str(original.get("narrative_summary") or original.get("summary") or "")[:120]
    original["strength"] = min(float(original.get("strength", 0.5)), 0.1)
    original["status"] = "resolved"
    original["resolved_at"] = time.time()
    original["resolved_by"] = "user_correction"
    original["correction"] = correction
    correction_id = f"ep_correction_{int(time.time() * 1000)}_{uuid.uuid4().hex[:8]}"
    memories.append({
        "id": correction_id,
        "timestamp": time.time(),
        "raw_facts": [correction],
        "topic_keywords": list(original.get("topic_keywords") or original.get("tags") or []),
        "emotion_peak": "neutral",
        "narrative_summary": correction,
        "summary": correction,
        "strength": 0.7,
        "status": "resolved",
        "resolved_at": time.time(),
        "resolved_by": "user_correction",
        "temporal_ref": "none",
        "event_time": None,
        "expires_at": None,
        "retrieval_count": 0,
        "last_retrieved": None,
        "is_correction": True,
        "corrects_episode_id": ep_id,
        "tags": list(original.get("tags") or []),
    })
    _save_memories(user_id, memories, char_id=char_id)
    _rebuild_index(user_id, memories, char_id=char_id)
    try:
        from core.memory import provenance_log
        origin = {"source": "assistant_tool", "tool": "revise_memory"}
        provenance_log.append(
            user_id, char_id, artifact="episodic", field=ep_id,
            before_gist=before_gist, after_gist=correction,
            trigger_signal="user_memory_correction", origin=origin,
        )
        provenance_log.append(
            user_id, char_id, artifact="episodic", field=correction_id,
            before_gist="", after_gist=correction,
            trigger_signal="user_memory_correction", origin=origin,
        )
    except Exception:
        pass
    logger.info("[episodic] revised episode ep_id=%s correction_id=%s uid=%s", ep_id, correction_id, user_id)
    return correction_id

def decay_all(user_id: str, *, char_id: str = DEFAULT_CHAR_ID, now: float | None = None) -> None:
    """每日衰减：统一 base_rate，按被提及次数差异化。核心记忆不衰减。

    只按「距上次衰减的天数」衰减（last_decay_at），避免用"创建至今天数"反复复利；
    缺 last_decay_at 的条目本次只初始化该字段、不衰减。
    """
    memories = _load_memories(user_id, char_id=char_id)
    if not memories:
        return
    now = time.time() if now is None else now
    for mem in memories:
        if mem.get("is_core"):
            continue
        last = mem.get("last_decay_at")
        if not isinstance(last, (int, float)):
            mem["last_decay_at"] = now
            continue
        days = max(0.0, (now - last) / 86400)
        retrieval = mem.get("retrieval_count", 0)
        recall_factor = max(0.3, 1.0 - retrieval * 0.1)
        rate = _DECAY_BASE_RATE * recall_factor
        mem["strength"] = max(0.05, mem.get("strength", 0.5) * math.exp(-rate * days))
        mem["last_decay_at"] = now

    _save_memories(user_id, memories, char_id=char_id)


def cleanup(user_id: str, max_count: int = 200) -> None:
    """手动清理存量记忆，保留strength最高的max_count条。核心记忆不删。"""
    memories = _load_memories(user_id)
    if len(memories) <= max_count:
        logger.info(f"[episodic] 无需清理，当前{len(memories)}条")
        return

    core = [m for m in memories if m.get("is_core")]
    normal = [m for m in memories if not m.get("is_core")]
    normal.sort(key=lambda m: m.get("strength", 0), reverse=True)

    keep_normal = max_count - len(core)
    kept = core + normal[:keep_normal]
    removed = len(memories) - len(kept)

    _save_memories(user_id, kept)
    _rebuild_index(user_id, kept)
    logger.info(f"[episodic] 清理完成，删除{removed}条，保留{len(kept)}条")



def list_episodes(user_id: str, *, char_id: str = DEFAULT_CHAR_ID) -> list[dict]:
    """列出该用户/角色下的全部情景记忆条目，按 timestamp 降序排列。"""
    try:
        memories = _load_memories(user_id, char_id=char_id)
    except EpisodicCorruptError:
        logger.error("[episodic.list_episodes] 文件损坏 uid=%s", user_id)
        return []
    return sorted(memories, key=lambda m: m.get("timestamp", 0), reverse=True)
