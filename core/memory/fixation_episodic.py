"""
core/memory/fixation_episodic.py — fixation 阶段 3：情景记忆提炼与时间/冲突闭合（拆分自 fixation_pipeline，行为不变）。
"""

import json
import re
import time
from datetime import datetime, timedelta
from typing import Literal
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

from core.memory.fixation_state import (_DATE_MDY_RE, _WEEKDAY_BY_CN, _enqueue_identity_if_due, _get_scope_from_payload, _log_fixation, _refresh_fixation_from_evidence, _should_consolidate)
from core.memory import fixation_midterm as _fixation_midterm


_CLOSURE_MATCH_WINDOW_SECONDS = 72 * 3600


_RESOLVED_STRENGTH_FLOOR = 0.2


_EPISODE_KINDS = {"conflict", "emotional", "ordinary"}


_EPISODE_OUTCOMES = {"repaired", "clarified", "unresolved", "paused"}


_REPAIR_LOOKBACK_SECONDS = 72 * 3600




# ── LLM prompt 模板 ────────────────────────────────────────────────────────────
_REFLECT_PROMPT_TEMPLATE = """\
你是一个对话记录分析器。请分析下面这些近期对话摘要，提炼出一条情景记忆，只输出JSON，不要有任何多余文字：
{{
  "user_said": ["{pronoun}明确说出的内容，尽量贴原话", "..."],
  "char_reading": ["{char_name}当时的理解/推测（这是理解，不是{pronoun}说过的话）", "..."],
  "topic_keywords": ["话题词1", "话题词2", "话题词3"],
  "emotion_peak": "neutral/happy/sad/gentle/surprised/angry 中选一个",
  "emotion_texture": "最有重量的情绪质感描述，20字以内，可留空",
  "emotion_arc": "情绪流动方向，10字以内，可留空",
  "user_state": "用户当时的状态短语，如 stressed_about_work / tired（这是{char_name}的推测，不是用户原话）",
  "narrative_summary": "一句自然语言描述这段时期发生了什么，15字以内，供{char_name}回忆用",
  "repairs_conflict": true/false,
  "is_closure": true/false,
  "closure_keywords": ["被结束或更新的事情关键词，如西瓜、考试；is_closure为false时为空数组"],
  "is_state_change": true/false,
  "temporal_ref": "future/past/none 中选一个",
  "event_time_hint": "明天/周末/下周三/具体日期，无则空字符串",
  "strength": 0到1之间的浮点数（以后回想你们的关系时，这件事有多大代表性、还需要记得多久。情绪激烈本身不代表重要；一次争执里的多轮来回只算一件事）,
  "emotional_intensity": 0到1之间的浮点数（当时情绪有多激烈，仅作记录，不代表重要程度）
}}
修复判定：这段内容是在为之前发生过的争执/误会做澄清、道歉或和好时，repairs_conflict=true，否则为 false。
完结/更新判定：用户明确表示先前提过的事情已经完成、结束、取消或状态已更新时，is_closure=true，
例如“吃完了”“考完了”“不去了”“已经到了”；closure_keywords 只列被结束或更新的事情关键词。
状态变更判定：is_closure=true 且这是持久状态的翻转（换了工作、搬了家、分手了、戒掉某习惯），
而不是一次性事件的完结（吃完了、考完了）时，is_state_change=true，否则 is_state_change=false。
时间判定：主要指向未来的计划或事件时 temporal_ref=future，并原样提取简短 event_time_hint；
主要回顾过去时 temporal_ref=past；没有明确时间指向时 temporal_ref=none 且 event_time_hint 为空。
重要：用第三人称客观陈述，不要使用文学化语言，不要写动作描写。"""



_REFLECT_RUN_ADDENDUM = """

这批摘要是同一段连续的情绪/争执过程（从起因到收尾），请把它作为【一条】完整记忆来写：包含起因、经过、澄清或道歉、最后的结果。
在 JSON 里额外输出以下字段：
  "episode_kind": "conflict/emotional/ordinary 中选一个（双方有分歧或争执为 conflict；单方情绪波动为 emotional）",
  "outcome": "repaired/clarified/unresolved/paused 中选一个（和好=repaired；说清楚了但没道歉=clarified；还没解决=unresolved；暂时搁置=paused）",
  "repair_note": "怎么收尾的（谁澄清了什么、谁道歉、最后状态），40字以内，没有则为空字符串"
"""




# ═══════════════════════════════════════════════════════════════════════════════
# 校验函数（内部）
# ═══════════════════════════════════════════════════════════════════════════════

def _validate_episode(data: dict) -> bool:
    if not isinstance(data, dict):
        return False
    if not isinstance(data.get("is_closure"), bool):
        data["is_closure"] = False
    if not isinstance(data.get("is_state_change"), bool):
        data["is_state_change"] = False
    closure_keywords = data.get("closure_keywords")
    if not isinstance(closure_keywords, list):
        data["closure_keywords"] = []
    else:
        data["closure_keywords"] = [
            keyword.strip()
            for keyword in closure_keywords
            if isinstance(keyword, str) and keyword.strip()
        ]
    if data.get("temporal_ref") not in ("future", "past", "none"):
        data["temporal_ref"] = "none"
    if not isinstance(data.get("event_time_hint"), str):
        data["event_time_hint"] = ""
    else:
        data["event_time_hint"] = data["event_time_hint"].strip()
    # M3：user_said / char_reading 是新字段，raw_facts 保留为两者合并（兼容老读者）；
    # 旧输出只有 raw_facts 时 user_said/char_reading 视为缺省。
    for _k in ("user_said", "char_reading"):
        _v = data.get(_k)
        data[_k] = [x.strip() for x in _v if isinstance(x, str) and x.strip()] if isinstance(_v, list) else []
    if not isinstance(data.get("raw_facts"), list) or not data.get("raw_facts"):
        merged = [*data["user_said"], *data["char_reading"]]
        if merged:
            data["raw_facts"] = merged
    for key in ("raw_facts", "topic_keywords", "emotion_peak", "strength"):
        if key not in data:
            return False
    if not isinstance(data["raw_facts"], list) or len(data["raw_facts"]) == 0:
        return False
    if not isinstance(data["topic_keywords"], list) or len(data["topic_keywords"]) == 0:
        return False
    if data["emotion_peak"] not in {"neutral", "happy", "sad", "gentle", "surprised", "angry"}:
        return False
    try:
        s = float(data["strength"])
        if not (0.0 <= s <= 1.0):
            return False
    except (TypeError, ValueError):
        return False
    # M2 可选字段：缺失/非法一律回退默认，不影响旧输出
    data["repairs_conflict"] = data.get("repairs_conflict") is True
    if data.get("episode_kind") not in _EPISODE_KINDS:
        data["episode_kind"] = None
    if data.get("outcome") not in _EPISODE_OUTCOMES:
        data["outcome"] = None
    note = data.get("repair_note")
    data["repair_note"] = note.strip()[:40] if isinstance(note, str) else ""
    # emotional_intensity 可选：缺失/非法按 None 处理（旧输出兼容）
    try:
        ei = float(data["emotional_intensity"])
        data["emotional_intensity"] = ei if 0.0 <= ei <= 1.0 else None
    except (KeyError, TypeError, ValueError):
        data["emotional_intensity"] = None
    return True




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




# ═══════════════════════════════════════════════════════════════════════════════
# Job 3 — reflect_to_episodic（slow_queue handler）
# ═══════════════════════════════════════════════════════════════════════════════

async def reflect_to_episodic(
    uid: str,
    mid_ids: list[str],
    trigger: Literal["eager", "sweep", "emotional_run"] = "eager",
    *,
    char_id: str = DEFAULT_CHAR_ID,
) -> str | None:
    """
    将一批 mid_term 条目合并反思为一条 episodic 记忆。
    幂等：已 promoted 或已生成对应 episodic 的条目跳过。
    完成后更新 fixation_state，如达阈值则入队 consolidate_to_identity。

    返回 ep_id（已写入）或 None（跳过）。
    """
    from core.memory import locks, mid_term as _mt
    from core.memory.lineage import normalize_source_event_ids
    from core.memory.episodic_memory import write_episode, _load_memories, _save_memories, _rebuild_index
    from core import llm_client
    from core.post_process import slow_queue
    from core.config_loader import get_config
    from core.llm_output_validator import record_failure, reset as _reset

    _ts_start = time.time()
    mid_ids_set = set(mid_ids)
    ep_id: str | None = None

    async with locks.uid_lock(uid):
        all_events = _mt.load(uid, char_id=char_id)

        # 只处理请求的、且未晋升的条目；触发轮（无真实用户输入）不铸造 episodic
        trigger_skipped = [
            e for e in all_events
            if e.get("mid_id") in mid_ids_set
            and not e.get("promoted_to_episodic_id")
            and e.get("is_trigger_turn")
        ]
        if trigger_skipped:
            logger.info(
                "[fixation.reflect_to_episodic] 跳过触发轮 mid_term 条目 uid=%s ids=%s",
                uid, [e.get("mid_id") for e in trigger_skipped],
            )
        to_process = [
            e for e in all_events
            if e.get("mid_id") in mid_ids_set
            and not e.get("promoted_to_episodic_id")
            and not e.get("is_trigger_turn")
        ]
        from core.memory.source_policy import role_source_allowed
        to_process = [e for e in to_process if role_source_allowed(e.get("source")) and not e.get("invalidated")]

        if not to_process:
            _facade._enqueue_identity_if_due(uid,char_id,_facade._refresh_fixation_from_evidence(uid,char_id,_load_memories(uid,char_id=char_id)))
            _facade._log_fixation("reflect_to_episodic", uid, {
                "mid_ids": mid_ids, "trigger": trigger,
            }, "ok", "already promoted")
            return None

        # 幂等：检查 episodic 里是否已有相同 source_mid_ids 的条目
        existing_eps = _load_memories(uid, char_id=char_id)
        covered = {mid:ep["id"] for ep in existing_eps if ep.get("id")
            for mid in (ep.get("source_mid_ids") or []) if mid in mid_ids_set}
        for e in to_process:
            if e.get("mid_id") in covered:
                _mt.mark_promoted(uid,e["mid_id"],covered[e["mid_id"]],char_id=char_id)
        if any(e.get("mid_id") in covered and e.get("promoted_to_episodic_id") != covered[e["mid_id"]]
               for e in _mt.load(uid,char_id=char_id)):
            raise RuntimeError("reflection_lineage_commit_incomplete")
        to_process = [e for e in to_process if e.get("mid_id") not in covered]
        if not to_process:
            _facade._enqueue_identity_if_due(uid,char_id,_facade._refresh_fixation_from_evidence(uid,char_id,existing_eps))
            return None

        # 构造 LLM 输入
        from core.character_name_provider import get_char_name
        try:
            char_name = get_char_name(char_id)
        except (ValueError, FileNotFoundError):
            char_name = char_id
        summaries_text = "\n".join(
            f"{i+1}. {e.get('summary', '')}"
            for i, e in enumerate(to_process)
        )
        from core.memory.user_facts import get_user_pronoun as _get_pronoun
        prompt_system = _REFLECT_PROMPT_TEMPLATE.format(
            char_name=char_name,
            pronoun=_get_pronoun(uid, char_id=char_id),
        )
        if trigger == "emotional_run":
            prompt_system += _REFLECT_RUN_ADDENDUM
        base_user = f"对话摘要：\n{summaries_text}"
        _quotes = _facade._collect_user_quotes(uid, char_id, to_process)
        if _quotes:
            base_user += (
                "\n\n用户原话（逐条截取，user_said 请尽量贴这里的原话；摘要里的归属若与原话不符，以原话为准）：\n"
                + _quotes
            )

        # LLM 调用（最多 3 次）
        _fail_key = f"reflect_to_episodic_{uid}"
        data = None
        _last_raw = ""
        for attempt in range(3):
            suffix = "" if attempt == 0 else "\n\n上次输出不符合格式要求，请严格只输出JSON。"
            _last_raw = await llm_client.chat(
                messages=[{"role": "user", "content": prompt_system + "\n\n" + base_user + suffix}],
                max_tokens_override=600 if trigger == "emotional_run" else 400,
                call_category="consolidation",
                char_id=char_id,
            )
            try:
                cleaned = re.sub(r"```json|```", "", _last_raw or "").strip()
                candidate = json.loads(cleaned)
                if _facade._validate_episode(candidate):
                    data = candidate
                    break
            except Exception:
                pass

        if data is None:
            record_failure(_fail_key, (_last_raw or "")[:200], uid)
            _facade._log_fixation("reflect_to_episodic", uid, {
                "mid_ids": mid_ids, "trigger": trigger,
            }, "error", "LLM 解析失败")
            raise RuntimeError("reflection_synthesis_invalid")

        ep_id = f"ep_{int(time.time() * 1000)}"
        if data.get("is_closure"):
            _facade._resolve_matching_open_episodes(
                uid,
                data.get("closure_keywords", []),
                ep_id,
                char_id=char_id,
                state_change=bool(data.get("is_state_change", False)),
            )

        # 过滤平淡内容。closure 已在此前执行，因此中性低强度完结事件也能关闭旧记忆。
        # group 来源（stage 群聊投影）豁免：给底分 0.4，确保群聊事实能进 episodic。
        if (
            data.get("emotion_peak") == "neutral"
            and data.get("strength", 0) < 0.4
            and not data.get("repairs_conflict")  # 为之前争执收尾的修复点不能被平淡过滤丢掉
        ):
            _is_group_source = any(
                str(e.get("source", "")).startswith("group:")
                for e in to_process
            )
            if _is_group_source:
                data["strength"] = 0.4
            else:
                _facade._log_fixation("reflect_to_episodic", uid, {
                    "mid_ids": mid_ids, "trigger": trigger,
                }, "ok", "neutral skip")
                return None

        _now = time.time()
        episode: dict = {
            "id": ep_id,
            "timestamp": _now,
            "occurred_at": _facade._batch_occurred_at(to_process, _now),
            "raw_facts": data.get("raw_facts", []),
            "topic_keywords": data.get("topic_keywords", []),
            "emotion_peak": data.get("emotion_peak", "neutral"),
            "emotion_texture": data.get("emotion_texture", ""),
            "emotion_arc": data.get("emotion_arc", ""),
            "user_state": data.get("user_state", ""),
            "narrative_summary": data.get("narrative_summary", ""),
            "temporal_ref": data.get("temporal_ref", "none"),
            "event_time": None,
            "expires_at": None,
            "strength": data.get("strength", 0.5),
            "emotional_intensity": data.get("emotional_intensity"),
            "retrieval_count": 0,
            "last_retrieved": None,
            # 血缘字段
            "source_mid_ids": [e.get("mid_id") for e in to_process if e.get("mid_id")],
            "source_refs": list(dict.fromkeys(ref for e in to_process for ref in e.get("source_refs", [])))[:20],
            "source_event_ids": normalize_source_event_ids(
                [event_id for e in to_process for event_id in (e.get("source_event_ids") or [])]
            ),
            "consolidated_at": None,
        }
        if data.get("user_said"):
            episode["user_said"] = data["user_said"]
        if data.get("char_reading"):
            episode["char_reading"] = data["char_reading"]
        if to_process and all(_facade._is_low_conf_voice(e) for e in to_process):
            episode["voice_low_confidence"] = True  # A3 标记缺失时恒为 False，不写字段
        _kind = data.get("episode_kind") or ("emotional" if trigger == "emotional_run" else None)
        if _kind:
            episode["episode_kind"] = _kind
        if data.get("outcome") and _kind in ("conflict", "emotional"):
            episode["outcome"] = data["outcome"]
            if data.get("repair_note"):
                episode["repair_note"] = data["repair_note"]
        event_time = _facade._parse_event_time_hint(data.get("event_time_hint", ""))
        if event_time is not None:
            episode["event_time"] = event_time
            if episode["temporal_ref"] == "future":
                episode["expires_at"] = event_time + 86400
        sources = sorted({str(e.get("source") or "") for e in to_process if e.get("source")})
        strength_factors = [
            max(0.0, min(1.0, float(e.get("memory_strength", 1.0))))
            for e in to_process
        ]
        if sources:
            episode["source"] = sources[0] if len(sources) == 1 else sources
        if strength_factors:
            episode["strength"] = round(
                float(episode["strength"]) * min(strength_factors),
                3,
            )

        # Patch A — core dedup: if a similar is_core episode already exists, merge
        # rather than creating a recycled clone with a fresh timestamp (which would
        # bypass the age-based guard in retrieve_fallback and restart the loop).
        _dup_ep = _facade._find_core_duplicate(
            episode.get("topic_keywords", []),
            episode.get("narrative_summary", ""),
            existing_eps,
        )
        if _dup_ep is not None:
            _dup_ep["source_mid_ids"] = list(dict.fromkeys([
                *(_dup_ep.get("source_mid_ids") or []), *episode["source_mid_ids"]]))
            _dup_ep["last_retrieved"] = time.time()
            _dup_ep["retrieval_count"] = _dup_ep.get("retrieval_count", 0) + 1
            _dup_ep["source_event_ids"] = normalize_source_event_ids([
                *(_dup_ep.get("source_event_ids") or []),
                *(episode.get("source_event_ids") or []),
            ])
            _dup_ep["source_refs"] = list(dict.fromkeys([
                *(_dup_ep.get("source_refs") or []), *(episode.get("source_refs") or [])]))[:20]
            _save_memories(uid, existing_eps, char_id=char_id)
            _rebuild_index(uid, existing_eps, char_id=char_id)
            from core.memory.provenance_log import append as _prov_append
            _prov_append(
                uid, char_id,
                artifact="episodic",
                field=str(_dup_ep.get("id") or ""),
                after_gist=(_dup_ep.get("narrative_summary") or "")[:120],
                trigger_signal="core_dedup_merge",
                turn_id=str(_dup_ep.get("id") or ""),
                source_event_ids=_dup_ep.get("source_event_ids"),
            )
            _reset(_fail_key)
            logger.info(
                "[fixation.reflect_to_episodic] core 记忆去重合并 uid=%s dup=%s",
                uid, _dup_ep.get("id"),
            )
            _facade._log_fixation("reflect_to_episodic", uid, {
                "mid_ids": mid_ids, "trigger": trigger,
                "core_dedup": _dup_ep.get("id"),
            }, "ok", "core dedup merge")
            ep_id = _dup_ep["id"]
        else:
            write_episode(uid, episode, char_id=char_id)
            _reset(_fail_key)
            from core.memory.provenance_log import append as _prov_append
            _prov_append(
                uid, char_id,
                artifact="episodic",
                after_gist=(episode.get("narrative_summary") or "")[:120],
                trigger_signal=summaries_text[:120],
                turn_id=ep_id,
                source_event_ids=episode.get("source_event_ids"),
            )
            if data.get("repairs_conflict"):
                _facade._attach_repair_to_conflict(uid, char_id, episode, data.get("repair_note") or "")
            # 语义索引（fail-open，不阻塞主流程）
            try:
                from core.memory import vector_store as _vs
                _ep_text = (
                    episode.get("narrative_summary")
                    or episode.get("summary")
                    or " ".join(episode.get("raw_facts") or [])
                ).strip()
                if _ep_text:
                    asyncio.ensure_future(
                        _vs.upsert(uid, char_id, "episodic", ep_id, episode.get("timestamp", 0), _ep_text)
                    )
            except Exception as _vs_e:
                logger.debug("[fixation] vector_store upsert schedule error: %s", _vs_e)

        persisted = next((ep for ep in _load_memories(uid,char_id=char_id) if ep.get("id")==ep_id),None)
        if persisted is None or not set(episode["source_mid_ids"]) <= set(persisted.get("source_mid_ids") or []):
            raise RuntimeError("reflection_episode_commit_incomplete")
        # 回写 mid_term：标记已晋升（指向新建 ep 或合并目标的 id）
        for e in to_process:
            if e.get("mid_id"):
                _mt.mark_promoted(uid, e["mid_id"], ep_id, char_id=char_id)

        if any(e.get("mid_id") in episode["source_mid_ids"] and e.get("promoted_to_episodic_id") != ep_id
               for e in _mt.load(uid,char_id=char_id)):
            raise RuntimeError("reflection_lineage_commit_incomplete")
        state = _facade._refresh_fixation_from_evidence(uid,char_id,_load_memories(uid,char_id=char_id))

    # uid_lock 释放后检查阈值，携带入队时的 char_id 快照
    if _facade._should_consolidate(state):
        slow_queue.enqueue("consolidate_to_identity", {
            "uid": uid,
            "char_id": char_id,
            "scope": MemoryScope.reality_scope(str(uid), char_id).to_payload(),
        })
        logger.info(f"[fixation] consolidate_to_identity 已入队: uid={uid}")

    duration_ms = int((time.time() - _ts_start) * 1000)
    _facade._log_fixation("reflect_to_episodic", uid, {
        "ep_id": ep_id,
        "input_ids": mid_ids,
        "output_id": ep_id,
        "trigger": trigger,
        "duration_ms": duration_ms,
    }, "ok")
    return ep_id




# ═══════════════════════════════════════════════════════════════════════════════
# Job — storyline_evicted_input（slow_queue handler，Brief 80 §3）
#
# 原 digest_evicted_episodes（Brief 46 §1，即时 LLM 压缩写 memory_digest.md）已退役——
# storyline aggregator 吸收了这份职责（00d 裁决 2）。淘汰批次现在只做一件事：暂存进
# storyline_inbox.json，等周频 storyline_weekly 聚合统一消费+清空，省一路即时 LLM 调用。
# 存量 memory_digest.md 原地只读保留，不删数据、不再有新写入。
# ═══════════════════════════════════════════════════════════════════════════════

async def handler_storyline_evicted_input(payload: dict) -> None:
    """把上限裁剪淘汰的 episodic 条目暂存进 storyline_inbox（fail-open，写失败只记日志不重试——
    同原 digest job：这里没有可重新触发的上游事件，重试没有意义）。"""
    from core.memory import storyline as _sl

    scope = _facade._get_scope_from_payload(payload, "handler_storyline_evicted_input")
    episodes = payload.get("episodes", [])
    if not episodes:
        return

    ep_ids = [e.get("id", "") for e in episodes]
    entries = [
        {
            "id": e.get("id", ""),
            "summary": (
                e.get("narrative_summary")
                or e.get("summary")
                or "；".join(e.get("raw_facts") or [])
                or "（无摘要）"
            ),
            "ts": e.get("occurred_at") or e.get("timestamp") or time.time(),
            "strength": e.get("strength", 0.0),
            "source_event_ids": list(e.get("source_event_ids") or []),
        }
        for e in episodes
    ]

    try:
        _sl.append_to_inbox(scope.uid, entries, char_id=scope.character_id)
        _facade._log_fixation("storyline_evicted_input", scope.uid, {
            "ep_ids": ep_ids, "count": len(episodes),
        }, "ok")
    except Exception as e:
        _facade._log_fixation("storyline_evicted_input", scope.uid, {
            "ep_ids": ep_ids, "count": len(episodes),
        }, "error", str(e))

    from core.memory.provenance_log import append as _prov_append
    _prov_append(
        scope.uid, scope.character_id,
        artifact="storyline",
        field="inbox",
        after_gist="；".join(en["summary"] for en in entries)[:120],
        trigger_signal="evict_to_inbox",
        source_event_ids=[event_id for entry in entries for event_id in (entry.get("source_event_ids") or [])],
    )


async def handler_reflect_to_episodic(payload: dict) -> None:
    scope = _facade._get_scope_from_payload(payload, "handler_reflect_to_episodic")
    await _facade.reflect_to_episodic(
        uid=scope.uid,
        mid_ids=payload.get("mid_ids", []),
        trigger=payload.get("trigger", "eager"),
        char_id=scope.character_id,
    )
