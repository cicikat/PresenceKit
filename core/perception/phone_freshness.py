"""Field-local phone timestamps. A receipt never renews an older observation."""
from datetime import datetime
import math
import re
import time

POWER_TTL = 300
FIELDS = ("battery", "charging", "plugged", "steps", "location", "screen_sessions")


def sample_time(value, now):
    if value is None:
        return None
    if type(value) not in {float, int} or not 0 < value <= now + 5 or not math.isfinite(value):
        raise ValueError("invalid_observed_at")
    return min(value, now)


def merge(summary, data, received):
    """Retain monotonically newer fields and daily maximum counters."""
    observed = sample_time(data.get("observed_at"), received)
    moment = observed if observed is not None else received
    day = datetime.fromtimestamp(moment).date().isoformat()
    if day != datetime.fromtimestamp(received).date().isoformat():
        return summary
    result = dict(summary or {})
    if result.get("date") != day:
        result = {}
    stamps = dict(result.get("samples", {}))
    changed = False
    for key in FIELDS:
        value = data.get(key)
        if value is None:
            continue
        last = stamps.get(key, {})
        if (last.get("observed_at") or last.get("received_at", 0)) >= moment:
            continue
        if key in {"steps", "screen_sessions"} and value < result.get(key, 0):
            continue
        result[key] = value
        stamps[key] = {"observed_at": observed, "received_at": received}
        changed = True
    if not changed:
        return summary
    result.update(date=day, samples=stamps,
                  last_updated=datetime.fromtimestamp(received).isoformat(timespec="seconds"))
    return result


def prompt_parts(summary, question, choose, *, now=None):
    """Only an explicit battery question receives a time-labelled power sample."""
    now = time.time() if now is None else now
    day = datetime.fromtimestamp(now).date().isoformat()
    if summary.get("date") != day:
        return []
    stamps = summary.get("samples", {})
    parts = []
    power = re.search(r"电量|充电|手机.{0,6}电|battery|charg(?:ing|ed|e)\b", question or "", re.I)

    def label(key):
        stamp = stamps.get(key) or {}
        observed = stamp.get("observed_at")
        moment = observed or stamp.get("received_at")
        if not moment or not 0 <= now - moment < 86400 * 2:
            return None
        when = datetime.fromtimestamp(moment).astimezone()
        if when.date().isoformat() != day:
            return None
        prefix = choose("截至", "as of ") if observed else choose("上次收到于", "last received ")
        if key != "steps" and now - moment >= POWER_TTL:
            prefix = choose("历史记录，非当前，", "historical, not current, ") + prefix
        return prefix + when.strftime("%H:%M %z")

    if summary.get("steps") is not None:
        stamp = label("steps") or choose("当日记录，时间未知", "daily log, time unknown")
        parts.append(f"{stamp} {summary['steps']}" + choose("步", " steps"))
    if power:
        for key in ("battery", "charging"):
            stamp = label(key)
            if not stamp or summary.get(key) is None:
                continue
            if key == "battery":
                value = choose("电量", "battery ") + f"{summary[key]}%"
            else:
                value = choose("采样时充电中", "charging at observation") if summary[key] else choose(
                    "采样时未充电", "not charging at observation")
            parts.append(f"{stamp} {value}")
    if summary.get("location") and label("location"):
        parts.append(f"{label('location')} {summary['location']}")
    return parts
