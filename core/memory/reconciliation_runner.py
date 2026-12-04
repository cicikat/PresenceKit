"""Focused implementation for history reconciliation.

Functions are rebound by the legacy facade to preserve monkeypatch seams.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from core.memory.path_resolver import resolve_path
from core.memory.scope import MemoryScope
from core.safe_write import safe_write_json

def apply_dry_run(scope: MemoryScope, *, backup_verified: bool = False) -> dict[str, Any]:
    """Advance only the batch ledger; source stores remain untouched.

    The write/apply path is deliberately delegated to event_migration and
    requires an explicit verified backup.  Other stores stay deferred until
    their authority-specific adapter is authorized.
    """
    state = read_state(scope)
    if state.get("paused"):
        return {"status": "paused", "reason": state.get("pause_reason", "")}
    manifest = state.get("manifest") or create_manifest(scope)
    items = state.get("items") or manifest.get("items") or {}
    if not backup_verified:
        for item in items.values():
            if item.get("status") == "pending":
                item["status"] = "deferred"; item["last_error"] = "backup_not_verified"
        state["items"] = items; state["updated_at"] = time.time(); safe_write_json(_state_path(scope), state, keep_bak=True)
        return {"status": "deferred", "reason": "backup_not_verified", "items": items}
    from core.memory import event_migration
    plan = event_migration.scan_legacy(scope)
    result = {"status": "committed" if not plan.get("indeterminate") else "deferred",
              "source_digest": plan.get("source_digest", ""), "would_write": plan.get("would_write", 0),
              "plan_conflict": plan.get("plan_conflict", 0), "items": items}
    for item in items.values():
        if item.get("store_kind") == "event_log":
            item["status"] = result["status"]
            item["attempt"] = int(item.get("attempt") or 0) + 1
            item["last_error"] = "" if result["status"] == "committed" else str(plan.get("comparison_status") or "indeterminate")
        elif item.get("status") == "pending":
            item["status"] = "deferred"; item["last_error"] = "authority_adapter_pending"
    state["items"] = items; state["last_plan"] = {k: v for k, v in plan.items() if k != "entries"}; state["updated_at"] = time.time()
    if not safe_write_json(_state_path(scope), state, keep_bak=True):
        raise OSError("history_reconciliation_state_write_failed")
    return result


def apply_batch(scope: MemoryScope, *, backup: dict[str, Any], batch_size: int = 10,
                dry_run: bool = True) -> dict[str, Any]:
    """Apply one bounded event-log batch after an explicit verified backup.

    ``dry_run`` is the default and never writes source evidence.  A non-dry
    invocation delegates to the existing atomic event migration adapter; other
    source kinds remain deferred in this first A-C slice.
    """
    if dry_run:
        return apply_dry_run(scope, backup_verified=False)
    state = read_state(scope)
    if state.get("paused"):
        return {"status": "paused", "reason": state.get("pause_reason", "")}
    if not isinstance(backup, dict) or backup.get("verified") is not True:
        return apply_dry_run(scope, backup_verified=False)
    state = read_state(scope)
    manifest = state.get("manifest") if isinstance(state.get("manifest"), dict) else {}
    if str(state.get("frozen_manifest_revision") or "") != str(manifest.get("manifest_revision") or ""):
        return {"status": "deferred", "reason": "manifest_not_frozen"}
    from core.memory import event_migration
    plan = event_migration.scan_legacy(scope)
    if plan.get("indeterminate"):
        return {"status": "deferred", "reason": plan.get("comparison_status", "indeterminate")}
    result = event_migration.apply_batch(
        scope, plan, batch_size=batch_size, backup=backup, skip_conflicts=True,
    )
    if int(result.get("conflict") or 0) and str(result.get("status") or "") == "completed":
        try:
            result["conflict_preservation"] = event_migration.preserve_conflicts(
                scope, plan, backup=backup,
            )
        except (OSError, ValueError, TypeError):
            result["conflict_preservation"] = {"status": "retryable_failed", "preserved": 0}
    state = read_state(scope)
    items = state.get("items") if isinstance(state.get("items"), dict) else {}
    event_items = [item for item in items.values() if item.get("store_kind") == "event_log"]
    if event_items:
        migration_status = str(result.get("status") or "")
        if migration_status in {"completed", "committed"}:
            conflict_count = int(result.get("conflict") or 0)
            isolated=bool((result.get('conflict_preservation') or {}).get('all_sources_preserved'))
            next_status = "deferred" if conflict_count and not isolated else "committed"
            error = "conflict" if conflict_count and not isolated else ""
        elif migration_status in {"paused", "deferred"}:
            next_status = "deferred"
            error = str(result.get("last_error") or result.get("status") or "deferred")[:128]
        else:
            next_status = "retryable_failed"
            error = str(result.get("last_error") or result.get("status") or "apply_failed")[:128]
        for item in event_items:
            item.update({"status": next_status, "attempt": int(item.get("attempt") or 0) + 1, "last_error": error})
            item['preservation'] = result.get('preservation') or {}
        state["items"] = items
    state["last_apply"] = {"status": result.get("status"), "source_digest": plan.get("source_digest", ""),
                            "updated_at": time.time()}
    # Once the event adapter has passed its conflict gate, reconcile the
    # remaining derived stores in bounded evidence-only receipts.  Their
    # source files are never rewritten and no semantic dossier claim is made.
    if str(result.get("status") or "") in {"committed", "completed", "paused"}:
        derived_results: dict[str, Any] = {}
        for store_kind in ("event_store", "mid_term", "episodic", "storyline", "user_identity"):
            source_item = next((value for value in items.values()
                                if value.get("store_kind") == store_kind), None)
            if not isinstance(source_item, dict) or source_item.get("status") in {"committed", "excluded"}:
                continue
            try:
                derived = _commit_derived_source_batch(
                    scope, store_kind, source_item, backup=backup, batch_size=batch_size,
                )
            except (OSError, ValueError, TypeError, sqlite3.Error) as exc:
                derived = {"status": "retryable_failed", "reason": type(exc).__name__}
            derived_results[store_kind] = derived
            source_item["next_offset"] = int(derived.get("next_offset") or source_item.get("next_offset") or 0)
            source_item["total"] = int(derived.get("total") or source_item.get("total") or 0)
            source_item["input_digest"] = _digest({"store_kind": store_kind,
                                                     "source_revision": source_item.get("source_revision"),
                                                     "next_offset": source_item["next_offset"]})
            source_item["target_revision"] = str(derived.get("target_revision") or "")
            source_item["operation_receipt"] = str(derived.get("operation_id") or "")
            source_item["rule_version"] = RULES_VERSION
            source_item["revisit_condition"] = "source_revision_changed" if derived.get("status") in {"committed", "completed"} else str(derived.get("reason") or "retryable")[:128]
            source_item["attempt"] = int(source_item.get("attempt") or 0) + 1
            if derived.get("status") in {"committed", "completed"} and source_item["next_offset"] >= source_item["total"]:
                source_item["status"] = "committed"
                source_item["last_error"] = ""
            elif derived.get("status") == "committed":
                source_item["status"] = "pending"
                source_item["last_error"] = ""
            elif derived.get("status") == "deferred":
                source_item["status"] = "deferred"
                source_item["last_error"] = str(derived.get("reason") or "deferred")[:128]
            else:
                source_item["status"] = "retryable_failed"
                source_item["last_error"] = str(derived.get("reason") or "apply_failed")[:128]
        if derived_results:
            state["derived"] = derived_results
            state["items"] = items
    safe_write_json(_state_path(scope), state, keep_bak=True)
    return {"status": result.get("status", "retryable_failed"), "migration": result,
            "derived": state.get("derived", {})}


def rollback_batch(scope: MemoryScope, *, source_ids: list[str] | None = None,
                   reason: str = "operator_rollback") -> dict[str, Any]:
    """Reopen derived receipts without deleting source evidence.

    Rollback is deliberately reversible: dossier evidence-only receipts are
    moved back to pending, while source ledgers and legacy files remain intact.
    """
    reason = str(reason or "").strip()[:128]
    if not reason:
        raise ValueError("rollback_reason_required")
    from core.memory import dossiers
    reopened = dossiers.reopen_evidence_only(scope, source_ids=source_ids)
    state = read_state(scope)
    items = state.get("items") if isinstance(state.get("items"), dict) else {}
    for item in items.values():
        if not isinstance(item, dict) or item.get("status") not in {"committed", "deferred"}:
            continue
        if source_ids and item.get("store_kind") not in {"event_store", "event_log"}:
            continue
        item["status"] = "pending"
        item["last_error"] = "rolled_back:" + reason
        item["revisit_condition"] = "operator_reopened"
    state["items"] = items
    state["last_rollback"] = {"reason": reason, "reopened": reopened, "updated_at": time.time()}
    if not safe_write_json(_state_path(scope), state, keep_bak=True):
        raise OSError("history_reconciliation_state_write_failed")
    return {"status": "rolled_back", "reopened": reopened, "reason": reason}


def verify_backup_snapshot(snapshot: Path) -> dict[str, Any]:
    """Verify an offline snapshot and return only safe metadata for apply admission."""
    from core.backup_state import verify_snapshot

    result = verify_snapshot(Path(snapshot))
    return {"verified": bool(result.get("ok")), "errors": result.get("errors", [])}


def _derived_source_items(scope: MemoryScope, store_kind: str, source_revision: str) -> list[dict[str, Any]]:
    """Read a derived store and produce content-free, evidence-only receipts.

    ``source_revision`` on each item is the item digest, not the store-file
    watermark. A later store rewrite therefore only opens pending rows for
    identities whose content hash actually changed.
    """
    path = resolve_path(scope, {"event_store": "event_store", "mid_term": "mid_term",
                                "episodic": "episodic", "storyline": "storyline",
                                "user_identity": "identity"}[store_kind])
    values: list[tuple[str, Any]] = []
    item_store_kind = "event" if store_kind == "event_store" else store_kind
    if store_kind == "event_store":
        if path.exists():
            with sqlite3.connect(path) as connection:
                connection.row_factory = sqlite3.Row
                event_rows = connection.execute(
                    """SELECT rowid AS ingest_sequence,event_id,ingested_at,occurred_at,redaction_state,
                              COALESCE(NULLIF(memory_text,''),visible_text) AS text
                       FROM events ORDER BY rowid"""
                ).fetchall()
            result = []
            store_watermark = str(source_revision or "")
            for row in event_rows:
                text = str(row["text"] or "")[:1000]
                payload = {"event_id": row["event_id"], "ingested_at": row["ingested_at"],
                           "redaction_state": str(row["redaction_state"] or ""), "text": text}
                revision = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True,
                                                     separators=(",", ":")).encode("utf-8")).hexdigest()
                result.append({"store_kind": item_store_kind, "source_id": str(row["event_id"])[:512],
                               "source_revision": revision, "ingest_sequence": int(row["ingest_sequence"]),
                               "input_digest": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                               "store_watermark": store_watermark, "semantic_outcomes": ["evidence_only"],
                               "ingested_at": float(row["ingested_at"] or 0),
                               "occurred_at": float(row["occurred_at"] or 0)})
            return result
    elif store_kind == "mid_term":
        if path.exists():
            raw = json.loads(path.read_text(encoding="utf-8"))
            values = [(str(item.get("mid_id") or f"mid:{index}"), item)
                      for index, item in enumerate(raw.get("events", [])) if isinstance(item, dict)]
    elif store_kind == "episodic":
        if path.exists():
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                raise ValueError("episodic_not_list")
            values = [(str(item.get("id") or f"episode:{index}"), item)
                      for index, item in enumerate(raw) if isinstance(item, dict)]
    elif store_kind == "storyline":
        if path.exists():
            raw = json.loads(path.read_text(encoding="utf-8"))
            arcs = raw.get("arcs", []) if isinstance(raw, dict) else []
            for index, arc in enumerate(arcs):
                if not isinstance(arc, dict):
                    continue
                arc_id = str(arc.get("arc_id") or arc.get("id") or f"arc:{index}")
                values.append((arc_id, arc))
                for node_index, node in enumerate(arc.get("nodes", []) or []):
                    if isinstance(node, dict):
                        values.append((str(node.get("node_id") or f"{arc_id}:node:{node_index}"), node))
    elif store_kind == "user_identity":
        if path.exists():
            import yaml
            raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            if not isinstance(raw, dict):
                raise ValueError("identity_not_mapping")
            values = [(str(key), value) for key, value in sorted(raw.items())]
    result = []
    store_watermark = str(source_revision or "")
    for sequence, (source_id, value) in enumerate(values, start=1):
        digest = hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                           separators=(",", ":"), default=str).encode("utf-8")).hexdigest()
        stamp = None
        if isinstance(value, dict):
            for field in ("occurred_at", "event_time", "updated_at", "created_at", "timestamp", "ts"):
                if isinstance(value.get(field), (int, float)):
                    stamp = float(value[field])
                    break
        result.append({"store_kind": item_store_kind, "source_id": source_id[:512],
                       "source_revision": digest, "ingest_sequence": sequence,
                       "input_digest": digest, "store_watermark": store_watermark,
                       "semantic_outcomes": ["evidence_only"], "occurred_at": stamp})
    return result


def claim_batch(scope: MemoryScope, *, batch_size: int = 10, store_kind: str = "",
                task_id: str = "", now: float | None = None,
                cold_theme_share: float | None = None) -> dict[str, Any]:
    """Claim a bounded history batch and inspect already-linked dossiers.

    Titles, aliases and membership lists are not used as idempotency keys.
    The lookup only returns dossier IDs, revisions and matching source IDs.
    """
    from core.memory import dossiers
    share = DEFAULT_COLD_THEME_SHARE if cold_theme_share is None else float(cold_theme_share)
    state = read_state(scope)
    frozen_range = state.get("first_night_range") if isinstance(state.get("first_night_range"), dict) else {}
    if cold_theme_share is None and isinstance(frozen_range.get("cold_theme_share"), (int, float)):
        share = float(frozen_range["cold_theme_share"])
    claimed = dossiers.claim_source_items(
        scope, limit=max(1, int(batch_size)), store_kind=store_kind, task_id=task_id, now=now,
        cold_theme_share=share,
    )
    related = dossiers.related_dossiers_for_sources(scope, claimed["items"])
    return {**claimed, "related_dossiers": related}


def _item_store_kind(store_kind: str) -> str:
    return "event" if store_kind == "event_store" else store_kind


def _commit_derived_source_batch(scope: MemoryScope, store_kind: str, item: dict[str, Any],
                                 *, backup: dict[str, Any], batch_size: int) -> dict[str, Any]:
    if backup.get("verified") is not True:
        return {"status": "deferred", "reason": "backup_not_verified"}
    from core.memory import dossiers
    item_kind = _item_store_kind(store_kind)
    claimed = claim_batch(scope, batch_size=max(1, int(batch_size)), store_kind=item_kind)
    batch = claimed["items"]
    related = claimed["related_dossiers"]
    if not batch:
        return {"status": "completed", "next_offset": int(item.get("next_offset") or 0),
                "total": int(item.get("total") or 0), "processed": 0,
                "related_dossiers": related, "reconciled": claimed["reconciled"]}
    processing_items = []
    for row in batch:
        outcomes = row.get("semantic_outcomes") or ["evidence_only"]
        processing_items.append({
            "store_kind": row["store_kind"], "source_id": row["source_id"],
            "source_revision": row["source_revision"], "ingest_sequence": row["ingest_sequence"],
            "input_digest": row["input_digest"], "semantic_outcomes": outcomes,
        })
    operation_id = hashlib.sha256(
        (
            f"history:{scope.uid}:{scope.character_id}:{item_kind}:"
            + ":".join(f"{row['source_id']}:{row['source_revision']}" for row in batch)
        ).encode("utf-8")
    ).hexdigest()[:32]
    try:
        result = dossiers.apply_operations(
            scope, [], operation_id=operation_id,
            actor=f"character:{scope.character_id}", chain="maintenance",
            processing_items=processing_items,
        )
    except (OSError, ValueError, TypeError, sqlite3.Error, dossiers.DossierError) as exc:
        dossiers.fail_source_item_claim(scope, batch, error=type(exc).__name__[:128])
        return {"status": "retryable_failed", "reason": type(exc).__name__,
                "processed": 0, "related_dossiers": related,
                "reconciled": claimed["reconciled"]}
    leftover = 0
    for status in ("pending", "retryable_failed", "running"):
        leftover += int(dossiers.list_source_items(
            scope, store_kind=item_kind, status=status, limit=1,
        )["total"])
    processed = int(result.get("processed") or len(batch))
    next_offset = int(item.get("next_offset") or 0) + processed
    total = next_offset + leftover
    return {"status": "completed" if leftover == 0 else "committed",
            "next_offset": next_offset, "total": total, "processed": processed,
            "operation_id": operation_id, "related_dossiers": related,
            "reconciled": claimed["reconciled"]}


async def consolidate_imported_events(
    scope: MemoryScope,
    *,
    preset: str = "便宜小模型grok-see",
    stop_at: float | None = None,
) -> dict[str, Any]:
    """Run one bounded dossier pass for this imported scope.

    The existing consolidation capability owns model calls, grants, budgets,
    foreground yielding, and atomic dossier commits. This explicit operator
    wrapper never enables the global scheduler or sends a conversation
    message; it bypasses only the night-window/enabled gate.
    """
    from core.agent_runtime.models import TaskPrincipal
    from core.memory import consolidation_worker

    return await consolidation_worker.run_operator_pass(
        TaskPrincipal.reality(scope.uid, scope.character_id),
        preset_override=preset,
        stop_at=stop_at,
    )


async def run_first_night(
    scope: MemoryScope,
    *,
    backup_snapshot: Path,
    manifest_revision: str,
    batch_size: int = 10,
    stop_at: float | None = None,
    preset: str = "便宜小模型grok-see",
) -> dict[str, Any]:
    """Run bounded historical import batches until a cutoff or terminal state.

    This is an explicit operator action, never a scheduler default. Every
    batch reuses the verified snapshot, frozen manifest, and production
    admission gates. The report is metadata-only and deliberately distinguishes
    imported event evidence from dossier passes and deferred source adapters.
    Admission itself never enables the scheduler or sends a conversation
    message.
    """
    if not 1 <= int(batch_size) <= 100:
        raise ValueError("invalid_batch_size")
    verification = verify_backup_snapshot(Path(backup_snapshot))
    if not verification["verified"]:
        return {"status": "deferred", "reason": "backup_not_verified", "errors": verification["errors"]}
    gate = _require_admission(scope, manifest_revision=str(manifest_revision))
    if not gate["ok"]:
        return {"status": "deferred", "reason": gate["reason"]}
    admission = gate["admission"]
    admitted_stop = float(admission["stop_at"])
    requested = float(stop_at) if stop_at is not None else admitted_stop
    deadline = min(requested, admitted_stop)
    stamp = time.time()
    if stamp >= admitted_stop:
        return {"status": "deferred", "reason": "stop_deadline_passed"}
    preset = str(admission.get("preset") or preset)[:128]
    batches = 0
    dossier_passes = 0
    last: dict[str, Any] = {}
    stop_reason = "morning_cutoff"
    while time.time() < deadline:
        before = status(scope)
        if before.get("paused"):
            stop_reason = str(before.get("pause_reason") or "paused")
            break
        leftover = (
            int(before.get("source_item_executable") or 0)
            + int((before.get("source_item_counts") or {}).get("running") or 0)
            + int(before.get("executable") or 0)
        )
        if leftover > 0:
            result = apply_batch(
                scope, backup={"verified": True, "backup_path": str(backup_snapshot)},
                batch_size=int(batch_size), dry_run=False,
            )
            last = result
            batches += 1
            after = status(scope)
            conservation = _batch_conservation(before, after)
            last["conservation"] = conservation
            if not conservation["ok"]:
                stop_reason = conservation["errors"][0]
                break
            if result.get("status") not in {"committed", "completed"}:
                stop_reason = str(result.get("reason") or result.get("status") or "batch_stopped")
                break
            continue
        if time.time() >= deadline:
            stop_reason = "morning_cutoff"
            break
        dossier_result = await consolidate_imported_events(scope, preset=preset, stop_at=deadline)
        last["dossier_pass"] = dossier_result
        dossier_passes += 1
        if int(dossier_result.get("model_calls") or 0) <= 0:
            stop_reason = str(dossier_result.get("status") or "no_work")
            break
        if str(dossier_result.get("status") or "") in {"paused", "stopped", "backoff", "budget_exhausted", "busy", "foreground_active", "outcome_unknown"}:
            stop_reason = str(dossier_result.get("status") or "dossier_pass")
            break
    closeout = _closeout_report(
        scope, batches=batches, dossier_passes=dossier_passes, last=last, reason=stop_reason,
    )
    state = read_state(scope)
    state["last_closeout"] = closeout
    safe_write_json(_state_path(scope), state, keep_bak=True)
    return {**closeout, "last": last}


def status(scope: MemoryScope) -> dict[str, Any]:
    state = read_state(scope); items = state.get("items") or {}
    counts = {name: sum(1 for item in items.values() if item.get("status") == name) for name in STATES}
    total = sum(counts.values())
    ratios = {name: (counts[name] / total if total else 0.0) for name in STATES}
    from core.memory import dossiers
    source_counts = dossiers.source_item_counts(scope)
    source_total = sum(source_counts.values())
    source_ratios = {name: (source_counts[name] / source_total if source_total else 0.0) for name in STATES}
    return {"schema_version": "memory-reconciliation-status.v1", "paused": bool(state.get("paused")),
            "pause_reason": str(state.get("pause_reason") or ""), "counts": counts,
            "ratios": ratios, "executable": counts["pending"] + counts["retryable_failed"],
            "incremental_pending": counts["pending"], "total": total,
            "source_item_counts": source_counts, "source_item_total": source_total,
            "source_item_ratios": source_ratios,
            "source_item_executable": source_counts["pending"] + source_counts["retryable_failed"],
            "manifest_revision": (state.get("manifest") or {}).get("manifest_revision", ""),
            "frozen_manifest_revision": str(state.get("frozen_manifest_revision") or ""),
            "frozen_at": state.get("frozen_at"),
            "first_night_range": state.get("first_night_range") if isinstance(state.get("first_night_range"), dict) else None,
            "source_item_priority_counts": dossiers.source_item_priority_counts(scope),
            "last_calibration": state.get("last_calibration") if isinstance(state.get("last_calibration"), dict) else None,
            "admission": state.get("admission") if isinstance(state.get("admission"), dict) else None,
            "source_item_outcomes": dossiers.source_item_outcome_counts(scope),
            "last_error": str(state.get("last_error") or "")[:128],
            "last_closeout": state.get("last_closeout") if isinstance(state.get("last_closeout"), dict) else None}
