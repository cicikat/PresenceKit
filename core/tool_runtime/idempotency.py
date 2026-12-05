"""Durable atomic reservations for tool writes.

Claim before invocation; duplicates never invoke again. Successful receipts
expire after configured TTL. In-flight/unknown reservations survive restart
and require explicit reconciliation rather than expiring into a second write.
Keys are hashed; observation exposes counts only.
"""
from __future__ import annotations

import dataclasses
import threading
import time

from core.tool_runtime.contracts import ToolExecutionOutcome

DEFAULT_TTL_S = 300.0

_LOCK = threading.Lock()
_ENTRIES: dict[tuple[str, str, str, str], tuple[float, ToolExecutionOutcome]] = {}


def _ttl_s() -> float:
    try:
        from core import config_loader

        cfg = config_loader.get_config() or {}
        section = cfg.get("tool_preflight", {}) if isinstance(cfg, dict) else {}
        if isinstance(section, dict):
            value = float(section.get("idempotency_ttl_s", DEFAULT_TTL_S))
            return value if value > 0 else DEFAULT_TTL_S
    except Exception:
        pass
    return DEFAULT_TTL_S


def _connection():
    import sqlite3
    from core.sandbox import get_paths
    path = get_paths().root_dir() / "runtime" / "tool_idempotency.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.execute("CREATE TABLE IF NOT EXISTS submissions (key TEXT PRIMARY KEY, recorded REAL, outcome TEXT)")
    return db


def _key(user_id, char_id, tool_name, key):
    import hashlib, json
    return hashlib.sha256(json.dumps([user_id, char_id, tool_name, key]).encode()).hexdigest()


def _decode(raw):
    import json
    data = json.loads(raw)
    for name in ("missing_parameters", "suggestions"):
        data[name] = tuple(data.get(name) or ())
    return ToolExecutionOutcome(**data)


def lookup(user_id, char_id, tool_name, key):
    with _connection() as db:
        row = db.execute("SELECT recorded,outcome FROM submissions WHERE key=?", (_key(user_id,char_id,tool_name,key),)).fetchone()
    if not row:
        return None
    result = _decode(row[1])
    # Unknown/in-flight submissions never expire into an unsafe automatic retry.
    if result.status != "outcome_unknown" and time.time() - row[0] > _ttl_s():
        return None
    return result


def claim(user_id, char_id, tool_name, key):
    import json
    digest = _key(user_id,char_id,tool_name,key)
    with _connection() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT recorded,outcome FROM submissions WHERE key=?", (digest,)).fetchone()
        if row:
            prior = _decode(row[1])
            if prior.status == "outcome_unknown" or time.time() - row[0] <= _ttl_s():
                return prior
        reserved = ToolExecutionOutcome(status="outcome_unknown",
            result="写操作已被受理或执行结果待核实，请先检查真实状态，不要重复提交。",
            failure_code="outcome_unknown", failure_reason="in_flight_or_interrupted")
        db.execute("INSERT OR REPLACE INTO submissions VALUES (?,?,?)",
            (digest,time.time(),json.dumps(dataclasses.asdict(reserved),ensure_ascii=False)))
    return None


def record(user_id, char_id, tool_name, key, outcome):
    import json
    with _connection() as db:
        db.execute("INSERT OR REPLACE INTO submissions VALUES (?,?,?)",
            (_key(user_id,char_id,tool_name,key),time.time(),json.dumps(dataclasses.asdict(outcome),ensure_ascii=False)))


def duplicate_receipt(outcome: ToolExecutionOutcome) -> ToolExecutionOutcome:
    """Annotate a stored first receipt as a duplicate-submission replay."""
    if outcome.status == "outcome_unknown":
        return outcome
    return dataclasses.replace(
        outcome,
        failure_code="duplicate_submission",
        failure_reason="重复提交已拦截：该写操作已执行过，返回首次执行回执，未重复执行。",
    )


def clear() -> None:
    """Explicit test/operator reset; not called during startup recovery."""
    with _connection() as db:
        db.execute("DELETE FROM submissions")


def observability_snapshot():
    with _connection() as db:
        rows = db.execute("SELECT outcome FROM submissions").fetchall()
    counts = {}
    for (raw,) in rows:
        status = _decode(raw).status
        counts[status] = counts.get(status, 0) + 1
    return {"counts": counts, "total": len(rows)}
