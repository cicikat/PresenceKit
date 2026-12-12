"""Bounded, process-local delivery timings. Only opaque message hashes are retained."""

from collections import OrderedDict
from hashlib import sha256
from math import ceil
from threading import Lock
import time

_lock = Lock()
_traces = OrderedDict()


def mark(message_id: str, stage: str, *, at_ms: int | None = None, **details) -> None:
    if not message_id:
        return
    key = sha256(message_id.encode("utf-8")).hexdigest()[:16]
    entry = {"stage": stage, "at_ms": at_ms if at_ms is not None else time.time_ns() // 1_000_000, **details}
    with _lock:
        stages = _traces.setdefault(key, [])
        stages.append(entry)
        del stages[:-24]
        _traces.move_to_end(key)
        if len(_traces) > 256:
            _traces.popitem(last=False)


def snapshot() -> dict:
    with _lock:
        traces = [{"id_hash": key, "events": list(events)} for key, events in reversed(_traces.items())]
    segments = {}
    for segment, start, end in (
        ("backend", "turn_ready", "queued"),
        ("relay", "publish_started", "publish_finished"),
    ):
        samples = []
        for trace in traces:
            events = trace["events"]
            first = next((event for event in events if event["stage"] == start), None)
            last = next((event for event in reversed(events) if event["stage"] == end), None)
            if first and last and last.get("outcome", "ok") == "ok" and last["at_ms"] >= first["at_ms"]:
                samples.append(last["at_ms"] - first["at_ms"])
        if samples:
            samples.sort()
            segments[segment] = {
                "count": len(samples),
                "p50_ms": samples[ceil(len(samples) * 0.50) - 1],
                "p95_ms": samples[ceil(len(samples) * 0.95) - 1],
            }
    return {"traces": traces, "segments": segments}


def recent_summary() -> dict[str, str]:
    """Latest queued message in this process, never join unrelated stage timestamps."""
    result = dict.fromkeys(("queue", "channel", "service", "fetch", "ack", "display", "age"), "unknown")
    events = []
    with _lock:
        for row in reversed(_traces.values()):
            for index in range(len(row) - 1, -1, -1):
                if row[index]["stage"] == "queued":
                    if not events or events[0]["at_ms"] < row[index]["at_ms"]:
                        events = row[index:]
                    break
    if not events:
        return result
    elapsed = time.time_ns() // 1_000_000 - events[0]["at_ms"]
    stages = {event["stage"] for event in events}
    result["queue"] = "queued"
    if elapsed >= 0:
        result["age"] = "minute" if elapsed < 60_000 else "hour" if elapsed < 3600_000 else "older"
    if stages & {"push_enqueued", "fcm_server_accepted", "fcm_send_failed"}:
        result["channel"] = "fcm"
        accepted = "fcm_server_accepted" in stages
        failed = "fcm_send_failed" in stages
        if accepted and failed:
            result["service"] = "mixed"
        elif accepted or failed:
            result["service"] = "accepted" if accepted else "failed"
    elif stages & {"publish_started", "publish_finished", "publish_skipped"}:
        result["channel"] = "relay"
        latest = next(e for e in reversed(events) if e["stage"].startswith("publish_"))
        if latest["stage"] == "publish_skipped":
            result["service"] = "skipped"
        elif latest["stage"] == "publish_finished":
            if latest.get("outcome") == "ok":
                result["service"] = "accepted"
            elif latest.get("outcome") in {"network_error", "unexpected_error", "http_error"}:
                result["service"] = "failed"
    if "push_fetched" in stages:
        result["fetch"] = "device"
    elif "poll_finished" in stages:
        result["fetch"] = "poll"
    if "acked" in stages:
        result["ack"] = "acked"
    return result
