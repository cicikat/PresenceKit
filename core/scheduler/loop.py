"""Scheduler loop facade: public lifecycle plus backwards-compatible helper exports."""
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
def _log_effective_gap_if_changed() -> None:
    """A1: config 热加载后，让 "生效没生效" 直接在日志里可见。
    每次调用都会经过 get_config() 的 mtime 检查（core/config_loader.py），磁盘变化
    会在 ≤ 一次调用内被读到；这里只在数值变化时打印，cheap 到可以每 tick 调用。
    """
    global _last_logged_gap
    gap = float(_cfg().get("global_proactive_min_gap_seconds", 90 * 60))
    if gap != _last_logged_gap:
        logger.info("[scheduler] effective global_proactive_min_gap_seconds=%s", gap)
        _last_logged_gap = gap
def get_status() -> dict:
    """返回所有触发器的状态信息，含 enabled 状态"""
    from core.config_loader import get_config
    cfg = get_config().get("scheduler", {})
    _TRIGGER_CONFIG_KEYS: dict[str, str] = {
        "morning_greeting":  "morning_greeting",
        "night_reminder":    "night_reminder",
        "random_message":    "random_message",
        "daily_journal":     "daily_journal",
        "period_reminder":   "period_reminder",
        "diary_reminder":    "diary_reminder",
        "presence_nag":      "presence_nag",
    }
    now = time.time()
    result = {}
    from core.scheduler.gating import MAINTENANCE_ONLY_TRIGGERS
    scoped_char_id = _active_char_id_or_none()
    for name, cooldown in _COOLDOWNS.items():
        last = _latest_trigger_ts(
            name,
            char_id=None if name in MAINTENANCE_ONLY_TRIGGERS else scoped_char_id,
        )
        elapsed = now - last if last > 0 else cooldown + 1
        remaining = max(0, cooldown - elapsed)
        cfg_key = _TRIGGER_CONFIG_KEYS.get(name)
        enabled = bool(cfg.get(cfg_key, True)) if cfg_key else None
        entry = {
            "last_triggered": (
                datetime.fromtimestamp(last).strftime("%Y-%m-%d %H:%M:%S")
                if last > 0 else "从未"
            ),
            "cooldown_sec":   cooldown,
            "remaining_sec":  int(remaining),
            "ready":          remaining == 0,
        }
        if enabled is not None:
            entry["enabled"] = enabled
        result[name] = entry
    return result
async def manual_trigger(name: str) -> str:
    """Queue a manual autonomy opportunity; this endpoint never sends a turn."""
    from core.scheduler.gating import (
        MIGRATED_TRIGGERS,
        MAINTENANCE_ONLY_TRIGGERS,
        canonical_trigger_name,
    )
    original_name = str(name or "")
    name = canonical_trigger_name(original_name)
    if name in MAINTENANCE_ONLY_TRIGGERS:
        return f"{original_name or name} maintenance task queued"
    if name == "period_reminder":
        oid = _owner_id()
        if not oid:
            return "owner_id 未配置"
        from core.memory.health_state import get_period_info
        if not get_period_info(oid, char_id=_active_char_id_or_none()).get("last_period_date"):
            logger.info("[period] missing_period_date")
            return "missing_period_date"
    if name in MIGRATED_TRIGGERS:
        oid = _owner_id()
        char_id = _active_char_id_or_none()
        if not oid or not char_id:
            return "owner_id or active character not configured"
        from core.autonomy.signal_adapters import emit_trigger_signal
        priority = 0.9 if name in _HIGH_PRIORITY_TRIGGERS else 0.2
        queued, status = emit_trigger_signal(
            oid,
            char_id,
            name,
            evidence=[{"fact": "manual_autonomy_opportunity", "trigger": name}],
            priority=priority,
            urgency=priority,
        )
        if queued or status == "duplicate":
            return f"{name} autonomy opportunity {status}"
        return f"{name} autonomy opportunity failed: {status}"
    from core.scheduler.gating import ACTIVE_TRIGGERS
    if name in ACTIVE_TRIGGERS:
        oid = _owner_id()
        char_id = _active_char_id_or_none()
        if not oid or not char_id:
            return "owner_id or active character not configured"
        from core.autonomy.signal_adapters import emit_trigger_signal
        queued, status = emit_trigger_signal(
            oid,
            char_id,
            name,
            evidence=[{"fact": "manual_active_signal", "trigger": name}],
            priority=0.2,
            urgency=0.2,
        )
        if queued or status == "duplicate":
            return f"{name} autonomy opportunity {status}"
        return f"{name} autonomy opportunity failed: {status}"
    from core.scheduler.gating import TRIGGER_MIGRATION_STATUS
    return (
        f"{name} 不支持直接执行"
        if name in TRIGGER_MIGRATION_STATUS
        else f"未知或未注册触发器: {name}"
    )
async def _loop(*, loaded_role_reader=None):
    """调度器主循环，每 60 秒检查一次"""
    logger.info("[scheduler] 调度器已启动，每 60 秒检查一次")
    _log_effective_gap_if_changed()
    _sa = _cfg().get("sensor_aware", {})
    if _sa.get("enabled", False):
        logger.info(
            "[scheduler] sensor_aware ENABLED, tick interval=%ds",
            _sa.get("tick_interval_seconds", 30),
        )
    else:
        logger.info("[scheduler] sensor_aware DISABLED by config")
    while True:
        try:
            cfg = _cfg()
            _log_effective_gap_if_changed()
            from core.autonomy.effective_state import scheduler_enabled
            if scheduler_enabled(cfg):
                from core.scheduler.triggers.time_based import (
                    _check_weather, _check_episodic_decay,
                    _check_inner_diary_write,
                    _check_dlq_monitor,
                )
                from core.scheduler.triggers.diary import _check_diary_inject
                from core.scheduler.triggers.episodic_sweep import _check_episodic_sweep
                from core.scheduler.triggers.garden_water import _check_garden_water
                from core.scheduler.triggers.garden_daily import _check_garden_daily
                from core.scheduler.triggers.hidden_state_decay import (
                    _check_hidden_state_decay, _check_hidden_state_consolidate,
                )
                from core.scheduler.triggers.event_log_salvage import _check_event_log_salvage
                from core.scheduler.triggers.memory_janitor import _check_memory_janitor
                from core.scheduler.triggers.memory_consolidation import _check_memory_consolidation
                from core.scheduler.triggers.event_edge_proposer import _check_event_edge_proposer
                from core.scheduler.triggers.private_exchange import _check_private_exchange
                from core.scheduler.triggers.storyline_weekly import _check_storyline_weekly
                from core.scheduler.triggers.coplay_watch import _check_coplay_watch
                from core.scheduler.triggers.spend_monitor import _check_spend_monitor
                from core.scheduler.triggers.gmail_poll import check_gmail_poll
                oid = _owner_id()
                if oid:
                    from core.scheduler.gating import run_shadow_tick
                    try:
                        await run_shadow_tick(oid)
                    except Exception as exc:
                        logger.error("[scheduler] speech proposal tick failed: %s", exc, exc_info=True)
                try:
                    from core.wake_bridge import WakeBridge
                    await WakeBridge().drain_due()
                except Exception as exc:
                    logger.error(
                        "[scheduler] wake bridge drain raised %s: %s",
                        type(exc).__name__, exc,
                        exc_info=exc,
                    )
                if oid:
                    try:
                        from core.autonomy.runner import tick as _autonomy_tick
                        from core.scheduler.last_mentioned import recall_last_mentioned
                        from core.scheduler.overflow_bucket import compute_signals as _overflow_signals
                        _autonomy_char = _active_char_id_or_none()
                        if _autonomy_char:
                            try:
                                from core.qzone_events import tick as _qzone_tick
                                await asyncio.wait_for(_qzone_tick(oid, _autonomy_char), timeout=45)
                            except Exception as exc:
                                logger.warning('[scheduler] QZone source scan failed: %s', type(exc).__name__)
                            try:
                                from core.ime_awareness import tick as _ime_tick
                                await asyncio.wait_for(_ime_tick(oid, _autonomy_char), timeout=45)
                            except Exception as exc:
                                logger.warning('[scheduler] IME awareness failed: %s', type(exc).__name__)
                            try:
                                from core.autonomy import store as _autonomy_store
                                _autonomy_cfg = _autonomy_store.load(
                                    oid, _autonomy_char
                                ).get("config", {})
                                _autonomy_timeout = max(
                                    1.0,
                                    float(_autonomy_cfg.get("total_timeout_seconds") or 120),
                                ) + 10.0
                            except Exception:
                                _autonomy_timeout = 130.0
                            await asyncio.wait_for(
                                _autonomy_tick(
                                    oid,
                                    _autonomy_char,
                                    last_mentioned_reader=recall_last_mentioned,
                                    overflow_signal_reader=_overflow_signals,
                                ),
                                timeout=_autonomy_timeout,
                            )
                    except Exception as exc:
                        logger.error("[scheduler] autonomy tick failed: %s", exc, exc_info=True)
                _trigger_names = [
                    "weather",
                    "reminders", "diary_inject",
                    "episodic_decay", "inner_diary_write",
                    "dlq_monitor", "log_maintenance",
                    "episodic_sweep", "garden_water", "garden_daily",
                    "hidden_state_decay", "hidden_state_consolidate",
                    "storyline_weekly",
                    "event_log_salvage", "memory_janitor", "memory_consolidation", "private_exchange",
                    "event_edge_proposer",
                    "sensor_aware", "coplay_watch",
                    "spend_monitor",
                ]
                _trigger_results = await asyncio.gather(
                    _check_weather(),
                    _check_reminders(),
                    _check_diary_inject(),
                    _check_episodic_decay(),
                    _check_inner_diary_write(),
                    _check_dlq_monitor(),
                    _check_log_maintenance(),
                    _check_episodic_sweep(),
                    _check_garden_water(),
                    _check_garden_daily(),
                    _check_hidden_state_decay(),
                    _check_hidden_state_consolidate(),
                    _check_storyline_weekly(),
                    _check_event_log_salvage(),
                    _check_memory_janitor(),
                    _check_memory_consolidation(),
                    _check_event_edge_proposer(),
                    _check_private_exchange(),
                    _check_sensor_aware(),
                    _check_coplay_watch(loaded_role_reader=loaded_role_reader),
                    _check_spend_monitor(),
                    check_gmail_poll(oid, _active_char_id_or_none()),
                    return_exceptions=True,
                )
                for _tname, _tres in zip(_trigger_names, _trigger_results):
                    if isinstance(_tres, Exception):
                        logger.error(
                            "[scheduler] trigger %r raised %s: %s",
                            _tname, type(_tres).__name__, _tres,
                            exc_info=_tres,
                        )
        except Exception as e:
            log_error("scheduler._loop", e)
        await asyncio.sleep(60)
def start() -> asyncio.Task:
    from core.no_outbound import assert_outbound_allowed
    assert_outbound_allowed("scheduler_start")
    """启动调度器后台 Task，返回 Task 对象供 main.py 管理"""
    global _scheduler_task
    _ensure_persistent_state_loaded()
    from core.scheduler.runtime_ports import runtime_ports
    _scheduler_task = asyncio.create_task(
        _loop(loaded_role_reader=runtime_ports().loaded_role_reader)
    )
    logger.info("[scheduler] 调度器 Task 已创建")
    return _scheduler_task
logger = logging.getLogger(__name__)
from .state_store import _COOLDOWNS
from .state_store import _last_trigger
from .state_store import _persistent_state_path_token
from .state_store import _cooldown_key
from .state_store import _latest_trigger_ts
from .state_store import _migrate_scheduler_state_once
from .state_store import _load_scheduler_state
from .state_store import _get_last_diary_share
from .state_store import _last_diary_share
from .state_store import _persistent_state_token
from .state_store import _ensure_persistent_state_loaded
from .state_store import _scheduler_start_time
from .state_store import _last_sensor_aware_tick
from .state_store import _scheduler_task
from .state_store import _TRIGGER_OUTLET_ALLOWED_KINDS
from .state_store import _assert_trigger_outlet_kind
from .state_store import _HIGH_PRIORITY_TRIGGERS
from .state_store import _cfg
from .state_store import _cfg_retention
from .state_store import _is_ready
from .state_store import _ATTEMPT_BACKOFF_INITIAL_SECS
from .state_store import _attempt_backoff_secs
from .state_store import _attempt_cooldown_until
from .state_store import _record_attempt_failure
from .state_store import _clear_attempt_backoff
from .state_store import _attempt_cooldown_ready
from .state_store import _persist_cooldowns
from .state_store import _mark
from .state_store import _last_logged_gap
from .delivery import _TRIGGER_OUTLET_REJECTED_KINDS
from .delivery import _send
from .delivery import _pipeline_send
from .delivery import _compose_trigger_reply
from .maintenance import _all_observation_paths
from .maintenance import _user_talked_today
from .maintenance import mark_diary_shared
from .maintenance import _check_sensor_aware
from .maintenance import _check_log_maintenance
from .maintenance import _check_reminders
from . import state_store as _state_store
from . import delivery as _delivery
from . import maintenance as _maintenance
from .facade_compat import bind_module_functions as _bind_module_functions
_bind_module_functions(globals(), _state_store, _delivery, _maintenance)
