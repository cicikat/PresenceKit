"""Trace Explorer read model (E2-01).

Builds an execution timeline for one trace / request / task from the
existing ledgers (api_call_log rows carry trace_id since E2-00).  This is
a read-only projection: it never writes business state, and a diagnostics
failure degrades to ``storage_unavailable`` instead of breaking callers.

Only safe fields are projected — no prompts, bodies, tokens or raw
provider payloads ever enter a timeline node or an exported bundle.
"""
from __future__ import annotations

from typing import Any

from .redaction import redact_text

_NODE_FIELDS = (
    "ts", "caller", "purpose", "provider", "model", "ok", "duration_ms",
    "error_category", "request_id", "logical_call_id", "attempt_id",
    "task_id", "turn_id", "trace_id", "route_role", "switch_reason",
    "skip_reason", "logical_final",
)


def _project(row: dict) -> dict[str, Any]:
    node = {k: row.get(k) for k in _NODE_FIELDS if row.get(k) not in (None, "")}
    node["stage"] = str(row.get("caller") or "unknown")
    node["status"] = "succeeded" if row.get("ok") else "failed"
    return node


def trace_timeline(*, trace_id: str = "", request_id: str = "",
                   task_id: str = "", logical_call_id: str = "",
                   limit: int = 200) -> dict[str, Any]:
    """Return the timeline for one execution chain.

    ``found=False`` with ``storage_unavailable=False`` means "no error
    records" — a different answer from the ledger being unreadable.
    """
    from core import api_call_log

    wanted = {
        "trace_id": trace_id, "request_id": request_id,
        "task_id": task_id, "logical_call_id": logical_call_id,
    }
    wanted = {k: v for k, v in wanted.items() if v}
    if not wanted:
        return {"found": False, "storage_unavailable": False,
                "reason": "no_lookup_key", "nodes": []}
    faults_before = api_call_log.read_fault_count()
    try:
        rows = api_call_log._iter_rows()
    except Exception:
        return {"found": False, "storage_unavailable": True, "nodes": []}
    faults_after = api_call_log.read_fault_count()
    matched = [
        row for row in rows
        if any(str(row.get(k) or "") == v for k, v in wanted.items())
    ]
    matched.sort(key=lambda r: float(r.get("ts") or 0))
    nodes = [_project(r) for r in matched[:limit]]
    failures = [n for n in nodes if n["status"] == "failed"]
    return {
        "found": bool(nodes),
        "storage_unavailable": False,
        "read_faults": {
            "fault_lines": faults_after["fault_lines"] - faults_before["fault_lines"],
            "unread_files": faults_after["unread_files"] - faults_before["unread_files"],
        },
        "lookup": wanted,
        "nodes": nodes,
        "failure_node": failures[-1] if failures else None,
        "attempts": len(nodes),
        "failovers": sum(1 for n in nodes if n.get("route_role") == "fallback"),
    }


def export_bundle(**lookup: str) -> dict[str, Any]:
    """Redacted diagnostic bundle for one chain (re-redacted on export)."""
    timeline = trace_timeline(**lookup)
    bundle = {
        "lookup": timeline.get("lookup", {}),
        "found": timeline["found"],
        "nodes": [
            {k: (redact_text(v) if isinstance(v, str) else v)
             for k, v in node.items()}
            for node in timeline.get("nodes", [])
        ],
    }
    return bundle
