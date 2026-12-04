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

def retrieve(
    user_id: str,
    topic: str = "",
    top_k: int = 3,
    *,
    char_id: str = DEFAULT_CHAR_ID,
    char_name: str = "",
    allow_strengthen: bool = True,
    return_trace: bool = False,
    query_vec: list | None = None,
    sem_hits: list | None = None,
    since_ts: float | None = None,
    until_ts: float | None = None,
) -> list | tuple:
    """
    按话题标签+情绪检索最相关的情景记忆，检索后强化strength。
    返回list[dict]，按相关性排序。

    since_ts / until_ts（Brief 48，查询侧时间意图）：非 None 时按 occurred_at（缺失回退
    timestamp）过滤候选，[since_ts, until_ts) 半开区间。过滤发生在关键词/语义候选之后、
    评分之前；过滤后为空时改用时间范围内的全量记忆参与评分（"上周聊了什么"这类
    time-only 查询没有关键词也要能召回）。默认 None=现行为，不受影响。

    allow_strengthen: 控制是否执行召回后写回（strength += 递减 boost；
      Brief 47：boost = _RETRIEVAL_BOOST_BASE / (1 + retrieval_count)，收益递减防永动机）。
      N2-A: fetch_context（读路径）调用时必须传 allow_strengthen=False，
      避免"召回→增强→更易召回"的永动机效应。
      post_process / 写路径可保持默认 True（向后兼容）。

    return_trace: 若 True，返回 (result, trace_items) 而非单独的 result。
      trace_items: list[dict] — 所有通过 MIN_SCORE 的候选项明细（score, selected 等）。

    query_vec / sem_hits（Brief 36，executor 化收尾）：sem_hits 是调用方已经
      通过 vector_store.query_async(..., sources=["episodic"]) 异步查询好的
      (source_id, distance, ts) 列表；query_vec 仅作为"是否启用语义候选扩展"的
      开关保留。retrieve() 本身不再直接调用同步的 vector_store.query()，所有
      sqlite IO 都留在调用方的 query_async（单 worker executor），retrieve()
      保持同步签名。
    """
    try:
        memories = _load_memories(user_id, char_id=char_id)
    except EpisodicCorruptError:
        logger.error("[episodic.retrieve] 文件损坏，本轮跳过 episodic uid=%s", user_id)
        return ([], []) if return_trace else []
    if not memories:
        return ([], []) if return_trace else []

    index = _load_index(user_id, char_id=char_id)
    return select_episodes(memories, index, user_id=user_id, topic=topic, top_k=top_k, char_id=char_id, char_name=char_name, allow_strengthen=allow_strengthen, return_trace=return_trace, query_vec=query_vec, sem_hits=sem_hits, since_ts=since_ts, until_ts=until_ts)


def select_episodes(
    memories: list, index: dict,
    user_id: str,
    topic: str = "",
    top_k: int = 3,
    *,
    char_id: str = DEFAULT_CHAR_ID,
    char_name: str = "",
    allow_strengthen: bool = True,
    return_trace: bool = False,
    query_vec: list | None = None,
    sem_hits: list | None = None,
    since_ts: float | None = None,
    until_ts: float | None = None,
) -> list | tuple:
    """Shared domain selection over evidence-admitted derived memories."""
    now = time.time()

    # 候选集：n-gram 分别命中 topic_keywords / raw_facts；keyword 为主信号，facts 为弱辅证
    candidate_ids = set()
    matched_map: dict = {}      # mem_id -> set(全部命中 gram)
    kw_matched_map: dict = {}   # mem_id -> set(命中 topic_keywords 的 gram)
    df: dict = {}
    query_grams: set = set()
    idf: dict = {}
    exact_kw_map: dict = {}     # mem_id -> set(精确命中 topic_keywords 条目的 gram)
    if topic:
        from core.text_match import ngram_tokens
        _clean = topic.replace(char_name, "  ") if char_name else topic
        query_grams = ngram_tokens(_clean, stopwords={char_name} if char_name else None)
        for mem in memories:
            keywords_text = " ".join(mem.get("topic_keywords") or mem.get("tags", []))
            facts_text = " ".join(mem.get("raw_facts", []))
            kw_hit = {g for g in query_grams if g in keywords_text}
            fact_hit = {g for g in query_grams if g in facts_text}
            matched = kw_hit | fact_hit
            if matched:
                matched_map[mem["id"]] = matched
                kw_matched_map[mem["id"]] = kw_hit
                for g in matched:
                    df[g] = df.get(g, 0) + 1

        N = max(1, len(memories))
        idf = {g: math.log((N + 1) / (c + 1)) + 1.0 for g, c in df.items()}
        SPECIFIC_DF_FRAC = 0.10
        _specific_cap = max(1, int(SPECIFIC_DF_FRAC * N))
        specific = {g for g, c in df.items() if c <= _specific_cap}

        # 精确命中：查询 gram 与某条 topic_keywords 条目完全相等——策划过的 tag 精确
        # 命中不该受小语料 DF 特异性过滤挡（小语料下常见词也会被判定为"不 specific"）。
        exact_kw_map: dict = {}
        for mem in memories:
            exact = query_grams & set(mem.get("topic_keywords") or [])
            if exact:
                exact_kw_map[mem["id"]] = exact

        for mid, matched in matched_map.items():
            kwm = kw_matched_map.get(mid, set())
            # 主证据：命中关键词里的具体词，命中≥2个关键词，或精确命中某个 topic_keywords 条目
            if (kwm & specific) or (len(kwm) >= 2) or exact_kw_map.get(mid):
                candidate_ids.add(mid)
            # 弱辅证：纯 facts 命中要更强（≥2个不同具体词）才入选，挡掉"到了/一起"这类单词偶然命中
            elif len(matched & specific) >= 2:
                candidate_ids.add(mid)

    # ── X2: semantic candidate extension ─────────────────────────────────────
    # Build sem_sim_map {ep_id -> similarity} from vector store hits,
    # then add semantic-only hits (no keyword overlap) to the candidate pool.
    # Brief 36: hits are pre-fetched by the caller via vector_store.query_async()
    # (single worker executor) and handed in as sem_hits — retrieve() itself no
    # longer performs the (blocking, event-loop-thread) sync vector_store.query().
    sem_sim_map: dict[str, float] = {}
    if query_vec is not None:
        try:
            from core.memory.vector_store import dist_to_sim as _d2s
            _mem_by_id = {m["id"]: m for m in memories}
            _sem_floor = 0.0
            try:
                from core.config_loader import get_config as _gc_sem
                _sem_floor = float((_gc_sem().get("recall", {}) or {}).get("semantic_min_similarity", 0.0) or 0.0)
            except Exception:
                _sem_floor = 0.0
            for _src_id, _dist, _ts in (sem_hits or []):
                sem_sim_map[_src_id] = _d2s(_dist)
                if _src_id not in candidate_ids and _src_id in _mem_by_id:
                    # S1：纯语义候选（无关键词命中）低于相似度下限不进候选池
                    if _sem_floor > 0 and sem_sim_map[_src_id] < _sem_floor:
                        continue
                    candidate_ids.add(_src_id)
        except Exception as _se:
            logger.debug("[episodic.retrieve] semantic lookup failed: %s", _se)

    # ── Brief 48: 查询侧时间过滤 ──────────────────────────────────────────────
    # 在关键词/语义候选之后、评分之前过滤；过滤后为空则退化为"时间范围内全量记忆"，
    # 让纯 time-only 查询（无关键词命中）也能召回。
    if since_ts is not None or until_ts is not None:
        def _occurred_at(mem: dict) -> float:
            ts = mem.get("occurred_at")
            return ts if isinstance(ts, (int, float)) else mem.get("timestamp", 0)

        def _in_range(ts: float) -> bool:
            if since_ts is not None and ts < since_ts:
                return False
            if until_ts is not None and ts >= until_ts:
                return False
            return True

        time_candidate_ids = {m["id"] for m in memories if _in_range(_occurred_at(m))}
        filtered_ids = candidate_ids & time_candidate_ids
        candidate_ids = filtered_ids if filtered_ids else time_candidate_ids

    # 无真实词面命中且无语义命中：主路径不强行倒高强度记忆，交给 fallback。
    if topic and not candidate_ids:
        logger.debug("[episodic.retrieve] 无足够词面证据，主召回返回空，交给 fallback uid=%s", user_id)
        return ([], []) if return_trace else []

    # 评分
    REL_SCALE = 5.0   # idf_sum 归一化尺度（约"一个稀有词≈满分"），据 trace 可调
    MIN_SCORE = 0.15  # 浮起阈值：分数太低的记忆不注入，宁可不说也不强行关联
    rel_map: dict = {}   # mem_id -> relevance_norm，供 trace 段读取
    scored = []
    from core.memory.vector_store import score_recall as _score_recall
    for mem in memories:
        if mem["id"] not in candidate_ids:
            continue
        # 已解决事件默认不再召回；若未来需要偶尔浮起，可改为对 score 乘低权重。
        if mem.get("status", "open") in ("resolved", "elapsed", "forgotten", "invalidated"):
            continue

        days = (now - mem["timestamp"]) / 86400
        decay = max(0.3, math.exp(-0.05 * days))  # 地板 0.3，防止高强度旧记忆被时间洗没
        strength = mem.get("strength", 0.5)
        # M4：不再按"记忆情绪 == 当前心情"加分（心情低落 → 想起难过的事 → 更低落 的同调回路）
        FACTS_WEIGHT = 0.3   # 纯 facts 命中的折扣（据 trace 可调）
        _kwm = kw_matched_map.get(mem["id"], set())
        _fact_only = matched_map.get(mem["id"], set()) - _kwm
        idf_sum = sum(idf.get(g, 0.0) for g in _kwm) + FACTS_WEIGHT * sum(idf.get(g, 0.0) for g in _fact_only)
        relevance_norm = min(1.0, idf_sum / REL_SCALE)
        if exact_kw_map.get(mem["id"]):
            # 精确命中给个下限，避免小语料 idf 归一化把策划过的 tag 精确命中压得太低
            relevance_norm = max(relevance_norm, 0.5)
        rel_map[mem["id"]] = relevance_norm
        sem_sim = sem_sim_map.get(mem["id"], 0.0)
        base_score = _score_recall(sem_sim, relevance_norm, strength, decay)
        expires_at = mem.get("expires_at")
        is_expired = isinstance(expires_at, (int, float)) and now > expires_at
        # 到期降权只影响排序，不应在 MIN_SCORE 判定前就把降权后的分数当依据——
        # 否则"到期事件降权仍可召回"的设计意图等价于被直接排除。
        rank_score = base_score * 0.3 if is_expired else base_score
        if base_score >= MIN_SCORE:
            scored.append((rank_score, mem))

    scored.sort(key=lambda x: x[0], reverse=True)

    sorted_results = [mem for _, mem in scored]
    pool_size = min(top_k * 2, len(sorted_results))
    candidates = sorted_results[:pool_size]

    if len(candidates) <= top_k:
        result = candidates
    else:
        # 第一条永远是最高分，保证相关性下限
        selected = [candidates[0]]
        pool = candidates[1:]

        while len(selected) < top_k and pool:
            best, best_novelty = None, -1.0
            for c in pool:
                c_tex = c.get("emotion_texture", "") or ""
                max_sim = 0.0
                for s in selected:
                    s_tex = s.get("emotion_texture", "") or ""
                    # texture 缺失视作完全不像，不参与筛选也不被惩罚
                    if not c_tex or not s_tex:
                        continue
                    sim = _texture_similarity(c_tex, s_tex)
                    if sim > max_sim:
                        max_sim = sim
                novelty = 1.0 - max_sim
                if novelty > best_novelty:
                    best, best_novelty = c, novelty
            if best is None:
                break
            selected.append(best)
            pool.remove(best)

        result = selected

    # ── hop-2：关键词二跳（保守、flag 可关）────────────────────────────────
    from core.config_loader import get_config
    _two_hop = get_config().get("episodic", {}).get("two_hop_enabled", False)
    hop2_added: list = []
    if _two_hop and topic and result:
        HOP2_MAX = 2
        HOP2_DECAY = 0.4
        mem_by_id = {m["id"]: m for m in memories}
        _seed_ids = {m["id"] for m in result}
        _already = _seed_ids | candidate_ids

        _N = max(1, len(memories))
        _KW_SHARE_CAP = max(2, int(0.10 * _N))
        cand_scores: dict = {}
        for seed in result:
            seed_rel = rel_map.get(seed["id"], 0.5)
            for kw in (seed.get("topic_keywords") or []):
                linked = index.get(kw, [])
                if not (1 < len(linked) <= _KW_SHARE_CAP):
                    continue
                for mid in linked:
                    if mid in _already or mid not in mem_by_id:
                        continue
                    m = mem_by_id[mid]
                    if m.get("status", "open") in ("resolved", "elapsed", "forgotten", "invalidated"):
                        continue
                    if m.get("strength", 0) < 0.5:
                        continue
                    cand_scores[mid] = cand_scores.get(mid, 0.0) + \
                        seed_rel * HOP2_DECAY * m.get("strength", 0.5)

        ranked = sorted(cand_scores.items(), key=lambda kv: kv[1], reverse=True)
        for mid, sc in ranked:
            if len(hop2_added) >= HOP2_MAX:
                break
            if sc < MIN_SCORE:
                continue
            m = mem_by_id[mid]
            m_tex = m.get("emotion_texture", "") or ""
            if m_tex and any(
                _texture_similarity(m_tex, s.get("emotion_texture", "") or "") > 0.6
                for s in result if s.get("emotion_texture")
            ):
                continue
            hop2_added.append(m)

        result = result + hop2_added

    # 检索后强化（N2-A: allow_strengthen=False 时跳过，读路径不写回）
    _COOLDOWN_S = 6 * 3600
    _STRENGTH_CEIL_NONCORE = 0.9
    if allow_strengthen:
        ids_to_strengthen = {m["id"] for m in result}
        changed = False
        for mem in memories:
            if mem["id"] in ids_to_strengthen:
                # P0-4: 冷却 + 上限，防 strength 单调爬升
                last = mem.get("last_retrieved") or 0
                if now - last < _COOLDOWN_S:
                    continue
                ceil = 1.0 if mem.get("is_core") else _STRENGTH_CEIL_NONCORE
                retrieval_count_before = mem.get("retrieval_count", 0)
                boost = _RETRIEVAL_BOOST_BASE / (1 + retrieval_count_before)
                mem["strength"] = min(ceil, mem.get("strength", 0.5) + boost)
                mem["retrieval_count"] = retrieval_count_before + 1
                mem["last_retrieved"] = now
                changed = True

        if changed:
            _save_memories(user_id, memories, char_id=char_id)

    else:
        logger.debug(
            "[episodic.retrieve] allow_strengthen=False，跳过 strength 写回 uid=%s", user_id
        )

    if return_trace:
        _selected_ids = {m["id"] for m in result}
        trace_items = []
        for score, mem in scored:
            _hay = (" ".join(mem.get("topic_keywords") or mem.get("tags", []))
                    + " " + " ".join(mem.get("raw_facts", [])))
            trace_items.append({
                "id": mem["id"],
                "score": round(score, 4),
                "hop": 1,
                "kw": sorted(g for g in query_grams if g in _hay),
                "rel": round(rel_map.get(mem["id"], 0.0), 3),
                "sem_sim": round(sem_sim_map.get(mem["id"], 0.0), 3),
                "summary": (mem.get("narrative_summary") or mem.get("summary", ""))[:80],
                "strength": round(mem.get("strength", 0.5), 3),
                "emotion_peak": mem.get("emotion_peak", "neutral"),
                "kw_src": "keyword" if kw_matched_map.get(mem["id"]) else ("semantic" if sem_sim_map.get(mem["id"]) else "facts"),
                "sim": round(sem_sim_map.get(mem["id"], 0.0), 3),
                "match": (
                    "keyword" if kw_matched_map.get(mem["id"])
                    else "semantic" if sem_sim_map.get(mem["id"])
                    else "time" if (since_ts is not None or until_ts is not None)
                    else "keyword"
                ),
                "selected": mem["id"] in _selected_ids,
            })
        for mem in hop2_added:
            trace_items.append({
                "id": mem["id"],
                "score": round(cand_scores.get(mem["id"], 0.0), 4),
                "hop": 2,
                "kw": [],
                "rel": round(rel_map.get(mem["id"], 0.0), 3),
                "summary": (mem.get("narrative_summary") or mem.get("summary", ""))[:80],
                "strength": round(mem.get("strength", 0.5), 3),
                "emotion_peak": mem.get("emotion_peak", "neutral"),
                "kw_src": "two_hop",
                "selected": True,
            })
        return result, trace_items
    return result

def _anchor_ts(mem: dict, default: float) -> float:
    ts = mem.get("occurred_at")
    if not isinstance(ts, (int, float)):
        ts = mem.get("timestamp", default)
    return ts if isinstance(ts, (int, float)) else default


_REPAIR_OUTCOMES = ("repaired", "clarified")
_RECENT_DAYS = 3
_MID_DAYS = 30


def _bucket_of(mem: dict, now: float) -> str:
    """M4 分桶：repair（已和好/澄清的冲突）> long（>30 天或核心）> recent（<72h）> mid（3-30 天）。"""
    if mem.get("outcome") in _REPAIR_OUTCOMES:
        return "repair"
    if mem.get("is_core"):
        return "long"
    age_days = max(0.0, (now - _anchor_ts(mem, now)) / 86400)
    if age_days < _RECENT_DAYS:
        return "recent"
    if age_days <= _MID_DAYS:
        return "mid"
    return "long"


def select_mixed(
    memories: list, index: dict,
    user_id: str,
    topic: str = "",
    *,
    char_id: str = DEFAULT_CHAR_ID,
    char_name: str = "",
    history: list[str] | None = None,
    long_term: bool = False,
    return_trace: bool = False,
    query_vec: list | None = None,
    sem_hits: list | None = None,
    since_ts: float | None = None,
    until_ts: float | None = None,
) -> list | tuple:
    """Shared domain selection over evidence-admitted derived memories."""
    now = time.time()
    quotas = {"recent": 1, "mid": 1, "long": 1, "repair": 1}
    if long_term:
        quotas = {"recent": 0, "mid": 1, "long": 2, "repair": 2}

    pool_size = max(50, len(memories))
    hits, trace = select_episodes(
        memories, index,
        user_id=user_id, topic=topic, top_k=pool_size, char_id=char_id, char_name=char_name,
        allow_strengthen=False, return_trace=True, query_vec=query_vec, sem_hits=sem_hits,
        since_ts=since_ts, until_ts=until_ts,
    )
    score_by_id = {t["id"]: t["score"] for t in trace if t.get("hop") == 1}
    ranked = sorted(hits, key=lambda m: score_by_id.get(m["id"], 0.0), reverse=True)

    recent_texts = [h for h in (history or [])[-10:] if h]

    def _alive(m: dict) -> bool:
        return m.get("status", "open") not in ("resolved", "elapsed", "forgotten", "invalidated")

    chosen: dict[str, list[dict]] = {k: [] for k in quotas}
    chosen_ids: set[str] = set()
    for m in ranked:
        if not _alive(m):
            continue
        bucket = _bucket_of(m, now)
        if len(chosen[bucket]) >= quotas[bucket]:
            continue
        if bucket == "recent":
            summary = m.get("narrative_summary") or m.get("summary", "")
            if any(_is_similar(summary, h) for h in recent_texts):
                continue
        chosen[bucket].append(m)
        chosen_ids.add(m["id"])

    # 长期问题：词面没命中/不足时，从 long / repair 桶按 强度×新近度 补足（不依赖话题词）
    if long_term:
        def _fallback_score(m: dict) -> float:
            age_days = max(0.0, (now - _anchor_ts(m, now)) / 86400)
            return m.get("strength", 0.5) * max(0.5, 1.0 / (age_days + 1))

        for bucket in ("repair", "long"):
            if len(chosen[bucket]) >= quotas[bucket]:
                continue
            extra = sorted(
                (m for m in memories
                 if m["id"] not in chosen_ids and _alive(m) and _bucket_of(m, now) == bucket),
                key=_fallback_score, reverse=True,
            )
            for m in extra[: quotas[bucket] - len(chosen[bucket])]:
                chosen[bucket].append(m)
                chosen_ids.add(m["id"])

    result: list[dict] = []
    for bucket in ("repair", "long", "mid", "recent"):
        for m in chosen[bucket]:
            tagged = dict(m)
            tagged["_bucket"] = bucket
            result.append(tagged)

    if return_trace:
        bucket_by_id = {m["id"]: m["_bucket"] for m in result}
        trace_items = []
        for t in trace:
            item = dict(t)
            item["bucket"] = _bucket_of(next((m for m in memories if m["id"] == t["id"]), {}), now) \
                if t["id"] in score_by_id else ""
            item["selected"] = t["id"] in bucket_by_id
            trace_items.append(item)
        for m in result:
            if not any(t["id"] == m["id"] for t in trace_items):
                trace_items.append({
                    "id": m["id"], "score": 0.0, "hop": "long_term_fill", "bucket": m["_bucket"],
                    "match": "long_term_fill", "sim": 0.0,
                    "summary": (m.get("narrative_summary") or m.get("summary", ""))[:80],
                    "strength": round(m.get("strength", 0.5), 3), "selected": True,
                })
        return result, trace_items
    return result
