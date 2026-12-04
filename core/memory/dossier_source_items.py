"""Dossier persistence responsibilities, implemented behind dossiers facade."""
from __future__ import annotations
from core.memory.dossiers import DEFAULT_COLD_THEME_SHARE, DEFAULT_LEASE_SECONDS, _visibility_guard



def _priority_class(value: object) -> str:
    name = str(value or "remaining").strip()
    return name if name in _PRIORITY_RANK else "remaining"


def _priority_order_sql() -> str:
    cases = " ".join(
        f"WHEN '{name}' THEN {rank}" for name, rank in _PRIORITY_RANK.items()
    )
    return f"CASE priority_class {cases} ELSE {len(_PRIORITY_RANK)} END"


def _claim_slot_split(limit: int, cold_theme_share: float, has_remaining: bool) -> tuple[int, int]:
    """Reserve a fair remaining/cold slice so high-priority work cannot starve it."""
    if not has_remaining or limit <= 1:
        return limit, 0
    share = min(0.5, max(0.0, float(cold_theme_share)))
    if share <= 0:
        return limit, 0
    reserved = min(limit - 1, max(1, math.ceil(limit * share)))
    return limit - reserved, reserved


def _select_claim_rows(hot_rows: list[sqlite3.Row], cold_rows: list[sqlite3.Row],
                       hot_slots: int, cold_slots: int, limit: int) -> list[sqlite3.Row]:
    selected = list(hot_rows[:hot_slots])
    selected.extend(cold_rows[:cold_slots])
    if len(selected) < limit:
        used = {(row["store_kind"], row["source_id"], row["source_revision"]) for row in selected}
        leftovers = [
            row for row in list(hot_rows) + list(cold_rows)
            if (row["store_kind"], row["source_id"], row["source_revision"]) not in used
        ]
        selected.extend(leftovers[:limit - len(selected)])
    selected.sort(key=lambda row: (
        _PRIORITY_RANK.get(_priority_class(row["priority_class"] if "priority_class" in row.keys() else "remaining"),
                           len(_PRIORITY_RANK)),
        str(row["store_kind"]),
        int(row["ingest_sequence"] or 0),
        str(row["source_id"]),
    ))
    return selected[:limit]


def _source_item_select_extras(connection: sqlite3.Connection) -> str:
    columns = {str(row[1]) for row in connection.execute("PRAGMA table_info(source_items)")}
    extras = [name for name in ("rule_version", "target_revision", "lease_until", "task_id", "priority_class")
              if name in columns]
    return ("," + ",".join(extras)) if extras else ""


def _source_item_payload(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    try:
        outcomes = json.loads(item.pop("semantic_outcomes_json") or "[]")
    except json.JSONDecodeError:
        outcomes = []
    item["semantic_outcomes"] = outcomes if isinstance(outcomes, list) else []
    item.setdefault("rule_version", "")
    item.setdefault("target_revision", "")
    item.setdefault("lease_until", 0.0)
    item.setdefault("task_id", "")
    item["priority_class"] = _priority_class(item.get("priority_class"))
    return item


def seed_source_items(scope: MemoryScope, items: list[Mapping[str, Any]], *,
                      now: float | None = None) -> dict[str, int]:
    """Insert pending source-item receipts without copying source prose.

    Existing rows for the same store_kind/source_id/source_revision keep their
    processing status. A changed source revision leaves the old row in place
    and opens a new pending row.
    """
    scope = _scope(scope)
    if not isinstance(items, list) or len(items) > 10_000:
        raise DossierError("invalid_source_item_batch")
    timestamp = time.time() if now is None else float(now)
    inserted = skipped = 0
    path = _path(scope)
    with _lock(path), _connect(path) as connection:
        _initialize(connection)
        connection.execute("BEGIN IMMEDIATE")
        try:
            for item in items:
                if not isinstance(item, Mapping):
                    raise DossierError("invalid_processing_item")
                store_kind = _text(item.get("store_kind"), required=True, limit=64)
                source_id = _text(item.get("source_id"), required=True, limit=512)
                source_revision = _text(item.get("source_revision"), required=True, limit=256)
                ingest_sequence = int(item.get("ingest_sequence") or 0)
                input_digest = _text(item.get("input_digest") or source_revision, required=True, limit=128)
                rule_version = _text(item.get("rule_version") or RULES_REVISION, required=True, limit=128)
                revisit = _text(item.get("revisit_condition") or "source_revision_changed", limit=128)
                priority = _priority_class(item.get("priority_class"))
                existing = connection.execute(
                    "SELECT status FROM source_items WHERE store_kind=? AND source_id=? AND source_revision=?",
                    (store_kind, source_id, source_revision),
                ).fetchone()
                if existing is not None:
                    skipped += 1
                    continue
                connection.execute(
                    """INSERT INTO source_items
                      (store_kind,source_id,source_revision,ingest_sequence,status,semantic_outcomes_json,
                       attempt,operation_id,input_digest,last_error,revisit_condition,updated_at,
                       rule_version,target_revision,priority_class)
                      VALUES(?,?,?,?,'pending','[]',0,'',?, '', ?, ?, ?, '', ?)""",
                    (store_kind, source_id, source_revision, ingest_sequence, input_digest,
                     revisit, timestamp, rule_version, priority),
                )
                inserted += 1
            connection.commit()
        except Exception:
            connection.rollback()
            raise
    return {"inserted": inserted, "skipped": skipped, "total": inserted + skipped}


def list_source_items(scope: MemoryScope, *, store_kind: str = "", status: str = "",
                      source_id: str = "", offset: int = 0, limit: int = 50) -> dict[str, Any]:
    """Return a bounded, content-free page of source-item processing receipts."""
    scope = _scope(scope)
    path = _path(scope)
    offset = max(0, int(offset))
    limit = min(100, max(1, int(limit)))
    empty = {"total": 0, "offset": offset, "limit": limit, "items": []}
    if not path.exists():
        return empty
    filters = ["1=1"]
    params: list[Any] = []
    if store_kind:
        filters.append("store_kind=?")
        params.append(_text(store_kind, required=True, limit=64))
    if status:
        if status not in _SOURCE_ITEM_STATES:
            raise DossierError("invalid_source_item_status")
        filters.append("status=?")
        params.append(status)
    if source_id:
        filters.append("source_id=?")
        params.append(_text(source_id, required=True, limit=512))
    where = " AND ".join(filters)
    with _lock(path), _connect(path, readonly=True) as connection:
        extras = _source_item_select_extras(connection)
        total = int(connection.execute(f"SELECT COUNT(*) FROM source_items WHERE {where}", params).fetchone()[0])
        rows = connection.execute(
            f"""SELECT store_kind,source_id,source_revision,ingest_sequence,status,semantic_outcomes_json,
                       attempt,operation_id,input_digest,last_error,revisit_condition,updated_at{extras}
                FROM source_items WHERE {where}
                ORDER BY store_kind,ingest_sequence,source_id LIMIT ? OFFSET ?""",
            (*params, limit, offset),
        ).fetchall()
    return {"total": total, "offset": offset, "limit": limit,
            "items": [_source_item_payload(row) for row in rows]}


def source_item_outcome_counts(scope: MemoryScope) -> dict[str, int]:
    """Count combinable semantic outcomes; this is not a completion denominator."""
    scope = _scope(scope)
    path = _path(scope)
    counts: dict[str, int] = {}
    if not path.exists():
        return counts
    with _lock(path), _connect(path, readonly=True) as connection:
        rows = connection.execute("SELECT semantic_outcomes_json FROM source_items").fetchall()
    for row in rows:
        try:
            outcomes = json.loads(row[0] or "[]")
        except json.JSONDecodeError:
            continue
        if not isinstance(outcomes, list):
            continue
        for name in outcomes:
            key = str(name or "").strip()[:64]
            if key:
                counts[key] = counts.get(key, 0) + 1
    return counts


def source_item_counts(scope: MemoryScope) -> dict[str, int]:
    """Return processing-status counts over the per-source-item ledger."""
    scope = _scope(scope)
    path = _path(scope)
    counts = {name: 0 for name in _SOURCE_ITEM_STATES}
    if not path.exists():
        return counts
    with _lock(path), _connect(path, readonly=True) as connection:
        for status, total in connection.execute("SELECT status,COUNT(*) FROM source_items GROUP BY status"):
            if status in counts:
                counts[str(status)] = int(total)
    return counts


def source_item_priority_counts(scope: MemoryScope) -> dict[str, int]:
    """Return pending/retryable_failed counts by first-night priority class."""
    scope = _scope(scope)
    path = _path(scope)
    counts = {name: 0 for name in PRIORITY_CLASSES}
    if not path.exists():
        return counts
    with _lock(path), _connect(path, readonly=True) as connection:
        columns = {str(row[1]) for row in connection.execute("PRAGMA table_info(source_items)")}
        if "priority_class" not in columns:
            remaining = connection.execute(
                "SELECT COUNT(*) FROM source_items WHERE status IN ('pending','retryable_failed')"
            ).fetchone()
            counts["remaining"] = int(remaining[0] or 0)
            return counts
        rows = connection.execute(
            "SELECT priority_class,COUNT(*) FROM source_items "
            "WHERE status IN ('pending','retryable_failed') GROUP BY priority_class"
        )
        for name, total in rows:
            counts[_priority_class(name)] += int(total)
    return counts


def _reconcile_source_item_leases_unlocked(connection: sqlite3.Connection, now: float) -> dict[str, int]:
    """Recover expired running rows from durable receipts before any retry."""
    extras = _source_item_select_extras(connection)
    rows = connection.execute(
        f"""SELECT store_kind,source_id,source_revision,ingest_sequence,status,semantic_outcomes_json,
                   attempt,operation_id,input_digest,last_error,revisit_condition,updated_at{extras}
            FROM source_items WHERE status='running' AND lease_until>0 AND lease_until<?""",
        (now,),
    ).fetchall()
    committed = released = 0
    for row in rows:
        receipt = connection.execute(
            """SELECT operation_id FROM processing_commits
               WHERE store_kind=? AND source_id=? AND source_revision=?
               ORDER BY created_at DESC LIMIT 1""",
            (row["store_kind"], row["source_id"], row["source_revision"]),
        ).fetchone()
        if receipt is not None:
            connection.execute(
                """UPDATE source_items SET status='committed',operation_id=?,last_error='',
                   lease_until=0,updated_at=?
                   WHERE store_kind=? AND source_id=? AND source_revision=? AND status='running'""",
                (str(receipt["operation_id"]), now, row["store_kind"], row["source_id"],
                 row["source_revision"]),
            )
            committed += 1
            continue
        connection.execute(
            """UPDATE source_items SET status='retryable_failed',last_error='lease_expired',
               lease_until=0,updated_at=?
               WHERE store_kind=? AND source_id=? AND source_revision=? AND status='running'""",
            (now, row["store_kind"], row["source_id"], row["source_revision"]),
        )
        released += 1
    return {"committed": committed, "released": released, "inspected": len(rows)}


def reconcile_source_item_leases(scope: MemoryScope, *, now: float | None = None) -> dict[str, int]:
    """Mark expired running items from receipts; otherwise return them to retryable_failed."""
    scope = _scope(scope)
    path = _path(scope)
    timestamp = time.time() if now is None else float(now)
    empty = {"committed": 0, "released": 0, "inspected": 0}
    if not path.exists():
        return empty
    with _lock(path), _connect(path) as connection:
        _initialize(connection)
        connection.execute("BEGIN IMMEDIATE")
        try:
            result = _reconcile_source_item_leases_unlocked(connection, timestamp)
            connection.commit()
        except Exception:
            connection.rollback()
            raise
    return result


def claim_source_items(scope: MemoryScope, *, limit: int = 10, lease_seconds: int = DEFAULT_LEASE_SECONDS,
                       task_id: str = "", store_kind: str = "", now: float | None = None,
                       cold_theme_share: float = DEFAULT_COLD_THEME_SHARE) -> dict[str, Any]:
    """Claim a bounded, stably ordered source-item batch with a recoverable lease."""
    scope = _scope(scope)
    limit = min(MAX_CLAIM_BATCH, max(1, int(limit)))
    lease_seconds = min(3600, max(1, int(lease_seconds)))
    task = _text(task_id, limit=64) if task_id else ""
    kind = _text(store_kind, required=True, limit=64) if store_kind else ""
    timestamp = time.time() if now is None else float(now)
    lease_until = timestamp + lease_seconds
    path = _path(scope)
    empty = {"items": [], "count": 0, "reconciled": {"committed": 0, "released": 0, "inspected": 0}}
    if not path.exists():
        return empty
    with _lock(path), _connect(path) as connection:
        _initialize(connection)
        connection.execute("BEGIN IMMEDIATE")
        try:
            reconciled = _reconcile_source_item_leases_unlocked(connection, timestamp)
            filters = ["status IN ('pending','retryable_failed')"]
            params: list[Any] = []
            if kind:
                filters.append("store_kind=?")
                params.append(kind)
            extras = _source_item_select_extras(connection)
            select_sql = (
                f"""SELECT store_kind,source_id,source_revision,ingest_sequence,status,semantic_outcomes_json,
                           attempt,operation_id,input_digest,last_error,revisit_condition,updated_at{extras}
                    FROM source_items WHERE """
            )
            where = " AND ".join(filters)
            columns = {str(row[1]) for row in connection.execute("PRAGMA table_info(source_items)")}
            if "priority_class" in columns:
                hot_rows = connection.execute(
                    select_sql + where + " AND priority_class!='remaining' "
                    f"ORDER BY {_priority_order_sql()},store_kind,ingest_sequence,source_id LIMIT ?",
                    (*params, limit),
                ).fetchall()
                cold_rows = connection.execute(
                    select_sql + where + " AND priority_class='remaining' "
                    "ORDER BY store_kind,ingest_sequence,source_id LIMIT ?",
                    (*params, limit),
                ).fetchall()
                hot_slots, cold_slots = _claim_slot_split(limit, cold_theme_share, bool(cold_rows))
                rows = _select_claim_rows(hot_rows, cold_rows, hot_slots, cold_slots, limit)
            else:
                rows = connection.execute(
                    select_sql + where +
                    " ORDER BY store_kind,ingest_sequence,source_id LIMIT ?",
                    (*params, limit),
                ).fetchall()
            items: list[dict[str, Any]] = []
            for row in rows:
                connection.execute(
                    """UPDATE source_items SET status='running',attempt=attempt+1,lease_until=?,
                       task_id=?,last_error='',updated_at=?
                       WHERE store_kind=? AND source_id=? AND source_revision=?
                         AND status IN ('pending','retryable_failed')""",
                    (lease_until, task, timestamp, row["store_kind"], row["source_id"],
                     row["source_revision"]),
                )
                item = _source_item_payload(row)
                item.update({"status": "running", "attempt": int(row["attempt"] or 0) + 1,
                             "lease_until": lease_until, "task_id": task, "updated_at": timestamp,
                             "last_error": ""})
                items.append(item)
            connection.commit()
        except Exception:
            connection.rollback()
            raise
    return {"items": items, "count": len(items), "reconciled": reconciled}


def fail_source_item_claim(scope: MemoryScope, items: list[Mapping[str, Any]], *,
                           error: str, now: float | None = None) -> int:
    """Return a claimed batch to retryable_failed without recording a commit."""
    scope = _scope(scope)
    path = _path(scope)
    if not path.exists() or not items:
        return 0
    timestamp = time.time() if now is None else float(now)
    message = _text(error, required=True, limit=128)
    updated = 0
    with _lock(path), _connect(path) as connection:
        _initialize(connection)
        connection.execute("BEGIN IMMEDIATE")
        try:
            for item in items:
                if not isinstance(item, Mapping):
                    continue
                cursor = connection.execute(
                    """UPDATE source_items SET status='retryable_failed',last_error=?,lease_until=0,
                       updated_at=?
                       WHERE store_kind=? AND source_id=? AND source_revision=? AND status='running'""",
                    (message, timestamp,
                     _text(item.get("store_kind"), required=True, limit=64),
                     _text(item.get("source_id"), required=True, limit=512),
                     _text(item.get("source_revision"), required=True, limit=256)),
                )
                updated += int(cursor.rowcount or 0)
            connection.commit()
        except Exception:
            connection.rollback()
            raise
    return updated
