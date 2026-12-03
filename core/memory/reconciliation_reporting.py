"""Settlement, conservation, and closeout reporting."""
from __future__ import annotations


def _batch_conservation(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """Compare store-level and source-item counts without treating outcomes as completion."""
    errors: list[str] = []
    for label, key in (("store", "counts"), ("source_item", "source_item_counts")):
        previous = before.get(key) if isinstance(before.get(key), dict) else {}
        current = after.get(key) if isinstance(after.get(key), dict) else {}
        before_total = sum(int(previous.get(name) or 0) for name in STATES)
        after_total = sum(int(current.get(name) or 0) for name in STATES)
        if after_total < before_total:
            errors.append(f"{label}_total_regressed")
        if int(current.get("committed") or 0) < int(previous.get("committed") or 0):
            errors.append(f"{label}_committed_regressed")
    frozen = str(before.get("frozen_manifest_revision") or "")
    if frozen and frozen != str(after.get("frozen_manifest_revision") or ""):
        errors.append("manifest_revision_changed")
    return {"ok": not errors, "errors": errors}


def _closeout_report(scope: MemoryScope, *, batches: int, dossier_passes: int,
                     last: dict[str, Any], reason: str = "") -> dict[str, Any]:
    current = status(scope)
    from core.memory import dossiers
    source_counts = current.get("source_item_counts") if isinstance(current.get("source_item_counts"), dict) else {}
    executable = int(source_counts.get("pending") or 0) + int(source_counts.get("retryable_failed") or 0) + int(source_counts.get("running") or 0)
    outcomes = dossiers.source_item_outcome_counts(scope)
    understood = int(source_counts.get("committed") or 0)
    deferred = int(source_counts.get("deferred") or 0)
    excluded = int(source_counts.get("excluded") or 0)
    maintenance = dossiers.maintenance_status(scope)
    closeout = {
        "status": "stopped",
        "reason": str(reason or "")[:128],
        "batches": batches,
        "dossier_passes": dossier_passes,
        "stopped_at": datetime.now(timezone.utc).isoformat(),
        "processed": {
            "committed": int(source_counts.get("committed") or 0),
            "retryable_failed": int(source_counts.get("retryable_failed") or 0),
            "deferred": deferred,
            "excluded": excluded,
            "pending": int(source_counts.get("pending") or 0),
            "running": int(source_counts.get("running") or 0),
            "unprocessed": executable,
        },
        "semantic_outcomes": outcomes,
        "understood_complete": False,
        "note": "excluded/deferred are not treated as understood; pending/failed remain unprocessed.",
        "dossiers": {
            "coverage_ingest_sequence": maintenance.get("coverage_ingest_sequence"),
            "backlog": maintenance.get("backlog"),
            "needs_recompute": int((dossiers.status_snapshot(scope).get("needs_recompute") or 0)),
        },
        "denominator": {
            "source_item_total": current.get("source_item_total"),
            "frozen_manifest_revision": current.get("frozen_manifest_revision"),
            "range_totals": ((current.get("admission") or {}) if isinstance(current.get("admission"), dict) else {}).get("range_totals"),
        },
        "ledger": current,
        "last": {key: value for key, value in last.items() if key != "migration"},
        "conversation_messages": 0,
        "scheduler_enabled": False,
    }
    dossier_backlog = int((maintenance.get("backlog") or 0))
    finished_cleanly = reason in {"no_work", "completed", "succeeded"} or (
        reason == "morning_cutoff" and (batches > 0 or dossier_passes > 0)
    )
    closeout["status"] = "completed" if executable == 0 and dossier_backlog == 0 and finished_cleanly else "stopped"
    closeout["understood_complete"] = (
        executable == 0 and dossier_backlog == 0 and deferred == 0 and excluded == 0
        and understood > 0 and finished_cleanly
    )
    return closeout


def settle_evidence_only(scope: MemoryScope, *, reason: str, operator: str = "admin") -> dict[str, Any]:
    """Close remaining dossier inputs without making semantic claims.

    This is an explicit operator action for provider outages or calibration
    pauses.  It records ``evidence_only`` processing receipts and leaves the
    source event and dossier tables unchanged.
    """
    reason = str(reason or "").strip()[:256]
    if not reason:
        raise ValueError("evidence_only_reason_required")
    from core.memory import dossiers
    events = dossiers.maintenance_candidates(scope, limit=100, max_chars=24000)
    if not events:
        return {"status": "no_work", "processed": 0, "reason": reason}
    items = [{"store_kind": event["store_kind"], "source_id": event["source_id"],
              "source_revision": event["source_revision"], "ingest_sequence": event["ingest_sequence"],
              "input_digest": event["input_digest"], "semantic_outcomes": ["evidence_only"]}
             for event in events]
    operation_id = hashlib.sha256(
        f"evidence-only:{scope.uid}:{scope.character_id}:{reason}:{items[-1]['ingest_sequence']}".encode()
    ).hexdigest()[:32]
    result = dossiers.apply_operations(
        scope, [], operation_id=operation_id, actor=f"character:{scope.character_id}",
        chain="admin_recovery", processing_items=items,
    )
    return {"status": "committed", "processed": result["processed"],
            "reason": reason, "operator": str(operator)[:128], "operation_id": operation_id}
