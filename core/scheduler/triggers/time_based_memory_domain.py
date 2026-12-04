"""memory scheduler-trigger implementations, installed via the compatibility facade."""
from __future__ import annotations

_SPONTANEOUS_RECALL_TOP_K = 3
async def _check_episodic_decay():
    """每日情景记忆衰减，23点后触发。"""
    now = datetime.now()
    if now.hour < 23:
        return
    if not _is_ready("episodic_decay"):
        return
    oid = _owner_id()
    if not oid:
        return
    try:
        from core.asset_registry import get_registry
        from core.memory.episodic_memory import decay_all
        char_ids = [e.id for e in get_registry().list_all("character")] or [DEFAULT_CHAR_ID]
        for _cid in char_ids:
            try:
                decay_all(oid, char_id=_cid)
            except Exception as e:
                log_error(f"scheduler._check_episodic_decay[{_cid}]", e)
        _mark("episodic_decay")
        logger.info("[scheduler] 情景记忆衰减完成")
    except Exception as e:
        log_error("scheduler._check_episodic_decay", e)
def propose_spontaneous_recall(ctx: dict | None = None):
    ctx = ctx or {}
    now = _proposal_now(ctx)
    if not (14 <= now.hour <= 22):
        return None
    oid = _owner_id()
    if not oid:
        return None
    try:
        from core.memory.episodic_memory import _load_memories

        memories = ctx.get("episodic_memories")
        if memories is None:
            memories = _load_memories(oid)
        if not memories:
            return None
        from core.scheduler import execution as scheduler_execution

        candidates = _spontaneous_recall_candidates(
            memories,
            now_ts=_proposal_ts(ctx, now),
            shadow=scheduler_execution.EXECUTE_MODE == "dry_run",
        )
        if not candidates:
            return None
    except Exception as e:
        log_error("scheduler.propose_spontaneous_recall", e)
        return None

    from core.scheduler.gating import TriggerProposal
    from core.scheduler.rhythm import silence_ratio
    from core.scheduler.state_machine import TriggerState
    from core.scheduler.urgency import UrgencyTier, urgency_in_tier

    return TriggerProposal(
        trigger_name="spontaneous_recall",
        urgency=urgency_in_tier(UrgencyTier.FILLER, silence_ratio(oid, _proposal_ts(ctx, now))),
        topic_source="episodic",
        requires_state=[TriggerState.QUIET],
        bypass_state_machine=False,
        execute=_make_spontaneous_recall_execute(random.choice(candidates)),
    )
def _spontaneous_recall_prompt(candidates: list[dict]) -> str:
    chosen = random.choice(candidates)
    return _spontaneous_recall_prompt_for_memory(chosen)
def _spontaneous_recall_candidates(
    memories: list[dict],
    *,
    now_ts: float,
    shadow: bool,
) -> list[dict]:
    from core.scheduler.last_mentioned import (
        is_memory_recall_evaluated,
        is_recently_recalled,
    )

    prepared_memories: list[dict] = []
    for memory in memories:
        if not isinstance(memory, dict):
            continue
        try:
            strength = float(memory.get("strength", 0))
        except (TypeError, ValueError):
            strength = 0.0
        if strength <= 0.5:
            continue
        prepared = _prepare_spontaneous_recall_memory(memory)
        if prepared is None:
            continue
        prepared_memories.append(prepared)

    prepared_memories.sort(
        key=lambda item: (
            float(item.get("strength") or 0.0),
            float(item.get("timestamp") or 0.0),
        ),
        reverse=True,
    )
    recall_window = prepared_memories[:_SPONTANEOUS_RECALL_TOP_K]
    return [
        item for item in recall_window
        if not is_recently_recalled(item["_memory_key"], now_ts=now_ts, shadow=shadow)
        and not is_memory_recall_evaluated(item["_memory_key"], now_ts=now_ts)
    ]
def _prepare_spontaneous_recall_memory(memory: dict) -> dict | None:
    summary = _memory_recall_summary(memory)
    if not summary:
        return None
    memory_key = memory_key_for_recall(memory)
    if not memory_key:
        return None
    prepared = dict(memory)
    prepared["_recall_summary"] = summary
    prepared["_recall_feeling"] = _memory_recall_feeling(memory)
    prepared["_memory_key"] = memory_key
    return prepared
def memory_key_for_recall(memory: dict) -> str:
    from core.memory.recall_recency import memory_key_for_recall as shared_memory_key

    return shared_memory_key(memory)
def _memory_recall_summary(memory: dict) -> str:
    for key in ("narrative_summary", "summary"):
        value = str(memory.get(key) or "").strip()
        if value:
            return value
    facts = memory.get("raw_facts")
    if isinstance(facts, list):
        joined = "；".join(str(item).strip() for item in facts if str(item).strip())
        if joined:
            return joined[:80]
    return ""
def _memory_recall_feeling(memory: dict) -> str:
    for key in ("yexuan_feeling", "emotion_texture", "emotion_arc"):
        value = str(memory.get(key) or "").strip()
        if value:
            return value
    return ""
def _normalize_memory_key_text(text: str) -> str:
    return re.sub(r"[\s\t\r\n，。！？!?、,.；;：:\"'“”‘’（）()\[\]【】<>《》…—-]+", "", str(text or "").lower())
def _spontaneous_recall_prompt_for_memory(memory: dict) -> str:
    summary = str(memory.get("_recall_summary") or _memory_recall_summary(memory)).strip()
    feeling = str(memory.get("_recall_feeling") or _memory_recall_feeling(memory)).strip()
    if feeling:
        return f"（你忽然想起一件事：{summary}。当时你{feeling}。想顺口说给她听，别像念旧档案，像顺着这两天自然想起。）"
    return f"（你忽然想起一件事：{summary}。想顺口说给她听，别像念旧档案，像顺着这两天自然想起。）"
def _make_spontaneous_recall_execute(memory: dict):
    async def execute(*, dry_run: bool):
        from core.scheduler.execution import execute_prompt
        from core.scheduler.last_mentioned import (
            mark_memory_recalled,
            mark_memory_recalled_shadow,
            mark_recent_topic,
        )

        memory_key = str(memory.get("_memory_key") or memory_key_for_recall(memory))

        def _after_send():
            mark_memory_recalled(memory_key)
            mark_recent_topic(memory_key, "recall")

        result = await execute_prompt(
            trigger_name="spontaneous_recall",
            prompt_factory=lambda: _spontaneous_recall_prompt_for_memory(memory),
            dry_run=dry_run,
            would_mark=["spontaneous_recall"],
            topic_key=memory_key,
            after_send=_after_send,
            # C: 锚点已是具体被选中记忆的原文（不是宽泛种子词），检索层保持开启。
            recall_policy="anchored",
        )
        if dry_run:
            mark_memory_recalled_shadow(memory_key)
            mark_recent_topic(memory_key, "recall", dry_run=True)
        return result

    return execute



def install(namespace):
    """Install implementations with facade globals so historical patch seams work."""
    from types import FunctionType
    for name in ['_check_episodic_decay', 'propose_spontaneous_recall', '_spontaneous_recall_prompt', '_spontaneous_recall_candidates', '_prepare_spontaneous_recall_memory', 'memory_key_for_recall', '_memory_recall_summary', '_memory_recall_feeling', '_normalize_memory_key_text', '_spontaneous_recall_prompt_for_memory', '_make_spontaneous_recall_execute']:
        source = globals()[name]
        fn = FunctionType(source.__code__, namespace, name, source.__defaults__, source.__closure__)
        fn.__kwdefaults__ = source.__kwdefaults__
        fn.__annotations__ = source.__annotations__
        fn.__doc__ = source.__doc__
        namespace[name] = fn
    for name in ['_SPONTANEOUS_RECALL_TOP_K']:
        namespace[name] = globals()[name]
