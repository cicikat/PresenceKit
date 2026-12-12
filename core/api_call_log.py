"""Fail-open ledger for outbound API calls; never stores request bodies or secrets."""
from __future__ import annotations

import time
from collections import Counter
from datetime import datetime, timedelta

from core.safe_write import safe_append_jsonl
from core.sandbox import get_paths

_KEEP_N = 7

# E0-06: read-fault observability. A corrupt JSONL line or an unreadable
# ledger file must never take down a query, but the damage has to be
# countable instead of silently swallowed.  Counters are process-local
# and deliberately NOT written back into the ledger (no recursive
# self-logging).
_read_fault_lines = 0
_unread_files = 0


def read_fault_count() -> dict[str, int]:
    """Snapshot of JSONL read faults observed by this process."""
    return {"fault_lines": _read_fault_lines, "unread_files": _unread_files}


def _note_fault_line() -> None:
    global _read_fault_lines
    _read_fault_lines += 1


def _note_unread_file() -> None:
    global _unread_files
    _unread_files += 1


def _parse_jsonl_lines(lines) -> list[dict]:
    """Parse JSONL lines one by one; bad lines are counted and skipped."""
    import json

    rows: list[dict] = []
    for line in lines:
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except Exception:
            _note_fault_line()
            continue
        if not isinstance(row, dict):
            _note_fault_line()
            continue
        rows.append(row)
    return rows


def _daily_path(base_path, ts: float) -> object:
    day = datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
    return base_path.with_name(f"{base_path.stem}-{day}{base_path.suffix}")


def _prune_daily_logs(base_path, now: float) -> None:
    cutoff = (datetime.fromtimestamp(now).date() - timedelta(days=_KEEP_N - 1))
    pattern = f"{base_path.stem}-*{base_path.suffix}"
    for candidate in base_path.parent.glob(pattern):
        day = candidate.stem.removeprefix(f"{base_path.stem}-")
        try:
            if datetime.strptime(day, "%Y-%m-%d").date() < cutoff:
                candidate.unlink()
        except (OSError, ValueError):
            continue


def append(
    *,
    caller: str,
    purpose: str,
    provider: str,
    model: str,
    duration_ms: int,
    ok: bool,
    output_hint: str = "",
    request_id: str = "",
    audit_id: str = "",
    protocol: str = "",
    error_category: str = "",
    logical_call_id: str = "",
    attempt_id: str = "",
    route_role: str = "",
    switch_reason: str = "",
    skip_reason: str = "",
    logical_final: bool | None = None,
    sdk_retry_policy: str = "",
    turn_id: str = "",
    turn_step: int = 0,
    effective_preset: str = "",
    tool_history_present: bool = False,
    breaker_open: bool = False,
    trace_id: str = "",
    prompt_cache: dict | None = None,
) -> bool:
    """Append one ledger row. Fail-open: returns False instead of raising."""
    try:
        now = time.time()
        path = _daily_path(get_paths().api_call_log(), now)
        if not trace_id:
            # E2-00: inherit the ambient trace so ledger rows join the
            # execution chain; trace failure must never block the ledger.
            try:
                from core.errors.trace import current_trace

                ambient = current_trace()
                if ambient is not None:
                    trace_id = ambient.trace_id
            except Exception:
                trace_id = ""
        row = {
            "ts": now,
            "caller": caller,
            "purpose": purpose,
            "provider": provider,
            "model": model,
            "duration_ms": max(0, int(duration_ms)),
            "ok": bool(ok),
            "output_hint": str(output_hint)[:120],
            "request_id": str(request_id)[:128],
            "audit_id": str(audit_id)[:128],
            "protocol": str(protocol)[:48],
            "error_category": str(error_category)[:64],
        }
        if caller == "llm_client" and purpose in {"chat", "tool_executor"}:
            from core.llm_turn_route import call_labels
            row.update(call_labels())
        if trace_id:
            row["trace_id"] = str(trace_id)[:64]
        if turn_id:
            row.update(turn_id=str(turn_id)[:64], turn_step=max(0, int(turn_step)))
        if effective_preset:
            row["effective_preset"] = str(effective_preset)[:128]
        row["tool_history_present"] = bool(tool_history_present)
        row["breaker_open"] = bool(breaker_open)
        if logical_call_id:
            row["logical_call_id"] = str(logical_call_id)[:64]
        if attempt_id:
            row["attempt_id"] = str(attempt_id)[:80]
        if route_role:
            row["route_role"] = str(route_role)[:16]
        if switch_reason:
            row["switch_reason"] = str(switch_reason)[:64]
        if skip_reason:
            row["skip_reason"] = str(skip_reason)[:64]
        if logical_final is not None:
            row["logical_final"] = bool(logical_final)
        if sdk_retry_policy:
            row["sdk_retry_policy"] = str(sdk_retry_policy)[:16]
        if prompt_cache is not None:
            row["prompt_cache"] = prompt_cache
        if logical_call_id and (not skip_reason or skip_reason == "cancelled"):
            from core.chat_timing import record_attempt
            record_attempt(row["duration_ms"], prompt_cache)
        written = safe_append_jsonl(path, row)
        _prune_daily_logs(get_paths().api_call_log(), now)
        return bool(written)
    except Exception:
        return False


def query(*, caller: str = "", provider: str = "", limit: int = 100) -> tuple[list[dict], dict[str, int]]:
    try:
        base_path = get_paths().api_call_log()
        paths = [base_path] + sorted(base_path.parent.glob(f"{base_path.stem}-*{base_path.suffix}"))
        paths = [path for path in paths if path.exists()]
        if not paths:
            return [], {}
        rows: list[dict] = []
        for path in paths:
            try:
                lines = path.read_text(encoding="utf-8").splitlines()
            except OSError:
                _note_unread_file()
                continue
            rows.extend(_parse_jsonl_lines(lines))
        rows = [
            r for r in rows
            if (not caller or r.get("caller") == caller)
            and (not provider or r.get("provider") == provider)
        ]
        rows = sorted(rows, key=lambda row: float(row.get("ts") or 0), reverse=True)[:limit]
        return rows, dict(Counter(str(r.get("provider") or "unknown") for r in rows))
    except Exception:
        return [], {}


def _iter_rows(*, since_ts: float | None = None, until_ts: float | None = None) -> list[dict]:
    base_path = get_paths().api_call_log()
    paths = [base_path] + sorted(base_path.parent.glob(f"{base_path.stem}-*{base_path.suffix}"))
    rows: list[dict] = []
    for path in paths:
        if not path.exists():
            continue
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            _note_unread_file()
            continue
        for row in _parse_jsonl_lines(lines):
            ts = float(row.get("ts") or 0)
            if since_ts is not None and ts < since_ts:
                continue
            if until_ts is not None and ts > until_ts:
                continue
            rows.append(row)
    return rows


def failover_stats(*, window_hours: float = 24.0, now: float | None = None) -> dict:
    """Attempt / logical / fallback rates for the given window.

    Denominators:
      attempts — every ledger row that has an attempt_id, else every row
      logical  — unique logical_call_id (legacy rows without one count as their own call)
      fallback — logical calls that actually issued a fallback attempt
    Skip reasons are counted from any row of a logical call, never from prompt bodies.
    """
    now = time.time() if now is None else now
    hours = max(1.0, min(float(window_hours or 24.0), 24.0 * 7))
    since = now - hours * 3600
    faults_before = read_fault_count()
    try:
        rows = [row for row in _iter_rows(since_ts=since, until_ts=now) if row.get("caller") != "stt"]
    except Exception:
        rows = []
    faults_after = read_fault_count()
    unread_files = faults_after["unread_files"] - faults_before["unread_files"]
    read_fault_lines = faults_after["fault_lines"] - faults_before["fault_lines"]

    attempts = rows
    attempt_total = len(attempts)
    attempt_fail = sum(1 for r in attempts if not r.get("ok"))

    groups: dict[str, list[dict]] = {}
    for row in rows:
        key = str(row.get("logical_call_id") or "") or f"legacy:{id(row)}"
        groups.setdefault(key, []).append(row)

    logical_total = len(groups)
    logical_fail = 0
    fallback_issued = 0
    fallback_ok = 0
    skip_counts: Counter[str] = Counter()
    switch_reason_counts: Counter[str] = Counter()
    by_purpose: dict[str, dict[str, int]] = {}
    last_switch: dict | None = None
    last_refusal: dict | None = None

    for members in groups.values():
        purpose = str(members[0].get("purpose") or "unknown")
        bucket = by_purpose.setdefault(purpose, {
            "logical": 0, "logical_fail": 0, "fallback_issued": 0, "fallback_ok": 0,
        })
        bucket["logical"] += 1
        has_fallback = any(r.get("route_role") == "fallback" for r in members)
        fallback_success = any(r.get("route_role") == "fallback" and r.get("ok") for r in members)
        finals = [r for r in members if r.get("logical_final")]
        if finals:
            ok = any(r.get("ok") for r in finals)
        else:
            ok = any(r.get("ok") for r in members)
        if not ok:
            logical_fail += 1
            bucket["logical_fail"] += 1
        if has_fallback:
            fallback_issued += 1
            bucket["fallback_issued"] += 1
            if fallback_success:
                fallback_ok += 1
                bucket["fallback_ok"] += 1
            fallback_rows = [r for r in members if r.get("route_role") == "fallback"]
            switch_row = max(fallback_rows, key=lambda r: float(r.get("ts") or 0))
            reason = str(switch_row.get("switch_reason") or "").strip()
            if reason:
                switch_reason_counts[reason] += 1
            candidate = {
                "ts": float(switch_row.get("ts") or 0),
                "iso": datetime.fromtimestamp(float(switch_row.get("ts") or 0)).isoformat(timespec="seconds"),
                "reason": reason,
                "logical_id": str(switch_row.get("logical_call_id") or ""),
                "purpose": purpose,
                "ok": bool(fallback_success),
            }
            if last_switch is None or candidate["ts"] >= last_switch["ts"]:
                last_switch = candidate
        for row in members:
            skip = str(row.get("skip_reason") or "").strip()
            if skip:
                skip_counts[skip] += 1
                refusal = {
                    "ts": float(row.get("ts") or 0),
                    "iso": datetime.fromtimestamp(float(row.get("ts") or 0)).isoformat(timespec="seconds"),
                    "reason": skip,
                    "logical_id": str(row.get("logical_call_id") or ""),
                    "purpose": str(row.get("purpose") or purpose),
                }
                if last_refusal is None or refusal["ts"] >= last_refusal["ts"]:
                    last_refusal = refusal

    skip_top = [
        {"reason": reason, "count": count}
        for reason, count in skip_counts.most_common(8)
    ]
    return {
        "window_hours": hours,
        "since_ts": since,
        "until_ts": now,
        "attempts": {
            "total": attempt_total,
            "failed": attempt_fail,
            "failure_rate": (attempt_fail / attempt_total) if attempt_total else 0.0,
        },
        "logical": {
            "total": logical_total,
            "failed": logical_fail,
            "failure_rate": (logical_fail / logical_total) if logical_total else 0.0,
        },
        "fallback": {
            "issued": fallback_issued,
            "succeeded": fallback_ok,
            "success_rate": (fallback_ok / fallback_issued) if fallback_issued else 0.0,
            "denominator": "logical calls that issued a fallback attempt",
        },
        "skip_reasons": dict(skip_counts),
        "skip_top": skip_top,
        "switch_reasons": dict(switch_reason_counts),
        "last_switch": last_switch,
        "last_refusal": last_refusal,
        "by_purpose": by_purpose,
        "truncated": False,
        "unread_files": unread_files,
        "read_fault_lines": read_fault_lines,
        "notes": {
            "attempt_denominator": "each ledger row is one application-layer attempt; SDK retries are not extra rows",
            "logical_denominator": "unique logical_call_id; rows without one count as their own call",
            "fallback_denominator": "logical calls that issued a fallback attempt",
            "bodies_stored": False,
        },
    }


def last_purpose_call(purpose: str, *, now: float | None = None) -> dict | None:
    """Latest logical call for one purpose, redacted: no prompt, body, or secrets."""
    now = time.time() if now is None else now
    try:
        rows = _iter_rows(until_ts=now)
    except Exception:
        return None
    wanted = str(purpose or "").strip()
    if not wanted:
        return None
    groups: dict[str, list[dict]] = {}
    for row in rows:
        if str(row.get("purpose") or "") != wanted:
            continue
        key = str(row.get("logical_call_id") or "") or f"legacy:{id(row)}"
        groups.setdefault(key, []).append(row)
    latest: dict | None = None
    latest_ts = -1.0
    for members in groups.values():
        ts = max(float(r.get("ts") or 0) for r in members)
        if ts < latest_ts:
            continue
        latest_ts = ts
        has_fallback = any(r.get("route_role") == "fallback" for r in members)
        fallback_ok = any(r.get("route_role") == "fallback" and r.get("ok") for r in members)
        finals = [r for r in members if r.get("logical_final")]
        if finals:
            ok = any(r.get("ok") for r in finals)
        else:
            ok = any(r.get("ok") for r in members)
        skip = next(
            (str(r.get("skip_reason") or "").strip() for r in reversed(members) if r.get("skip_reason")),
            "",
        )
        error = next(
            (str(r.get("error_category") or "").strip() for r in reversed(members) if r.get("error_category")),
            "",
        )
        switch = next(
            (str(r.get("switch_reason") or "").strip() for r in reversed(members) if r.get("switch_reason")),
            "",
        )
        last_row = max(members, key=lambda r: float(r.get("ts") or 0))
        latest = {
            "ts": ts,
            "iso": datetime.fromtimestamp(ts).isoformat(timespec="seconds") if ts else "",
            "ok": bool(ok),
            "fallback_issued": bool(has_fallback),
            "fallback_ok": bool(fallback_ok),
            "skip_reason": skip,
            "error_category": error,
            "switch_reason": switch,
            "route_role": str(last_row.get("route_role") or ""),
            "model": str(last_row.get("model") or "")[:64],
            "logical_call_id": str(last_row.get("logical_call_id") or "")[:64],
            "output_hint": str(last_row.get("output_hint") or "")[:64],
        }
    return latest
