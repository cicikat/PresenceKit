"""Anonymous edge candidates only. A phone observation is not a send command."""
from hashlib import sha256
import time

from core.autonomy import store
from core.autonomy.effective_state import autonomy_enabled, scheduler_enabled
from core.conversation_activity import user_active_recently
from core.perception import phone_usage


def _marker(row):
    key = f"{row.digest}:{row.session}:{row.revision}"
    return sha256(key.encode()).hexdigest()[:24]


def _signal_key(recent):
    if recent.get("status") != "available" or recent.get("transition") == "screen_off":
        return None
    duration = recent.get("continuous_seconds") or 0
    transition = recent.get("transition")
    if duration >= 1800 and transition in ("background", "continued", "switched"):
        # A recently ended segment keeps its original timestamp during debounce.
        return ("ended_30m" if transition != "continued" else "observed_30m",
                recent["observed_at"] - duration)
    if (recent.get("switches_5m") or 0) >= 4 and duration >= 120:
        return ("switches_then_stable", recent["observed_at"] - duration)
    return None


def _eligible(row, now):
    if (not row.policy.proactive or row.policy.muted or row.expires <= now
            or not scheduler_enabled() or user_active_recently(now=now)):
        return False
    if not row.check(now):
        return False
    return autonomy_enabled(row.owner, row.char, store.load(row.owner, row.char))


def observe(row, now):
    recent = row.periods.get("recent", {})
    edge = _signal_key(recent)
    detector = row.detector
    if not edge:
        detector.clear()
        return
    kind, started = edge
    if detector.get("kind") != kind or abs(detector.get("started", 0) - started) > 3:
        detector.clear()
        detector.update(kind=kind, started=started, first=now, settled=False)
        return
    if detector["settled"] or now - detector["first"] < 20:
        return
    detector["settled"] = True
    from core.autonomy.signal_adapters import enqueue_phone_ambient_signal
    from core.perception.phone_ambient import source_active as validate

    uid, char = row.owner, row.char
    evidence = {"fact":"phone_usage_window", "kind":"usage_activity",
                "to":kind, "observed_at":recent["observed_at"], "expires_at":row.expires,
                "confidence":.8, "device_session":_marker(row), "policy_revision":row.revision}
    # Run the same active-character gate as the runner; one authority at both boundaries.
    detector["queued_at"] = recent["observed_at"]
    if not validate(uid, char, [{"source":"phone_ambient", "evidence":[evidence]}]):
        detector.clear()
        return
    # Store only the last two admission times; no app, screen, device or usage history.
    with store._scope_lock(uid, char):
        state = store._load_unlocked(uid, char)
        budget = state["sources"].setdefault("phone_usage_budget", {})
        times = [stamp for stamp in budget.get("at", []) if now - stamp < 86400]
        if len(times) >= 2 or (times and now - times[-1] < 3600):
            return
        budget["at"] = [*times, now]
        if not store._save_unlocked(uid, char, state):
            return
        if not enqueue_phone_ambient_signal(uid, char, evidence):
            detector.pop("queued_at", None)


def source_active(uid, char, fact):
    with phone_usage.LOCK:
        row = phone_usage._leases.get((uid, char))
        now = time.time()
        if (not row or fact.get("fact") != "phone_usage_window"
                or fact.get("device_session") != _marker(row)
                or fact.get("policy_revision") != row.revision or fact.get("expires_at", 0) <= now
                or not row.detector.get("queued_at")
                or fact.get("observed_at") != row.detector["queued_at"]
                or fact.get("to") != row.detector["kind"]):
            return False
        return _eligible(row, now)
