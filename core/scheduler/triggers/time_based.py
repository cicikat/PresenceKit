import logging
import json
import random
import re
import time
from datetime import datetime, timedelta
from hashlib import sha1

from core.character_name_provider import get_char_name
from core.error_handler import log_error
from core.scheduler.loop import _is_ready, _mark, _owner_id, _cfg, _user_talked_today, _active_char_id_or_none
from core.scheduler.rhythm import LOGICAL_DAY_CUTOFF_HOUR
from core.data_paths import DEFAULT_CHAR_ID

logger = logging.getLogger(__name__)

_LAST_WEATHER_DETAIL: dict | None = None

# Keep spontaneous recall close to episodic_memory.retrieve(top_k=3) semantics
# without calling retrieve() from the read-only proposer path.

_DLQ_LAST_COUNT: int | None = None   # 上次检查看到的积压数（进程内）
_DLQ_LAST_WARN_AT = 0.0
_DLQ_REPEAT_WARN_SECONDS = 24 * 3600

async def _check_dlq_monitor():
    """每 6 小时扫描 DLQ；不发送任何消息，纯观测（工单 G）。

    可见性规则：首次检查、积压增长、或距上次告警满 24 小时才升 WARNING（稳定的每日信号），
    其余检查降为 INFO；告警里带按任务类型/失败原因的分组和真实的错误末行（旧版取的是
    traceback 第一行，永远是 "Traceback (most recent call last):"，样本毫无信息量）。
    """
    if not _is_ready("dlq_monitor"):
        return

    global _DLQ_LAST_COUNT, _DLQ_LAST_WARN_AT
    try:
        from core.sandbox import get_paths
        dlq_dir = get_paths().dead_letter_queue()

        if not dlq_dir.exists():
            _mark("dlq_monitor")
            return

        from core.config_loader import get_config
        from core.dlq_inspect import scan
        max_files = int(get_config().get("retention", {}).get("dead_letter_queue", {}).get("max_files", 200))
        summary = scan(dlq_dir, max_files=max_files)
        total = summary["count"]
        previous, _DLQ_LAST_COUNT = _DLQ_LAST_COUNT, total

        if total == 0:
            _mark("dlq_monitor")
            return

        breakdown = ", ".join(f"{name}: {info['count']}" for name, info in summary["by_task_type"].items())
        reasons = ", ".join(f"{name}: {count}" for name, count in
                            sorted(summary["reasons"].items(), key=lambda item: -item[1]))
        samples = "; ".join(f"[{item['task_type']}] {item['reason']}: {item['error']}"
                            for item in summary["recent_samples"][:3]) or "（无法读取错误信息）"
        if previous is None:
            trend = ""
        else:
            trend = f"，较上次检查 {total - previous:+d}"
        now = time.time()
        grew = previous is not None and total > previous
        loud = previous is None or grew or now - _DLQ_LAST_WARN_AT >= _DLQ_REPEAT_WARN_SECONDS
        if loud:
            _DLQ_LAST_WARN_AT = now
        logger.log(
            logging.WARNING if loud else logging.INFO,
            "DLQ 中有 %d 个未处理失败任务 (%s)%s。失败原因: %s。最早积压: %s。最近错误样本: %s",
            total, breakdown, trend, reasons, summary["oldest_failed_at"] or "未知", samples,
        )

        # 超出条数上限时删最旧（文件名以 ms_ts 开头，字典序 = 时间序）。
        # 这是既有的物理删除上限（默认 200）；本单不改它，也不新增任何删除或重放——积压里是待处理的
        # 记忆数据，失败原因（见 known-issues）未消除前重放只会再失败一次。
        if total > max_files:
            oldest = sorted(dlq_dir.glob("*.json"), key=lambda f: f.name)[:total - max_files]
            pruned = 0
            for f in oldest:
                try:
                    f.unlink()
                    pruned += 1
                except Exception:
                    pass
            if pruned:
                logger.warning("[dlq_monitor] 已删除 %d 个最旧 DLQ 文件（上限 %d）", pruned, max_files)
    except Exception as e:
        log_error("scheduler._check_dlq_monitor", e)

    _mark("dlq_monitor")

def _make_prompt_execute(
    trigger_name: str,
    prompt_factory,
    *,
    search_query: str = "",
    reads_cache_ok: bool = True,
    after_send=None,
    recall_policy: str = "seed",
):
    async def execute(*, dry_run: bool):
        from core.scheduler.execution import execute_prompt

        return await execute_prompt(
            trigger_name=trigger_name,
            prompt_factory=prompt_factory,
            dry_run=dry_run,
            search_query=search_query,
            would_mark=[trigger_name],
            reads_cache_ok=reads_cache_ok,
            after_send=after_send,
            recall_policy=recall_policy,
        )

    return execute

def _make_random_message_execute(oid: str):
    async def execute(*, dry_run: bool):
        from core.scheduler.execution import execute_prompt

        return await execute_prompt(
            trigger_name="random_message",
            prompt_factory=lambda: _build_random_message_prompt(
                _random_message_context_hint(oid, dry_run=dry_run)
            ),
            dry_run=dry_run,
            would_mark=["random_message"],
            recall_policy="none",
        )

    return execute

def _random_message_context_hint(oid: str, *, dry_run: bool = False) -> str:
    try:
        from core.memory.event_log import get_highlights
        from core.scheduler.last_mentioned import (
            compute_topic_freshness,
            mark_recent_topic,
            topic_key_for,
        )

        highlights = get_highlights(oid, days=2, char_id=_active_char_id_or_none() or DEFAULT_CHAR_ID)
        if not highlights:
            return ""
        items = [h.strip() for h in highlights.split("\n") if h.strip()]
        if not items:
            return ""

        now = datetime.now()
        pairs = [(item, topic_key_for(item)) for item in items]
        weights = [
            compute_topic_freshness(tk, "random", now=now, dry_run=dry_run) if tk else 1.0
            for _, tk in pairs
        ]
        picked_item, picked_key = random.choices(pairs, weights=weights, k=1)[0]
        if picked_key:
            mark_recent_topic(picked_key, "random", now=now, dry_run=dry_run)
        return f"（你忽然想到一件事：{picked_item}，想说给她听。）"
    except Exception:
        return ""

def _build_random_message_prompt(context_hint: str = "") -> str:
    prompt = "（你正做着自己的事，忽然想到她。）"
    if context_hint:
        prompt = f"{prompt}\n{context_hint}"
    return prompt

def _proposal_char_id(ctx: dict | None) -> str | None:
    if ctx and ctx.get("char_id"):
        return str(ctx["char_id"])
    return _active_char_id_or_none()

def _proposal_now(ctx: dict | None) -> datetime:
    if ctx and ctx.get("now_dt") is not None:
        return ctx["now_dt"]
    if ctx and ctx.get("now_ts") is not None:
        return datetime.fromtimestamp(float(ctx["now_ts"]))
    return datetime.now()

def _proposal_ts(ctx: dict | None, now: datetime) -> float:
    if ctx and ctx.get("now_ts") is not None:
        return float(ctx["now_ts"])
    return now.timestamp()

def _register_proposers() -> None:
    from core.scheduler.proposer_registry import register_proposer

    register_proposer("morning_greeting", propose_morning_greeting)
    register_proposer("night_reminder", propose_night_reminder)
    register_proposer("daily_journal", propose_daily_journal)
    register_proposer("weather_alert_heavy", propose_weather_alert, trigger_names={"weather_alert"})
    register_proposer("weather_alert_light", propose_weather_alert_light, trigger_names={"weather_alert"})
    register_proposer("random_message", propose_random_message)
    register_proposer("spontaneous_recall", propose_spontaneous_recall)

from core.scheduler.triggers.time_based_ambient_domain import install as _install_ambient
from core.scheduler.triggers.time_based_diary_domain import install as _install_diary
from core.scheduler.triggers.time_based_memory_domain import install as _install_memory
_install_ambient(globals())
_install_diary(globals())
_install_memory(globals())
_register_proposers()
