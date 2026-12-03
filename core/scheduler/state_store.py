"""Scheduler state store operations; functions resolve compatibility dependencies via loop facade."""
import asyncio
import uuid
import logging
import time
from datetime import datetime, date
from typing import Optional
from core.character_context import selected_character_id_or_none as _active_char_id_or_none
from core.owner_config import configured_owner_id as _owner_id
from core.error_handler import log_error
from core.sandbox import get_paths, safe_user_id

logger = logging.getLogger(__name__)

_COOLDOWNS: dict[str, int] = {
    "morning_greeting":      8 * 3600,   # 早安：8小时（日触发一次）
    "night_reminder":        5 * 3600,   # 晚安：5小时
    "random_message":        4 * 3600,   # 随机日间：4小时冷却，带4小时保底
    "hr_high":              30 * 60,     # 心率>100：30分钟
    "hr_critical":          60 * 60,     # 心率>120：1小时
    "sleep_end":             2 * 3600,   # 睡眠结束：2小时
    "weather_alert":         6 * 3600,   # 特殊天气：6小时
    "period_reminder":      24 * 3600,   # 生理期关心：24小时
    "diary_reminder":       20 * 3600,   # 日记提醒：20小时
    "diary_inject":          6 * 3600,   # 日记注入：6小时
    "daily_journal":         1 * 3600,   # 每日手账：1小时冷却（深夜触发）
    "diary_share_reminder":  8 * 3600,   # 日记分享提醒：8小时
    "topic_followup":       24 * 3600,   # 未完结话题追问：24小时
    "birthday_midnight": 365 * 24 * 3600,
    "birthday_eve":        20 * 3600,
    "birthday_afternoon":  20 * 3600,
    "birthday_night":      20 * 3600,
    "timenode":            20 * 3600,
    "festival":            20 * 3600,
    "holiday_boost":        2 * 3600,
    "episodic_decay":      20 * 3600,   # 情景记忆衰减：20小时
    "inner_diary_write":    2 * 3600,   # 角色内心日记静默写入：2小时冷却（幂等靠文件存在性）
    "spontaneous_recall":   4 * 3600,   # 主动回忆：4小时冷却
    "dlq_monitor":          6 * 3600,   # DLQ 扫描：6小时（升 WARNING 的规则见 _check_dlq_monitor：首次/增长/满24h）
    "log_maintenance":     24 * 3600,   # forensic 日志归档/滚动：24小时
    "episodic_sweep":      30 * 60,     # mid_term 老化扫描：30分钟
    "garden_water":       300 * 60,     # 花园自动浇水：300分钟
    "garden_daily":        24 * 3600,   # 花园每日扫描：harvest/vase 状态
    "garden_bloom":         8 * 3600,   # 开花发言冷却（同株短期不重复）
    "coplay_commentary":    300,        # 陪玩主动开口：≥5分钟一次（Brief 41 D5）
    "garden_harvest_expired": 4 * 3600,
    "garden_handle_gift":   4 * 3600,
    "garden_handle_self":   4 * 3600,
    "garden_vase_wilted":   4 * 3600,
    "hidden_state_decay":         12 * 3600,       # 用户隐性状态衰减：12小时
    "hidden_state_consolidate":   7 * 24 * 3600,   # 基线收敛：7天
    "storyline_weekly":          7 * 24 * 3600,    # storyline 叙事弧周频聚合（Brief 80 §2）：7天
    "event_log_salvage":         24 * 3600,        # event_log 过期前抢救持久事实：24小时
    "memory_janitor":            24 * 3600,        # 闲时整合 pass：episodic 近似重复合并 + 向量库一致性核对：24小时
    "memory_consolidation":      60,
    "event_edge_proposer":        60,               # per-scope persistent cooldown is enforced by the ledger
    "private_exchange":           2 * 3600,        # 角色间私聊：会话间隔下限（真正的每日总量闸是独立的 daily_limit 预算，Brief 86）
    "spend_monitor":             24 * 3600,
    "overflow":              3 * 3600,   # 理由累积溢出：3小时
    "presence_nag":          2 * 3600,   # 存在感弹窗：2小时最多一次
    "dream_exit":           60 * 60,     # 出梦主动开口：一梦一次，1小时冷却兜底
    "letter_writer":         7 * 24 * 3600,  # 真实邮件：7天最多一封
    # Wake Bridge delegates frequency to the shared ProactiveLedger.  A provider
    # event has stable source dedupe, so it must not inherit the unknown-trigger
    # one-hour per-name cooldown as a second, hidden throttle.
    "external_forum_message": 0,
}

_last_trigger: dict[str, float] = {}

_persistent_state_path_token: str | None = None

def _cooldown_key(name: str, char_id: str | None = None) -> str:
    """Return a per-character key when char_id is explicit; legacy callers stay global."""
    return f"{char_id}:{name}" if char_id else name

def _latest_trigger_ts(name: str, *, char_id: str | None = None) -> float:
    """Read the cooldown mark that matches the requested scope.

    Speech cooldowns are per-character. A scoped read never consults the bare
    global key, so one character cannot suppress another. True-global
    maintenance callers omit char_id and keep using the bare name.
    """
    _ensure_persistent_state_loaded()
    return float(_last_trigger.get(_cooldown_key(name, char_id), 0) or 0)

def _migrate_scheduler_state_once():
    """一次性迁移：拆分旧 scheduler_state.json → cooldowns + user_state，完成后删旧文件。"""
    old_path = get_paths()._p("scheduler_state.json")
    if not old_path.exists():
        return
    try:
        import json
        data = json.loads(old_path.read_text(encoding="utf-8"))
        from core.safe_write import safe_write_json as _swj
        cooldowns_path = get_paths().scheduler_cooldowns()
        if not cooldowns_path.exists():
            cooldowns_path.parent.mkdir(parents=True, exist_ok=True)
            _swj(cooldowns_path, {"triggers": data.get("triggers", {})})
        user_path = get_paths().scheduler_user_state()
        if not user_path.exists():
            user_path.parent.mkdir(parents=True, exist_ok=True)
            user_data = {k: v for k, v in data.items() if k != "triggers"}
            _swj(user_path, user_data)
        old_path.unlink()
        logger.info("[scheduler] scheduler_state.json 已拆分迁移 → cooldowns + user_state")
    except Exception as e:
        logger.warning("[scheduler] scheduler_state 迁移失败: %s", e)

def _load_scheduler_state():
    """启动时从 scheduler_cooldowns.json 读回冷却状态。"""
    _migrate_scheduler_state_once()
    try:
        import json
        p = get_paths().scheduler_cooldowns()
        if p.exists():
            d = json.loads(p.read_text(encoding="utf-8"))
            triggers = d.get("triggers", {})
            _last_trigger.update({k: float(v) for k, v in triggers.items()})
            logger.info(f"[scheduler] 冷却状态已恢复，{len(triggers)} 个触发器")
    except Exception as e:
        logger.warning(f"[scheduler] 冷却状态读取失败: {e}")

def _get_last_diary_share() -> float:
    try:
        import json
        p = get_paths().scheduler_user_state()
        if p.exists():
            d = json.loads(p.read_text(encoding="utf-8"))
            return float(d.get("last_diary_share", 0))
    except Exception:
        pass
    return 0.0

_last_diary_share: float = 0.0

def _persistent_state_token() -> str:
    """Identify the active DataPaths root without retaining a Path object."""
    return str(get_paths().root_dir().resolve())

def _ensure_persistent_state_loaded() -> None:
    """Load scheduler state lazily and discard state from a previous data root."""
    global _persistent_state_path_token, _last_diary_share
    token = _persistent_state_token()
    if token == _persistent_state_path_token:
        return
    _persistent_state_path_token = token
    _last_trigger.clear()
    _load_scheduler_state()
    _last_diary_share = _get_last_diary_share()

_scheduler_start_time: float = time.time()

_last_sensor_aware_tick: float = 0.0

_scheduler_task: Optional[asyncio.Task] = None

_TRIGGER_OUTLET_ALLOWED_KINDS: frozenset[str] = frozenset(
    {"trigger", "sensor", "scheduled", "wake"}
)

def _assert_trigger_outlet_kind(kind: str) -> None:
    """Raise ValueError if kind is not permitted through the trigger-only outlet."""
    if kind in _TRIGGER_OUTLET_REJECTED_KINDS:
        raise ValueError(
            f"[_pipeline_send] kind={kind!r} is explicitly rejected in the "
            f"trigger-only reality reply outlet. "
            f"Allowed: {_TRIGGER_OUTLET_ALLOWED_KINDS}"
        )
    if kind not in _TRIGGER_OUTLET_ALLOWED_KINDS:
        raise ValueError(
            f"[_pipeline_send] unknown kind={kind!r} rejected (not in allowed set). "
            f"Allowed: {_TRIGGER_OUTLET_ALLOWED_KINDS}"
        )

_HIGH_PRIORITY_TRIGGERS: frozenset[str] = frozenset({
    "birthday_midnight",
    "birthday_eve",
    "birthday_afternoon",
    "birthday_night",
    "period_reminder",
    "hr_critical",
})

def _cfg() -> dict:
    from core.config_loader import get_config
    return get_config().get("scheduler", {})

def _cfg_retention() -> dict:
    from core.config_loader import get_config
    return get_config().get("retention", {})

def _is_ready(name: str, *, char_id: str | None = None) -> bool:
    """检查触发器是否已度过冷却期（正式冷却 + 失败退避 attempt-cooldown 均需通过，A4）。"""
    _ensure_persistent_state_loaded()
    elapsed = time.time() - _latest_trigger_ts(name, char_id=char_id)
    if elapsed < _COOLDOWNS.get(name, 3600):
        return False
    return _attempt_cooldown_ready(name, char_id=char_id)

_ATTEMPT_BACKOFF_INITIAL_SECS = 15 * 60

_attempt_backoff_secs: dict[str, float] = {}

_attempt_cooldown_until: dict[str, float] = {}

def _record_attempt_failure(name: str, *, char_id: str | None = None) -> None:
    """记一次失败尝试：首次退避 15min，此后每次失败翻倍，封顶该触发器自身 _COOLDOWNS。"""
    key = _cooldown_key(name, char_id)
    cap = float(_COOLDOWNS.get(name, 3600))
    prev = _attempt_backoff_secs.get(key, 0.0)
    nxt = _ATTEMPT_BACKOFF_INITIAL_SECS if prev <= 0 else min(prev * 2, cap)
    _attempt_backoff_secs[key] = nxt
    _attempt_cooldown_until[key] = time.time() + nxt

def _clear_attempt_backoff(name: str, *, char_id: str | None = None) -> None:
    """成功发送后清除退避状态，下次失败重新从 15min 起算。"""
    key = _cooldown_key(name, char_id)
    _attempt_backoff_secs.pop(key, None)
    _attempt_cooldown_until.pop(key, None)

def _attempt_cooldown_ready(name: str, *, char_id: str | None = None) -> bool:
    key = _cooldown_key(name, char_id)
    return time.time() >= _attempt_cooldown_until.get(key, 0.0)

def _persist_cooldowns() -> None:
    """Persist _last_trigger to scheduler_cooldowns.json. Fail-soft."""
    _ensure_persistent_state_loaded()
    try:
        import json
        from core.safe_write import safe_write_json
        p = get_paths().scheduler_cooldowns()
        p.parent.mkdir(parents=True, exist_ok=True)
        existing = {}
        if p.exists():
            existing = json.loads(p.read_text(encoding="utf-8"))
        existing["triggers"] = _last_trigger
        safe_write_json(p, existing)
    except Exception as e:
        logger.warning(f"[scheduler] 冷却状态写入失败: {e}")

def _mark(name: str, *, char_id: str | None = None):
    """记录触发时间，同时持久化到 scheduler_cooldowns.json。"""
    _ensure_persistent_state_loaded()
    _last_trigger[_cooldown_key(name, char_id)] = time.time()
    _persist_cooldowns()

_last_logged_gap: float | None = None
