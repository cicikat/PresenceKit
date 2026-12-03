"""
core/memory/fixation_state.py — fixation 共享状态、触发审计与跨阶段纯工具（拆分自 fixation_pipeline，行为不变）。
"""

import json
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Literal
from core.error_handler import log_error
from core.memory.path_resolver import resolve_path
from core.memory.scope import MemoryScope, require_character_id
from core.safe_write import rotate_jsonl_if_needed, safe_append_jsonl, safe_write_json
from core.sandbox import get_paths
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


_HIGH_STRENGTH_THRESHOLD = 0.6     # episodic strength 达到此值算"高强度"


_CONSOLIDATE_MIN_HIGH_DAYS = 3     # 高强度 episodic 覆盖的不同自然日数门槛（条件 1，M3：同一天多条只算 1）


_CONSOLIDATE_MIN_STRENGTH_ACC = 4.0  # 累积 strength 门槛（条件 2）


_CONSOLIDATE_MIN_HOURS = 24        # 时间门槛（小时，条件 3）


_CONSOLIDATE_MIN_EPISODIC_COUNT = 3  # 条件 3 生效时最少 episodic 数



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



def _episode_day(ep: dict) -> str:
    """episode 所属自然日（本地日期）：优先 occurred_at，回退 timestamp。"""
    ts = ep.get("occurred_at")
    if not isinstance(ts, (int, float)):
        ts = ep.get("timestamp")
    if not isinstance(ts, (int, float)):
        ts = time.time()
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")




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
    path = _facade._state_read_file(uid, char_id=char_id)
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
    safe_write_json(_facade._state_write_file(uid, char_id=char_id), state)




def _refresh_fixation_from_evidence(uid: str, char_id: str, episodes: list[dict]) -> dict:
    """Rebuild counters after a partial commit, never increment them on replay."""
    from core.memory.source_policy import role_source_allowed
    remaining = [ep for ep in episodes if ep.get("consolidated_at") is None
        and not ep.get("invalidated") and role_source_allowed(ep.get("source"))]
    strong = [ep for ep in remaining if float(ep.get("strength") or 0) >= _HIGH_STRENGTH_THRESHOLD]
    state = _facade._load_fixation_state(uid,char_id=char_id)
    state.update(episodic_since_last=len(remaining),high_strength_since_last=len(strong),
        high_strength_days=sorted({_facade._episode_day(ep) for ep in strong})[-60:],
        strength_accumulated=round(sum(float(ep.get("strength") or 0) for ep in remaining),3))
    state["last_consolidated_at"] = max([float(state.get("last_consolidated_at") or 0)] +
        [float(ep.get("consolidated_at") or 0) for ep in episodes])
    _facade._save_fixation_state(uid,state,char_id=char_id)
    return state




def _enqueue_identity_if_due(uid: str, char_id: str, state: dict) -> None:
    if _facade._should_consolidate(state):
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




_WEEKDAY_BY_CN = {
    "一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6,
}



# M月D日 / M-D / M.D 形式的具体日期，年份可选。查询侧 temporal_query.py 复用同一模式
# （don't fork a second copy of this regex），只是年份缺失时的兜底方向相反（那边找未来，
# 这边找过去）。
_DATE_MDY_RE = re.compile(r"(?:(\d{4})[-/.年])?(\d{1,2})[-/.月](\d{1,2})日?")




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
        run_id_text = _facade._bounded_audit_text(run_id)
        if run_id_text:
            record["run_id"] = run_id_text
        correlation_text = _facade._bounded_audit_text(correlation_id)
        if correlation_text:
            record["correlation_id"] = correlation_text
        trigger_source_text = _facade._bounded_audit_text(trigger_source)
        if trigger_source_text:
            record["trigger_source"] = trigger_source_text
        delivery_kind_text = _facade._bounded_audit_text(delivery_kind)
        if delivery_kind_text:
            record["delivery_kind"] = delivery_kind_text
        dream_id_text = _facade._bounded_audit_text(dream_id)
        if dream_id_text:
            record["dream_id"] = dream_id_text
        provenance_text = _facade._bounded_audit_text(provenance_origin)
        if provenance_text:
            record["provenance_origin"] = provenance_text
        if user_authored is not None:
            record["user_authored"] = bool(user_authored)
        audit_path = get_paths()._p("event_log") / _suid(uid) / "trigger_audit.jsonl"
        audit_path.parent.mkdir(parents=True, exist_ok=True)
        _facade.safe_append_jsonl(audit_path, record)
    except Exception as _e:
        log_error("trigger_audit_log.write", _e)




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
