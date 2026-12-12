"""
core/memory/fixation_midterm.py — fixation 阶段 2：中期摘要与情绪段落跟踪（拆分自 fixation_pipeline，行为不变）。
"""

import time
from core.memory.scope import MemoryScope
from core.data_paths import DEFAULT_CHAR_ID
import logging

logger = logging.getLogger("core.memory.fixation_pipeline")


class _FacadeProxy:
    """惰性门面代理：fixation 家族内部互调一律经 fixation_pipeline 门面解析，
    保证 patch 在门面模块上的符号能穿透到每个子模块调用点（与 handler 转发同一契约）。"""

    def __getattr__(self, name):
        from core.memory import fixation_pipeline
        return getattr(fixation_pipeline, name)


_facade = _FacadeProxy()

from core.memory.fixation_state import (_get_scope_from_payload, _load_fixation_state, _log_fixation, _save_fixation_state)



# M2：情绪段落（一次争执/情绪波动整段入库）关闭条件
_RUN_CALM_CLOSE_TURNS = 3        # 连续 3 轮非 sad/angry 即收尾


_RUN_MAX_LEN = 12                # 段落长度上限（防 mid_term 20 条上限把前面挤掉）


_RUN_IDLE_SECONDS = 30 * 60      # 距上次追加超过 30 分钟视为已收尾




# ═══════════════════════════════════════════════════════════════════════════════
# Job 2 — summarize_to_midterm（slow_queue handler）
# ═══════════════════════════════════════════════════════════════════════════════

async def summarize_to_midterm(
    turn_id: str,
    uid: str,
    user_msg: str,
    reply: str,
    tags: list[str],
    emotion: str = "neutral",
    *,
    char_id: str = DEFAULT_CHAR_ID,
    source: str = "",
    memory_strength: float = 1.0,
    force_reflect: bool = False,
    trigger_name: str = "",
    input_modality: str = "",
    asr_low_confidence: bool = False,
    source_refs: list[str] | None = None,
    source_at: float | None = None,
) -> str | None:
    """
    LLM 压缩单轮对话到 mid_term，写入血缘字段。
    幂等：source_turn_id 已存在则跳过。
    完成后检查 eager 触发条件，满足则入队 reflect_to_episodic。

    返回 mid_id（已写入）或 None（跳过）。
    """
    from core.memory import locks, mid_term as _mt
    from core.memory.lineage import event_ids_for_turn
    from core import llm_client
    from core.post_process import slow_queue

    _ts_start = time.time()

    async with locks.uid_lock(uid):
        from core.conversation_recovery import hidden
        from core.memory.scope import MemoryScope
        if hidden(MemoryScope.reality_scope(str(uid), char_id), turn_id):
            return None
        existing = _mt.load(uid, char_id=char_id)
        if any(e.get("source_turn_id") == turn_id for e in existing):
            logger.debug(f"[fixation] summarize_to_midterm 幂等命中: turn_id={turn_id}")
            mid = next(e for e in existing if e.get("source_turn_id") == turn_id)
            if mid.get("mid_id"):
                _facade._complete_summary_followups(uid,char_id,mid["mid_id"],emotion,force_reflect)
            return None

    summary = await llm_client.summarize_turn(
        user_msg, reply, tags=tags, is_trigger_turn=bool(trigger_name), char_id=char_id,
    )
    if not summary:
        raise RuntimeError("summary_synthesis_empty")

    mid_id = f"mt_{uid}_{int(time.time() * 1000)}"
    async with locks.uid_lock(uid):
        from core.conversation_recovery import hidden
        from core.memory.scope import MemoryScope
        if hidden(MemoryScope.reality_scope(str(uid), char_id), turn_id):
            return None
        existing = _mt.load(uid, char_id=char_id)
        if any(e.get("source_turn_id") == turn_id for e in existing):
            logger.debug(f"[fixation] summarize_to_midterm 幂等命中: turn_id={turn_id}")
            mid = next(e for e in existing if e.get("source_turn_id") == turn_id)
            if mid.get("mid_id"):
                _facade._complete_summary_followups(uid,char_id,mid["mid_id"],emotion,force_reflect)
            return None
        append_kwargs = {"char_id": char_id}
        if source_refs:
            append_kwargs["source_refs"] = source_refs
        if source:
            append_kwargs["source"] = source
        if memory_strength != 1.0:
            append_kwargs["memory_strength"] = memory_strength
        if trigger_name:
            append_kwargs["is_trigger_turn"] = True
        if input_modality == "voice":
            # A3：语音轮摘要加「（语音）」前缀并打标，供 M3 降权消费。
            append_kwargs["input_modality"] = "voice"
            append_kwargs["asr_low_confidence"] = bool(asr_low_confidence)
            if not summary.startswith("（语音）"):
                summary = "（语音）" + summary
        _mt.append(
            uid,
            summary,
            tags=tags,
            mid_id=mid_id,
            source_turn_id=turn_id,
            source_event_ids=event_ids_for_turn(turn_id, is_trigger_turn=bool(trigger_name)),
            occurred_at=source_at or _facade._parse_turn_ms(turn_id),
            **append_kwargs,
        )
        if not any(e.get("mid_id")==mid_id for e in _mt.load(uid,char_id=char_id)):
            raise RuntimeError("summary_commit_incomplete")
        from core.memory.provenance_log import append as _prov_append
        _prov_append(
            uid, char_id,
            artifact="mid_term",
            after_gist=summary[:120],
            trigger_signal=(user_msg or "")[:120],
            turn_id=turn_id,
            source_event_ids=event_ids_for_turn(turn_id, is_trigger_turn=bool(trigger_name)),
        )

    duration_ms = int((time.time() - _ts_start) * 1000)
    _facade._log_fixation("summarize_to_midterm", uid, {
        "mid_id": mid_id, "turn_id": turn_id, "duration_ms": duration_ms,
    }, "ok")

    async with locks.uid_lock(uid):
        _facade._complete_summary_followups(uid,char_id,mid_id,emotion,force_reflect)
    return mid_id




def _complete_summary_followups(uid: str, char_id: str, mid_id: str, emotion: str, force_reflect: bool) -> None:
    """Called under uid_lock, including summary replay after its canonical write."""
    from core.post_process import slow_queue
    # 情绪段落缓冲（M2）：sad/angry 轮不再逐轮 reflect，而是并入 open_emotional_run，
    # 段落收尾时整段入队一次。happy / force_reflect 保持 eager。
    eager = bool(force_reflect)
    if not force_reflect:
        _closed_runs, _in_run = _facade._advance_emotional_run(uid, char_id, mid_id, emotion, time.time())
        if emotion == "happy" and not _in_run:
            eager = True
    if eager:
        slow_queue.enqueue("reflect_to_episodic", {
            "uid": uid,
            "mid_ids": [mid_id],
            "trigger": "eager",
            "char_id": char_id,
            "scope": MemoryScope.reality_scope(str(uid), char_id).to_payload(),
        })
        logger.info(f"[fixation] reflect_to_episodic eager 已入队: uid={uid} emotion={emotion}")



_QUOTE_PER_MSG = 120


_QUOTE_TOTAL = 1200




def _is_low_conf_voice(entry: dict) -> bool:
    """A3 语音标记（input_modality=voice 且 asr_low_confidence）；字段缺失按非语音处理。"""
    return entry.get("input_modality") == "voice" and bool(entry.get("asr_low_confidence"))




def _collect_user_quotes(uid: str, char_id: str, entries: list[dict]) -> str:
    """按 source_event_ids 取对应的用户原话（每条 ≤120 字、总 ≤1200 字）。fail-open，取不到返回空串。"""
    try:
        from core.memory import event_query
        scope = MemoryScope.reality_scope(str(uid), char_id)
        lines: list[str] = []
        total = 0
        for e in entries:
            for event_id in e.get("source_event_ids") or []:
                if not str(event_id).endswith(":user"):
                    continue
                event = event_query.get_event(scope, str(event_id))
                if not event or event.get("tombstoned"):
                    continue
                text = (event.get("memory_text") or event.get("raw_text") or "").strip()
                if not text:
                    continue
                text = text[:_QUOTE_PER_MSG]
                if total + len(text) > _QUOTE_TOTAL:
                    return "\n".join(lines)
                lines.append(f"- {text}")
                total += len(text)
        return "\n".join(lines)
    except Exception as exc:
        logger.debug("[fixation] user quotes lookup failed (fail-open): %s", exc)
        return ""




def _enqueue_emotional_run(uid: str, char_id: str, mid_ids: list[str]) -> None:
    from core.post_process import slow_queue
    slow_queue.enqueue("reflect_to_episodic", {
        "uid": uid,
        "mid_ids": list(mid_ids),
        "trigger": "emotional_run",
        "char_id": char_id,
        "scope": MemoryScope.reality_scope(str(uid), char_id).to_payload(),
    })
    logger.info(f"[fixation] reflect_to_episodic emotional_run 已入队: uid={uid} mids={len(mid_ids)}")




def _advance_emotional_run(
    uid: str, char_id: str, mid_id: str, emotion: str, now: float,
) -> tuple[list[list[str]], bool]:
    """在调用方持有 uid_lock 时推进情绪段落缓冲。

    返回 (本次需要入队 reflect 的已关闭段落 mid_ids 列表, 当前轮是否并入了打开中的段落)。
    run 打开期间后续每轮（不论情绪）都追加；连续 3 轮非 sad/angry、距上次追加超 30 分钟、
    或长度达 12 时关闭。
    """
    state = _facade._load_fixation_state(uid, char_id=char_id)
    run = state.get("open_emotional_run")
    if isinstance(run,dict) and mid_id in (run.get("mid_ids") or []):
        return [], True
    closed: list[list[str]] = []
    dirty = False
    hot = emotion in ("sad", "angry")

    if isinstance(run, dict) and run.get("mid_ids"):
        if now - float(run.get("last_at") or 0.0) > _RUN_IDLE_SECONDS:
            closed.append(list(run["mid_ids"]))
            run = None
            dirty = True
    else:
        run = None

    in_run = False
    if run is None and hot:
        run = {"started_at": now, "last_at": now, "mid_ids": [], "calm_streak": 0}
    if run is not None:
        run["mid_ids"].append(mid_id)
        run["last_at"] = now
        run["calm_streak"] = 0 if hot else int(run.get("calm_streak", 0)) + 1
        in_run = True
        dirty = True
        if run["calm_streak"] >= _RUN_CALM_CLOSE_TURNS or len(run["mid_ids"]) >= _RUN_MAX_LEN:
            closed.append(list(run["mid_ids"]))
            run = None

    if dirty:
        # Persist downstream work before clearing a closed run. A replay of
        # the old state re-admits the same durable ID rather than losing it.
        for mids in closed:
            _facade._enqueue_emotional_run(uid,char_id,mids)
        state["open_emotional_run"] = run
        _facade._save_fixation_state(uid, state, char_id=char_id)
    return closed, in_run




async def close_stale_emotional_run(uid: str, char_id: str, now: float | None = None) -> bool:
    """episodic_sweep 调用：打开中的情绪段落超过 30 分钟无新轮次则收尾入队。返回是否入队。"""
    from core.memory import locks
    now = time.time() if now is None else now
    async with locks.uid_lock(uid):
        state = _facade._load_fixation_state(uid, char_id=char_id)
        run = state.get("open_emotional_run")
        if not isinstance(run, dict) or not run.get("mid_ids"):
            return False
        if now - float(run.get("last_at") or 0.0) <= _RUN_IDLE_SECONDS:
            return False
        mids = list(run["mid_ids"])
        _facade._enqueue_emotional_run(uid, char_id, mids)
        state["open_emotional_run"] = None
        _facade._save_fixation_state(uid, state, char_id=char_id)
    return True




async def handler_summarize_to_midterm(payload: dict) -> None:
    # D2/X3 isolation: skip mid-term summarization for turns where dream impressions,
    # web-search recall, or an active coplay session were active — prevents
    # non-reality (or not-yet-consolidated coplay) facts from being promoted into
    # episodic/identity via the normal consolidation chain. Coplay's own memory
    # flowback lives in game_log (Brief 42), not mid_term/episodic/identity.
    _echo_reason = (
        "dream_echo" if payload.get("dream_echo")
        else "web_echo" if payload.get("web_echo")
        else "coplay_echo" if payload.get("coplay_echo")
        else None
    )
    if _echo_reason is None:
        from core.memory.source_policy import is_isolated
        if is_isolated(payload.get("source")):
            _echo_reason = f"source:{payload['source']}"
    if _echo_reason:
        from core.runtime_signal_observability import record

        record(
            category="boundary_invariants",
            code="midterm_write_skipped_for_isolated_source",
            status="ok",
            context={"source": _echo_reason},
        )
        logger.debug("[fixation] handler_summarize_to_midterm skipped (%s=True)", _echo_reason)
        return
    scope = _facade._get_scope_from_payload(payload, "handler_summarize_to_midterm")
    kwargs = {
        "turn_id": payload["turn_id"],
        "uid": scope.uid,
        "user_msg": payload["user_content"],
        "reply": payload["reply"],
        "tags": payload.get("tags", []),
        "emotion": payload.get("emotion", "neutral"),
        "char_id": scope.character_id,
    }
    if payload.get("source"):
        kwargs["source"] = payload["source"]
    if payload.get("source_refs"):
        kwargs["source_refs"] = payload["source_refs"]
    if payload.get("source_at"):
        kwargs["source_at"] = payload["source_at"]
    if "memory_strength" in payload:
        kwargs["memory_strength"] = payload["memory_strength"]
    if payload.get("force_reflect"):
        kwargs["force_reflect"] = True
    if payload.get("trigger_name"):
        kwargs["trigger_name"] = payload["trigger_name"]
    if payload.get("input_modality") == "voice":
        kwargs["input_modality"] = "voice"
        kwargs["asr_low_confidence"] = bool(payload.get("asr_low_confidence"))
    await _facade.summarize_to_midterm(
        **kwargs,
    )
