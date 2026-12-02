"""
core/memory/fixation_pipeline.py — 信息固化显式 pipeline

三个具名 job，每个有明确触发条件、输入、输出、幂等保证、可观测日志：

  capture_turn         — 同步写 short_term + event_log（含 turn_id 血缘）
  summarize_to_midterm — LLM 压缩单轮到 mid_term（slow_queue handler）
  reflect_to_episodic  — mid_term 列表 → episodic entry（slow_queue handler）

晋升关系：turn → mid_term → episodic → identity
所有 IO 走 core/sandbox.get_paths()，写入用 core/safe_write，锁用 core/memory/locks。
"""

import json
import logging
import math
import re
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

from core.error_handler import log_error
from core.memory.path_resolver import resolve_path
from core.memory.scope import MemoryScope, require_character_id
from core.safe_write import rotate_jsonl_if_needed, safe_append_jsonl, safe_write_json, safe_write_text
from core.sandbox import get_paths
from core.data_paths import DEFAULT_CHAR_ID

logger = logging.getLogger(__name__)

# ── 阈值常量 ──────────────────────────────────────────────────────────────────
_HIGH_STRENGTH_THRESHOLD = 0.6     # episodic strength 达到此值算"高强度"
_CONSOLIDATE_MIN_HIGH_DAYS = 3     # 高强度 episodic 覆盖的不同自然日数门槛（条件 1，M3：同一天多条只算 1）
_CONSOLIDATE_MIN_STRENGTH_ACC = 4.0  # 累积 strength 门槛（条件 2）
_CONSOLIDATE_MIN_HOURS = 24        # 时间门槛（小时，条件 3）
_CONSOLIDATE_MIN_EPISODIC_COUNT = 3  # 条件 3 生效时最少 episodic 数
_CLOSURE_MATCH_WINDOW_SECONDS = 72 * 3600
_RESOLVED_STRENGTH_FLOOR = 0.2
_COUNTER_EVIDENCE_HALFLIFE_DAYS = 30  # identity-1: counter_evidence_count 半衰期衰减（Brief 47）

# fixation_state 字段默认值（扩展了 4 个基本字段 + high_strength_since_last）
_STATE_DEFAULTS: dict = {
    "janitor_vector_repair": None,
    "last_consolidated_at": 0.0,
    "episodic_since_last": 0,
    "high_strength_since_last": 0,   # 本字段为扩展，spec JSON 不含但向后兼容
    "high_strength_days": [],        # M3：高强度 episodic 所覆盖的自然日（YYYY-MM-DD，去重）
    "strength_accumulated": 0.0,
    "last_sweep_at": 0.0,
    "salvaged_dates": [],   # event_log_salvage 已处理的 YYYY-MM-DD 列表，滚动保留 60 个（Brief 46 §2）
    "janitor_last_run_at": 0.0,   # memory_janitor 上次运行时间（Brief 49）
    "janitor_merged_count": 0,    # memory_janitor 累计合并对数（Brief 49）
    "open_emotional_run": None,   # M2：打开中的情绪段落 {started_at,last_at,mid_ids,calm_streak}
}

# M2：情绪段落（一次争执/情绪波动整段入库）关闭条件
_RUN_CALM_CLOSE_TURNS = 3        # 连续 3 轮非 sad/angry 即收尾
_RUN_MAX_LEN = 12                # 段落长度上限（防 mid_term 20 条上限把前面挤掉）
_RUN_IDLE_SECONDS = 30 * 60      # 距上次追加超过 30 分钟视为已收尾
_EPISODE_KINDS = {"conflict", "emotional", "ordinary"}
_EPISODE_OUTCOMES = {"repaired", "clarified", "unresolved", "paused"}
_REPAIR_LOOKBACK_SECONDS = 72 * 3600

def _episode_day(ep: dict) -> str:
    """episode 所属自然日（本地日期）：优先 occurred_at，回退 timestamp。"""
    ts = ep.get("occurred_at")
    if not isinstance(ts, (int, float)):
        ts = ep.get("timestamp")
    if not isinstance(ts, (int, float)):
        ts = time.time()
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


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

_IDENTITY_SYSTEM_PROMPT = """\
你是一个客观分析器，负责归纳用户的稳定行为模式。
你不是任何角色，不要带角色立场。
你将看到一份"旧版印象"和一些"最近发生的事"，请基于这些，
输出 9 个维度的最新判断。

9 个维度：
- trust_pattern（信任建立模式）
- emotion_expression（情绪表达方式）
- help_seeking（求助风格）
- stress_response（压力反应模式）
- intimacy_comfort（亲密舒适度）
- sleep_pattern（作息模式）
- topic_preference（话题偏好）
- self_relation（自我关系）
- address_style（称呼习惯：她平时怎么称呼角色/自己，有没有固定的爱称、昵称、角色化称呼，如"主人"等）

规则：
1. 每个维度的 text 字段必须是第三人称"她"开头的短句，30-60 字，自然口语，不要心理学术语。
2. 严禁出现具体日期、时间戳、"上周""3 月 15 日"等时间锚点。可以用"经常""偶尔""有时"等频次词。
3. 如果某个维度没有新证据或证据不足以判断，沿用旧版本的 text 不动，last_updated 可以保留旧值。如果是全新维度从未判断过，text 留空字符串。
4. confidence 是你对此判断的把握度（0-1）。把握度低就写低，不要硬给高分。
5. evidence_episodes 是你得出这个结论所依据的"最近发生的事"的编号列表（如 [1, 3, 4]）。只列真正支持该判断的编号，不要编造；证据数量由系统按这些 episode 覆盖的不同日期自行计算，你不需要给数字。
6. 只把"跨多条 episode 反复出现"的特征写成模式。如果某个特征只在一两条 episode 里出现过，不要写成稳定人格，宁可留空或保持旧判断。
7. 用户的单次情绪爆发、玩笑、自嘲、角色扮演式表达，不得固化为稳定人格。判断标准不是"这次是不是认真的"（你无法判断），而是"这个特征是否反复出现"。只出现一次的，一律不固化。
8. 如果新证据与旧版印象冲突（比如旧版说"慢热"，但最近多次快速信任），不要直接推翻旧判断，而是：保留 text 但降低 confidence，并在返回的 counter_evidence_count 里反映冲突次数。让矛盾积累，而不是非黑即白地翻转。你报告的 counter_evidence_count 只需反映【本批新证据中】与旧判断冲突的次数，不需要累加历史——历史累积由系统负责。
9. 如果你判断旧版印象的某个维度已经明显不再成立（新证据反复与之相反），不要继续保留旧 text，直接基于新证据重写该维度的 text，并把 counter_evidence_count 报告为 0（视为建立了全新判断）。
10. 有明确时间弧线的过程性叙事（职业方向转变、一个项目的推进、一段持续的情绪历程）不属于这里，
   那是 storyline 层的职责——你只归纳跨情景反复出现、没有特定时间跨度的稳定属性（Brief 80）。

输出严格 JSON，结构：
{
  "trust_pattern": {"text": "...", "confidence": 0.7, "evidence_episodes": [1, 3, 4], "counter_evidence_count": 2},
  "emotion_expression": {...},
  ...,
  "address_style": {"text": "...", "confidence": 0.8, "evidence_count": 5, "counter_evidence_count": 0}
}

如果"最近发生的事"里包含跨角色客观事实（不属于上面 9 个维度、无论哪个角色在场
都成立的客观信息），额外输出一个可选的顶层字段 "global_facts"，值为数组，
每个元素 {"key": "...", "value": "..."}，key 只能从以下白名单中选择：
preferred_language / timezone / device_os / project_paths /
writing_style_preferences / stable_preferences / known_projects /
tool_usage_preferences
角色主观印象、关系、称呼习惯、情绪评价一律不属于 global_facts——那些是上面
9 个维度（尤其 address_style）的职责。没有可输出的客观事实时省略该字段或给
空数组。
不要输出 JSON 之外的文字。"""


# ═══════════════════════════════════════════════════════════════════════════════
# fixation_state 读写
# ═══════════════════════════════════════════════════════════════════════════════

def _state_read_file(uid: str, *, char_id: str = DEFAULT_CHAR_ID) -> Path:
    require_character_id(char_id)
    scope = MemoryScope.reality_scope(str(uid), char_id)
    return resolve_path(scope, "fixation_state")


def _state_write_file(uid: str, *, char_id: str = DEFAULT_CHAR_ID) -> Path:
    """写路径：始终写新布局。"""
    require_character_id(char_id)
    scope = MemoryScope.reality_scope(str(uid), char_id)
    p = resolve_path(scope, "fixation_state")
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _load_fixation_state(uid: str, *, char_id: str = DEFAULT_CHAR_ID) -> dict:
    """读取 fixation_state，缺失字段按默认值填充，不阻塞读路径。"""
    path = _state_read_file(uid, char_id=char_id)
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            state = dict(_STATE_DEFAULTS)
            state.update({k: data[k] for k in _STATE_DEFAULTS if k in data})
            return state
    except Exception as e:
        log_error("fixation_pipeline._load_fixation_state", e)
    return dict(_STATE_DEFAULTS)


def _save_fixation_state(uid: str, state: dict, *, char_id: str = DEFAULT_CHAR_ID) -> None:
    safe_write_json(_state_write_file(uid, char_id=char_id), state)


def _refresh_fixation_from_evidence(uid: str, char_id: str, episodes: list[dict]) -> dict:
    """Rebuild counters after a partial commit, never increment them on replay."""
    from core.memory.source_policy import role_source_allowed
    remaining = [ep for ep in episodes if ep.get("consolidated_at") is None
        and not ep.get("invalidated") and role_source_allowed(ep.get("source"))]
    strong = [ep for ep in remaining if float(ep.get("strength") or 0) >= _HIGH_STRENGTH_THRESHOLD]
    state = _load_fixation_state(uid,char_id=char_id)
    state.update(episodic_since_last=len(remaining),high_strength_since_last=len(strong),
        high_strength_days=sorted({_episode_day(ep) for ep in strong})[-60:],
        strength_accumulated=round(sum(float(ep.get("strength") or 0) for ep in remaining),3))
    state["last_consolidated_at"] = max([float(state.get("last_consolidated_at") or 0)] +
        [float(ep.get("consolidated_at") or 0) for ep in episodes])
    _save_fixation_state(uid,state,char_id=char_id)
    return state


def _enqueue_identity_if_due(uid: str, char_id: str, state: dict) -> None:
    if _should_consolidate(state):
        from core.post_process import slow_queue
        slow_queue.enqueue("consolidate_to_identity",{"uid":uid,"char_id":char_id,
            "scope":MemoryScope.reality_scope(uid,char_id).to_payload()})


def _should_consolidate(state: dict) -> bool:
    """检查是否满足 consolidate_to_identity 触发阈值（满足任一即返回 True）。"""
    high = state.get("high_strength_since_last", 0)
    strength_acc = state.get("strength_accumulated", 0.0)
    last_at = state.get("last_consolidated_at", 0.0)
    since = state.get("episodic_since_last", 0)
    hours_since = (time.time() - last_at) / 3600

    # 条件 1：高强度 episodic 来自 ≥ 3 个不同自然日（一场争执拆成多条也只算一天）
    days = state.get("high_strength_days")
    if isinstance(days, list) and len(set(days)) >= _CONSOLIDATE_MIN_HIGH_DAYS:
        return True
    # 条件 2：累积 strength ≥ 4.0
    if strength_acc >= _CONSOLIDATE_MIN_STRENGTH_ACC:
        return True
    # 条件 3：距上次固化 ≥ 24h 且 新增 episodic ≥ 3
    if hours_since >= _CONSOLIDATE_MIN_HOURS and since >= _CONSOLIDATE_MIN_EPISODIC_COUNT:
        return True
    return False


# ═══════════════════════════════════════════════════════════════════════════════
# 可观测日志
# ═══════════════════════════════════════════════════════════════════════════════

def _log_fixation(
    job: str,
    uid: str,
    extra: dict,
    status: Literal["ok", "error"],
    detail: str = "",
) -> None:
    record: dict = {"ts": time.time(), "job": job, "uid": uid, "status": status}
    record.update(extra)
    if detail:
        record["detail"] = detail
    path = get_paths().fixation_log()
    safe_append_jsonl(path, record)
    from core.config_loader import get_config
    cfg = get_config().get("forensic_logs", {})
    rotate_jsonl_if_needed(
        path,
        max_bytes=int(cfg.get("max_size_mb", 5) * 1024 * 1024),
        keep_n=int(cfg.get("keep", 5)),
    )
    if status == "error":
        logger.warning(f"[fixation.{job}] uid={uid} error: {detail}")
    else:
        logger.debug(f"[fixation.{job}] uid={uid} ok {extra}")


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


_WEEKDAY_BY_CN = {
    "一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6,
}

# M月D日 / M-D / M.D 形式的具体日期，年份可选。查询侧 temporal_query.py 复用同一模式
# （don't fork a second copy of this regex），只是年份缺失时的兜底方向相反（那边找未来，
# 这边找过去）。
_DATE_MDY_RE = re.compile(r"(?:(\d{4})[-/.年])?(\d{1,2})[-/.月](\d{1,2})日?")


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
        ms = _parse_turn_ms(e.get("source_turn_id") or "")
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
    return _derive_occurred_at(to_process, fallback)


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


def _validate_growth_content(observer: str) -> bool:
    """校验 observer 段（===FELT=== 前的内容），100~500 字且含 Markdown 标题。"""
    stripped = observer.strip()
    if not stripped:
        return False
    if not (100 <= len(stripped) <= 500):
        return False
    if not re.search(r"^#+ ", stripped, re.MULTILINE):
        return False
    return True


# ═══════════════════════════════════════════════════════════════════════════════
# Job 1 — capture_turn（同步，在 uid_lock 内、detect_emotion 后调用）
# ═══════════════════════════════════════════════════════════════════════════════

# capture_turn 会把 audit_extras 透传到这里。发送方可能带上关联字段
# （autonomy 的 run_id / correlation_id，companion 的 provenance 等）；
# 未声明的键必须丢弃，不能 **kwargs 直接展开，否则 TypeError 会打断正文落盘。
_TRIGGER_AUDIT_EXTRA_FIELDS: frozenset[str] = frozenset({
    "event_id",
    "dedupe_key",
    "source",
    "kind",
    "trust",
    "dream_guard_status",
    "gate_result",
    "did_generate_reply",
    "provider",
    "external_id_hash",
    "raw_hash",
    "run_id",
    "correlation_id",
    "trigger_source",
    "delivery_kind",
    "dream_id",
    "provenance_origin",
    "user_authored",
})


def _forward_audit_extras(audit_extras: dict | None) -> dict:
    """Keep only fields _write_trigger_audit_log accepts; drop the rest."""
    if not audit_extras:
        return {}
    return {
        key: value
        for key, value in audit_extras.items()
        if key in _TRIGGER_AUDIT_EXTRA_FIELDS
    }


def _bounded_audit_text(value, *, limit: int = 128) -> str:
    text = str(value or "").strip()
    return text[:limit]


def _write_trigger_audit_log(
    uid: str,
    turn_id: str,
    trigger_name: str,
    reply: str | None,
    emotion: str,
    char_id: str,
    *,
    event_id: str = "",
    dedupe_key: str = "",
    source: str = "",
    kind: str = "",
    trust: str = "",
    dream_guard_status: str = "",
    gate_result: str = "",
    did_generate_reply: bool = True,
    provider: str = "",
    external_id_hash: str = "",
    raw_hash: str = "",
    run_id: str = "",
    correlation_id: str = "",
    trigger_source: str = "",
    delivery_kind: str = "",
    dream_id: str = "",
    provenance_origin: str = "",
    user_authored: bool | None = None,
) -> None:
    """Write trigger turn metadata to trigger_audit.jsonl (per-uid, under event_log dir).

    Only stores metadata + content hash — never the full generated reply text or prompt.
    Called in place of short_term.append for trigger turns (P0 boundary rule).

    Structured provenance fields (event_id, dedupe_key, gate_result, dream_guard_status,
    source, trust, run_id, correlation_id, trigger_source) are populated when threaded
    from talk_gate / _pipeline_send via audit_extras; they default to empty for paths
    that don't thread them (e.g. slow_queue retry without extras).
    """
    import hashlib
    try:
        from core.sandbox import get_paths, safe_user_id as _suid
        content_hash = hashlib.sha256((reply or "").encode()).hexdigest()[:16] if reply else "empty"
        record: dict = {
            "ts": time.time(),
            "uid": uid,
            "char_id": char_id,
            "trigger_name": trigger_name,
            "turn_id": turn_id,
            "emotion": emotion,
            "reply_hash": content_hash,
            "reply_len": len(reply) if reply else 0,
            "did_generate_reply": did_generate_reply,
        }
        # Provenance fields: include only when populated so legacy records stay compact.
        if event_id:
            record["event_id"] = event_id
        if dedupe_key:
            record["dedupe_key"] = dedupe_key
        if source:
            record["source"] = source
        # v0.1 code still calls these paths "trigger"; persisted envelope
        # terminology is intentionally the stable conceptual name.
        record["kind"] = "stimulus"
        if trust:
            record["trust"] = trust
        if dream_guard_status:
            record["dream_guard_status"] = dream_guard_status
        if gate_result:
            record["gate_result"] = gate_result
        if provider:
            record["provider"] = provider
        if external_id_hash:
            record["external_id_hash"] = external_id_hash
        if raw_hash:
            record["raw_hash"] = raw_hash
        run_id_text = _bounded_audit_text(run_id)
        if run_id_text:
            record["run_id"] = run_id_text
        correlation_text = _bounded_audit_text(correlation_id)
        if correlation_text:
            record["correlation_id"] = correlation_text
        trigger_source_text = _bounded_audit_text(trigger_source)
        if trigger_source_text:
            record["trigger_source"] = trigger_source_text
        delivery_kind_text = _bounded_audit_text(delivery_kind)
        if delivery_kind_text:
            record["delivery_kind"] = delivery_kind_text
        dream_id_text = _bounded_audit_text(dream_id)
        if dream_id_text:
            record["dream_id"] = dream_id_text
        provenance_text = _bounded_audit_text(provenance_origin)
        if provenance_text:
            record["provenance_origin"] = provenance_text
        if user_authored is not None:
            record["user_authored"] = bool(user_authored)
        audit_path = get_paths()._p("event_log") / _suid(uid) / "trigger_audit.jsonl"
        audit_path.parent.mkdir(parents=True, exist_ok=True)
        safe_append_jsonl(audit_path, record)
    except Exception as _e:
        log_error("trigger_audit_log.write", _e)


# 会话型触发器：主动说给用户听、期待用户回应，其 assistant 正文写入 short_term
# 保留对话连续性。纯维护型触发（episodic_sweep / hidden_state_decay 等）不发言，
# 不调用 capture_turn，无需列出。
CONVERSATIONAL_TRIGGERS: frozenset[str] = frozenset({
    "autonomy",
    # 花园伴生事件（G4：dry/ask 已改落 history 记录，不再主动发消息）
    "garden_bloom", "garden_harvest_expired",
    "garden_handle_gift", "garden_handle_self", "garden_vase_wilted",
    # 时间类问候 / 碎碎念
    "morning_greeting", "night_reminder", "random_message", "weather_alert",
    "daily_journal", "spontaneous_recall",
    # 日记相关
    "diary_reminder", "diary_share_reminder",
    # 关心 / 追问
    "period_reminder", "topic_followup", "overflow", "presence_nag",
    # 生日系列
    "birthday_midnight", "birthday_eve", "birthday_afternoon", "birthday_night",
    # 时间节点 / 节日
    "timenode", "festival", "holiday_boost",
    # 备忘录到点提醒
    "reminders",
    # Apple Watch 事件
    "hr_critical", "hr_high", "sleep_end",
    # 传感器主动开口
    "sensor_aware",
    # 出梦 / 来信
    "dream_exit", "letter_writer",
})


def _append_event_ledger(
    *,
    uid: str,
    char_id: str,
    turn_id: str,
    user_msg: str,
    reply: str | None,
    visible_reply: str | None,
    raw_user_text: str | None,
    trigger_name: str,
    channel: str,
    source: str,
    media_refs: list[dict] | None,
    envelope,
    occurred_at: float,
    relation_hints: dict[str, str] | None = None,
    topics: set[str] | None = None,
    event_context=None,
    observer_started_at: float | None = None,
    input_modality: str = "",
    asr_low_confidence: bool = False,
    reply_sidecar: dict | None = None,
) -> dict[str, object]:
    """Best-effort dual-write of message evidence; never affects legacy memory."""
    try:
        from core.memory.event_store import append_event, append_topics

        scope = MemoryScope.reality_scope(uid, char_id)
        if event_context is not None:
            if event_context.scope != scope or event_context.turn_id != turn_id:
                raise ValueError("event_context scope or turn_id mismatch")
        ledger_source = source or str(getattr(getattr(envelope, "source", None), "value", "") or "")
        ledger_channel = channel or ("scheduler" if trigger_name else "unknown")
        common = {
            "turn_id": turn_id,
            "occurred_at": occurred_at,
            "ingested_at": time.time(),
            "realm": "reality",
            "channel": ledger_channel,
            "source": ledger_source,
            "ingress_event_id": str(getattr(event_context, "ingress_event_id", "") or ""),
            "causation_id": str(getattr(event_context, "causation_id", "") or ""),
            "media_refs_json": media_refs or [],
            "redaction_state": "memory_cleaned",
        }
        hints = {str(key): str(value) for key, value in (relation_hints or {}).items() if value}
        records: list[dict] = []
        if not trigger_name:
            raw_text = raw_user_text if raw_user_text is not None else user_msg
            records.append({
                **common,
                "event_id": f"{turn_id}:user",
                # The owner input happened at ingress, before model/tools.
                # Assistant evidence keeps the actual completion timestamp.
                "occurred_at": (event_context.occurred_at if event_context is not None
                                and event_context.occurred_at > 0 else occurred_at),
                "seq": 0,
                "actor": "user",
                "kind": "user_message",
                "raw_payload_json": (
                    {
                        **(
                            {"role": "user", "input_modality": "voice", "asr_low_confidence": bool(asr_low_confidence)}
                            if input_modality == "voice" else {"role": "user"}
                        ),
                        **({"reply_to": reply_sidecar} if reply_sidecar else {}),
                    }
                ),
                "raw_text": raw_text,
                "visible_text": raw_text,
                "memory_text": user_msg,
                # append_event 的正规 hint 通道是顶层 {relation}_event_id
                # 字段；直接传 relation_hints_json dict 会被存成 repr
                # 字符串、解析失败而丢边（既有隐患，本次一并修复）。
                **{
                    f"{key}_event_id": value
                    for key, value in hints.items()
                    if key in {"reply_to", "derived_from", "correction_of", "media_of"}
                },
            })
        if reply is not None:
            visible_text = visible_reply if visible_reply is not None else reply
            records.append({
                **common,
                "event_id": f"{turn_id}:assistant",
                "seq": len(records),
                "actor": "assistant",
                "kind": "trigger_assistant" if trigger_name else "assistant_message",
                "raw_payload_json": {"role": "assistant", "trigger_name": trigger_name},
                "raw_text": visible_text,
                "visible_text": visible_text,
                "memory_text": reply,
                **{
                    f"{key}_event_id": value
                    for key, value in hints.items()
                    if key in {"triggered_by", "derived_from", "correction_of", "media_of"}
                },
            })

        append_results = []
        for record in records:
            result = append_event(scope, record)
            append_results.append(result)
            if result.ok:
                append_topics(scope, result.event_id, topics or set())
                continue
            try:
                from core.runtime_signal_observability import record as record_signal

                record_signal(
                    category="memory_event_ledger",
                    code="append_failed",
                    status="attention",
                    context={
                        "character": char_id,
                        "realm": "reality",
                        "kind": str(record["kind"]),
                        "error": result.error_code,
                    },
                )
            except Exception:
                pass
            logger.warning(
                "[fixation] event ledger append failed turn_id=%s kind=%s code=%s",
                turn_id,
                record["kind"],
                result.error_code,
            )
        succeeded = sum(1 for result in append_results if result.ok)
        failed_results = [result for result in append_results if not result.ok]
        disposition = (
            "committed" if append_results and succeeded == len(append_results)
            else "partial" if succeeded
            else "failed"
        )
        error_code = failed_results[0].error_code if failed_results else ""
        try:
            from core.event_context_observer import record as observe_context
            observe_context(
                stage="evidence",
                disposition=disposition,
                context=event_context,
                error_code=error_code,
                orphan=event_context is None,
                started_at=observer_started_at,
            )
        except Exception:
            pass
        return {
            "disposition": disposition,
            "attempted": len(append_results),
            "succeeded": succeeded,
            "error_code": error_code,
        }
    except Exception as exc:
        # The evidence ledger is additive in this phase. Its failure must not
        # block short_term, event_log, send, or the slow queue.
        try:
            from core.runtime_signal_observability import record as record_signal

            record_signal(
                category="memory_event_ledger",
                code="append_exception",
                status="attention",
                context={"character": char_id, "realm": "reality"},
            )
        except Exception:
            pass
        logger.warning("[fixation] event ledger dual-write failed: %s", exc)
        try:
            from core.event_context_observer import record as observe_context
            observe_context(
                stage="evidence",
                disposition="failed",
                context=event_context,
                error_code="identity_mismatch" if isinstance(exc, ValueError) else "append_failed",
                orphan=event_context is None,
                started_at=observer_started_at,
            )
        except Exception:
            pass
        return {
            "disposition": "failed", "attempted": 0, "succeeded": 0,
            "error_code": "identity_mismatch" if isinstance(exc, ValueError) else "append_failed",
        }


def capture_turn(
    uid: str,
    user_msg: str,
    reply: str,
    emotion: str = "neutral",
    turn_id: str | None = None,
    trigger_name: str = "",
    envelope=None,
    *,
    char_id: str = DEFAULT_CHAR_ID,
    audit_extras: dict | None = None,
    source: str = "",
    event_channel: str = "",
    event_source: str = "",
    visible_reply: str | None = None,
    raw_user_text: str | None = None,
    media_refs: list[dict] | None = None,
    reply_context: dict | None = None,
    reply_to_event_id: str = "",
    triggered_by_event_id: str = "",
    derived_from_event_id: str = "",
    correction_of_event_id: str = "",
    media_of_event_id: str = "",
    event_context=None,
    observer_started_at: float | None = None,
    occurred_at: float | None = None,
    require_evidence: bool = False,
) -> str:
    """
    生成 turn_id，写 short_term + event_log。
    trigger_name 非空时为 scheduler/sensor/watch 触发路径：
      - 会话型触发（trigger_name in CONVERSATIONAL_TRIGGERS）：写 short_term assistant 行
        保留对话连续性，同时写 event_log + trigger_audit_log。
      - 非会话型触发（系统锚点等）：不写 short_term，只写 event_log + trigger_audit_log。
    P0 trigger boundary rule: trigger 的 user_msg 侧永远不是 history；
    会话型触发的 assistant 正文例外，以维持角色主动开口后的上下文连续性。

    调用约束：必须在 uid_lock 内、detect_emotion 完成后调用。
    envelope 未传时默认零值（fail-closed）。
    char_id 决定写入哪个角色桶，生产路径必须显式传入。
    source 透传给 event_log.append（Brief 79 §1）：本轮携带 web/dream/coplay 回流内容时
    标记来源，供 event_log_salvage 抢救链过滤，堵住外部信息绕过固化隔离重新进入
    important_facts 的通路。
    """
    from core.write_envelope import WriteEnvelope
    if envelope is None:
        envelope = WriteEnvelope()

    from core.memory import short_term, event_log

    # A3：语音输入打标（由 owner 入口经 audit_extras 传入；缺失即非语音）。
    _voice = bool(audit_extras) and audit_extras.get("input_modality") == "voice"
    _voice_low = _voice and bool(audit_extras.get("asr_low_confidence"))
    _voice_kw = {"input_modality": "voice", "asr_low_confidence": _voice_low} if _voice else {}

    ts = time.time() if occurred_at is None else occurred_at
    turn_id = turn_id or f"{uid}_{int(ts * 1000)}"
    from core.conversation_recovery import hidden
    from core.memory.scope import MemoryScope
    if hidden(MemoryScope.reality_scope(str(uid), char_id), turn_id):
        return turn_id

    if event_context is not None:
        expected_scope = MemoryScope.reality_scope(uid, char_id)
        if event_context.scope != expected_scope:
            raise ValueError("event_context scope does not match capture_turn")
        if event_context.turn_id and event_context.turn_id != turn_id:
            raise ValueError("event_context turn_id does not match capture_turn")
        if not event_context.turn_id:
            event_context = event_context.with_turn(turn_id)

    if not envelope.can_write_memory:
        return turn_id

    # 引用回复 sidecar（结构化落盘，正文恒纯净）：由 owner 入口核验后透传，
    # 这里只收敛为契约形状，分别写 short_term 条目与 user_event payload。
    from core.reply_context import reply_sidecar as _to_reply_sidecar
    _reply_sidecar = _to_reply_sidecar(reply_context)

    # Brief 54-B · 分段坍缩信号采集：必须用 scrub 之前的原始 reply——
    # scrub_reality_output_text 按行过滤、_sanitize_assistant_message 在 load() 时才生效，
    # 两者都可能吃掉换行或正文，破坏"是否分段"的判定依据。fail-open，异常不影响主写入路径。
    try:
        from core.memory.short_term import (
            note_segment_collapse_signal,
            DEFAULT_SEGMENT_MIN_LEN as _ac_seg_min_len_default,
            DEFAULT_SEGMENT_RECENT_N as _ac_seg_recent_n_default,
            DEFAULT_HINT_ROUNDS as _ac_hint_rounds_default,
        )
        from core.config_loader import get_config as _get_config_ac
        _ac_cfg = _get_config_ac().get("anti_collapse", {})
        if _ac_cfg.get("enabled", True) and reply:
            note_segment_collapse_signal(
                uid,
                reply,
                char_id=char_id,
                segment_min_len=_ac_cfg.get("segment_min_len", _ac_seg_min_len_default),
                segment_recent_n=_ac_cfg.get("segment_recent_n", _ac_seg_recent_n_default),
                hint_rounds=_ac_cfg.get("hint_rounds", _ac_hint_rounds_default),
            )
    except Exception as e:
        log_error("fixation_pipeline.note_segment_collapse_signal", e)

    # REALITY_MEMORY authority scrub — capture_turn is the final, authoritative scrub
    # point for all REALITY_MEMORY writes (short_term + event_log).  Upstream callers
    # (main.py QQ paths, turn_sink.record_assistant_turn) may have already pre-scrubbed
    # the same text, but this call must be kept: it is the defense-in-depth guard that
    # blocks action/narration from reaching short_term or event_log even when a new
    # reality outlet is added without upstream pre-scrubbing.
    # Invariants: (1) scrub_reality_output_text is idempotent — double-scrub is safe.
    #             (2) Dream output must never reach capture_turn; dream_pipeline does
    #                 not call this function.
    from core.reality_output_scrubber import scrub_reality_output_text as _scrub
    _scrubbed_reply = _scrub(reply)

    # Admit recovery before the first projection write. This bounded execution
    # snapshot is removed on completion and is never a chat retrieval source.
    from core.post_process import slow_queue, memory_outbox
    _repair_id = slow_queue.enqueue("capture_turn_retry", {
        "uid": uid, "char_id": char_id, "scope": MemoryScope.reality_scope(uid, char_id).to_payload(),
        "turn_id": turn_id, "user_content": user_msg, "reply": reply,
        "emotion": emotion, "trigger_name": trigger_name, "source": source,
        "event_channel": event_channel, "event_source": event_source,
        "visible_reply": visible_reply, "raw_user_text": raw_user_text,
        "media_refs": media_refs, "reply_context": _reply_sidecar, "audit_extras": {
            key: value for key, value in (audit_extras or {}).items()
            if key in _TRIGGER_AUDIT_EXTRA_FIELDS or key in {"input_modality", "asr_low_confidence"}
        },
        "event_context": event_context.to_payload() if event_context is not None else None,
        "envelope_source": envelope.source.value, "occurred_at": ts,
    })

    if trigger_name:
        # P0 trigger boundary: non-conversational triggers must NOT enter short_term.
        # Conversational triggers (those that speak to the user and expect a reply)
        # additionally write their assistant reply to short_term so that the next
        # user turn has context.  The forensic audit path is unchanged for all triggers.
        _write_trigger_audit_log(
            uid, turn_id, trigger_name, _scrubbed_reply, emotion, char_id,
            **_forward_audit_extras(audit_extras),
        )
        writes = [
            event_log.append(uid, "assistant", _scrubbed_reply, emotion=emotion, turn_id=turn_id, trigger_name=trigger_name, char_id=char_id, source=source, occurred_at=ts)
            if _scrubbed_reply is not None else True,
        ]
        if (trigger_name in CONVERSATIONAL_TRIGGERS or trigger_name.startswith("activity_comment:")) and _scrubbed_reply is not None:
            writes.append(
                short_term.append(uid, "assistant", _scrubbed_reply, turn_id=turn_id, char_id=char_id)
            )
    else:
        writes = [
            short_term.append(uid, "user", user_msg, turn_id=turn_id, char_id=char_id,
                              **({"reply_to": _reply_sidecar} if _reply_sidecar else {}),
                              **_voice_kw),
            short_term.append(uid, "assistant", _scrubbed_reply, turn_id=turn_id, char_id=char_id)
            if _scrubbed_reply is not None else True,
            event_log.append(uid, "user", user_msg, turn_id=turn_id, char_id=char_id, source=source, occurred_at=ts, **_voice_kw),
            event_log.append(uid, "assistant", _scrubbed_reply, emotion=emotion, turn_id=turn_id, char_id=char_id, source=source, occurred_at=ts)
            if _scrubbed_reply is not None else True,
        ]

    try:
        from core.tag_rules import get_tags
        _event_topics = set(get_tags(user_msg))
    except Exception:
        _event_topics = set()
    _ledger_result = _append_event_ledger(
        uid=uid,
        char_id=char_id,
        turn_id=turn_id,
        user_msg=user_msg,
        reply=_scrubbed_reply,
        visible_reply=visible_reply,
        raw_user_text=raw_user_text,
        trigger_name=trigger_name,
        channel=event_channel,
        source=source or event_source,
        media_refs=media_refs,
        envelope=envelope,
        occurred_at=ts,
        relation_hints={
            "reply_to": reply_to_event_id or ((_reply_sidecar or {}).get("message_id") or ""),
            "triggered_by": triggered_by_event_id,
            "derived_from": derived_from_event_id,
            "correction_of": correction_of_event_id,
            "media_of": media_of_event_id,
        },
        topics=_event_topics,
        event_context=event_context,
        observer_started_at=observer_started_at,
        input_modality="voice" if _voice else "",
        asr_low_confidence=_voice_low,
        reply_sidecar=_reply_sidecar,
    )
    if not all(writes):
        raise RuntimeError(f"capture_turn 写入不完整: turn_id={turn_id} writes={writes}")
    memory_outbox.record_turn_stage(uid,char_id,turn_id,"critical_written")
    evidence_complete = (
        (not _ledger_result.get("attempted") and not _ledger_result.get("error_code"))
        or _ledger_result.get("disposition") == "committed"
    )
    if require_evidence and not evidence_complete:
        raise RuntimeError("capture_turn evidence projection incomplete")

    # Explicit owner corrections become versioned profile facts without waiting
    # for the periodic summarizer. Never consume assistant/media/isolated text.
    if not trigger_name and source in {"", "user_chat", "qq", "wechat"} and not _voice_low:
        try:
            from core.config_loader import get_config
            from core.write_envelope import SourceType
            if (str(uid) == str(get_config().get("scheduler", {}).get("owner_id", ""))
                    and envelope.source in {SourceType.USER_CHAT, SourceType.QQ, SourceType.WECHAT}):
                from core.memory.temporal_facts import extract, record
                record(MemoryScope.reality_scope(uid, char_id), extract(
                    raw_user_text if raw_user_text is not None else user_msg,
                    source_id=f"{turn_id}:user",
                    occurred_at=event_context.occurred_at if event_context is not None else ts,
                ))
        except Exception as exc:
            log_error("fixation_pipeline.temporal_facts", exc)

    if not trigger_name and _scrubbed_reply and user_msg:
        from core.conversation_stats import record
        record("chat_round", uid=uid, char_id=char_id,
               event_id=f"round:{uid}:{char_id}:{turn_id}", ts=ts)

    if evidence_complete and _repair_id:
        memory_outbox.record_turn_stage(uid,char_id,turn_id,"evidence_projected" if _ledger_result.get("disposition")=="committed" else "evidence_not_required")
        memory_outbox.finish(_repair_id, succeeded=True)
    return turn_id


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
                _complete_summary_followups(uid,char_id,mid["mid_id"],emotion,force_reflect)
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
                _complete_summary_followups(uid,char_id,mid["mid_id"],emotion,force_reflect)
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
            occurred_at=_parse_turn_ms(turn_id),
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
    _log_fixation("summarize_to_midterm", uid, {
        "mid_id": mid_id, "turn_id": turn_id, "duration_ms": duration_ms,
    }, "ok")

    async with locks.uid_lock(uid):
        _complete_summary_followups(uid,char_id,mid_id,emotion,force_reflect)
    return mid_id


def _complete_summary_followups(uid: str, char_id: str, mid_id: str, emotion: str, force_reflect: bool) -> None:
    """Called under uid_lock, including summary replay after its canonical write."""
    from core.post_process import slow_queue
    # 情绪段落缓冲（M2）：sad/angry 轮不再逐轮 reflect，而是并入 open_emotional_run，
    # 段落收尾时整段入队一次。happy / force_reflect 保持 eager。
    eager = bool(force_reflect)
    if not force_reflect:
        _closed_runs, _in_run = _advance_emotional_run(uid, char_id, mid_id, emotion, time.time())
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
    state = _load_fixation_state(uid, char_id=char_id)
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
            _enqueue_emotional_run(uid,char_id,mids)
        state["open_emotional_run"] = run
        _save_fixation_state(uid, state, char_id=char_id)
    return closed, in_run


async def close_stale_emotional_run(uid: str, char_id: str, now: float | None = None) -> bool:
    """episodic_sweep 调用：打开中的情绪段落超过 30 分钟无新轮次则收尾入队。返回是否入队。"""
    from core.memory import locks
    now = time.time() if now is None else now
    async with locks.uid_lock(uid):
        state = _load_fixation_state(uid, char_id=char_id)
        run = state.get("open_emotional_run")
        if not isinstance(run, dict) or not run.get("mid_ids"):
            return False
        if now - float(run.get("last_at") or 0.0) <= _RUN_IDLE_SECONDS:
            return False
        mids = list(run["mid_ids"])
        _enqueue_emotional_run(uid, char_id, mids)
        state["open_emotional_run"] = None
        _save_fixation_state(uid, state, char_id=char_id)
    return True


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
            _enqueue_identity_if_due(uid,char_id,_refresh_fixation_from_evidence(uid,char_id,_load_memories(uid,char_id=char_id)))
            _log_fixation("reflect_to_episodic", uid, {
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
            _enqueue_identity_if_due(uid,char_id,_refresh_fixation_from_evidence(uid,char_id,existing_eps))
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
        _quotes = _collect_user_quotes(uid, char_id, to_process)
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
                if _validate_episode(candidate):
                    data = candidate
                    break
            except Exception:
                pass

        if data is None:
            record_failure(_fail_key, (_last_raw or "")[:200], uid)
            _log_fixation("reflect_to_episodic", uid, {
                "mid_ids": mid_ids, "trigger": trigger,
            }, "error", "LLM 解析失败")
            raise RuntimeError("reflection_synthesis_invalid")

        ep_id = f"ep_{int(time.time() * 1000)}"
        if data.get("is_closure"):
            _resolve_matching_open_episodes(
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
                _log_fixation("reflect_to_episodic", uid, {
                    "mid_ids": mid_ids, "trigger": trigger,
                }, "ok", "neutral skip")
                return None

        _now = time.time()
        episode: dict = {
            "id": ep_id,
            "timestamp": _now,
            "occurred_at": _batch_occurred_at(to_process, _now),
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
        if to_process and all(_is_low_conf_voice(e) for e in to_process):
            episode["voice_low_confidence"] = True  # A3 标记缺失时恒为 False，不写字段
        _kind = data.get("episode_kind") or ("emotional" if trigger == "emotional_run" else None)
        if _kind:
            episode["episode_kind"] = _kind
        if data.get("outcome") and _kind in ("conflict", "emotional"):
            episode["outcome"] = data["outcome"]
            if data.get("repair_note"):
                episode["repair_note"] = data["repair_note"]
        event_time = _parse_event_time_hint(data.get("event_time_hint", ""))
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
        _dup_ep = _find_core_duplicate(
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
            _log_fixation("reflect_to_episodic", uid, {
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
                _attach_repair_to_conflict(uid, char_id, episode, data.get("repair_note") or "")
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
        state = _refresh_fixation_from_evidence(uid,char_id,_load_memories(uid,char_id=char_id))

    # uid_lock 释放后检查阈值，携带入队时的 char_id 快照
    if _should_consolidate(state):
        slow_queue.enqueue("consolidate_to_identity", {
            "uid": uid,
            "char_id": char_id,
            "scope": MemoryScope.reality_scope(str(uid), char_id).to_payload(),
        })
        logger.info(f"[fixation] consolidate_to_identity 已入队: uid={uid}")

    duration_ms = int((time.time() - _ts_start) * 1000)
    _log_fixation("reflect_to_episodic", uid, {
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

    scope = _get_scope_from_payload(payload, "handler_storyline_evicted_input")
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
        _log_fixation("storyline_evicted_input", scope.uid, {
            "ep_ids": ep_ids, "count": len(episodes),
        }, "ok")
    except Exception as e:
        _log_fixation("storyline_evicted_input", scope.uid, {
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


def _decay_counter_evidence(old_identity: dict, now: float) -> tuple[dict, list[dict]]:
    """
    identity-1：counter_evidence_count 只增不减会被历史反证永久压死某维度，
    这里在每次 consolidate 时按 last_conflict_at 做半衰期衰减再参与判断（Brief 47）。
    last_conflict_at 缺失（旧数据）视为兼容层，不猜、不衰减。
    返回 (衰减后的 identity 副本, 实际发生变化的维度列表[{key, before, after}])。
    """
    decayed = dict(old_identity or {})
    events: list[dict] = []
    for key, dim in (old_identity or {}).items():
        if not isinstance(dim, dict):
            continue
        last_conflict_at = dim.get("last_conflict_at")
        cev = dim.get("counter_evidence_count", 0)
        if not last_conflict_at or not cev:
            continue
        days = max(0.0, (now - last_conflict_at) / 86400)
        new_cev = math.floor(cev * (0.5 ** (days / _COUNTER_EVIDENCE_HALFLIFE_DAYS)))
        if new_cev == cev:
            continue
        new_dim = dict(dim)
        if new_cev < 1:
            new_dim["counter_evidence_count"] = 0
            new_dim["last_conflict_at"] = None
        else:
            new_dim["counter_evidence_count"] = new_cev
        decayed[key] = new_dim
        events.append({
            "key": key,
            "before": cev,
            "after": new_dim["counter_evidence_count"],
        })
    return decayed, events


async def _synthesize_identity(
    uid: str,
    old_identity: dict,
    new_episodes: list[dict],
    user_profile_data: dict,
    llm_client,
    *,
    char_id: str = DEFAULT_CHAR_ID,
) -> tuple[dict, list] | None:
    """
    输入旧 identity + 待固化 episodic 列表，调 LLM 输出新 identity dict。
    计算最终 confidence（含反例惩罚），不做文件 IO。
    LLM 输出格式错误返回 None，由调用方降级处理。
    返回 (identity_result, global_facts_items)：global_facts_items 是可选
    输出段 [{key, value}]（Brief 89），解析失败或缺失时为 []，不影响
    identity_result 的严格校验（该段在校验前从 candidate 中摘除）。
    """
    from core.memory.user_identity import IDENTITY_DIMENSIONS
    from core.llm_output_validator import record_failure as _rf

    # 格式化旧 identity
    if old_identity:
        old_lines = []
        for key, label in IDENTITY_DIMENSIONS:
            dim = old_identity.get(key)
            if dim and dim.get("text"):
                conf = dim.get("confidence", 0.0)
                old_lines.append(f"- {label}：{dim['text']}（把握度 {conf:.2f}）")
        old_identity_formatted = "\n".join(old_lines) or "（无旧版印象，请基于新证据初次归纳）"
    else:
        old_identity_formatted = "（无旧版印象，请基于新证据初次归纳）"

    # 格式化 episodes（M3）：只给「用户明确说过的」user_said + 日期，不给 char_reading / narrative_summary
    # （角色的解读不能当事实证据）。低置信语音转写的 episode 不参与证据；旧 episode 没有 user_said 时退回 raw_facts。
    eligible = [
        ep for ep in new_episodes
        if not ep.get("voice_low_confidence") and not _is_low_conf_voice(ep)
    ]
    if not eligible:
        return {}, []
    day_by_idx: dict[int, str] = {}
    episodes_lines = []
    for idx, ep in enumerate(eligible, 1):
        said = ep.get("user_said") or ep.get("raw_facts") or []
        said_text = "；".join(str(x) for x in said if x) or "（无）"
        day_by_idx[idx] = _episode_day(ep)
        episodes_lines.append(f"[{idx}] {day_by_idx[idx]}：{said_text}")
    episodes_formatted = "\n".join(episodes_lines)

    # 格式化 user profile
    profile_lines = [
        f"- {k}: {v}"
        for k, v in user_profile_data.items()
        if isinstance(v, str) and v
    ]
    user_profile_formatted = "\n".join(profile_lines) if profile_lines else "（暂无基本信息）"

    user_content = (
        f"旧版印象：\n{old_identity_formatted}\n\n"
        f"用户基本事实（仅供参考，这些不是行为模式）：\n{user_profile_formatted}\n\n"
        f"最近发生的事（共 {len(eligible)} 条，均为用户明确说过的内容，带编号和日期）：\n{episodes_formatted}"
    )

    _fail_key = f"consolidate_to_identity_{uid}"
    _last_raw = ""
    data = None
    global_facts_items: list = []

    for attempt in range(3):
        suffix = "" if attempt == 0 else "\n\n上次输出格式不符，请严格只输出 JSON，不要有任何其他文字。"
        _last_raw = await llm_client.chat(
            [
                {"role": "system", "content": _IDENTITY_SYSTEM_PROMPT},
                {"role": "user", "content": user_content + suffix},
            ],
            max_tokens_override=2000,
            call_category="consolidation",
            char_id=char_id,
        )
        _last_raw = (_last_raw or "").strip()
        try:
            cleaned = re.sub(r"```json|```", "", _last_raw).strip()
            candidate = json.loads(cleaned)
            if isinstance(candidate, dict) and candidate:
                # global_facts 是可选分流段，摘除后再校验剩余 9 维结构，
                # 该段格式错误不得影响主产物解析（Brief 89）
                _gf_raw = candidate.pop("global_facts", None)
                if all(
                    isinstance(v, dict) and {"text", "confidence"} <= v.keys()
                    and ("evidence_episodes" in v or "evidence_count" in v)
                    for v in candidate.values()
                ):
                    data = candidate
                    global_facts_items = _gf_raw if isinstance(_gf_raw, list) else []
                    break
        except Exception:
            pass

    if data is None:
        _rf(_fail_key, (_last_raw or "")[:500], uid)
        return None

    now = time.time()
    result = {}
    for key, _ in IDENTITY_DIMENSIONS:
        dim_raw = data.get(key)
        if dim_raw is None:
            if key in old_identity:
                result[key] = old_identity[key]
            continue

        raw_conf = max(0.0, min(1.0, float(dim_raw.get("confidence", 0.5))))
        new_conflict = max(0, int(dim_raw.get("counter_evidence_count", 0)))

        old_dim = old_identity.get(key) or {}
        # M3：证据数由代码按所引 episode 覆盖的不同自然日数计算（同一天多条只算 1），不再采信模型自报；
        # 沿用旧 text 时与旧 evidence_days 取并集（累计跨日），重写 text 则重新计数。
        refs = dim_raw.get("evidence_episodes")
        cited_days = {
            day_by_idx[i] for i in (refs if isinstance(refs, list) else [])
            if isinstance(i, int) and i in day_by_idx
        }
        same_text = str(dim_raw.get("text", "")) == old_dim.get("text", "")
        base_days = (
            {d for d in (old_dim.get("evidence_days") or []) if isinstance(d, str)} if same_text else set()
        )
        all_days = base_days | cited_days
        ev = len(all_days)
        if not cited_days:
            try:
                claimed = max(0, int(dim_raw.get("evidence_count", 0)))
            except (TypeError, ValueError):
                claimed = 0
            ev = max(ev, min(claimed, len(set(day_by_idx.values()))))
        old_cev = old_dim.get("counter_evidence_count", 0)
        # LLM 重写了 text → 新判断，counter 归零重新计数；沿用旧 text → 累积历史冲突
        if str(dim_raw.get("text", "")) != old_dim.get("text", ""):
            cev = new_conflict
        else:
            cev = old_cev + new_conflict

        evidence_factor = ev / (ev + cev * 2) if (ev + cev) > 0 else 0.0
        maturity_factor = min(ev / 10, 1.0)
        final_conf = round(raw_conf * evidence_factor * maturity_factor, 4)

        if new_conflict > 0:
            last_conflict_at = now
        else:
            last_conflict_at = old_dim.get("last_conflict_at", 0.0)

        result[key] = {
            "text": str(dim_raw.get("text", "")),
            "confidence": final_conf,
            "evidence_count": ev,
            "evidence_days": sorted(all_days)[-120:],
            "counter_evidence_count": cev,
            "last_updated": now,
            "last_conflict_at": last_conflict_at,
        }

    return result, global_facts_items


async def consolidate_to_identity(uid: str, llm_client, *, char_id: str = DEFAULT_CHAR_ID, episode_ids: list[str] | None = None) -> bool:
    """
    读取待固化 episodic，调 _synthesize_identity 生成新 identity，
    写入 user_identity.yaml，标记 episodic consolidated_at，重置 fixation_state。
    幂等：consolidated_at 已写的 episodic 不再参与。
    """
    from core.memory import locks
    from core.memory import user_identity as _ui
    from core.memory import user_profile as _up
    from core.memory.episodic_memory import load_unconsolidated, _load_memories, _save_memories
    from core.llm_output_validator import record_failure

    _ts_start = time.time()
    _fail_key = f"consolidate_to_identity_{uid}"

    # 读旧 identity、待处理 episodic、user profile（各自管理自身锁）
    old_identity = await _ui.load(uid, char_id=char_id)
    new_episodes = load_unconsolidated(uid, char_id=char_id)
    from core.memory.source_policy import role_source_allowed
    new_episodes = [ep for ep in new_episodes if role_source_allowed(ep.get("source")) and not ep.get("invalidated")]
    if episode_ids is not None:
        new_episodes = [ep for ep in new_episodes if ep.get("id") in episode_ids]
    user_profile_data = _up.load(uid, char_id=char_id)
    from core.memory import user_facts as _uf
    user_facts_snapshot = _uf.load_user_facts(uid,char_id=char_id)

    if not new_episodes:
        if episode_ids is not None:
            async with locks.uid_lock(uid):
                _refresh_fixation_from_evidence(uid,char_id,_load_memories(uid,char_id=char_id))
        _log_fixation("consolidate_to_identity", uid, {}, "ok", "no unconsolidated episodes")
        return True

    from core.post_process import memory_outbox
    recovery_key = memory_outbox.put("consolidate_to_identity", {
        "uid":uid,"char_id":char_id,"scope":MemoryScope.reality_scope(uid,char_id).to_payload(),
        "episode_ids":sorted(episode_ids if episode_ids is not None else [str(ep["id"]) for ep in new_episodes if ep.get("id")])})
    plan = memory_outbox.payload_for(recovery_key).get("identity_plan")

    # identity-1: counter_evidence_count 半衰期衰减，衰减后的版本参与 LLM 合成判断（Brief 47）
    decayed_identity, decay_events = _decay_counter_evidence(old_identity, time.time())

    # LLM 合成（锁外）
    _synth = (plan["new_identity"], plan["global_facts_items"]) if plan else await _synthesize_identity(
        uid,
        decayed_identity,
        new_episodes,
        user_profile_data,
        llm_client,
        char_id=char_id,
    )

    if _synth is None:
        record_failure(_fail_key, "synthesis returned None", uid)
        _log_fixation("consolidate_to_identity", uid, {}, "error", "LLM 合成失败")
        raise RuntimeError(f"consolidate_to_identity LLM 合成失败: uid={uid}")

    new_identity, global_facts_items = _synth
    if plan:
        decayed_identity, decay_events = plan["decayed_identity"], plan["decay_events"]
    else:
        plan = {"old_identity":old_identity,"new_identity":new_identity,
            "decayed_identity":decayed_identity,"decay_events":decay_events,
            "global_facts_items":global_facts_items,"profile":user_profile_data,
            "user_facts":user_facts_snapshot}
        memory_outbox.checkpoint(recovery_key,"identity_plan",plan)

    _trigger_signal = "; ".join(
        (ep.get("narrative_summary") or ep.get("summary") or "")[:40]
        for ep in new_episodes[:3]
    )

    # 非空 → 写 identity；空 dict 但有衰减 → 仍写回衰减结果；都没有 → 跳过写入，仍标记 episodes
    if new_identity or decay_events:
        to_save = {**decayed_identity, **new_identity}
        if old_identity != _ui.normalize_identity(to_save):
            if old_identity != plan["old_identity"]:
                raise RuntimeError("identity_changed_during_recovery")
            ok = await _ui.save(uid, to_save, char_id=char_id, expected_current=old_identity)
        else:
            ok = True
        if not ok:
            _log_fixation("consolidate_to_identity", uid, {}, "error", "identity 写入失败")
            raise RuntimeError(f"consolidate_to_identity identity 写入失败: uid={uid}")

        # Provenance: record each dimension whose text changed
        from core.memory.provenance_log import append as _prov_append
        for _key, _new_dim in new_identity.items():
            _old_dim = plan["old_identity"].get(_key) or {}
            _old_text = _old_dim.get("text", "")
            _new_text = _new_dim.get("text", "")
            if _new_text != _old_text:
                _prov_append(
                    uid, char_id,
                    artifact="identity",
                    field=_key,
                    before_gist=_old_text[:120],
                    after_gist=_new_text[:120],
                    trigger_signal=_trigger_signal,
                )
        for _ev in decay_events:
            _prov_append(
                uid, char_id,
                artifact="identity",
                field=_ev["key"],
                before_gist=str(_ev["before"]),
                after_gist=str(_ev["after"]),
                trigger_signal="counter_decay",
            )
    else:
        _log_fixation("consolidate_to_identity", uid, {}, "ok", "no dimension updated")

    # global_facts 分流（Brief 89）：与 identity 主产物是否变更无关，独立落盘；
    # 内部完全防御，坏/空段零动作，不影响上面已完成的主产物写入
    if global_facts_items:
        if _up.load(uid,char_id=char_id) != plan["profile"]:
            raise RuntimeError("profile_changed_during_recovery")
        _uf.apply_global_facts_patch_checked(
            uid, char_id, global_facts_items, expected_current=plan["user_facts"],trigger_signal=_trigger_signal,
        )

    # 标记 episodes + 重置 fixation_state（uid_lock 内原子操作）
    now = time.time()
    snapshot_ids = {ep.get("id") for ep in new_episodes}

    async with locks.uid_lock(uid):
        all_episodes = _load_memories(uid, char_id=char_id)
        for ep in all_episodes:
            if ep.get("id") in snapshot_ids and ep.get("consolidated_at") is None:
                ep["consolidated_at"] = now
        _save_memories(uid, all_episodes, char_id=char_id)
        persisted = _load_memories(uid, char_id=char_id)
        if any(ep.get("id") in snapshot_ids and ep.get("consolidated_at") is None for ep in persisted):
            raise RuntimeError("identity_evidence_commit_incomplete")

        _refresh_fixation_from_evidence(uid,char_id,persisted)

    ep_count = len(snapshot_ids)
    duration_ms = int((time.time() - _ts_start) * 1000)
    _log_fixation("consolidate_to_identity", uid, {
        "ep_count": ep_count,
        "duration_ms": duration_ms,
    }, "ok")
    logger.info(f"[fixation] consolidate_to_identity 完成: uid={uid} ep_count={ep_count}")
    memory_outbox.finish(recovery_key,succeeded=True)
    return True


# ═══════════════════════════════════════════════════════════════════════════════
# slow_queue handler 包装
# ═══════════════════════════════════════════════════════════════════════════════

def _get_scope_from_payload(payload: dict, handler_name: str) -> MemoryScope:
    """从 payload 解析 MemoryScope。

    优先读 payload["scope"]（新格式）；无 scope 时 fallback 到 legacy uid+char_id；
    两者均缺时 WARN + fallback yexuan（DLQ 兼容层）。
    payload["scope"] 存在但解析失败或 domain 非 reality → fail-loud，不 fallback。
    """
    raw = payload.get("scope")
    if raw is not None:
        scope = MemoryScope.from_payload(raw)  # 坏数据 fail-loud
        if scope.domain != "reality":
            raise ValueError(
                f"[fixation.{handler_name}] scope domain must be 'reality', got {scope.domain!r}"
            )
        return scope

    # legacy fallback：旧 payload 无 scope 字段
    uid = payload.get("uid", "unknown")
    char_id = payload.get("char_id")
    if char_id:
        return MemoryScope.reality_scope(str(uid), char_id)

    logger.warning(
        "[fixation.%s] payload 缺少 scope/char_id，使用 legacy DLQ fallback char_id=%s "
        "(uid=%s)",
        handler_name, DEFAULT_CHAR_ID, uid,
    )
    return MemoryScope.reality_scope(str(uid), DEFAULT_CHAR_ID)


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
    scope = _get_scope_from_payload(payload, "handler_summarize_to_midterm")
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
    if "memory_strength" in payload:
        kwargs["memory_strength"] = payload["memory_strength"]
    if payload.get("force_reflect"):
        kwargs["force_reflect"] = True
    if payload.get("trigger_name"):
        kwargs["trigger_name"] = payload["trigger_name"]
    if payload.get("input_modality") == "voice":
        kwargs["input_modality"] = "voice"
        kwargs["asr_low_confidence"] = bool(payload.get("asr_low_confidence"))
    await summarize_to_midterm(
        **kwargs,
    )


async def handler_capture_turn_retry(payload: dict) -> None:
    from core.memory import locks
    from core.write_envelope import WriteEnvelope, SourceType

    scope = _get_scope_from_payload(payload, "handler_capture_turn_retry")
    uid = scope.uid
    char_id = scope.character_id
    # Only authorized captures are admitted; keep the original source. Legacy
    # DLQ payloads without a source retain their INGEST compatibility behavior.
    _env = WriteEnvelope(
        source=SourceType(payload.get("envelope_source") or SourceType.INGEST.value),
        can_write_memory=True,
        can_affect_mood=False,
    )
    event_context = None
    if payload.get("event_context") is not None:
        from core.event_context import EventContext
        event_context = EventContext.from_payload(payload["event_context"])
    async with locks.uid_lock(uid):
        capture_kwargs = {
            "turn_id": payload["turn_id"],
            "trigger_name": payload.get("trigger_name", ""),
            "envelope": _env,
            "char_id": char_id,
        }
        if payload.get("occurred_at") is not None:
            capture_kwargs["occurred_at"] = payload["occurred_at"]
            capture_kwargs["require_evidence"] = True
        if event_context is not None:
            capture_kwargs["event_context"] = event_context
        if payload.get("audit_extras"):
            capture_kwargs["audit_extras"] = payload["audit_extras"]
        for key in ("source", "event_channel", "event_source", "media_refs", "visible_reply", "raw_user_text", "reply_context"):
            if payload.get(key) is not None:
                capture_kwargs[key] = payload[key]
        capture_turn(
            uid,
            payload["user_content"],
            payload["reply"],
            payload.get("emotion", "neutral"),
            **capture_kwargs,
        )
    logger.info(f"[fixation] capture_turn retry 完成: {payload['turn_id']}")


async def handler_reflect_to_episodic(payload: dict) -> None:
    scope = _get_scope_from_payload(payload, "handler_reflect_to_episodic")
    await reflect_to_episodic(
        uid=scope.uid,
        mid_ids=payload.get("mid_ids", []),
        trigger=payload.get("trigger", "eager"),
        char_id=scope.character_id,
    )


async def handler_consolidate_to_identity(payload: dict) -> None:
    from core import llm_client
    scope = _get_scope_from_payload(payload, "handler_consolidate_to_identity")
    await consolidate_to_identity(uid=scope.uid, llm_client=llm_client, char_id=scope.character_id,
        **({"episode_ids":payload["episode_ids"]} if "episode_ids" in payload else {}))
