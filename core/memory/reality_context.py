"""Collect scoped Reality evidence for prompt assembly, with no chat or delivery effects."""

import asyncio
import logging

from core.error_handler import log_error
from core.memory.scope import MemoryScope

logger = logging.getLogger("core.pipeline")


class RealityContextReader:
    def __init__(self, *, resolve_scope, read_snapshot):
        if not callable(resolve_scope) or not callable(read_snapshot):
            raise TypeError("RealityContextReader requires scope and snapshot capabilities")
        self._resolve_scope = resolve_scope
        self._read_snapshot = read_snapshot

    async def fetch(self, user_id: str, content: str, group_id: str | None = None,
                    frozen_scope: MemoryScope | None = None, recall_policy: str = "seed",
                    query_free_fallback: bool = False,
                    reply_context: dict | None = None) -> dict:
        """Read evidence against the ingress-frozen character and recall policy.

        content 恒为纯净 user_text：probe / 向量检索 / tag_rules /
        parse_query_time_range 只消费它。reply_context 是引用回复的显式
        结构化通道（core.reply_context.resolve_reply_context 的产物）：
        若未来要让引用内容辅助召回，只能从这里显式取用，禁止再把引用
        前缀拼回 content 污染 embedding。当前不消费（召回行为与历史一致）。
        """
        scope = frozen_scope if frozen_scope is not None else self._resolve_scope(user_id)
        snapshot = self._read_snapshot()
        from core.character_session import CharacterContextSnapshot
        if not isinstance(snapshot, CharacterContextSnapshot):
            raise TypeError("context reader requires a CharacterContextSnapshot")
        character = snapshot.character
        lore_engine = snapshot.lore_engine
        active_character_id = snapshot.active_character_id
        uid = scope.uid
        char_id = scope.character_id
        assert char_id is not None
        scoped_character = character
        scoped_lore_engine = lore_engine
        if char_id != active_character_id:
            from core.character_loader import load as load_character
            from core.lore_engine import LoreEngine

            scoped_character = load_character(char_id)
            scoped_lore_engine = LoreEngine()
            scoped_lore_engine.load(char_id=char_id)
            if scoped_character.world_book:
                scoped_lore_engine.load_entries(scoped_character.world_book)

        from core.memory import short_term, user_profile, group_context, mid_term
        from core.memory import user_identity, user_facts, event_recall
        from core import user_relation

        # Brief 48: 查询侧时间意图，一轮只解析一次，非 None 时透传给 event_recall
        # （fail-open：解析失败已在 parse_query_time_range 内部兜底为 None）。
        import time as _time
        from core.memory.temporal_query import parse_query_time_range
        _parsed_time_range = parse_query_time_range(content, _time.time())
        _since_ts, _until_ts = _parsed_time_range if _parsed_time_range else (None, None)

        # M5：长期/关系层问题（认识多久、怎么看我…）——不等模型自己想起来调工具，系统直接拉齐关系层记忆
        try:
            from core.tag_rules import get_tags as _lt_get_tags
            _long_term_query = "query.relationship_longterm" in _lt_get_tags(content)
        except Exception:
            _long_term_query = False

        from core.recall_gate import is_low_information as _is_low_info
        _low_info = _is_low_info(content)
        # C: recall_policy="none" 跳过主召回与 web_recall 检索层（RC6）。
        _skip_recall = _low_info or recall_policy == "none"
        _long_term_query = _long_term_query and not _skip_recall
        _er_policy = (
            "none" if recall_policy == "none"
            else "seed"
        )

        # X2/X3: compute query embedding once (fail-open), shared between
        # event_recall.fetch(..., query_vec=...) and web_recall (avoids double embed).
        _query_vec: list | None = None
        _semantic_hits: list = []
        _embed_status_override = ""
        if not _skip_recall:
            try:
                from core.memory.embedding import embed
                _q_vecs = await embed([content])
                _query_vec = _q_vecs[0]
                from core.memory import vector_store as _vs
                _semantic_hits = await _vs.query_async(uid, char_id, _query_vec, k=8)
                if _semantic_hits:
                    logger.debug(
                        "[pipeline.semantic_recall] uid=%s top-%d: %s",
                        uid, len(_semantic_hits),
                        [(h[0], round(h[1], 4)) for h in _semantic_hits],
                    )
            except Exception as _ee:
                _embed_status_override = "embedding_unavailable"
                logger.warning("primary recall failed boundary=embedding_or_vector error_type=%s", type(_ee).__name__)

        # 同步读取（内存/小文件，不值得并发），history 同时供 mid_term 与 event_recall 使用
        history = short_term.load_for_prompt(uid, char_id=char_id)
        # 需要 IO 的任务并发进行
        loop = asyncio.get_event_loop()
        event_recall_task = asyncio.create_task(
            event_recall.fetch(
                scope,
                content,
                char_name=scoped_character.name,
                history=history,
                long_term=_long_term_query,
                occurred_after=_since_ts,
                occurred_before=_until_ts,
                query_vec=_query_vec,
                embed_if_missing=False,
                semantic_status_override=_embed_status_override,
                recall_policy=_er_policy,
                query_free_fallback=query_free_fallback,
            )
        )
        profile_future = loop.run_in_executor(
            None, lambda: user_profile.load(uid, char_id=char_id)
        )
        mid_term_future = loop.run_in_executor(
            None, lambda: mid_term.format_for_prompt(uid, char_id=char_id, history=history)
        )
        # 旧的失败条目在本轮历史投影完成后重试；本轮使用裁剪兜底。
        short_term.schedule_long_user_summaries(uid, char_id=char_id)
        recent_group_ctx = group_context.get_recent(group_id, char_id=char_id)
        relation         = user_relation.get_relation(uid, char_id=char_id)
        lore_entries, _lore_trace = scoped_lore_engine.match(content, history, return_trace=True)

        # 关系事实（动态世界书）— 只注入 confirmed 条目，不含 pending
        try:
            from core.relationship_facts import match as _rf_match
            rf_entries = _rf_match(uid, content, history, char_id=char_id)
            if rf_entries:
                lore_entries = lore_entries + rf_entries
        except Exception as _rfe:
            logger.warning("[pipeline.fetch_context] relationship_facts match failed: %s", _rfe)

        # 等待异步任务（T7-C：统一由 event_recall.fetch 承担主召回与 dossier 抑制/可见性校验）
        _er_res = await event_recall_task
        _er_trace = _er_res.get("trace") if isinstance(_er_res.get("trace"), dict) else {}
        event_search_result = str(_er_res.get("event_search_result") or "")
        episodic_result = str(_er_res.get("episodic_result") or "")
        episodic_fallback_result = str(_er_res.get("episodic_fallback_result") or "")
        memory_dossier_context = str(_er_res.get("memory_dossier_context") or "")
        _episodic_top_bucket = str(_er_res.get("episodic_top_bucket") or "")
        _er_event_ids = list(_er_res.get("event_ids") or [])
        _er_episode_ids = list(_er_res.get("episode_ids") or [])
        _dossier_suppression = _er_trace.get("dossier_suppression") or {}

        profile              = await profile_future
        mid_term_text        = await mid_term_future
        user_identity_text   = await user_identity.format_for_prompt(uid, char_id=char_id)
        # Character-owned user facts; no cross-character fallback
        user_facts_text      = user_facts.format_for_prompt(uid, char_id=char_id)

        # M5：相识日期事实——只在长期问题时取，平时不常驻
        _relationship_span_text = ""
        _span_source = "none"
        if _long_term_query:
            try:
                from core.memory.relationship_span import first_interaction_info, format_span_fact
                _first_ts, _span_source = first_interaction_info(uid, char_id)
                _relationship_span_text = format_span_fact(_first_ts)
            except Exception as _rse:
                logger.debug("[pipeline.fetch_context] relationship span skip: %s", _rse)

        from core.tools.reminder import get_reminders
        reminders = get_reminders(uid, char_id=char_id)
        from core.memory.diary_context import load as _load_diary, load_meta as _load_diary_meta
        diary_context = _load_diary(uid)
        if diary_context:
            from datetime import date as _date
            _meta = _load_diary_meta(uid)
            _latest = _meta.get("latest_entry_date")
            _fresh = False
            if _latest:
                try:
                    from core.config_loader import get_config as _get_config
                    _max_age = _get_config().get("diary", {}).get("context_max_age_days", 4)
                    _age = (_date.today() - _date.fromisoformat(_latest)).days
                    _fresh = _age <= _max_age
                except ValueError:
                    _fresh = False
            if not _fresh:
                diary_context = ""
        if _low_info:
            diary_context = ""

        # Context fetching is read-only; clock time never invents a mood.

        # Dream impression — forced for the exact post-exit rounds, then topic recall.
        try:
            from core.dream.impression_loader import load_impression_text as _load_imp
            try:
                from core.dream.dream_state import read_state as _read_dream_state_for_imp
                _dream_state = _read_dream_state_for_imp(uid)
            except Exception:
                _dream_state = {}
            try:
                from core.config_loader import get_config as _get_config_for_imp
                _dream_cfg = _get_config_for_imp().get("dream") or {}
                _imp_cfg = _dream_cfg.get("impression") or {}
            except Exception:
                _imp_cfg = {}
            try:
                from core.tag_rules import get_tags as _get_tags_for_imp
                _imp_tags = set(_get_tags_for_imp(content))
            except Exception:
                _imp_tags = set()
            try:
                _forced_left = max(0, int(_dream_state.get("forced_impression_rounds_left", 0)))
            except (TypeError, ValueError):
                _forced_left = 0
            dream_impression_text = _load_imp(
                uid,
                char_id=char_id,
                char_name=scoped_character.name,
                forced_rounds_left=_forced_left,
                latest_dream_id=str(_dream_state.get("last_dream_id") or ""),
                user_text=content,
                tags=_imp_tags,
                recall_enabled=bool(_imp_cfg.get("recall_enabled", True)),
            )
        except Exception:
            dream_impression_text = ""

        # Coplay context — ambient, read-only, active-only (Brief 41). Already
        # fail-open inside build_coplay_context_text() itself; wrapped again here
        # for defense-in-depth (fetch_context must never raise on this).
        try:
            from core.coplay.game_state import build_coplay_context_text as _build_coplay_ctx
            coplay_context_text = _build_coplay_ctx(uid, char_id=char_id)
        except Exception:
            coplay_context_text = ""

        # Coplay afterglow + game_log recall (Brief 42) — only meaningful when
        # NOT currently in an active coplay session (coplay_context already
        # covers "the game you're playing right now").
        coplay_residue_text = ""
        coplay_recall_text = ""
        if not coplay_context_text:
            try:
                from core.coplay.afterglow import load_afterglow_text as _load_coplay_afterglow
                coplay_residue_text = _load_coplay_afterglow(uid, char_id=char_id)
            except Exception:
                coplay_residue_text = ""
            try:
                from core.coplay.game_state import build_game_log_recall_text as _build_coplay_recall
                coplay_recall_text = _build_coplay_recall(uid, content, char_id=char_id)
            except Exception:
                coplay_recall_text = ""

        logger.debug(
            f"[pipeline.fetch_context] uid={uid} "
            f"history={len(history)} lore={len(lore_entries)}"
        )

        # X3: web-sourced semantic recall — query vector_store for source="web" items
        _web_recall_text = ""
        _web_recall_hits: list = []
        if not _skip_recall and _query_vec:
            try:
                from core.memory import vector_store as _vs_web
                _web_hits = await _vs_web.query_with_preview_async(
                    uid, char_id, _query_vec, k=3, sources=["web"]
                )
                if _web_hits:
                    _web_parts = []
                    for _url, _preview, _dist in _web_hits:
                        if _preview:
                            _web_parts.append(
                                f"• {_preview.strip()}\n  来源：{_url}"
                            )
                    _web_recall_hits = [(_u, round(_d, 4)) for _u, _p, _d in _web_hits]
                    if _web_parts:
                        _web_recall_text = "\n\n".join(_web_parts)
                        logger.debug(
                            "[pipeline.web_recall] uid=%s hits=%d", uid, len(_web_hits)
                        )
            except Exception as _we:
                logger.debug("[pipeline.fetch_context] web_recall skip: %s", _we)

        # Recall trace — diagnostic only, never raises, not on hot path.
        # 放在 X3 之后写入，才能带上 web_recall_hits（A2：CC 任务 23）。
        try:
            from core.recall_trace import write_trace as _write_recall_trace
            from core.sensitive_redaction import redact_for_export as _redact_trace_query
            from core.memory.mood_state import get_current as _get_mood, get_intensity as _get_intensity
            from datetime import datetime as _dt
            _write_recall_trace(uid, char_id, {
                "ts": _dt.now().isoformat(timespec="seconds"),
                "uid": uid,
                "char_id": char_id,
                "query": "" if (_er_trace.get("status") == "failed" or _embed_status_override) else _redact_trace_query(content),
                "episodic_hits": list(_er_trace.get("episodic_hits") or []),
                "long_term_query": _long_term_query,
                "relationship_span_source": _span_source,
                "episodic_fallback_used": bool(episodic_fallback_result),
                "episodic_fallback_mode": "spontaneous" if episodic_fallback_result else "none",
                "episodic_fallback_hits": list(_er_trace.get("episodic_fallback_hits") or []),
                "event_log_hits": list(_er_trace.get("event_log_hits") or []),
                "lore_hits": _lore_trace,
                # h = (source_id, distance, ts) — vector_store.query_async() 三元组，
                # 用下标而非解包，兼容 core/memory/vector_store.py 之后再加字段。
                "semantic_hits": [(h[0], round(h[1], 4)) for h in _semantic_hits],
                "web_recall_hits": _web_recall_hits,
                "event_recall": {
                    "retrieval_mode": _er_res.get("retrieval_mode", "event_evidence_unified"),
                    "recall_policy": _er_policy,
                    "status": _er_trace.get("status", "unknown"),
                    "failure_boundary": _er_trace.get("failure_boundary", ""),
                    "error_type": _er_trace.get("error_type", ""),
                    "history_state": _er_res.get("history_state", ""),
                    "semantic_status": _er_res.get("semantic_status", ""),
                    "event_ids": _er_event_ids,
                    "episode_ids": _er_episode_ids,
                    "seed_event_ids": list(_er_trace.get("seed_event_ids") or []),
                    "chars": int(_er_res.get("chars") or 0),
                    "estimated_tokens": int(_er_res.get("estimated_tokens") or 0),
                    "derived_rejections": int(_er_trace.get("derived_rejections") or 0),
                    "withdrawn_event_count": int(_er_trace.get("withdrawn_event_count") or 0),
                    "truncation_reason": _er_trace.get("truncation_reason", ""),
                    "timeout_reason": _er_trace.get("timeout_reason", ""),
                    "elapsed_ms": int(_er_trace.get("elapsed_ms") or 0),
                },
                "dossier_suppression": _dossier_suppression or None,
                "parsed_time_range": (
                    [round(_since_ts, 3) if _since_ts is not None else None,
                     round(_until_ts, 3) if _until_ts is not None else None]
                    if _parsed_time_range else None
                ),
                "mood": {
                    "current": _get_mood(char_id=char_id),
                    "intensity": round(_get_intensity(char_id=char_id), 3),
                },
            })
        except Exception as _te:
            logger.warning("[pipeline.fetch_context] recall trace write failed: %s", _te)

        # Brief 27: 最近工具动作痕迹（跨轮"你刚才做过什么"），fail-open
        _action_trace_entries: list = []
        try:
            from core.memory import action_trace
            from core.config_loader import get_config as _get_config_at
            _at_cfg = _get_config_at().get("action_trace", {})
            _action_trace_entries = action_trace.recent(
                uid, char_id,
                max_items=_at_cfg.get("inject_max_items", 5),
                window_hours=_at_cfg.get("inject_window_hours", 24),
            )
        except Exception as _ate:
            logger.debug("[pipeline.fetch_context] action_trace recent failed: %s", _ate)

        # Hardware jobs are persistent system state; only active jobs are
        # rendered and the remaining time is calculated by core.hardware.jobs.
        _hardware_jobs_text = ""
        try:
            from core.hardware import jobs as _hardware_jobs
            _hardware_jobs_text = _hardware_jobs.format_prompt()
        except Exception as _hje:
            logger.debug("[pipeline.fetch_context] hardware job state failed: %s", _hje)

        # 工单 S2：StatePacket 影子模式只需要 ID/指标，关闭时不计算。
        _state_trace: dict = {}
        try:
            from core.state_composer import enabled_for as _state_shadow_enabled
            if _state_shadow_enabled(uid, char_id):
                _state_trace = {
                    "episodic_ids": _er_episode_ids,
                    "episodic_event_ids": list(_er_trace.get("derived_event_ids") or []),
                    "episodic_matches": list(_er_trace.get("derived_matches") or []),
                    "fallback_ids": list(_er_trace.get("fallback_ids") or []),
                    "fallback_event_ids": list(_er_trace.get("fallback_event_ids") or []),
                    "event_log_ids": list(_er_trace.get("raw_turn_ids") or []),
                    "event_log_event_ids": list(_er_trace.get("raw_event_ids") or []),
                    "dossier_ids": list(_er_trace.get("dossier_ids") or []),
                    "dossier_event_ids": list(_er_trace.get("dossier_event_ids") or []),
                    "time_intent": bool(_parsed_time_range),
                    "long_term": bool(_long_term_query),
                }
        except Exception as _ste:
            logger.debug("[pipeline.fetch_context] state trace skip: %s", _ste)

        fetched_context = {
            "history":             history,
            "profile":             profile,
            "relation":            relation,
            "group_context":       recent_group_ctx,
            "user_identity_text":  user_identity_text,
            "user_facts_text":     user_facts_text,
            "event_search_result": event_search_result,
            "lore_entries":        lore_entries,
            "reminders":           reminders,
            "diary_context":       diary_context,
            "episodic_result":          episodic_result,
            "episodic_fallback_result": episodic_fallback_result,
            # M4：首条记忆来自哪个桶（recent/mid/long/repair），9.5 层据此决定是否再注入一遍
            "long_term_query":          _long_term_query,
            "relationship_span_text":   _relationship_span_text,
            "episodic_top_bucket":      _episodic_top_bucket,
            "memory_dossier_context":   memory_dossier_context,
            "mid_term":                 mid_term_text,
            "dream_impression_text":    dream_impression_text,
            "coplay_context_text":      coplay_context_text,
            "coplay_residue_text":    coplay_residue_text,
            "coplay_recall_text":       coplay_recall_text,
            "_scoped_character":        scoped_character,
            "suppress_emotional_recall": _low_info,
            # 语义召回候选（X2 接管 score_recall；X3 复用 query_vec）
            "semantic_hits":    _semantic_hits,
            "query_vec":        _query_vec,
            # X3: web 资料召回（外部事实，已标注来源，不进 episodic/identity）
            "web_recall_result": _web_recall_text,
            "web_recall_hits":   _web_recall_hits,
            "action_trace_entries": _action_trace_entries,
            "_continuity_private": not group_id,
            "hardware_jobs_text": _hardware_jobs_text,
            "_state_trace": _state_trace,
        }
        if not group_id:
            try:
                from core.memory.temporal_facts import project
                fetched_context = await loop.run_in_executor(
                    None, lambda: project(MemoryScope.reality_scope(uid, char_id), profile, fetched_context),
                )
            except Exception as exc:
                log_error("pipeline.temporal_facts", exc)
        return fetched_context
