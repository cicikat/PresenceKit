"""ambient scheduler-trigger implementations, installed via the compatibility facade."""
from __future__ import annotations

def propose_morning_greeting(ctx: dict | None = None):
    """Shadow proposal for morning_greeting; read-only and does not mark cooldown."""
    cfg = _cfg()
    if not cfg.get("morning_greeting", True):
        return None
    now = _proposal_now(ctx)
    if not (7 <= now.hour < 9):
        return None
    from core.scheduler.rhythm import daytime_window_ratio, is_present

    if not is_present(_proposal_ts(ctx, now)):
        return None
    oid = _owner_id()
    if oid and _user_talked_today(oid):
        return None

    from core.scheduler.gating import TriggerProposal
    from core.scheduler.state_machine import TriggerState
    from core.scheduler.urgency import UrgencyTier, urgency_in_tier

    return TriggerProposal(
        trigger_name="morning_greeting",
        urgency=urgency_in_tier(UrgencyTier.DAILY_RHYTHM, daytime_window_ratio(now, 7, 9)),
        topic_source="random",
        requires_state=[TriggerState.QUIET, TriggerState.RESTLESS],
        bypass_state_machine=False,
        execute=_make_prompt_execute(
            "morning_greeting",
            lambda: "（清晨，你看了看时间，想着她应该快起床了。想道句早安。）",
            recall_policy="none",
        ),
    )
def propose_night_reminder(ctx: dict | None = None):
    """Shadow proposal for night_reminder; read-only and does not mark cooldown."""
    cfg = _cfg()
    if not cfg.get("night_reminder", True):
        return None
    now = _proposal_now(ctx)
    from core.scheduler.rhythm import in_night_window, is_present, night_window_ratio, triggered_on_logical_day

    if not in_night_window(now):
        return None
    if not is_present(_proposal_ts(ctx, now)):
        return None
    if triggered_on_logical_day("night_reminder", now, char_id=_proposal_char_id(ctx)):
        return None

    from core.scheduler.gating import TriggerProposal
    from core.scheduler.state_machine import TriggerState
    from core.scheduler.urgency import UrgencyTier, urgency_in_tier

    return TriggerProposal(
        trigger_name="night_reminder",
        urgency=urgency_in_tier(UrgencyTier.DAILY_RHYTHM, night_window_ratio(now)),
        topic_source="random",
        requires_state=[TriggerState.QUIET, TriggerState.RESTLESS],
        bypass_state_machine=False,
        execute=_make_prompt_execute(
            "night_reminder",
            lambda: "（深夜，你看了眼时间，想起她该睡了。）",
            recall_policy="none",
        ),
    )
def propose_daily_journal(ctx: dict | None = None):
    """Shadow proposal for daily_journal; read-only and does not mark cooldown."""
    cfg = _cfg()
    if not cfg.get("enabled", True):
        return None
    now = _proposal_now(ctx)
    if now.hour < 23:
        return None
    oid = _owner_id()
    if not oid:
        return None
    from core.scheduler.rhythm import night_window_ratio, quiet_floor_elapsed, triggered_on_logical_day

    if not quiet_floor_elapsed(oid, _proposal_ts(ctx, now)):
        return None
    if triggered_on_logical_day("daily_journal", now, char_id=_proposal_char_id(ctx)):
        return None

    from core.scheduler.gating import TriggerProposal
    from core.scheduler.state_machine import TriggerState
    from core.scheduler.urgency import UrgencyTier, urgency_in_tier

    return TriggerProposal(
        trigger_name="daily_journal",
        urgency=urgency_in_tier(UrgencyTier.DAILY_RHYTHM, night_window_ratio(now)),
        topic_source="diary",
        requires_state=[TriggerState.QUIET],
        bypass_state_machine=False,
        execute=_make_prompt_execute(
            "daily_journal",
            lambda: "（深夜，他回想起今天和你说的话，提笔写下此刻的感受，并且一想到你，就忍不住写了很多）",
            # C¹: 只注入当日 event_log 原文（种子 prompt 已带今日对话概要），不做语义
            # 检索——"今天" 这种宽泛词会捞出无关旧情景记忆（RC6）。
            recall_policy="none",
        ),
    )
def propose_random_message(ctx: dict | None = None):
    ctx = ctx or {}
    cfg = _cfg()
    if not cfg.get("random_message", True):
        return None
    now = _proposal_now(ctx)
    if not (10 <= now.hour < 18):
        return None
    oid = _owner_id()
    if not oid:
        return None

    from core.scheduler.gating import TriggerProposal
    from core.scheduler.rhythm import silence_ratio
    from core.scheduler.state_machine import TriggerState
    from core.scheduler.urgency import UrgencyTier, urgency_in_tier

    return TriggerProposal(
        trigger_name="random_message",
        urgency=urgency_in_tier(UrgencyTier.FILLER, silence_ratio(oid, _proposal_ts(ctx, now))),
        topic_source="random",
        requires_state=[TriggerState.QUIET],
        bypass_state_machine=False,
        execute=_make_random_message_execute(oid),
    )
async def _check_weather(force: bool = False):
    """Refresh the weather cache used by weather proposers. Does not speak."""
    from core.config_loader import get_config

    if not get_config().get("tools", {}).get("weather", {}).get("enabled", True):
        return
    cfg = _cfg()
    if not cfg.get("enabled", True):
        return
    if not force:
        now = datetime.now()
        if not (8 <= now.hour < 21):
            return

    oid = _owner_id()
    if not oid:
        return

    try:
        from core.memory.user_profile import load as _load_profile
        location = _load_profile(oid).get("location", "")
        if not location:
            return

        from core.tools.weather import get_weather_detail
        w = await get_weather_detail(location)
        if not w:
            return
        _remember_weather_detail(w)
        logger.debug(
            "[scheduler] weather cache refreshed: %s %s°C",
            w.get("desc"), w.get("temp_c"),
        )
    except Exception as e:
        log_error("scheduler._check_weather", e)
def _remember_weather_detail(detail: dict) -> None:
    global _LAST_WEATHER_DETAIL
    _LAST_WEATHER_DETAIL = {**detail, "received_at": time.time()}
def get_last_weather_detail() -> dict | None:
    return dict(_LAST_WEATHER_DETAIL) if _LAST_WEATHER_DETAIL else None
def _classify_weather(detail: dict, now: datetime) -> tuple[str, float] | None:
    temp = detail["temp_c"]
    humidity = detail["humidity"]
    precip = detail["precip_mm"]
    cloud = detail["cloud_cover"]
    wind = detail["wind_kmph"]
    desc = detail["desc"]
    is_day = detail["is_day"]
    uv = detail["uv_index"]

    if any(k in desc for k in ("暴雨", "大雨", "雷暴", "雷阵雨")) or precip > 10:
        return "heavy", min(1.0, max(0.0, precip / 30))
    if temp >= 30:
        return "heavy", min(1.0, (temp - 30) / 10)
    if temp <= -5:
        return "heavy", min(1.0, (-5 - temp) / 15)
    if any(k in desc for k in ("雾", "霾", "大雾")):
        return "light", 0.6
    if any(k in desc for k in ("小雨", "毛毛雨", "阵雨")) and precip > 0:
        return "light", min(1.0, max(0.2, precip / 5))
    if wind > 40:
        return "light", min(1.0, (wind - 40) / 40)
    if cloud < 20 and is_day and uv >= 6 and 11 <= now.hour < 14:
        return "light", min(1.0, (uv - 6) / 5)
    if cloud < 30 and 17 <= now.hour < 19:
        return "light", 0.5
    if humidity > 85 and any(k in desc for k in ("晴", "多云")):
        return "light", min(1.0, (humidity - 85) / 15)
    return None
def propose_weather_alert(ctx: dict | None = None):
    return _propose_weather_alert(ctx, required_severity="heavy")
def propose_weather_alert_light(ctx: dict | None = None):
    return _propose_weather_alert(ctx, required_severity="light")
def _propose_weather_alert(ctx: dict | None = None, required_severity: str = "heavy"):
    ctx = ctx or {}
    from core.config_loader import get_config
    if not get_config().get("tools", {}).get("weather", {}).get("enabled", True):
        return None
    cfg = _cfg()
    if not cfg.get("enabled", True):
        return None
    now = _proposal_now(ctx)
    if not (8 <= now.hour < 21):
        return None
    detail = ctx.get("weather_detail") or get_last_weather_detail()
    if not detail:
        return None
    now_ts = _proposal_ts(ctx, now)
    if now_ts - float(detail.get("received_at") or now_ts) > 6 * 3600:
        return None
    try:
        classified = _classify_weather(detail, now)
    except Exception:
        return None
    if classified is None:
        return None
    severity, ratio = classified
    if severity != required_severity:
        return None
    location = _weather_location()
    if not location:
        return None
    prompt = _weather_prompt(detail, now, location)
    if not prompt:
        return None

    from core.scheduler.gating import TriggerProposal
    from core.scheduler.rhythm import daytime_window_ratio
    from core.scheduler.state_machine import TriggerState
    from core.scheduler.urgency import UrgencyTier, urgency_in_tier

    tier = UrgencyTier.WINDOW_EVENT if severity == "heavy" else UrgencyTier.REACTIVE
    required_state = [TriggerState.QUIET, TriggerState.RESTLESS] if severity == "heavy" else [TriggerState.QUIET]
    urgency_ratio = max(float(ratio), daytime_window_ratio(now, 8, 21)) if severity == "heavy" else float(ratio)
    return TriggerProposal(
        trigger_name="weather_alert",
        urgency=urgency_in_tier(tier, urgency_ratio),
        topic_source="random",
        requires_state=required_state,
        bypass_state_machine=False,
        execute=_make_prompt_execute(
            "weather_alert",
            lambda detail=detail, now=now, location=location: _weather_prompt(detail, now, location) or "",
            reads_cache_ok=bool(detail),
            recall_policy="none",
        ),
    )
def _coerce_card_text(value, limit: int) -> str:
    """角色卡字段可能是 str 或 list[str]，统一拼成纯文本并截断。"""
    if isinstance(value, list):
        value = "".join(str(x) for x in value)
    return str(value or "").strip()[:limit]
def _weather_location() -> str:
    oid = _owner_id()
    if not oid:
        return ""
    try:
        from core.memory.user_profile import load as _load_profile

        return str(_load_profile(oid).get("location", "") or "")
    except Exception:
        return ""
def _weather_prompt(detail: dict, now: datetime, location: str) -> str | None:
    temp = detail["temp_c"]
    humidity = detail["humidity"]
    precip = detail["precip_mm"]
    cloud = detail["cloud_cover"]
    wind = detail["wind_kmph"]
    desc = detail["desc"]
    is_day = detail["is_day"]
    uv = detail["uv_index"]

    # 极端天气（最高优先级）
    if any(k in desc for k in ("暴雨", "大雨", "雷暴", "雷阵雨")) or precip > 10:
        return f"（你看了一眼{location}的天气，发现外面在下大雨，有点担心她。）"
    if temp >= 30:
        return f"（你看到{location}今天{temp}度，皱了皱眉，想把温度告诉她。）"
    if temp <= -5:
        return f"（你看到{location}今天零下{abs(temp)}度，有点担心，想把温度告诉她。）"

    # 氛围天气（次优先级）
    if any(k in desc for k in ("雾", "霾", "大雾")):
        return f"（你看到{location}今天有雾，能见度很低，想提醒她出门小心。）"
    if any(k in desc for k in ("小雨", "毛毛雨", "阵雨")) and precip > 0:
        return f"（你注意到{location}在下小雨，有点淅淅沥沥的，想提醒她带伞。）"
    if wind > 40:
        return f"（你看到{location}今天风很大，{wind}km/h，想提醒她注意。）"

    # 好天气氛围（低优先级，只在特定时段触发）
    if cloud < 20 and is_day and uv >= 6 and 11 <= now.hour < 14:
        return f"（你抬头看了看，{location}今天阳光很好，想说给她听。）"
    if cloud < 30 and 17 <= now.hour < 19:
        return f"（你往窗外看了一眼，{location}傍晚的光很好看，想说给她听。）"
    if humidity > 85 and any(k in desc for k in ("晴", "多云")):
        return f"（你感觉{location}今天有点闷热潮湿，想说给她听。）"
    return None



def install(namespace):
    """Install implementations with facade globals so historical patch seams work."""
    from types import FunctionType
    for name in ['propose_morning_greeting', 'propose_night_reminder', 'propose_daily_journal', 'propose_random_message', '_check_weather', '_remember_weather_detail', 'get_last_weather_detail', '_classify_weather', 'propose_weather_alert', 'propose_weather_alert_light', '_propose_weather_alert', '_coerce_card_text', '_weather_location', '_weather_prompt']:
        source = globals()[name]
        fn = FunctionType(source.__code__, namespace, name, source.__defaults__, source.__closure__)
        fn.__kwdefaults__ = source.__kwdefaults__
        fn.__annotations__ = source.__annotations__
        fn.__doc__ = source.__doc__
        namespace[name] = fn
    for name in []:
        namespace[name] = globals()[name]
