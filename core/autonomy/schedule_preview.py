"""Calendar candidates only; no scheduler tick, queue mutation or delivery."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo


def next_slot(cfg: dict, *, now: float, last: float, scheduler_enabled: bool,
              autonomy_enabled: bool) -> dict:
    from core.autonomy.runner import _schedule_due

    if not cfg.get("enabled"):
        return {"reason": "schedule_disabled", "next_at": None}
    if not scheduler_enabled:
        return {"reason": "scheduler_disabled", "next_at": None}
    if not autonomy_enabled:
        return {"reason": "autonomy_disabled", "next_at": None}
    if not cfg.get("weekdays"):
        return {"reason": "no_weekdays", "next_at": None}
    try:
        zone = str(cfg.get("timezone") or "local")
        local = datetime.fromtimestamp(now, None if zone == "local" else ZoneInfo(zone))
        hour, minute = map(int, cfg["time"].split(":"))
        start = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if _schedule_due(cfg, now, last):
            return {"reason": "due", "next_at": now, "timezone": zone}
        # DST folds/gaps round-trip through the runner's own clock and weekday checks.
        catch_up = cfg.get("restart_miss_policy") == "catch_up_once"
        for days in range(8):
            slot = start + timedelta(days=days)
            if slot.weekday() not in cfg["weekdays"]:
                continue
            candidates = set()
            for fold in (0, 1):
                stamp = slot.replace(fold=fold).timestamp()
                for offset in range(61 if catch_up else 1):
                    at = stamp + 60 * offset
                    if at >= now and _schedule_due(cfg, at, last):
                        candidates.add(at)
                        break
            if candidates:
                return {"reason": "scheduled", "next_at": min(candidates), "timezone": zone}
    except (TypeError, ValueError, KeyError, AttributeError, OSError, OverflowError):
        return {"reason": "invalid_schedule", "next_at": None}
    return {"reason": "outside_window", "next_at": None}
