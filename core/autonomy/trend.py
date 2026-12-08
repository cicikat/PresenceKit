"""Server-side activity-trend aggregation (work order 20261207-03).

Counting definition — "autonomous activity" for the admin overview trend:

- One activity = one autonomy **Run** that actually started inside the
  window (``started_at``). A Run is the durable ledger record written by
  the autonomy runner for one evaluated opportunity, so candidates,
  queued signals and pending opportunities are *not* activities; they
  belong to the funnel view (``/observability/autonomy-opportunities``).
- Runs are deduplicated by run ``id``: a run whose row is rewritten
  (retry/finish updates) counts once, at its ``started_at``. Tool steps,
  multi-channel deliveries and ``updated_at`` changes never add counts.
  Legacy rows without an id count once each (they cannot be matched to
  another row).
- Categories derive from the run's recorded outcome:
  ``delivered`` (talk_sent), ``silent`` (evaluated silent / tools-only
  completion), ``blocked_or_failed`` (everything else with a recorded
  disposition, including admission-blocked and canceled), and runs with
  no disposition yet count in ``total`` only as ``in_progress``.
- Sources are whatever the ledger recorded on the run (for example
  ``interval``, ``schedule``, ``overflow``, ``autonomy``); the response
  breaks totals down by source instead of guessing. Self-wakeup pins are
  a separate ledger and are *not* autonomy runs; sandbox tasks are a
  separate work queue and are never counted here.

The store keeps at most ``MAX_RUNS`` runs per (uid, char_id); the caller
must surface ``ledger_capped`` so a capped ledger is never presented as a
complete window.
"""
from __future__ import annotations

from typing import Any

_SILENT_STATUSES = {"evaluated_silent", "tools_completed_no_talk"}


def _category(run: dict) -> str:
    if run.get("talk_sent"):
        return "delivered"
    status = str(run.get("evaluation_status") or "")
    if status in _SILENT_STATUSES:
        return "silent"
    if status:
        return "blocked_or_failed"
    if run.get("disposition"):
        return "blocked_or_failed"
    return "in_progress"


def aggregate_runs(
    runs: list[dict],
    *,
    window_start: float,
    window_end: float,
    bucket_seconds: int = 3600,
) -> dict[str, Any]:
    """Aggregate ledger runs into fixed time buckets over [start, end)."""
    if bucket_seconds <= 0:
        raise ValueError("bucket_seconds must be positive")
    span = max(0.0, window_end - window_start)
    bucket_count = int(span // bucket_seconds) + (1 if span % bucket_seconds else 0)
    bucket_count = max(bucket_count, 1)

    deduped: dict[str, dict] = {}
    anonymous = 0
    for run in runs or []:
        if not isinstance(run, dict):
            continue
        run_id = str(run.get("id") or "")
        if run_id:
            deduped[run_id] = run  # last write wins (finish/retry update)
        else:
            anonymous += 1
            deduped[f"__legacy_{anonymous}"] = run

    buckets = [
        {
            "start": window_start + i * bucket_seconds,
            "total": 0,
            "delivered": 0,
            "silent": 0,
            "blocked_or_failed": 0,
            "in_progress": 0,
        }
        for i in range(bucket_count)
    ]
    totals = {"total": 0, "delivered": 0, "silent": 0, "blocked_or_failed": 0, "in_progress": 0}
    by_source: dict[str, int] = {}
    for run in deduped.values():
        try:
            started = float(run.get("started_at") or 0)
        except (TypeError, ValueError):
            continue
        if started < window_start or started >= window_end:
            continue
        idx = int((started - window_start) // bucket_seconds)
        if idx < 0 or idx >= bucket_count:
            continue
        category = _category(run)
        buckets[idx]["total"] += 1
        buckets[idx][category] += 1
        totals["total"] += 1
        totals[category] += 1
        source = str(run.get("source") or "unknown")
        by_source[source] = by_source.get(source, 0) + 1
    return {
        "buckets": buckets,
        "totals": totals,
        "by_source": by_source,
        "unique_runs": len(deduped),
    }


def aggregate_api_calls(
    rows: list[dict],
    *,
    window_start: float,
    window_end: float,
    bucket_seconds: int = 3600,
) -> dict[str, Any]:
    """Bucket API-call ledger rows (attempts) and count logical calls.

    Every ledger row is one provider attempt; ``logical_call_id`` groups
    retries of one logical call. Rows without a logical id count as their
    own logical call (same convention as failover_stats).
    """
    if bucket_seconds <= 0:
        raise ValueError("bucket_seconds must be positive")
    span = max(0.0, window_end - window_start)
    bucket_count = int(span // bucket_seconds) + (1 if span % bucket_seconds else 0)
    bucket_count = max(bucket_count, 1)
    buckets = [
        {"start": window_start + i * bucket_seconds, "attempts": 0, "failed": 0}
        for i in range(bucket_count)
    ]
    logical: set[str] = set()
    attempts = 0
    failed = 0
    for index, row in enumerate(rows or []):
        if not isinstance(row, dict):
            continue
        try:
            ts = float(row.get("ts") or 0)
        except (TypeError, ValueError):
            continue
        if ts < window_start or ts >= window_end:
            continue
        idx = int((ts - window_start) // bucket_seconds)
        if idx < 0 or idx >= bucket_count:
            continue
        buckets[idx]["attempts"] += 1
        attempts += 1
        if not row.get("ok", True):
            buckets[idx]["failed"] += 1
            failed += 1
        logical.add(str(row.get("logical_call_id") or "") or f"legacy:{index}")
    return {
        "buckets": buckets,
        "attempts": attempts,
        "failed": failed,
        "logical_calls": len(logical),
    }
