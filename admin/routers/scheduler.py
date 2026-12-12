"""
调度器管理路由
提供调度器状态查询、配置读写、手动触发等接口
"""

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from admin import editor_binding

from admin.auth import require_scopes
from admin.config_control import read_config_file, write_config_file, reload_after_write
from core.config_loader import get_config, reload_config
from core.autonomy.effective_state import (
    DAILY_REVIEW_EPOCH, DEFAULT_PRESENCE_NAG_MINUTES, SCHEDULER_SWITCH_DEFAULTS,
    daily_review_epoch, scheduler_source_enabled, scheduler_source_configured,
)
from core.owner_config import OWNER_ID_RE, valid_owner_birthday

router = APIRouter()
CONFIG_FILE: Path | None = None

# owner_id 合法字符集：与 config.example.yaml 注释、面板校验口径一致（Brief 95 §1）






def _sched_cfg() -> dict:
    return get_config().get("scheduler", {})


def _save_sched_cfg(new_sched: dict, *, user_display_name: str | None = None):
    """将修改后的 scheduler 节（及可选 user.display_name）写回 config.yaml"""
    full = read_config_file(CONFIG_FILE)
    full["scheduler"] = new_sched
    if user_display_name is not None:
        full.setdefault("user", {})["display_name"] = user_display_name
    write_config_file(CONFIG_FILE, full)
    reload_after_write(reload_config)


# ── 状态 ──────────────────────────────────────────────────────────────────────

@router.get("/scheduler/status", summary="获取调度器触发状态")
async def get_scheduler_status(auth=Depends(require_scopes("state.read"))):
    """返回各触发器的冷却状态和上次触发时间"""
    from core.scheduler.loop import get_status
    return {
        "enabled": _sched_cfg().get("enabled", True),
        "triggers": get_status(),
    }


@router.get("/scheduler/proactive-ledger", summary="获取 ProactiveLedger 账本快照")
async def get_proactive_ledger(auth=Depends(require_scopes("state.read"))):
    """
    统一发送预算/记账观测端点（CC 任务 19 · B）。

    返回 effective_gap_seconds（当前内存生效的全局间隔，可与 config.yaml 的
    global_proactive_min_gap_seconds 对比核实是否已热加载）、next_allowed_ts、
    今日已发条数/预算、最近 3 条发送 gist。"止血生效没有"以后一眼可查。
    """
    from core.scheduler.proactive_ledger import snapshot
    return snapshot()


# ── 配置读写 ──────────────────────────────────────────────────────────────────

@router.get("/scheduler/config", summary="读取调度器配置")
async def get_sched_config(auth=Depends(require_scopes("state.read")), response: Response = None):
    """
    PUT 侧接受 global_proactive_min_gap_hours（小时，前端易用单位），
    落盘/消费统一走 global_proactive_min_gap_seconds。GET 侧补一个派生的
    _hours 字段做对称回显，避免调用方 PUT hours 后在 GET 里读不到同名字段。

    D5：额外并列返回 effective_gap_seconds（ProactiveLedger 当前实际使用的内存值）
    与文件值 global_proactive_min_gap_seconds。A1 的 config 热加载落地后两者应恒
    一致——若不一致，说明热加载链路出了问题，需要手动 reload_config()。
    """
    cfg = {**SCHEDULER_SWITCH_DEFAULTS, **_sched_cfg()}
    editor_binding.publish(response, editor_binding.revision("scheduler", cfg.get("owner_id"), None, None))
    cfg.pop(DAILY_REVIEW_EPOCH, None)
    cfg.pop("diary_reminder", None)
    sensor = cfg.get("sensor_aware")
    cfg["sensor_aware"] = {**(sensor if isinstance(sensor, dict) else {}),
                           "enabled": scheduler_source_configured("sensor_aware", cfg)}
    seconds = cfg.get("global_proactive_min_gap_seconds")
    if seconds is not None:
        cfg["global_proactive_min_gap_hours"] = round(float(seconds) / 3600, 4)
    from core.scheduler.proactive_ledger import snapshot as _ledger_snapshot
    ledger = _ledger_snapshot()
    effective = ledger["effective_gap_seconds"]
    cfg.setdefault("presence_nag_minutes", DEFAULT_PRESENCE_NAG_MINUTES)
    cfg.setdefault("global_proactive_min_gap_hours", round(float(effective) / 3600, 4))
    cfg.setdefault("max_daily_proactive", ledger["daily_budget"])
    cfg["effective_gap_seconds"] = effective
    cfg["effective_gap_reload_needed"] = (
        seconds is not None and float(effective) != float(seconds)
    )
    return cfg


@router.put("/scheduler/config", summary="更新调度器配置")
async def put_sched_config(body: dict, auth=Depends(require_scopes("admin")), request: Request = None):
    """
    支持局部更新，只传需要改的字段。
    signatures 字段若传入则整体替换。
    """
    cfg = dict(_sched_cfg())

    editor_binding.check(request, editor_binding.revision("scheduler", cfg.get("owner_id"), None, None))
    if "diary_reminder" in body:
        raise HTTPException(422, "日记缺失提醒已退役")
    if "sensor_aware" in body:
        change = body["sensor_aware"]
        if not isinstance(change, dict) or set(change) != {"enabled"} or not isinstance(change["enabled"], bool):
            raise HTTPException(422, "仅允许更新 sensor_aware.enabled 布尔值")
        section = cfg.get("sensor_aware", {})
        if not isinstance(section, dict):
            raise HTTPException(409, "感知候选配置格式无效")
        cfg["sensor_aware"] = {**section, **change}

    was_active = scheduler_source_enabled("daily_journal", cfg)
    for f in SCHEDULER_SWITCH_DEFAULTS:
        if f in body:
            if not isinstance(body[f], bool):
                raise HTTPException(422, f"{f} 必须为布尔值")
            cfg[f] = body[f]
    if was_active and not scheduler_source_enabled("daily_journal", cfg):
        cfg[DAILY_REVIEW_EPOCH] = daily_review_epoch(cfg) + 1

    if "owner_id" in body:
        owner_id = str(body["owner_id"] or "").strip()
        if owner_id and not OWNER_ID_RE.match(owner_id):
            raise HTTPException(
                status_code=422,
                detail="owner_id 只能包含字母、数字、下划线、短横线（A-Za-z0-9_-）",
            )
        cfg["owner_id"] = owner_id

    if "owner_birthday" in body:
        birthday = str(body["owner_birthday"] or "").strip()
        if birthday and not valid_owner_birthday(birthday):
            raise HTTPException(status_code=422, detail="owner_birthday 必须是合法的 MM-DD 格式，如 04-24")
        cfg["owner_birthday"] = birthday

    if "presence_nag_minutes" in body:
        try:
            minutes = int(body["presence_nag_minutes"])
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="presence_nag_minutes 必须是正整数")
        if minutes <= 0:
            raise HTTPException(status_code=422, detail="presence_nag_minutes 必须是正整数")
        cfg["presence_nag_minutes"] = minutes

    if "global_proactive_min_gap_hours" in body:
        try:
            hours = float(body["global_proactive_min_gap_hours"])
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="global_proactive_min_gap_hours 必须是数字")
        if not (0 < hours <= 24):
            raise HTTPException(status_code=422, detail="global_proactive_min_gap_hours 需在 (0, 24] 小时内")
        cfg["global_proactive_min_gap_seconds"] = int(round(hours * 3600))

    if "signatures" in body:
        sigs = body["signatures"]
        if not isinstance(sigs, list):
            raise HTTPException(status_code=422, detail="signatures 必须为数组")
        cfg["signatures"] = [str(s).strip() for s in sigs if str(s).strip()]

    if "max_daily_proactive" in body:
        try:
            daily = int(body["max_daily_proactive"])
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="max_daily_proactive 必须是正整数")
        if isinstance(body["max_daily_proactive"], bool) or not 1 <= daily <= 64:
            raise HTTPException(status_code=422, detail="max_daily_proactive 需在 1–64 内")
        cfg["max_daily_proactive"] = daily

    display_name: str | None = None
    if "user_display_name" in body:
        display_name = str(body["user_display_name"] or "").strip()[:64]

    _save_sched_cfg(cfg, user_display_name=display_name)
    return {"message": "调度器配置已保存", "config": {k: v for k, v in cfg.items() if k != DAILY_REVIEW_EPOCH}}


@router.delete("/scheduler/signatures", summary="删除一条签名")
async def delete_signature(body: dict, auth=Depends(require_scopes("admin"))):
    text = str(body.get("text", "")).strip()
    cfg = dict(_sched_cfg())
    sigs = [s for s in cfg.get("signatures", []) if s != text]
    cfg["signatures"] = sigs
    _save_sched_cfg(cfg)
    return {"message": "已删除", "signatures": sigs}


# ── 手动触发 ─────────────────────────────────────────────────────────────────

@router.post("/scheduler/trigger/{name}", summary="排队一次测试触发（不直接发送）")
async def manual_trigger(name: str, auth=Depends(require_scopes("admin"))):
    """
    可触发的名称：
      morning_greeting / night_reminder / random_message / letter_writer
    """
    from core.scheduler.loop import manual_trigger as _trigger
    result = await _trigger(name)
    return {
        "message": result,
        "test_only": True,
        "direct_delivery": False,
        "runtime_admission_required": True,
    }


# ── sensor_aware 审计 ─────────────────────────────────────────────────────────

@router.get("/scheduler/sensor_aware/audit", summary="获取 sensor_aware 最近决策审计日志")
async def get_sensor_aware_audit(n: int = 50, auth=Depends(require_scopes("state.read"))):
    """
    返回最近 N 条 sensor_aware 完整决策快照（新→旧）。
    N 最大 50，默认 50。

    每条 entry 包含：tick_at、candidates、picked_event、judge_input_prompt、
    judge_output_raw、judge_score、judge_reason、tier、candidate_behavior、
    pipeline_send_prompt、pipeline_send_reply、action_packet、final_stage、
    cooldown_remaining_seconds。
    """
    try:
        from core.scheduler.triggers.sensor_aware_audit import get_recent
        entries = get_recent(min(max(n, 1), 50))
    except Exception:
        entries = []
    return {"count": len(entries), "entries": entries}
