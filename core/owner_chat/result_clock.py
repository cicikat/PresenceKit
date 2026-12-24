"""Reality-clock projections. Compare instants for age, civil dates for day buckets."""
from __future__ import annotations

from datetime import date, datetime
import re

from core.reality_clock import chat_time, evidence_time

DAY = re.compile(r"(?<!\d)(\d{4}-\d\d-\d\d)(?:[ T](\d\d:\d\d)(?::\d\d(?:\.\d+)?)?(Z|[+-]\d\d:?\d\d)?)?")
EPOCH = re.compile(r"(?<![\w.])(1[5-9]\d{8}(?:\.\d+)?)(?![\w.])")
SCREEN = frozenset({"observe_user_screen", "peek_screen_content", "get_ambient_state",
                    "observe_camera", "get_device_status", "3.9_screen_awareness"})
TODAY = frozenset({"3.7_sensor", "read_phone_usage", "get_phone_sensor", "get_battery", "read_steps"})
HEALTH = frozenset({"read_watch", "read_hds_heart_rate", "read_heart_rate", "3.6_watch",
                     "3.75_heart_rate", "read_sleep", "read_exercise"})


def local(value, *, zone=None):
    if isinstance(value, datetime):
        return value.astimezone(zone) if value.tzinfo else value.replace(tzinfo=zone)
    if isinstance(value, str):
        try:
            # Python 3.10 requires an explicit UTC offset for ISO timestamps.
            dt = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
        except ValueError:
            return None
        if dt.tzinfo:
            return evidence_time(dt.timestamp())
        return dt.replace(tzinfo=zone or chat_time().tzinfo)
    return evidence_time(value)


def label(when, now):
    if when is None:
        return "无日期"
    delta = (when.date() - now.date()).days
    word = {-2: "前天", -1: "昨天", 0: "今天", 1: "明天", 2: "后天"}.get(delta)
    return f"{word or when.strftime('%Y-%m-%d' if when.year != now.year else '%m-%d')} {when:%H:%M}"


def project_dates(text, now):
    def replace(m):
        if not m[2]:
            return m[0]  # A calendar date is not evidence of a specific hour.
        dt = local(m[0], zone=now.tzinfo)
        return label(dt, now) if dt else m[0]
    rendered = DAY.sub(replace, text)
    return EPOCH.sub(lambda m: label(evidence_time(float(m[1])), now), rendered).replace("[日期不详]", "[无日期]")


def _measurements(body, now):
    for match in DAY.finditer(body):
        try:
            day = date.fromisoformat(match[1])
        except ValueError:
            continue
        if match[2]:
            yield local(match[0], zone=now.tzinfo)
        else:
            # Midnight as a conservative lower bound for TTL only, never for display.
            yield datetime.combine(day, datetime.min.time(), tzinfo=now.tzinfo)
    for match in EPOCH.finditer(body):
        yield evidence_time(float(match[1]))


def fresh(kind, body, captured, now):
    if kind not in SCREEN | TODAY | HEALTH:
        return True
    stamps = [dt for dt in _measurements(body, now) if dt]
    captured_dt = local(captured, zone=now.tzinfo)
    if kind in HEALTH and not stamps and kind != "3.6_watch":
        # A recent lookup of undated health data is not a recent measurement.
        return False
    if captured_dt:
        stamps.append(captured_dt)
    if not stamps:
        return False
    if kind in TODAY:
        return all(dt.date() == now.date() and dt.timestamp() <= now.timestamp() for dt in stamps)
    ttl = 300 if kind in SCREEN else 86400
    return all(0 <= now.timestamp() - dt.timestamp() <= ttl for dt in stamps)
