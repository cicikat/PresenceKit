"""Dossier persistence responsibilities, implemented behind dossiers facade."""
from __future__ import annotations
from core.memory.dossiers import _visibility_guard

def search(scope: MemoryScope, query: str = "", *, limit: int = 3) -> list[dict[str, Any]]:
    scope = _scope(scope)
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 20: raise DossierError("invalid_limit")
    path = _path(scope)
    if not path.exists(): return []
    needle = f"%{str(query or '').strip()}%"
    from core.memory.event_query import withdrawn_event_ids
    withdrawn=withdrawn_event_ids(scope)
    with _lock(path), _connect(path, readonly=True) as connection:
        visibility_sql=_visible_dossier_sql(connection,withdrawn)
        rows = connection.execute("""SELECT d.*,u.summary,u.occurred_from,u.occurred_to,u.coverage_ingest_seq
          FROM dossiers d LEFT JOIN understandings u ON u.understanding_id=d.active_understanding_id
          WHERE """ + visibility_sql + """ AND d.status IN ('active','dormant') AND d.needs_recompute=0
            AND (?='%%' OR d.title LIKE ? OR d.aliases_json LIKE ? OR COALESCE(u.summary,'') LIKE ?)
          ORDER BY d.updated_at DESC,d.dossier_id LIMIT ?""", (needle, needle, needle, needle, limit)).fetchall()
    return [{"dossier_id": row["dossier_id"], "title": row["title"], "status": row["status"],
             "revision": row["revision"], "summary": row["summary"] or "",
             "occurred_from": row["occurred_from"], "occurred_to": row["occurred_to"],
             "coverage_ingest_seq": row["coverage_ingest_seq"] or 0} for row in rows]


def read(scope: MemoryScope, dossier_id: str) -> dict[str, Any] | None:
    scope = _scope(scope); dossier_id = _id(dossier_id, "dossier_id"); path = _path(scope)
    if not path.exists(): return None
    from core.memory.event_query import withdrawn_event_ids
    withdrawn=withdrawn_event_ids(scope)
    with _lock(path), _connect(path, readonly=True) as connection:
        visibility_sql=_visible_dossier_sql(connection,withdrawn)
        row = connection.execute("SELECT d.* FROM dossiers d WHERE d.dossier_id=? AND "+visibility_sql, (dossier_id,)).fetchone()
        if row is None: return None
        understanding = connection.execute("SELECT * FROM understandings WHERE understanding_id=?", (row["active_understanding_id"],)).fetchone() if row["active_understanding_id"] else None
        occurrences = connection.execute("""SELECT o.* FROM occurrences o JOIN memberships m ON m.occurrence_id=o.occurrence_id
          WHERE m.dossier_id=? AND m.status='active' ORDER BY o.occurred_to DESC,o.created_at DESC""", (dossier_id,)).fetchall()
        relations = connection.execute("SELECT * FROM relations WHERE (from_dossier_id=? OR to_dossier_id=?) AND status='active'", (dossier_id, dossier_id)).fetchall()
        confirmed_count = connection.execute("""SELECT COUNT(*) FROM occurrences o
          JOIN memberships m ON m.occurrence_id=o.occurrence_id
          WHERE m.dossier_id=? AND m.status='active' AND o.status='active'
            AND o.experience_state='confirmed'""", (dossier_id,)).fetchone()[0]
    result = dict(row); result["aliases"] = json.loads(result.pop("aliases_json")); result["occurrences"] = [dict(item) for item in occurrences]
    result["relations"] = [dict(item) for item in relations]; result["understanding"] = dict(understanding) if understanding else None
    result["confirmed_occurrence_count"] = int(confirmed_count)
    if result["understanding"]:
        for key in ("conditions_json", "supporting_json", "counterexamples_json"):
            result["understanding"][key.removesuffix("_json")] = json.loads(result["understanding"].pop(key))
    return result


def operation_receipt(scope: MemoryScope, operation_id: str) -> dict[str, Any] | None:
    scope = _scope(scope); operation_id = _id(operation_id, "operation_id"); path = _path(scope)
    if not path.exists(): return None
    with _lock(path), _connect(path, readonly=True) as connection:
        row = connection.execute("SELECT * FROM operations WHERE operation_id=?", (operation_id,)).fetchone()
    if row is None: return None
    result = dict(row); result["result"] = json.loads(result.pop("result_json")); return result


def dossier_events(scope: MemoryScope, dossier_id: str, *, offset: int = 0,
                   limit: int = 20) -> dict[str, Any]:
    """Return bounded occurrence/evidence metadata; never copies evidence text."""
    scope = _scope(scope); dossier_id = _id(dossier_id, "dossier_id")
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
        raise DossierError("invalid_offset")
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 50:
        raise DossierError("invalid_limit")
    path = _path(scope)
    if not path.exists(): return {"items": [], "next_offset": None, "truncated": False}
    with _lock(path), _connect(path, readonly=True) as connection:
        _row(connection, "dossiers", "dossier_id", dossier_id)
        rows = connection.execute("""SELECT o.* FROM occurrences o
          JOIN memberships m ON m.occurrence_id=o.occurrence_id
          WHERE m.dossier_id=? AND m.status='active'
          ORDER BY COALESCE(o.occurred_to,o.occurred_from,o.created_at) DESC,o.occurrence_id
          LIMIT ? OFFSET ?""", (dossier_id, limit + 1, offset)).fetchall()
        items = []
        for row in rows[:limit]:
            evidence = connection.execute("""SELECT reference_kind,source_id,source_revision,valid
              FROM occurrence_evidence WHERE occurrence_id=? ORDER BY reference_kind,source_id""",
              (row["occurrence_id"],)).fetchall()
            item = dict(row); item["participants"] = json.loads(item.pop("participants_json"))
            item["evidence"] = [dict(ref) for ref in evidence]; items.append(item)
    truncated = len(rows) > limit
    return {"items": items, "next_offset": offset + limit if truncated else None, "truncated": truncated}


def _query_terms(query: str) -> list[str]:
    value = str(query or "").strip().casefold()
    if not value: return []
    terms = [item for item in re.split(r"[\s,.;:!?，。；：！？、]+", value) if len(item) >= 2]
    return terms[:8] or [value[:80]]


def _unprocessed_evidence(scope: MemoryScope, *, after_sequence: int, query: str,
                          limit: int = 4) -> list[dict[str, Any]]:
    """Read late/new evidence by ledger ingest order (SQLite rowid), fail closed."""
    from core.memory import event_query
    try:
        rows=event_query.ingested_events(scope,after_sequence=after_sequence,limit=limit,terms=_query_terms(query),descending=True)
        return [{"ingest_sequence": int(row["ingest_sequence"]), "event_id": row["event_id"],
                 "occurred_at": row["occurred_at"], "actor": row["actor"], "kind": row["kind"],
                 "text": str(row["memory_text"] or row["visible_text"] or "")[:240]} for row in rows]
    except (OSError, sqlite3.Error, event_query.EventQueryError):
        return []


def referenced_event_ids(scope: MemoryScope, dossier_ids: list[str]) -> set[str]:
    """Event IDs cited by the active evidence of the given dossiers (read-only, fail-open)."""
    ids = [str(item) for item in dossier_ids or [] if item]
    path = _path(_scope(scope))
    if not ids or not path.exists(): return set()
    try:
        placeholders = ",".join("?" for _ in ids)
        with _lock(path), _connect(path, readonly=True) as connection:
            rows = connection.execute(f"""SELECT DISTINCT e.source_id FROM occurrence_evidence e
              JOIN memberships m ON m.occurrence_id=e.occurrence_id
              WHERE m.status='active' AND e.valid=1 AND e.reference_kind='event'
                AND m.dossier_id IN ({placeholders})""", ids).fetchall()
        return {str(row[0]) for row in rows}
    except (OSError, sqlite3.Error):
        return set()


def build_recall_context(scope: MemoryScope, query: str, *, max_dossiers: int = 3,
                         max_chars: int = 1200) -> dict[str, Any]:
    """Build the bounded automatic layer with current and unprocessed evidence."""
    max_dossiers = min(3, max(1, int(max_dossiers)))
    max_chars = min(1200, max(200, int(max_chars)))
    rows = search(scope, query, limit=max_dossiers)
    if not rows: return {"text": "", "dossier_ids": [], "truncated": False, "unreviewed": False, "event_ids": []}
    parts: list[str] = []
    remaining = max_chars
    unreviewed = False
    shown_new_event_ids: set[str] = set()
    for row in rows:
        line = f"dossier_id={row['dossier_id']} [{row['title']}] {row['summary'] or '尚无稳定理解'}"
        if row["occurred_from"] is not None or row["occurred_to"] is not None:
            line += f"；覆盖时间 {row['occurred_from'] or '?'}..{row['occurred_to'] or '?'}"
        new_events = _unprocessed_evidence(scope, after_sequence=int(row["coverage_ingest_seq"] or 0), query=query)
        if new_events:
            unreviewed = True
            shown_new_event_ids.update(str(item["event_id"]) for item in new_events)
            line += "\n未整理的新证据（与旧理解并列，尚未归纳）：" + "；".join(
                f"{item['event_id']} {item['text']}" for item in new_events
            )
        if len(line) > remaining:
            line = line[:max(0, remaining - 1)] + "…"
        if line:
            parts.append(line); remaining -= len(line) + 1
        if remaining <= 1: break
    text = "\n".join(parts)
    return {"text": text, "dossier_ids": [row["dossier_id"] for row in rows[:len(parts)]],
            "truncated": len(text) >= max_chars - 1, "unreviewed": unreviewed,
            "event_ids": sorted(referenced_event_ids(scope,[row['dossier_id'] for row in rows[:len(parts)]]) | shown_new_event_ids)}


def status_snapshot(scope: MemoryScope) -> dict[str, Any]:
    """Content-free scope status used by tools and the later control plane."""
    scope = _scope(scope); status = schema_status(scope); path = _path(scope)
    result = {**status.to_dict(), "scope": {"char_id": scope.character_id, "realm": "reality"},
              "dossiers": 0, "active": 0, "needs_recompute": 0, "operations": 0,
              "pending_sources": 0, "latest_operation_at": None}
    if not status.healthy or not path.exists(): return result
    with _lock(path), _connect(path, readonly=True) as connection:
        row = connection.execute("SELECT COUNT(*),SUM(status='active'),SUM(needs_recompute) FROM dossiers").fetchone()
        op = connection.execute("SELECT COUNT(*),MAX(committed_at) FROM operations WHERE status='committed'").fetchone()
        pending = connection.execute("SELECT COUNT(*) FROM source_items WHERE status IN ('pending','running','retryable_failed')").fetchone()[0]
    result.update({"dossiers": int(row[0] or 0), "active": int(row[1] or 0),
                   "needs_recompute": int(row[2] or 0), "operations": int(op[0] or 0),
                   "latest_operation_at": op[1], "pending_sources": int(pending or 0)})
    return result


def maintenance_checkpoint(scope: MemoryScope) -> int:
    scope = _scope(scope); path = _path(scope)
    if not path.exists(): return 0
    with _lock(path), _connect(path) as connection:
        _initialize(connection)
        connection.commit()
        row = connection.execute("SELECT value_json FROM maintenance_state WHERE state_key='event_checkpoint'").fetchone()
    try: return max(0, int(json.loads(row[0]))) if row else 0
    except (TypeError, ValueError, json.JSONDecodeError): return 0


def maintenance_candidates(scope: MemoryScope, *, limit: int = 100,
                           max_chars: int = 24000) -> list[dict[str, Any]]:
    """Read a bounded source batch after the durable ingest checkpoint."""
    from core.memory import event_query
    scope = _scope(scope); checkpoint = maintenance_checkpoint(scope)
    limit = min(100, max(1, int(limit))); max_chars = min(48000, max(1000, int(max_chars)))
    try:
        rows=event_query.ingested_events(scope,after_sequence=checkpoint,limit=limit)
    except event_query.EventQueryError as exc:
        raise DossierError("evidence_read_failed") from exc
    result, used = [], 0
    for row in rows:
        text = str(row["memory_text"] or row["visible_text"] or "")[:1000]
        size = len(text)
        if result and used + size > max_chars: break
        revision = hashlib.sha256(_json({"event_id": row["event_id"], "ingested_at": row["ingested_at"],
            "redaction_state": row["redaction_state"], "text": text}).encode("utf-8")).hexdigest()
        result.append({"store_kind": "event", "source_id": str(row["event_id"]),
            "source_revision": revision, "ingest_sequence": int(row["ingest_sequence"]),
            "occurred_at": float(row["occurred_at"] or 0), "actor": str(row["actor"] or ""),
            "kind": str(row["kind"] or ""), "text": text,
            "input_digest": hashlib.sha256(text.encode("utf-8")).hexdigest()})
        used += size
    return result


def reopen_evidence_only(scope: MemoryScope, *, source_ids: list[str] | None = None) -> int:
    """Requeue explicit evidence-only receipts for a later semantic pass."""
    scope = _scope(scope); path = _path(scope)
    if not path.exists():
        return 0
    with _lock(path), _connect(path) as connection:
        _initialize(connection)
        params: list[Any] = []
        clause = "store_kind='event' AND status='committed' AND semantic_outcomes_json LIKE '%evidence_only%'"
        if source_ids:
            placeholders = ",".join("?" for _ in source_ids)
            clause += f" AND source_id IN ({placeholders})"
            params.extend(str(value) for value in source_ids)
        rows = connection.execute(
            f"SELECT source_id,ingest_sequence FROM source_items WHERE {clause}", params,
        ).fetchall()
        if not rows:
            return 0
        connection.execute(
            f"UPDATE source_items SET status='pending',semantic_outcomes_json='[\"evidence_only\"]',last_error='reopened_for_semantic_pass' WHERE {clause}",
            params,
        )
        minimum = min(int(row[1]) for row in rows)
        connection.execute(
            "INSERT INTO maintenance_state VALUES('event_checkpoint',?,?) "
            "ON CONFLICT(state_key) DO UPDATE SET value_json=excluded.value_json,updated_at=excluded.updated_at",
            (_json(max(0, minimum - 1)), time.time()),
        )
        connection.commit()
    return len(rows)
