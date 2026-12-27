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
                    reply_context: dict | None = None,
                    session_id: str | None = None,
                    space_id: str | None = None,
                    current_message_id: str | None = None,
                    character_reference_query: str | None = None) -> dict:
        """Read evidence against the ingress-frozen character and recall policy.

        content 恒为纯净 user_text：probe / 向量检索 / tag_rules /
        parse_query_time_range 只消费它。reply_context 是引用回复的显式
        结构化通道（core.reply_context.resolve_reply_context 的产物）：
        禁止把引用前缀拼回 content 污染 embedding。批次 01 起，
        reply_context 由 Session Working Memory 协调层消费（Q2 引用
        通道 + 话题状态机引用优先），仍不拼回 content；协调层关闭
        （session_working_memory.enabled=false）时回退历史行为。
        session_id 缺省派生 reality:{uid}:{char_id}（Reality 会话按
        scope 连续）；space_id 仅在任务属于独立 Space 时透传隔离。
        current_message_id（批次 02 / A3）：当前消息已落盘的真实
        message_id（= Event Store event_id）。主聊天链路在 fetch 时
        消息尚未落盘（event_id 在 capture_turn 生成），调用方拿不到
        就留空——不得拿 ingress_event_id 冒充（两者是不同命名空间，
        event_store 已注明 ingress 只是溯源列）。有真实 ID 的调用方
        （回放/恢复路径）传入后，线程 evidence 与 Q6/Q2 才能按 ID 闭环。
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

        # ── 批次 02：Turn Interpretation（工单 §3 / A1）──────────────
        # 解析说话人/语境边界供召回与下游事实写入闸门消费：粘贴记录、
        # 转述、引用内容单列为 quoted 段，不并入用户当前断言。纯规则
        # 零 LLM，fail-open：解析失败按普通用户陈述处理。
        _turn_interp: dict = {}
        try:
            from core.memory.turn_interpretation import interpret_turn as _interpret_turn
            _turn_interp = _interpret_turn(
                content, source_message_id=current_message_id,
                reply_context=reply_context)
        except Exception as _ti_exc:
            logger.debug("[turn_interpretation] skip: %s", _ti_exc)
            _turn_interp = {}

        from core.recall_gate import is_low_information as _is_low_info
        _low_info = _is_low_info(content)
        # C: recall_policy="none" 跳过主召回与 web_recall 检索层（RC6）。
        _skip_recall = _low_info or recall_policy == "none"
        # ── 批次 01：Session Working Memory 协调（工单 §2）────────────
        # 先做话题状态迁移再定闸门：带有效引用 / 主线承接
        # 的短句不得被 low-information 跳过（§5.2）。整段 fail-open：
        # 协调层任何异常都回退上面的原闸门行为，绝不阻塞回复。
        # _wm 在多通道召回段继续使用，故在 try 外先置 None。
        _wm = None
        _wm_session_id = session_id or f"reality:{uid}:{char_id}"
        _wm_diag: dict = {}
        _wm_anchor = ""
        _reading_continuation = ""
        _wm_merged_tags: list = []
        _wm_merged_tag_sources: dict = {}
        try:
            from core.memory.session_working_memory import (
                MessageRecord as _WMRecord,
                SessionWorkingMemory as _WorkingMemory,
                session_working_memory_settings as _wm_settings,
                store_for_scope as _wm_store_for_scope,
            )
            if _wm_settings(char_id=char_id)["enabled"]:
                _wm = _WorkingMemory(store=_wm_store_for_scope(scope))
                _wm_state_before = _wm.load_state(
                    owner_id=uid, character_id=char_id,
                    session_id=_wm_session_id, space_id=space_id)
                _wm_active_before = _wm_state_before.get("active_thread") or {}
                from core.recall_gate import should_skip_recall as _wm_should_skip
                _skip_recall, _wm_skip_reason = _wm_should_skip(
                    content,
                    has_reply_context=bool(
                        reply_context and reply_context.get("message_id")),
                    has_active_thread=bool(_wm_active_before),
                    has_open_items=False,
                    recall_policy=recall_policy,
                )
                from core.memory.session_working_memory import WorkingMemoryStore
                _preview_store = WorkingMemoryStore()
                if _wm_state_before.get("version"):
                    from core.memory.session_working_memory import _scope_key
                    _preview_store._data[_scope_key(uid, char_id, _wm_session_id, space_id)] = _wm_state_before
                _preview = _WorkingMemory(store=_preview_store)
                _wm_turn = _preview.apply_turn(
                    owner_id=uid, character_id=char_id,
                    session_id=_wm_session_id, space_id=space_id,
                    message=_WMRecord(message_id=current_message_id or "",
                                      text=content, ts=_time.time()),
                    reply_context=reply_context,
                    recent=[],
                )
                _wm_diag = {
                    **(_wm_turn.get("diagnostics") or {}),
                    "skip_recall": _skip_recall,
                    "skip_reason": _wm_skip_reason,
                    "low_information": _low_info,
                    "update_failed": bool(_wm_turn.get("update_failed")),
                }
                # ── 批次 06（D1）：话题判断模糊时异步小模型提示 ──────
                # 规则已先行给出本轮迁移（SIDE_TURN=不确定时保主线）；
                # 仅当 task_routing.async_transition_hint 显式开启
                # （默认关）时，才把模糊案例交给 intent 类别小模型在
                # 后台判断，结果校验后停放待下一轮消费——绝不阻塞
                # 本轮回复，普通轮额外 LLM 调用恒为 0。
                try:
                    from core import task_routing as _tr
                    _hint_key = f"{uid}:{char_id}:{_wm_session_id}"
                    _prev_hint = _tr.pop_pending_hint(_hint_key)
                    if _prev_hint:
                        _wm_diag["async_hint_from_previous_turn"] = _prev_hint
                    if (_wm_diag.get("transition") == "SIDE_TURN"
                            and _wm_active_before
                            and _tr.async_hint_enabled()):
                        _classifier = _tr.build_transition_classifier(
                            char_id=char_id, message_text=content,
                            active_topic=str(
                                _wm_active_before.get("topic") or ""),
                            suspended_topics=[
                                str(_t.get("topic") or "")
                                for _t in (_wm_state_before.get(
                                    "suspended_threads") or [])],
                        )
                        if _classifier is not None:
                            _tr.schedule_transition_hint(
                                _classifier, key=_hint_key)
                            _wm_diag["async_hint_scheduled"] = True
                except Exception as _hint_exc:
                    logger.debug("[task_routing] hint skip: %s", _hint_exc)
                _wm = _preview
                _wm_state_now = _wm_turn.get("state") or {}
                _wm_active_now = ({} if _wm_diag.get("transition") == "SIDE_TURN"
                                  else _wm_state_now.get("active_thread") or {})
                from core.memory.session_working_memory import (
                    get_merged_tags as _wm_merged,
                )
                _wm_tags_set, _wm_merged_tag_sources = _wm_merged(
                    current_text=content,
                    reply_text=str((reply_context or {}).get("text") or ""),
                    thread_topic=str(_wm_active_now.get("topic") or ""),
                    thread_summary=str(_wm_active_now.get("summary") or ""),
                )
                _wm_merged_tags = sorted(_wm_tags_set)
        except Exception as _wm_exc:
            logger.debug("[working_memory] coordination skip: %s", _wm_exc)
            _wm = None
            _wm_diag = {"error_type": type(_wm_exc).__name__}
        _recall_query = content
        if _low_info and not _skip_recall:
            _recall_query = " ".join(filter(None, [
                str((reply_context or {}).get("text") or ""),
                str((_wm_active_before if _wm else {}).get("topic") or ""),
                str((_wm_active_before if _wm else {}).get("summary") or ""), content]))[:600]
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
        _fact_route = {"task_category": None, "source": "unavailable"}
        if not _skip_recall:
            try:
                from core.memory.embedding import embed
                from core.task_routing import fact_embedding_plan, fact_route_from_embedding
                _embedding_batch, _route_key = fact_embedding_plan(_recall_query)
                _q_vecs = await embed(_embedding_batch)
                _fact_route = fact_route_from_embedding(_q_vecs, _route_key)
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
        history = short_term.load_for_prompt(
            uid, char_id=char_id, query=content if not group_id and not _skip_recall else "",
        )
        # 需要 IO 的任务并发进行
        loop = asyncio.get_event_loop()
        event_recall_task = asyncio.create_task(
            event_recall.fetch(
                scope,
                _recall_query,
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

        # ── 批次 01：多通道召回合并（工单 §2.3）──────────────────────
        # 七通道独立检索后 RRF 合并：Q1/Q7 复用本轮 event_recall 既有
        # 候选（不重复 embedding），Q2 引用 / Q3 主线
        # 由协调层按状态生成，Q4 近期窗口。合并结果是独立候选集，
        # 不经 dossier suppression 清空；被 Dossier 明确覆盖的 ID
        # 只按 overlap 抑制并记录原因（底层 suppression 本身已在
        # 批次 02 收敛为 overlap）。fail-open：异常只丢诊断。
        # ── 批次 02：Q6 用户事实接统一事实契约的 ID 级候选（§4）──
        # 走 unified_facts.retrieve_facts（来源投影 + 裁决 + 按任务筛选）；
        # 任务类别由本轮共享 embedding 几何路由判定；判不出时不按任务注入。
        _q6_fact_ids: list = []
        _q6_facts: list = []
        _typed_evidence: list = []
        _fact_text: str = ""
        _task_category = _fact_route.get("task_category")
        try:
            from core.memory.unified_facts import retrieve_facts as _retrieve_facts
            _q6_facts = _retrieve_facts(uid, char_id=char_id, task_category=_task_category) if _task_category else []
            _q6_fact_ids = [fact["fact_id"] for fact in _q6_facts]
        except Exception as _q6_exc:
            logger.debug("[unified_facts] Q6 skip: %s", _q6_exc)
            _q6_fact_ids = []
        if _wm is not None:
            try:
                from core.memory import event_query
                def _wm_searcher(channel, query_text, *, scope_key, limit):
                    if _skip_recall:
                        return []
                    if channel == "Q2_reply":
                        from core.memory.working_recall import reply_event_ids
                        return reply_event_ids(scope, query_text, history=history)[:limit]
                    if channel == "Q1_current":
                        return list(_er_event_ids)[:limit]
                    if channel == "Q7_long_term":
                        return list(dict.fromkeys(_er_episode_ids + list(_er_trace.get("fallback_ids") or [])))[:limit]
                    if channel == "Q3_thread" and not _wm_active_before:
                        return []
                    return [row["event_id"] for row in event_query.recall_seeds(
                        scope, text=query_text, limit=limit,
                        occurred_after=_since_ts, occurred_before=_until_ts).get("items", [])]

                _wm_recall = _wm.recall(
                    owner_id=uid, character_id=char_id,
                    session_id=_wm_session_id, space_id=space_id,
                    message=_WMRecord(message_id=current_message_id or "",
                                      text=content),
                    reply_context=reply_context,
                    user_facts=[{"id": fid} for fid in _q6_fact_ids],
                    recent=[_WMRecord(message_id="", text=str(_h.get("content") or _h.get("text") or ""))
                            for _h in (history[-3:] if isinstance(history, list) else [])],
                    searcher=_wm_searcher,
                    transition=_wm_diag.get("transition"),
                    dossier_covered_ids=list(
                        (_dossier_suppression or {}).get("removed_event_ids") or []),
                    limit=12 + min(len(_q6_fact_ids), 8),
                )
                if not _skip_recall:
                    from core.memory.working_recall import render_fused_events
                    _fused = render_fused_events(scope, _wm_recall["candidates"],
                        occurred_after=_since_ts, occurred_before=_until_ts,
                        task_category=_task_category, space_id=space_id,
                        fallback_ids=_er_trace.get("fallback_ids") or [], history=history)
                    event_search_result = _fused["event_text"]
                    _fact_text = _fused["fact_text"]
                    _typed_evidence = _fused["evidence"]
                    episodic_result = _fused["episode_text"]
                    episodic_fallback_result = _fused["fallback_text"]
                    _er_event_ids = _fused["event_ids"]
                    _er_episode_ids = [ref["source_id"] for ref in _fused["typed_refs"]
                                       if ref["source_type"] == "episode"]
                    _prior_hits = {hit["id"]: hit for hit in _er_trace.get("event_log_hits", [])}
                    _scores = {hit["source_id"]: hit for hit in _wm_recall["candidates"]
                               if hit["source_type"] == "event"}
                    _er_trace["raw_event_ids"] = _er_event_ids
                    _er_trace["raw_turn_ids"] = _fused["turn_ids"]
                    _er_trace["event_log_hits"] = [
                        {**_prior_hits.get(event_id, {"id": event_id, "match": "rrf", "bucket": "event",
                           "score": _scores[event_id]["rrf_score"]}),
                         "rrf_score": _scores[event_id]["rrf_score"]} for event_id in _er_event_ids]
                    _wm_recall["diagnostics"]["injected_event_ids"] = _er_event_ids
                    _wm_recall["diagnostics"]["injected_typed_refs"] = _fused["typed_refs"]
                _wm_diag["recall"] = _wm_recall.get("diagnostics") or {}
                _wm_diag["q6_fact_ids"] = list(_q6_fact_ids)
                _wm_diag["fact_route"] = _fact_route
                if (not space_id and not group_id and scope.domain == "reality"
                        and _wm_session_id == f"reality:{uid}:{char_id}"):
                    from core.agent_runtime.commitment_dialogue import READING, topic_anchor
                    if READING.search(content):
                        _reading_continuation = await asyncio.to_thread(topic_anchor, uid, char_id, content, _wm_state_now)
                if _wm_diag.get("transition") not in {"SIDE_TURN", "SWITCH", "CLOSE", "BRANCH"}:
                    _wm_anchor = _wm.build_thread_anchor(
                        owner_id=uid, character_id=char_id,
                        session_id=_wm_session_id, space_id=space_id,
                        covered=[content, event_search_result, episodic_result, *(h.get("content") for h in history)],
                        covered_ids=_er_event_ids, scope=scope)
            except Exception as _wm_recall_exc:
                logger.debug("[working_memory] recall merge skip: %s",
                             _wm_recall_exc)
                _wm_diag["recall_error_type"] = type(_wm_recall_exc).__name__
        elif not _skip_recall and _q6_fact_ids:
            try:
                from core.memory.session_working_memory import fuse_channels
                from core.memory.working_recall import render_fused_events
                _fact_candidates = fuse_channels({"Q6_user_facts": _q6_fact_ids})
                for _fc in _fact_candidates:
                    _fc["scope"] = {"uid": str(uid), "char_id": str(char_id), "space_id": str(space_id or "")}
                _fact_fused = render_fused_events(
                    scope, _fact_candidates, task_category=_task_category, space_id=space_id,
                )
                _fact_text = _fact_fused["fact_text"]
                _typed_evidence = _fact_fused["evidence"]
            except Exception as _fact_fallback_exc:
                logger.debug("[unified_facts] render fallback skip: %s", _fact_fallback_exc)

        profile              = await profile_future
        mid_term_text        = await mid_term_future
        if _wm_anchor:
            from core.memory.topic_excerpts import project
            _wm_anchor = project(_wm_anchor.rows, [mid_term_text],
                                 {ref for _, ids in getattr(mid_term_text, "rows", ()) for ref in ids})
        if _wm_diag:
            _wm_diag["anchor_chars"] = len(_wm_anchor)
            _wm_diag["anchor_estimated_tokens"] = round(len(_wm_anchor) / 1.7, 1)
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

        forced_dream_id = ""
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
            if (_dream_state.get("char_id") != char_id
                    or _dream_state.get("last_dream_mode", "sandbox") != "sandbox"):
                _forced_left = 0
            if _forced_left:
                forced_dream_id = str(_dream_state.get("last_dream_id") or "")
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

        _life_events_text = ""
        _life_event_ids: list[str] = []
        _reality_timeline_text = ""
        _rumination_cues_text = ""
        _rumination_cue_ids: list[str] = []
        if not _skip_recall and not group_id:
            try:
                from core.memory import life_events as _le
                _le_res = await _le.recall_life_events_context(
                    scope, query=_recall_query, query_vec=_query_vec,
                    occurred_after=_since_ts, occurred_before=_until_ts,
                    limit=5, max_chars=500,
                )
                _life_events_text = str(_le_res.get("text") or "")
                _life_event_ids = list(_le_res.get("event_ids") or [])
            except Exception as _lee:
                logger.debug("[pipeline.fetch_context] life_events recall skip: %s", _lee)
            try:
                from core.memory.reality_timeline import build_reality_timeline as _build_tl
                _reality_timeline_text = _build_tl(scope)
            except Exception as _tle:
                logger.debug("[pipeline.fetch_context] reality_timeline skip: %s", _tle)
        character_reference_notes = []
        if (character_reference_query and not group_id and not _skip_recall
                and recall_policy != "none" and scope.domain == "reality"):
            try:
                from core.character_reference_notes import match_reference_notes

                character_reference_notes = await asyncio.to_thread(
                    match_reference_notes, uid, char_id, character_reference_query, space_id=space_id,
                )
            except Exception:
                logger.debug("[pipeline.fetch_context] character reference notes unavailable")

        if not group_id and recall_policy != "none":
            try:
                from core.memory.rumination import select_association
                quoted = reply_context or _turn_interp.get("is_transcript") or any(
                    part.get("assertion_status") == "quoted" for part in _turn_interp.get("segments", [])
                )
                _rum_res = {} if quoted else select_association(scope, content)
                _rumination_cues_text = str(_rum_res.get("text") or "")
                _rumination_cue_ids = list(_rum_res.get("cue_ids") or [])
            except Exception as _re:
                logger.debug("[pipeline.fetch_context] rumination_cues skip: %s", _re)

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
                "life_event_ids": _life_event_ids,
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
                # 批次 02 §3 观测：本轮语境解释摘要（不含正文）
                "turn_interpretation": (
                    {k: _turn_interp.get(k) for k in
                     ("speech_act", "assertion_status", "subject_hint",
                      "is_transcript", "confidence")}
                    if _turn_interp else None
                ),
                # 批次 01 §2.6 观测：线程迁移/各通道召回 ID/入选与抑制/
                # 版本号前后/闸门原因（脱敏：只含 ID 与计数，不含正文）
                "working_memory": _wm_diag or None,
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

        # 批次 06（D2）：未入选候选及原因——供 Prompt 组装记录说明
        # 「为什么其他候选没进入」（与 recall_trace 同源，不另建 trace）
        _assembly_rejected: list = []
        try:
            _seen_rejected: set = set()
            for _supp in ((_wm_diag.get("recall") or {}).get("suppressed")
                          or []):
                _sid = str(_supp.get("id") or "")
                if _sid and _sid not in _seen_rejected:
                    _seen_rejected.add(_sid)
                    _assembly_rejected.append(
                        {"id": _sid,
                         "reason": str(_supp.get("reason") or "suppressed")})
            for _rid in ((_dossier_suppression or {}).get(
                    "removed_event_ids") or []):
                _rid = str(_rid or "")
                if _rid and _rid not in _seen_rejected:
                    _seen_rejected.add(_rid)
                    _assembly_rejected.append(
                        {"id": _rid, "reason": "dossier_overlap_suppressed"})
        except Exception:
            _assembly_rejected = []

        fetched_context = {
            "history":             history,
            "profile":             profile,
            "relation":            relation,
            "group_context":       recent_group_ctx,
            "user_identity_text":  user_identity_text,
            "user_facts_text":     user_facts_text,
            "fact_text":           _fact_text,
            "event_search_result": event_search_result,
            "character_reference_notes": character_reference_notes,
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
            "_forced_dream_id": forced_dream_id,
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
            # 批次 02：Turn Interpretation（§3）——下游事实写入闸门与
            # Prompt 说话人边界消费；原始 content 不受其影响
            "turn_interpretation": _turn_interp,
            # 批次 01：Thread Anchor 文本（§2.4）与合并标签（§5.4）
            "thread_anchor_text": _wm_anchor,
            "reading_continuation": _reading_continuation,
            # 批次 06：组装未入选候选（pipeline 透传进 PromptContext）
            "assembly_rejected": _assembly_rejected,
            "typed_evidence": _typed_evidence,
            "merged_tags": _wm_merged_tags,
            "merged_tag_sources": _wm_merged_tag_sources,
            "working_memory_diag": _wm_diag,
            "_continuity_private": not group_id,
            "hardware_jobs_text": _hardware_jobs_text,
            "curator_context": {
                "life_events_text": _life_events_text,
                "life_event_ids": _life_event_ids,
                "reality_timeline_text": _reality_timeline_text,
                "rumination_cues_text": _rumination_cues_text,
                "rumination_cue_ids": _rumination_cue_ids,
            },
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
