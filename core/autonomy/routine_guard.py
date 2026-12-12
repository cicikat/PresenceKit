"""Revalidate durable scheduler inputs without canceling unrelated opportunities."""
from core.autonomy.models import Job, Opportunity, Signal

ROUTINE_TRIGGER_NAMES = frozenset({
    "daily_journal",
    "morning_greeting",
    "night_reminder",
    "good_night",
    "midday",
    "random_message",
    "timenode",
})


def routine_trigger_enabled(name: str) -> bool:
    """Respect the scheduler source switch at production and consumption time."""
    if name not in ROUTINE_TRIGGER_NAMES:
        return True
    try:
        from core.autonomy.effective_state import scheduler_source_enabled

        return scheduler_source_enabled(name)
    except Exception:
        return False


def routine_signal_current(signal: Signal | dict) -> bool:
    """v1 scheduler winners carried trigger only, with no reliable timestamp or epoch."""
    source = signal.get("source") if isinstance(signal, dict) else signal.source
    evidence = signal.get("evidence") if isinstance(signal, dict) else signal.evidence
    for fact in evidence or ():
        if not isinstance(fact, dict):
            continue
        key = fact.get("routine_key")
        if not key and source == "scheduler":
            key = fact.get("trigger")
        if key == "daily_journal":
            from core.autonomy.effective_state import daily_review_current
            if not daily_review_current(fact.get("review_epoch", 0)):
                return False
        elif key and not routine_trigger_enabled(str(key)):
            return False
    return True


def with_routine_key(evidence: list[dict], name: str) -> list[dict]:
    result: list[dict] = []
    for raw in evidence:
        item = dict(raw) if isinstance(raw, dict) else {"fact": str(raw)}
        item.setdefault("routine_key", name)
        result.append(item)
    return result


def routines_current(job: Job) -> bool:
    return all(routine_signal_current(row) for row in (job.opportunity or {}).get("signals") or ()
               if isinstance(row, dict))


def refresh_routines(job: Job) -> bool:
    """Only rebuild an aggregate before evaluation. Never reuse a stale prompt mid-flight."""
    opportunity = job.opportunity or {}
    rows = opportunity.get("signals") or ()
    kept = [row for row in rows if isinstance(row, dict) and routine_signal_current(row)]
    if len(kept) == len(rows):
        return True
    try:
        merged = Opportunity.merge([Signal.from_dict(row) for row in kept]).to_dict()
    except (TypeError, ValueError):
        return False
    for key in ("id", "created_at"):
        if key in opportunity:
            merged[key] = opportunity[key]
    job.opportunity = merged
    job.signal_sources = sorted({item["source"] for item in merged["signals"]})
    return True
