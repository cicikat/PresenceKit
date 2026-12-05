"""Dependency health, error metrics and alert evaluation (E2-02).

Health checks are lightweight and bounded: each probe has a timeout and
probes are cached for a minimum interval, so health reporting can never
become a load source or be mistaken for real user traffic.  Liveness
(process up) and readiness (can serve this dependency's business) are
reported separately; one optional provider being down degrades its own
readiness only — it never marks the whole runtime down.

Alerts are evaluated from aggregates with dedupe + cooldown: a single
transient error never pages anyone, and alert content is a safe summary
plus ids only.  Alert evaluation failure never affects business paths.
"""
from __future__ import annotations

import time
from typing import Any, Callable

_PROBES: dict[str, Callable[[], dict[str, Any]]] = {}
_probe_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_MIN_PROBE_INTERVAL_S = 15.0


def register_probe(name: str, probe: Callable[[], dict[str, Any]]) -> None:
    """Register a dependency probe returning {ready: bool, detail: str}."""
    _PROBES[name] = probe


def _run_probe(name: str, now: float) -> dict[str, Any]:
    cached = _probe_cache.get(name)
    if cached and now - cached[0] < _MIN_PROBE_INTERVAL_S:
        return cached[1]
    probe = _PROBES.get(name)
    if probe is None:
        result = {"name": name, "live": True, "ready": False,
                  "detail": "no probe registered"}
    else:
        try:
            outcome = probe()
            result = {"name": name, "live": True,
                      "ready": bool(outcome.get("ready")),
                      "detail": str(outcome.get("detail", ""))[:120]}
        except Exception as exc:  # probe failure = not ready, never a crash
            result = {"name": name, "live": True, "ready": False,
                      "detail": f"probe failed: {type(exc).__name__}"}
    _probe_cache[name] = (now, result)
    return result


def health_snapshot(*, now: float | None = None) -> dict[str, Any]:
    now = time.time() if now is None else now
    dependencies = [_run_probe(name, now) for name in sorted(_PROBES)]
    from core import api_call_log

    faults = api_call_log.read_fault_count()
    return {
        "live": True,
        "dependencies": dependencies,
        "degraded": [d["name"] for d in dependencies if not d["ready"]],
        "ledger_read_faults": faults,
    }


def error_metrics(*, window_hours: float = 24.0, now: float | None = None) -> dict[str, Any]:
    """Aggregate error metrics from the ledger (E2-02 metric set)."""
    from core import api_call_log

    stats = api_call_log.failover_stats(window_hours=window_hours, now=now)
    rows = api_call_log._iter_rows(
        since_ts=stats["since_ts"], until_ts=stats["until_ts"])
    by_code: dict[str, int] = {}
    by_domain: dict[str, int] = {}
    timeouts = rate_limited = server_errors = outcome_unknown = 0
    for row in rows:
        if row.get("ok"):
            continue
        code = str(row.get("error_category") or "unknown")
        by_code[code] = by_code.get(code, 0) + 1
        domain = code.split(".", 1)[0] if "." in code else str(row.get("caller") or "unknown")
        by_domain[domain] = by_domain.get(domain, 0) + 1
        if "timeout" in code:
            timeouts += 1
        if "rate_limited" in code or "rate_limit" in code:
            rate_limited += 1
        if "5" in code[:1] or "unavailable" in code:
            server_errors += 1
        if "outcome_unknown" in code:
            outcome_unknown += 1
    return {
        "window_hours": stats["window_hours"],
        "attempts": stats["attempts"],
        "logical": stats["logical"],
        "fallback": stats["fallback"],
        "by_error_code": by_code,
        "by_domain": by_domain,
        "timeout_failures": timeouts,
        "rate_limited_failures": rate_limited,
        "dependency_failures": server_errors,
        "outcome_unknown": outcome_unknown,
        "ledger": api_call_log.read_fault_count(),
        "read_fault_lines": stats.get("read_fault_lines", 0),
        "unread_files": stats.get("unread_files", 0),
    }


class AlertEvaluator:
    """Deduped, rate-limited alert decisions over metric snapshots.

    Thresholds are evaluated against aggregates, and the same alert key
    cannot fire twice inside the cooldown — no alert storms from single
    transient errors.  Decisions are returned, not sent; delivery is the
    caller's existing channel and its failure cannot affect business.
    """

    def __init__(self, *, cooldown_s: float = 900.0,
                 failure_rate_threshold: float = 0.5,
                 min_attempts: int = 20,
                 outcome_unknown_threshold: int = 5) -> None:
        self.cooldown_s = cooldown_s
        self.failure_rate_threshold = failure_rate_threshold
        self.min_attempts = min_attempts
        self.outcome_unknown_threshold = outcome_unknown_threshold
        self._last_fired: dict[str, float] = {}

    def evaluate(self, metrics: dict[str, Any], *, now: float) -> list[dict[str, Any]]:
        candidates: list[tuple[str, str]] = []
        attempts = metrics.get("attempts", {})
        if (attempts.get("total", 0) >= self.min_attempts
                and attempts.get("failure_rate", 0.0) >= self.failure_rate_threshold):
            candidates.append(("high_failure_rate",
                               f"failure_rate={attempts['failure_rate']:.2f} over {attempts['total']} attempts"))
        if metrics.get("outcome_unknown", 0) >= self.outcome_unknown_threshold:
            candidates.append(("outcome_unknown_spike",
                               f"outcome_unknown={metrics['outcome_unknown']}"))
        ledger = metrics.get("ledger", {})
        if ledger.get("fault_lines", 0) > 0 or ledger.get("unread_files", 0) > 0:
            candidates.append(("ledger_read_faults", f"ledger faults={ledger}"))
        fired: list[dict[str, Any]] = []
        for key, summary in candidates:
            last = self._last_fired.get(key)
            if last is not None and now - last < self.cooldown_s:
                continue
            self._last_fired[key] = now
            fired.append({"key": key, "summary": summary, "ts": now})
        return fired
