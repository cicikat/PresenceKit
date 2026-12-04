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

def _state_path(scope: MemoryScope) -> Path:
    return resolve_path(scope, "history_reconciliation_state")


def read_state(scope: MemoryScope) -> dict[str, Any]:
    path = _state_path(scope)
    if not path.exists():
        return {"schema_version": "memory-reconciliation-state.v1", "items": {}, "paused": False}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {"schema_version": "memory-reconciliation-state.v1", "items": {}, "paused": False,
                "last_error": "state_corrupt"}


def _event_priority_flags(scope: MemoryScope) -> dict[str, dict[str, bool]]:
    """Return content-free correction / active-theme flags keyed by event ID."""
    path = resolve_path(scope, "event_store")
    flags: dict[str, dict[str, bool]] = {}
    if not path.exists():
        return flags
    from core.memory import dossiers
    with sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=0.25) as connection:
        connection.row_factory = sqlite3.Row
        for row in connection.execute(
            """SELECT event_id,redaction_state,relation_hints_json FROM events
               WHERE uid=? AND char_id=? AND realm=?""",
            (scope.uid, scope.character_id, scope.domain),
        ):
            event_id = str(row["event_id"] or "")
            hints = {}
            try:
                parsed = json.loads(str(row["relation_hints_json"] or "{}"))
                if isinstance(parsed, dict):
                    hints = parsed
            except (TypeError, ValueError, json.JSONDecodeError):
                hints = {}
            flags[event_id] = {
                "correction": (
                    str(row["redaction_state"] or "") == "tombstoned"
                    or bool(str(hints.get("correction_of") or "").strip())
                ),
                "active_theme": False,
            }
    event_ids = list(flags)
    related: list[dict[str, Any]] = []
    for offset in range(0, len(event_ids), 100):
        related.extend(dossiers.related_dossiers_for_sources(
            scope,
            [{"store_kind": "event", "source_id": event_id} for event_id in event_ids[offset:offset + 100]],
            limit=50,
        ))
    for item in related:
        if item.get("status") != "active" or int(item.get("needs_recompute") or 0):
            continue
        for source_id in item.get("matching_source_ids") or []:
            current = flags.setdefault(str(source_id), {"correction": False, "active_theme": False})
            current["active_theme"] = True
    return flags


def _priority_for_item(store_kind: str, source_id: str, stamp: float | None, cutoff: float,
                       flags: dict[str, dict[str, bool]]) -> str:
    if store_kind == "storyline":
        if stamp is not None and float(stamp) >= cutoff:
            return "active_theme"
        return "remaining"
    if store_kind == "event":
        current = flags.get(source_id) or {}
        if current.get("correction"):
            return "correction"
        if current.get("active_theme"):
            return "active_theme"
    if stamp is not None and float(stamp) >= cutoff:
        return "recent"
    return "remaining"


def _event_log_source_items(scope: MemoryScope) -> list[dict[str, Any]]:
    """Enumerate event-log files by filename and metadata hash; never store paths or bodies."""
    directory = resolve_path(scope, "event_log")
    if not directory.is_dir():
        return []
    items: list[dict[str, Any]] = []
    for sequence, path in enumerate(sorted(directory.glob("*.md"), key=lambda item: item.name), start=1):
        info = _file_info(path)
        if not info["exists"] or not info["readable"]:
            continue
        match = _DAY_NAME_RE.match(path.name)
        stamp = None
        if match:
            day = datetime.strptime(match.group(1), "%Y-%m-%d").replace(tzinfo=timezone.utc)
            stamp = day.timestamp()
        items.append({
            "store_kind": "event_log",
            "source_id": path.name[:512],
            "source_revision": str(info["revision"]),
            "ingest_sequence": sequence,
            "input_digest": str(info["revision"]),
            "rule_version": RULES_VERSION,
            "revisit_condition": "source_revision_changed",
            "occurred_at": stamp,
        })
    return items


def enumerate_source_items(scope: MemoryScope, *, now: float | None = None) -> list[dict[str, Any]]:
    """Return content-free source-item identities for the frozen inventory kinds."""
    generated_at = float(time.time() if now is None else now)
    cutoff = generated_at - FIRST_NIGHT_WINDOW_SECONDS
    inventory = {item["store_kind"]: item for item in build_inventory(scope.uid, scope.character_id, now=generated_at)["items"]}
    records: list[dict[str, Any]] = []
    for store_kind in ("event_store", "mid_term", "episodic", "storyline", "user_identity"):
        revision = str((inventory.get(store_kind) or {}).get("source_revision") or "")
        records.extend(_derived_source_items(scope, store_kind, revision))
    records.extend(_event_log_source_items(scope))
    flags = _event_priority_flags(scope)
    for item in records:
        item.setdefault("rule_version", RULES_VERSION)
        item.setdefault("revisit_condition", "source_revision_changed")
        stamp = item.get("occurred_at")
        if not isinstance(stamp, (int, float)):
            stamp = item.get("ingested_at")
        item["priority_class"] = _priority_for_item(
            str(item["store_kind"]), str(item["source_id"]),
            float(stamp) if isinstance(stamp, (int, float)) else None,
            cutoff, flags,
        )
    records.sort(key=lambda item: (str(item["store_kind"]), int(item["ingest_sequence"]), str(item["source_id"])))
    return records


def create_manifest(scope: MemoryScope, *, now: float | None = None) -> dict[str, Any]:
    """Create a persisted, content-free manifest; this is always a dry-run."""
    inventory = build_inventory(scope.uid, scope.character_id, now=now)
    old = read_state(scope)
    prior = old.get("items") if isinstance(old.get("items"), dict) else {}
    items: dict[str, Any] = {}
    for item in inventory["items"]:
        key = f"{item['store_kind']}:{item['source_revision']}"
        previous = prior.get(key) if isinstance(prior.get(key), dict) else {}
        status = previous.get("status") if previous.get("status") in STATES else "pending"
        items[key] = {"store_kind": item["store_kind"], "source_revision": item["source_revision"],
                      "status": status, "attempt": int(previous.get("attempt") or 0),
                      "target_revision": str(previous.get("target_revision") or ""),
                      "operation_receipt": str(previous.get("operation_receipt") or ""),
                      "rule_version": RULES_VERSION,
                      "input_digest": str(previous.get("input_digest") or item["source_revision"]),
                      "revisit_condition": str(previous.get("revisit_condition") or "source_revision_changed")[:128],
                      "last_error": str(previous.get("last_error") or "")[:128]}
    source_records = enumerate_source_items(scope, now=now)
    from core.memory import dossiers
    seeded = {"inserted": 0, "skipped": 0, "total": 0}
    for offset in range(0, len(source_records), 1000):
        chunk = dossiers.seed_source_items(scope, source_records[offset:offset + 1000], now=now)
        seeded["inserted"] += int(chunk["inserted"])
        seeded["skipped"] += int(chunk["skipped"])
        seeded["total"] += int(chunk["total"])
    source_counts = dossiers.source_item_counts(scope)
    manifest = {"schema_version": "memory-reconciliation-manifest.v1", "inventory": inventory,
                "items": items, "dry_run": True, "created_at": float(time.time() if now is None else now),
                "manifest_revision": _digest(items),
                "source_item_total": int(sum(source_counts.values())),
                "source_items_seeded": seeded}
    state = {"schema_version": "memory-reconciliation-state.v1", "manifest": manifest,
             "items": items, "paused": bool(old.get("paused")), "updated_at": manifest["created_at"],
             "source_item_counts": source_counts}
    if not safe_write_json(_state_path(scope), state, keep_bak=True):
        raise OSError("history_reconciliation_state_write_failed")
    return manifest


def set_paused(scope: MemoryScope, paused: bool, *, reason: str = "") -> dict[str, Any]:
    state = read_state(scope)
    state["paused"] = bool(paused); state["pause_reason"] = str(reason or "")[:128]; state["updated_at"] = time.time()
    if not safe_write_json(_state_path(scope), state, keep_bak=True):
        raise OSError("history_reconciliation_state_write_failed")
    return {"paused": state["paused"], "pause_reason": state["pause_reason"]}


def freeze_manifest(scope: MemoryScope, *, manifest_revision: str | None = None) -> dict[str, Any]:
    """Freeze one manifest revision and its first-night priority range."""
    state = read_state(scope)
    manifest = state.get("manifest") if isinstance(state.get("manifest"), dict) else None
    revision = str((manifest or {}).get("manifest_revision") or "")
    if not revision or (manifest_revision and manifest_revision != revision):
        raise ValueError("manifest_revision_mismatch")
    from core.memory import dossiers
    inventory = (manifest or {}).get("inventory") if isinstance((manifest or {}).get("inventory"), dict) else {}
    watermark = inventory.get("watermark") if isinstance(inventory.get("watermark"), dict) else {}
    ranges = inventory.get("ranges") if isinstance(inventory.get("ranges"), dict) else {}
    first_night_range = {
        "priority_order": ["correction", "active_theme", "recent", "remaining"],
        "first_night_cutoff": watermark.get("first_night_cutoff"),
        "first_night_window_seconds": int(
            watermark.get("first_night_window_seconds") or FIRST_NIGHT_WINDOW_SECONDS
        ),
        "inventory_first_night_candidates": int(ranges.get("first_night_candidates") or 0),
        "inventory_remaining_history": int(ranges.get("remaining_history") or 0),
        "source_item_priority_counts": dossiers.source_item_priority_counts(scope),
        "cold_theme_share": DEFAULT_COLD_THEME_SHARE,
        "note": "30-day recent window is the initial suggestion; freeze uses this inventory snapshot.",
    }
    state["frozen_manifest_revision"] = revision
    state["frozen_at"] = time.time()
    state["updated_at"] = state["frozen_at"]
    state["first_night_range"] = first_night_range
    if not safe_write_json(_state_path(scope), state, keep_bak=True):
        raise OSError("history_reconciliation_state_write_failed")
    return {"frozen": True, "manifest_revision": revision, "frozen_at": state["frozen_at"],
            "first_night_range": first_night_range}


def _parse_go_live_date(value: Any) -> str:
    text = str(value or "").strip()
    match = _DATE_RE.fullmatch(text)
    if not match:
        raise ValueError("invalid_go_live_date")
    year, month, day = (int(part) for part in match.groups())
    try:
        datetime(year, month, day)
    except ValueError as exc:
        raise ValueError("invalid_go_live_date") from exc
    return text


def _parse_timezone(value: Any) -> str:
    name = str(value or "").strip()
    if not name:
        raise ValueError("invalid_timezone")
    try:
        ZoneInfo(name)
        return name
    except (ZoneInfoNotFoundError, ValueError):
        pass
    if name in _KNOWN_ZONE_OFFSETS or _OFFSET_RE.fullmatch(name):
        return name
    raise ValueError("invalid_timezone")


def _timezone_info(name: str) -> tzinfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        if name in _KNOWN_ZONE_OFFSETS:
            return timezone(timedelta(seconds=_KNOWN_ZONE_OFFSETS[name]))
        match = _OFFSET_RE.fullmatch(name)
        if match:
            sign = 1 if match.group(1) == "+" else -1
            seconds = sign * (int(match.group(2)) * 3600 + int(match.group(3)) * 60)
            return timezone(timedelta(seconds=seconds))
        raise ValueError("invalid_timezone")


def _positive_int(value: Any, *, field: str, high: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(field) from exc
    if number <= 0 or number > high:
        raise ValueError(field)
    return number


def _preconditions(raw: Any) -> dict[str, bool]:
    payload = raw if isinstance(raw, dict) else {}
    result = {key: bool(payload.get(key)) for key in PRECONDITION_KEYS}
    if not all(result.values()):
        raise ValueError("preconditions_incomplete")
    return result


def _range_totals(frozen_range: dict[str, Any]) -> dict[str, int]:
    counts = frozen_range.get("source_item_priority_counts")
    counts = counts if isinstance(counts, dict) else {}
    return {
        "first_night_candidates": int(frozen_range.get("inventory_first_night_candidates") or 0),
        "remaining_history": int(frozen_range.get("inventory_remaining_history") or 0),
        "correction": int(counts.get("correction") or 0),
        "active_theme": int(counts.get("active_theme") or 0),
        "recent": int(counts.get("recent") or 0),
        "remaining": int(counts.get("remaining") or 0),
    }


def _go_live_deadline(
    go_live_date: str,
    timezone_name: str,
    stop_at_local: str,
    *,
    now: float | None = None,
) -> float:
    hour, minute = (int(part) for part in str(stop_at_local).split(":", 1))
    local = datetime.fromisoformat(f"{go_live_date}T{hour:02d}:{minute:02d}:00").replace(
        tzinfo=_timezone_info(timezone_name),
    )
    stamp = local.timestamp()
    current = float(time.time() if now is None else now)
    if stamp <= current:
        local = local + timedelta(days=1)
        stamp = local.timestamp()
    return stamp


def admit_first_night(
    scope: MemoryScope,
    *,
    go_live_date: str,
    timezone_name: str,
    manifest_revision: str | None = None,
    grant_revision: int,
    preset: str = "便宜小模型grok-see",
    daily_call_budget: int,
    daily_token_budget: int,
    daily_cost_budget: float,
    stop_at_local: str = "07:00",
    restore_strategy: str = "verified_snapshot_rollback",
    preconditions: dict[str, bool] | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    """Freeze production-admission artifacts. This does not run first-night."""
    date = _parse_go_live_date(go_live_date)
    zone = _parse_timezone(timezone_name)
    stop = str(stop_at_local or "").strip()
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", stop):
        raise ValueError("invalid_stop_at_local")
    strategy = str(restore_strategy or "").strip()
    if strategy not in RESTORE_STRATEGIES:
        raise ValueError("invalid_restore_strategy")
    grant = _positive_int(grant_revision, field="invalid_grant_revision", high=1_000_000)
    calls = _positive_int(daily_call_budget, field="invalid_call_budget", high=100)
    tokens = _positive_int(daily_token_budget, field="invalid_token_budget", high=100_000)
    try:
        cost = float(daily_cost_budget)
    except (TypeError, ValueError) as exc:
        raise ValueError("invalid_cost_budget") from exc
    if cost <= 0 or cost > 10_000:
        raise ValueError("invalid_cost_budget")
    named_preset = str(preset or "").strip()[:128]
    if not named_preset:
        raise ValueError("invalid_preset")
    checks = _preconditions(preconditions)
    state = read_state(scope)
    frozen = str(state.get("frozen_manifest_revision") or "")
    revision = str(manifest_revision or frozen)
    if not frozen or frozen != revision:
        raise ValueError("manifest_not_frozen")
    frozen_range = state.get("first_night_range") if isinstance(state.get("first_night_range"), dict) else {}
    if not frozen_range:
        raise ValueError("first_night_range_missing")
    calibration = state.get("last_calibration") if isinstance(state.get("last_calibration"), dict) else {}
    if calibration.get("unlimited_run_allowed") is not False:
        raise ValueError("calibration_incomplete")
    if calibration.get("budget_unset") is True:
        raise ValueError("budget_unset")
    from core.memory import consolidation_worker
    cfg = consolidation_worker.config()
    if int(cfg["grant_revision"]) != grant:
        raise ValueError("grant_revision_mismatch")
    admitted_at = float(time.time() if now is None else now)
    deadline = _go_live_deadline(date, zone, stop, now=admitted_at)
    admission = {
        "schema_version": ADMISSION_SCHEMA,
        "admitted": True,
        "production_first_night": False,
        "go_live_date": date,
        "timezone": zone,
        "manifest_revision": frozen,
        "range_totals": _range_totals(frozen_range),
        "grant_revision": grant,
        "preset": named_preset,
        "hard_budgets": {
            "daily_call_budget": calls,
            "daily_token_budget": tokens,
            "daily_cost_budget": round(cost, 4),
        },
        "stop_at_local": stop,
        "stop_at": deadline,
        "restore_strategy": strategy,
        "preconditions": checks,
        "admitted_at": admitted_at,
        "note": "Admission freezes go-live artifacts; it does not enable the scheduler or run first-night.",
    }
    state["admission"] = admission
    state["updated_at"] = admitted_at
    if not safe_write_json(_state_path(scope), state, keep_bak=True):
        raise OSError("history_reconciliation_state_write_failed")
    return admission


def _require_admission(scope: MemoryScope, *, manifest_revision: str) -> dict[str, Any]:
    state = read_state(scope)
    admission = state.get("admission") if isinstance(state.get("admission"), dict) else None
    if not admission or admission.get("admitted") is not True:
        return {"ok": False, "reason": "not_admitted"}
    if str(admission.get("schema_version") or "") != ADMISSION_SCHEMA:
        return {"ok": False, "reason": "admission_schema_mismatch"}
    if str(state.get("frozen_manifest_revision") or "") != str(manifest_revision):
        return {"ok": False, "reason": "manifest_not_frozen"}
    if str(admission.get("manifest_revision") or "") != str(manifest_revision):
        return {"ok": False, "reason": "admission_manifest_mismatch"}
    if admission.get("unlimited_run_allowed") is True:
        return {"ok": False, "reason": "unlimited_run_forbidden"}
    budgets = admission.get("hard_budgets") if isinstance(admission.get("hard_budgets"), dict) else {}
    if not all(float(budgets.get(name) or 0) > 0 for name in ("daily_call_budget", "daily_token_budget", "daily_cost_budget")):
        return {"ok": False, "reason": "budget_unset"}
    if str(admission.get("restore_strategy") or "") not in RESTORE_STRATEGIES:
        return {"ok": False, "reason": "invalid_restore_strategy"}
    checks = admission.get("preconditions") if isinstance(admission.get("preconditions"), dict) else {}
    if not all(bool(checks.get(key)) for key in PRECONDITION_KEYS):
        return {"ok": False, "reason": "preconditions_incomplete"}
    from core.memory import consolidation_worker
    if int(consolidation_worker.config()["grant_revision"]) != int(admission.get("grant_revision") or 0):
        return {"ok": False, "reason": "grant_revision_mismatch"}
    if float(admission.get("stop_at") or 0) <= 0:
        return {"ok": False, "reason": "invalid_stop_at"}
    return {"ok": True, "admission": admission}


def _inspect_quality(operations: list[dict[str, Any]], events: list[dict[str, Any]],
                     related: list[dict[str, Any]]) -> dict[str, Any]:
    """Flag structural quality risks; this is not a semantic score."""
    hits = {name: False for name in QUALITY_CLASSES}
    source_ids = [str(item.get("source_id") or "") for item in events]
    related_sources = {
        str(source_id)
        for item in related
        for source_id in (item.get("matching_source_ids") or [])
    }
    titles: list[str] = []
    cited: list[str] = []
    created_dossiers = 0
    revises = 0
    retires = 0
    for operation in operations:
        action = str(operation.get("action") or "")
        if action == "create_dossier":
            created_dossiers += 1
            titles.append(str(operation.get("title") or "").strip().lower())
        elif action == "create_occurrence":
            evidence_ids = [
                str(ref.get("source_id") or "")
                for ref in (operation.get("evidence") or [])
                if isinstance(ref, dict)
            ]
            cited.extend(evidence_ids)
            if not operation.get("occurrence_key") and set(evidence_ids) & related_sources:
                hits["duplicate_facts"] = True
            if str(operation.get("assertion_kind") or "") == "user_stated" and operation.get("character_feeling"):
                hits["feeling_as_fact"] = True
        elif action == "revise_understanding":
            revises += 1
            if operation.get("character_feeling"):
                hits["feeling_as_fact"] = True
        elif action == "set_dossier_status" and str(operation.get("status") or "") == "retired":
            retires += 1
    if len(titles) != len(set(title for title in titles if title)):
        hits["classification_fragmentation"] = True
    if created_dossiers > 1 or (created_dossiers and related):
        hits["classification_fragmentation"] = True
    if cited:
        from collections import Counter
        if any(count > 1 for count in Counter(cited).values()):
            hits["duplicate_facts"] = True
    needs_recompute = any(int(item.get("needs_recompute") or 0) for item in related)
    if needs_recompute and revises == 0 and retires == 0:
        hits["stale_conclusion"] = True
    correction_sources = {str(item.get("source_id") or "") for item in events if item.get("priority_class") == "correction"}
    if not operations and correction_sources:
        hits["false_discard"] = True
    if operations and not cited and source_ids and created_dossiers == 0 and revises == 0:
        hits["false_discard"] = True
    return {
        "classes": QUALITY_CLASSES,
        "hits": hits,
        "operations": len(operations),
        "empty_patch": not operations,
        "note": "structural flags only; empty patch is evidence_only unless it drops a correction",
    }
