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

# Brief 47: 召回增强收益递减，boost = _RETRIEVAL_BOOST_BASE / (1 + retrieval_count_before)
_RETRIEVAL_BOOST_BASE = 0.15


class EpisodicCorruptError(Exception):
    """Raised when episodic.json exists but cannot be parsed. Prevents silent memory wipe."""


def _mem_read_file(user_id: str, *, char_id: str = DEFAULT_CHAR_ID) -> Path:
    require_character_id(char_id)
    uid = safe_user_id(user_id)
    scope = MemoryScope.reality_scope(uid, char_id)
    return resolve_path(scope, "episodic")


def _mem_write_file(user_id: str, *, char_id: str = DEFAULT_CHAR_ID) -> Path:
    require_character_id(char_id)
    uid = safe_user_id(user_id)
    scope = MemoryScope.reality_scope(uid, char_id)
    p = resolve_path(scope, "episodic")
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _index_read_file(user_id: str, *, char_id: str = DEFAULT_CHAR_ID) -> Path:
    require_character_id(char_id)
    uid = safe_user_id(user_id)
    scope = MemoryScope.reality_scope(uid, char_id)
    return resolve_path(scope, "memory_index")


def _index_write_file(user_id: str, *, char_id: str = DEFAULT_CHAR_ID) -> Path:
    require_character_id(char_id)
    uid = safe_user_id(user_id)
    scope = MemoryScope.reality_scope(uid, char_id)
    p = resolve_path(scope, "memory_index")
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _load_memories(user_id: str, *, char_id: str = DEFAULT_CHAR_ID, withdrawn_turns=None) -> list:
    require_character_id(char_id)  # guard before try — ValueError must not be swallowed
    p = _mem_read_file(user_id, char_id=char_id)
    try:
        from core.conversation_recovery import mask_derivatives
        from core.memory.scope import MemoryScope
        return mask_derivatives(MemoryScope.reality_scope(str(user_id), char_id), json.loads(p.read_text(encoding="utf-8")), "episodic",withdrawn=withdrawn_turns)
    except FileNotFoundError:
        return []
    except Exception as e:
        logger.error(
            "[episodic] 加载失败（疑似损坏），拒绝按空处理 uid=%s path=%s err=%s",
            user_id, p, e,
        )
        raise EpisodicCorruptError(str(p)) from e


def _save_memories(user_id: str, memories: list, *, char_id: str = DEFAULT_CHAR_ID) -> None:
    p = _mem_write_file(user_id, char_id=char_id)
    # Guard: refuse to overwrite a non-empty file with an empty list — almost certainly
    # means an upstream _load_memories failure leaked through.
    try:
        if (not memories) and p.exists() and p.stat().st_size > 1024:
            logger.error("[episodic] 拒绝用空列表覆写非空记忆文件 uid=%s", user_id)
            return
    except Exception:
        pass
    safe_write_json(p, memories)


def load_unconsolidated(user_id: str, *, char_id: str = DEFAULT_CHAR_ID) -> list[dict]:
    """供 consolidate 类慢任务读取待处理 episodic 的接口。

    返回所有 consolidated_at 为 None 的条目，按 timestamp 升序排列，
    便于增量处理时从最旧的记忆开始合并。
    不带检索语义（不评分、不做 topic 匹配），也不更新 strength 或 retrieval_count。
    """
    raw = [m for m in _load_memories(user_id, char_id=char_id) if m.get("consolidated_at") is None]
    return sorted(raw, key=lambda m: m.get("timestamp", 0))


def _load_index(user_id: str, *, char_id: str = DEFAULT_CHAR_ID) -> dict:
    require_character_id(char_id)  # guard before try — ValueError must not be swallowed
    p = _index_read_file(user_id, char_id=char_id)
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        pass
    except Exception as e:
        logger.error("[episodic] 索引损坏，从记忆重建 uid=%s path=%s err=%s", user_id, p, e)
    # index is derived data — rebuild from memories rather than returning empty and killing hop-2
    try:
        memories = _load_memories(user_id, char_id=char_id)
        _rebuild_index(user_id, memories, char_id=char_id)
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_index(user_id: str, index: dict, *, char_id: str = DEFAULT_CHAR_ID) -> None:
    safe_write_json(_index_write_file(user_id, char_id=char_id), index)


def _is_similar(a: str, b: str, threshold: float = 0.6) -> bool:
    if not a or not b:
        return False
    shorter = a if len(a) <= len(b) else b
    longer = b if len(a) <= len(b) else a
    overlap = sum(1 for ch in shorter if ch in longer)
    return overlap / max(len(shorter), 1) >= threshold


def _texture_similarity(a: str, b: str) -> float:
    """基于字符 bigram 的 Jaccard 相似度，返回 [0, 1]。"""
    if not a or not b or len(a) < 2 or len(b) < 2:
        return 0.0
    set_a = {a[i:i+2] for i in range(len(a) - 1)}
    set_b = {b[i:i+2] for i in range(len(b) - 1)}
    intersection = len(set_a & set_b)
    union = len(set_a | set_b)
    return intersection / union if union > 0 else 0.0


def _rebuild_index(user_id: str, memories: list, *, char_id: str = DEFAULT_CHAR_ID) -> None:
    """按标签建倒排索引：tag -> [memory_id, ...]"""
    index = {}
    for mem in memories:
        keywords = mem.get("topic_keywords") or mem.get("tags", [])
        for tag in keywords:
            index.setdefault(tag, [])
            if mem["id"] not in index[tag]:
                index[tag].append(mem["id"])
    _save_index(user_id, index, char_id=char_id)


def load_unconsolidated(user_id: str, *, char_id: str = DEFAULT_CHAR_ID) -> list[dict]:
    """供 consolidate 类慢任务读取待处理 episodic 的接口。

    返回所有 consolidated_at 为 None 的条目，按 timestamp 升序排列，
    便于增量处理时从最旧的记忆开始合并。
    不带检索语义（不评分、不做 topic 匹配），也不更新 strength 或 retrieval_count。
    """
    raw = [m for m in _load_memories(user_id, char_id=char_id) if m.get("consolidated_at") is None]
    return sorted(raw, key=lambda m: m.get("timestamp", 0))
