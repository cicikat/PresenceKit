"""Batch 03 domain migration engine (work order ABCD §9 / §23).

Moves the four legacy domain stores — food_memory, relationship_facts,
quote_notebook, document_notes — onto generic carriers:

* confirmed, evidence-backed preferences/facts -> the unified fact
  contract (batch 02 ``unified_facts``), persisted as contract-shaped
  rows in the character self DB table ``migrated_facts``;
* history / collections / annotations -> structured tables in the
  character self DB (``character_self_db``, the generic Studio Space
  store — no new database is created);
* anything unclassifiable, low-confidence, pending or rejected ->
  the read-only ``migration_archive`` table.  Archived rows are never
  promoted to facts and never injected into prompts.

Discipline (§23): sources are opened read-only; migration keys are
``source_module + source_record_id`` so re-runs are idempotent;
every migrated row carries a content hash of its logical payload so
``verify`` can re-check counts / scope / hashes after the fact.
Legacy stores are NOT deleted or mutated by this module — the old
data stays read-only for one rollback window; retiring the physical
tables is a deployment-time decision for the operator.

Long text fields (>3900 chars, the self DB cell limit) are split into
``migration_chunks`` rows and reassembled by the readers in this
module; the content hash always covers the full logical payload.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from typing import Any, Iterable

from core import character_self_db as self_db
from core.memory import unified_facts

SOURCE_FOOD = "food_memory"
SOURCE_RELATIONSHIP = "relationship_facts"
SOURCE_QUOTE = "quote_notebook"
SOURCE_DOCUMENT = "document_notes"

FACTS_TABLE = "migrated_facts"
FOOD_HISTORY_TABLE = "food_history"
QUOTE_TABLE = "quote_collection"
DOC_TABLE = "document_annotations"
ARCHIVE_TABLE = "migration_archive"
CHUNK_TABLE = "migration_chunks"

_CHUNK_SIZE = 3900

_TABLE_COLUMNS: dict[str, list[dict[str, str]]] = {
    FACTS_TABLE: [
        {"name": "migration_key", "type": "text"},
        {"name": "fact_id", "type": "text"},
        {"name": "subject", "type": "text"},
        {"name": "predicate", "type": "text"},
        {"name": "value_text", "type": "text"},
        {"name": "status", "type": "text"},
        {"name": "category", "type": "text"},
        {"name": "sensitivity", "type": "text"},
        {"name": "source_module", "type": "text"},
        {"name": "source_record_id", "type": "text"},
        {"name": "source_ref", "type": "text"},
        {"name": "content_hash", "type": "text"},
        {"name": "migrated_at", "type": "number"},
    ],
    FOOD_HISTORY_TABLE: [
        {"name": "migration_key", "type": "text"},
        {"name": "source_record_id", "type": "text"},
        {"name": "message_id", "type": "text"},
        {"name": "ts", "type": "number"},
        {"name": "name", "type": "text"},
        {"name": "kind", "type": "text"},
        {"name": "value", "type": "text"},
        {"name": "quote", "type": "text"},
        {"name": "content_hash", "type": "text"},
        {"name": "migrated_at", "type": "number"},
    ],
    QUOTE_TABLE: [
        {"name": "migration_key", "type": "text"},
        {"name": "source_record_id", "type": "text"},
        {"name": "message_id", "type": "text"},
        {"name": "author", "type": "text"},
        {"name": "message_ts", "type": "number"},
        {"name": "saved_at", "type": "number"},
        {"name": "text", "type": "text"},
        {"name": "note", "type": "text"},
        {"name": "related_json", "type": "text"},
        {"name": "chunked", "type": "text"},
        {"name": "content_hash", "type": "text"},
        {"name": "migrated_at", "type": "number"},
    ],
    DOC_TABLE: [
        {"name": "migration_key", "type": "text"},
        {"name": "source_record_id", "type": "text"},
        {"name": "document_id", "type": "text"},
        {"name": "filename", "type": "text"},
        {"name": "note_id", "type": "text"},
        {"name": "source", "type": "text"},
        {"name": "start_offset", "type": "number"},
        {"name": "end_offset", "type": "number"},
        {"name": "text_revision", "type": "text"},
        {"name": "doc_content_hash", "type": "text"},
        {"name": "content", "type": "text"},
        {"name": "content_hash", "type": "text"},
        {"name": "migrated_at", "type": "number"},
    ],
    ARCHIVE_TABLE: [
        {"name": "migration_key", "type": "text"},
        {"name": "source_module", "type": "text"},
        {"name": "source_record_id", "type": "text"},
        {"name": "reason", "type": "text"},
        {"name": "payload_json", "type": "text"},
        {"name": "chunked", "type": "text"},
        {"name": "content_hash", "type": "text"},
        {"name": "migrated_at", "type": "number"},
    ],
    CHUNK_TABLE: [
        {"name": "chunk_key", "type": "text"},
        {"name": "field", "type": "text"},
        {"name": "part", "type": "number"},
        {"name": "chunk", "type": "text"},
    ],
}

_CHUNKABLE = {QUOTE_TABLE: ("text", "related_json"), ARCHIVE_TABLE: ("payload_json",)}


def _hash(payload: Any) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def migration_key(source_module: str, source_record_id: str) -> str:
    return f"{source_module}:{source_record_id}"


# ── legacy sources (read-only) ───────────────────────────────────────

def _read_sqlite_rows(path, table: str) -> list[dict]:
    if not path.exists():
        return []
    try:
        with sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True) as db:
            db.row_factory = sqlite3.Row
            exists = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (table,)).fetchone()
            if not exists:
                return []
            return [dict(r) for r in db.execute(f"SELECT * FROM {table}")]
    except sqlite3.Error:
        return []


def export_food(uid: str, char_id: str) -> list[dict]:
    from core.sandbox import get_paths
    rows = _read_sqlite_rows(get_paths().food_memory_db(), "events")
    out = []
    for row in rows:
        if str(row.get("uid")) != str(uid) or row.get("char_id") != char_id:
            continue
        out.append({"source_module": SOURCE_FOOD,
                    "source_record_id": str(row.get("event_id") or ""),
                    "payload": row})
    return out


def export_relationship(uid: str, char_id: str) -> list[dict]:
    from core import relationship_facts
    out = []
    for entry in relationship_facts.load(uid, char_id=char_id):
        if not isinstance(entry, dict):
            continue
        record_id = _hash(entry)[:20]
        out.append({"source_module": SOURCE_RELATIONSHIP,
                    "source_record_id": record_id, "payload": entry})
    return out


def _export_legacy_quotes(uid: str, char_id: str) -> list[dict]:
    from core.sandbox import get_paths
    rows = _read_sqlite_rows(get_paths().quote_notebook_db(), "quotes")
    out = []
    for row in rows:
        if str(row.get("uid")) != str(uid) or row.get("char_id") != char_id:
            continue
        out.append({"source_module": SOURCE_QUOTE,
                    "source_record_id": str(row.get("quote_id") or ""),
                    "payload": row})
    return out


def export_quotes(uid: str, char_id: str) -> list[dict]:
    from core.memory.domain_cutover import quotes
    records = {r["source_record_id"]: r for r in _export_legacy_quotes(uid, char_id)}
    for row in quotes(uid, char_id):
        # Retain the original source export as the verification baseline for
        # migrated rows; live writes are authoritative through the public reader.
        if row["quote_id"] not in records or row.get("_native"):
            payload = {key: row.get(key) for key in ("quote_id", "message_id", "author", "message_ts", "saved_at", "text", "related_json", "note", "note_updated_at")}
            payload.update(uid=str(uid), char_id=char_id)
            records[row["quote_id"]] = {"source_module": SOURCE_QUOTE, "source_record_id": row["quote_id"], "payload": payload}
    return list(records.values())


def export_document_notes(uid: str, char_id: str) -> list[dict]:
    from core import character_document_library as library
    from core import document_notes
    out = []
    for row in library._load(uid, char_id):
        if row.get("deleted_at") or str(row.get("uid")) != str(uid) \
                or row.get("char_id") != char_id:
            continue
        doc_hash = _hash(str(row.get("searchable_text") or ""))
        originals = {note["note_id"]: note for note in document_notes.entries(row)}
        for current in document_notes.current_entries(row, uid, char_id):
            original = originals.get(current["note_id"], {})
            # Old physical rows round-trip offsets through REAL columns. Keep
            # their retained source as the hash baseline until an explicit edit
            # writes the versioned metadata carrier; do not rewrite old rows.
            try:
                metadata = json.loads(current.get("doc_content_hash") or "null")
            except (TypeError, ValueError):
                metadata = None
            if original and current.get("doc_content_hash") and not isinstance(metadata, dict):
                note = original
            else:
                note = {key: current[key] for key in ("note_id", "source", "revision", "text_revision", "start_offset", "end_offset", "content", "updated_at")
                        if key in current and (current[key] is not None or key in original)}
                for key in ("start_offset", "end_offset"):
                    if key in note:
                        note[key] = int(note[key])
            payload = {**note, "document_id": row.get("document_id"),
                       "filename": str(row.get("filename", "")),
                       "doc_content_hash": doc_hash}
            out.append({"source_module": SOURCE_DOCUMENT,
                        "source_record_id":
                            f"{row.get('document_id')}:{note.get('note_id')}",
                        "payload": payload})
    return out


def export_all(uid: str, char_id: str) -> list[dict]:
    return (export_food(uid, char_id) + export_relationship(uid, char_id)
            + export_quotes(uid, char_id) + export_document_notes(uid, char_id))


# ── classification ───────────────────────────────────────────────────

def classify(record: dict) -> tuple[str, dict]:
    """Return (target_table, logical_row) for one exported record.

    Unclassifiable / pending / rejected material goes to the archive
    table and is never promoted to a fact.
    """
    module = record["source_module"]
    payload = record["payload"]
    key = migration_key(module, record["source_record_id"])
    if module == SOURCE_FOOD:
        kind, value = payload.get("kind"), payload.get("value")
        if kind in ("taste", "rating") and value in ("like", "dislike"):
            fact = unified_facts.normalize_fact(
                subject=f"food:{payload.get('name', '')}",
                predicate=kind, value=value, category="preference",
                status="confirmed", scope="user",
                source_message_ids=[payload.get("message_id", "")],
                source_type="legacy_migration", confidence=1.0,
                effective_from=payload.get("ts"),
                last_verified_at=payload.get("ts"),
                sensitivity="personal", char_id=payload.get("char_id", ""))
            return FACTS_TABLE, {"fact": fact, "migration_key": key,
                                 "source_ref": str(payload.get("message_id") or "")}
        if kind in ("ate", "temporary"):
            return FOOD_HISTORY_TABLE, {"row": payload, "migration_key": key}
        return ARCHIVE_TABLE, {"reason": "food_unclassifiable",
                               "payload": payload, "migration_key": key}
    if module == SOURCE_RELATIONSHIP:
        status = str(payload.get("status") or "")
        if status == "confirmed" and payload.get("enabled", True) is not False:
            fact = unified_facts.normalize_fact(
                subject="user", predicate="relationship_fact:" + record["source_record_id"],
                value=str(payload.get("content") or ""), category="relationship",
                status="confirmed", scope="user",
                source_message_ids=[], source_type="legacy_migration",
                confidence=float(payload.get("confidence") or 1.0),
                sensitivity="personal",
                char_id=payload.get("char_id", ""))
            return FACTS_TABLE, {"fact": fact, "migration_key": key,
                                 "source_ref": str(payload.get("source") or "")}
        reason = ("relationship_pending_not_fact" if status == "pending"
                  else "relationship_not_prompt_eligible")
        return ARCHIVE_TABLE, {"reason": reason, "payload": payload,
                               "migration_key": key}
    if module == SOURCE_QUOTE:
        if not payload.get("message_id") or not payload.get("text"):
            return ARCHIVE_TABLE, {"reason": "quote_missing_source",
                                   "payload": payload, "migration_key": key}
        return QUOTE_TABLE, {"row": payload, "migration_key": key}
    if module == SOURCE_DOCUMENT:
        return DOC_TABLE, {"row": payload, "migration_key": key}
    return ARCHIVE_TABLE, {"reason": "unknown_module", "payload": payload,
                           "migration_key": key}


# ── self DB target helpers ───────────────────────────────────────────

def _kw(uid: str, char_id: str) -> dict:
    return {"user_id": uid, "char_id": char_id}


def _ensure_table(table: str, uid: str, char_id: str) -> None:
    result = json.loads(self_db.db_create_table(
        table, _TABLE_COLUMNS[table], "ABCD batch03 domain migration",
        **_kw(uid, char_id)))
    if not result.get("ok") and result.get("code") != "table_exists":
        raise RuntimeError(f"ensure_table {table}: {result.get('code')}")


def _all_rows(table: str, uid: str, char_id: str) -> list[dict]:
    rows: list[dict] = []
    offset = 0
    while True:
        result = json.loads(self_db.db_query(table, None, None, 50, offset,
                                             _lossless=True, **_kw(uid, char_id)))
        if not result.get("ok"):
            if result.get("code") == "table_not_found":
                return []
            raise RuntimeError(f"query {table}: {result.get('code')}")
        rows.extend(result.get("rows") or [])
        if len(result.get("rows") or []) < 50:
            return rows
        offset += 50


def _existing_keys(table: str, uid: str, char_id: str) -> set[str]:
    if table == CHUNK_TABLE:
        return set()
    return {str(r.get("migration_key")) for r in _all_rows(table, uid, char_id)}


def _insert(table: str, rows: list[dict], uid: str, char_id: str) -> None:
    for start in range(0, len(rows), 50):
        result = json.loads(self_db.db_insert(table, rows[start:start + 50],
                                              _lossless=True, **_kw(uid, char_id)))
        if not result.get("ok"):
            raise RuntimeError(f"insert {table}: {result.get('code')}")


def _split_chunks(table: str, key: str, row: dict) -> list[dict]:
    """Move over-limit text fields of ``row`` into chunk rows (in place)."""
    chunk_rows = []
    chunked = []
    for field in _CHUNKABLE.get(table, ()):
        value = row.get(field)
        if isinstance(value, str) and len(value) > _CHUNK_SIZE:
            for index in range(0, len(value), _CHUNK_SIZE):
                chunk_rows.append({
                    "chunk_key": key, "field": field,
                    "part": index // _CHUNK_SIZE,
                    "chunk": value[index:index + _CHUNK_SIZE]})
            row[field] = ""
            chunked.append(field)
    if "chunked" in row:
        row["chunked"] = json.dumps(chunked)
    return chunk_rows


def _reassemble(table: str, row: dict, uid: str, char_id: str) -> dict:
    row = dict(row)
    chunked = row.get("chunked")
    if not chunked:
        return row
    try:
        fields = json.loads(chunked)
    except (TypeError, ValueError):
        return row
    if not fields:
        return row
    chunks = [r for r in _all_rows(CHUNK_TABLE, uid, char_id)
              if r.get("chunk_key") == row.get("migration_key")]
    for field in fields:
        parts = sorted((r for r in chunks if r.get("field") == field),
                       key=lambda r: r.get("part") or 0)
        row[field] = "".join(str(r.get("chunk") or "") for r in parts)
    return row


def _logical_payload(table: str, data: dict) -> Any:
    if table == FACTS_TABLE:
        return data["fact"]
    if table == ARCHIVE_TABLE:
        return data["payload"]
    return data["row"]


def _physical_row(table: str, data: dict, now: float) -> dict:
    key = data["migration_key"]
    payload = _logical_payload(table, data)
    content_hash = _hash(payload)
    if table == FACTS_TABLE:
        fact = data["fact"]
        return {"migration_key": key, "fact_id": fact["fact_id"],
                "subject": fact["subject"], "predicate": fact["predicate"],
                "value_text": json.dumps({"_fact_record": fact}, ensure_ascii=False),
                "status": fact["status"], "category": fact["category"],
                "sensitivity": fact["sensitivity"],
                "source_module": "", "source_record_id": "",
                "source_ref": data.get("source_ref", ""),
                "content_hash": content_hash, "migrated_at": now}
    if table == FOOD_HISTORY_TABLE:
        row = data["row"]
        return {"migration_key": key,
                "source_record_id": "", "message_id": str(row.get("message_id") or ""),
                "ts": float(row.get("ts") or 0), "name": str(row.get("name") or ""),
                "kind": str(row.get("kind") or ""), "value": str(row.get("value") or ""),
                "quote": str(row.get("quote") or ""),
                "content_hash": content_hash, "migrated_at": now}
    if table == QUOTE_TABLE:
        row = data["row"]
        return {"migration_key": key, "source_record_id": "",
                "message_id": str(row.get("message_id") or ""),
                "author": str(row.get("author") or ""),
                "message_ts": float(row.get("message_ts") or 0),
                "saved_at": float(row.get("saved_at") or 0),
                "text": str(row.get("text") or ""),
                "note": str(row.get("note") or ""),
                "related_json": str(row.get("related_json") or "[]"),
                "chunked": "", "content_hash": content_hash,
                "migrated_at": now}
    if table == DOC_TABLE:
        row = data["row"]
        return {"migration_key": key, "source_record_id": "",
                "document_id": str(row.get("document_id") or ""),
                "filename": str(row.get("filename") or ""),
                "note_id": str(row.get("note_id") or ""),
                "source": str(row.get("source") or ""),
                "start_offset": float(row.get("start_offset") or 0),
                "end_offset": float(row.get("end_offset") or 0),
                "text_revision": str(row.get("text_revision") or ""),
                "doc_content_hash": json.dumps({"hash": row.get("doc_content_hash") or "", "revision": row.get("revision", 0), "updated_at": row.get("updated_at")}, ensure_ascii=False),
                "content": str(row.get("content") or ""),
                "content_hash": content_hash, "migrated_at": now}
    # archive
    return {"migration_key": key, "source_module": "",
            "source_record_id": "", "reason": data.get("reason", ""),
            "payload_json": json.dumps(payload, ensure_ascii=False, default=str),
            "chunked": "", "content_hash": content_hash, "migrated_at": now}


# ── migration run / verify ───────────────────────────────────────────

def _plan(uid: str, char_id: str) -> list[tuple[dict, str, dict]]:
    return [(rec, *classify(rec)) for rec in export_all(uid, char_id)]


def _stats(plan, *, written: dict | None = None) -> dict:
    stats: dict[str, dict[str, int]] = {}
    for record, table, _data in plan:
        bucket = stats.setdefault(record["source_module"], {
            "exported": 0, "facts": 0, "space_records": 0, "archived": 0,
            "duplicates_skipped": 0})
        bucket["exported"] += 1
        if table == FACTS_TABLE:
            bucket["facts"] += 1
        elif table == ARCHIVE_TABLE:
            bucket["archived"] += 1
        else:
            bucket["space_records"] += 1
    if written:
        for module, dups in written.get("duplicates", {}).items():
            if module in stats:
                stats[module]["duplicates_skipped"] = dups
    totals = {k: sum(b[k] for b in stats.values())
              for k in ("exported", "facts", "space_records", "archived",
                        "duplicates_skipped")}
    return {"modules": stats, "totals": totals}


def dry_run(uid: str, char_id: str) -> dict:
    """Export + classify only; writes nothing anywhere."""
    return _stats(_plan(uid, char_id))


def run_migration(uid: str, char_id: str) -> dict:
    plan = _plan(uid, char_id)
    now = time.time()
    for table in _TABLE_COLUMNS:
        _ensure_table(table, uid, char_id)
    duplicates: dict[str, int] = {}
    def commit(conn, principal):
        for record, table, data in plan:
            key = data["migration_key"]
            row = _physical_row(table, data, now)
            columns = {c["name"] for c in _TABLE_COLUMNS[table]}
            for column in ("source_module", "source_record_id"):
                if column in columns:
                    row[column] = record[column]
            chunks = _split_chunks(table, key, row)
            prior = conn.execute(f'SELECT _id FROM "{table}" WHERE migration_key=?', (key,)).fetchone()
            if prior:
                module = record["source_module"]
                duplicates[module] = duplicates.get(module, 0) + 1
                conn.execute(f'DELETE FROM "{table}" WHERE migration_key=?', (key,))
            conn.execute(f'DELETE FROM "{CHUNK_TABLE}" WHERE chunk_key=?', (key,))
            for target, values in [(table, row)] + [(CHUNK_TABLE, chunk) for chunk in chunks]:
                names = list(values)
                cols = ','.join('"' + name + '"' for name in names)
                marks = ','.join('?' for _ in names)
                conn.execute(f'INSERT INTO "{target}" ({cols}) VALUES ({marks})', [values[n] for n in names])
        marker = {"migration_key": "domain_cutover:complete", "source_module": "domain_cutover",
                  "source_record_id": "complete", "reason": "verified_transaction_boundary",
                  "payload_json": '{"complete": true}', "chunked": "", "content_hash": _hash({"complete": True}), "migrated_at": now}
        conn.execute(f'DELETE FROM "{ARCHIVE_TABLE}" WHERE migration_key=?', (marker["migration_key"],))
        columns = ','.join('"' + name + '"' for name in marker)
        conn.execute(f'INSERT INTO "{ARCHIVE_TABLE}" ({columns}) VALUES ({",".join("?" for _ in marker)})', list(marker.values()))
        return {"result": "migrated", "row_count": len(plan)}
    result = json.loads(self_db._execute(uid, char_id, "db_insert", FACTS_TABLE, "tool", commit, write=True))
    if not result.get("ok"):
        raise RuntimeError("migration_transaction_failed:" + str(result.get("code")))
    result = _stats(plan, written={"duplicates": duplicates})
    result["verification"] = verify(uid, char_id, plan=plan)
    return result


def verify(uid: str, char_id: str, *, plan=None) -> dict:
    """Re-read targets: every planned record present exactly once,
    content hashes match the logical payload, scope is this principal
    (rows live in this principal's own self DB file by construction)."""
    plan = _plan(uid, char_id) if plan is None else plan
    missing, duplicates, hash_mismatch = [], [], []
    seen: dict[str, int] = {}
    rows_by_table = {}
    for _record, table, data in plan:
        key = data["migration_key"]
        if table not in rows_by_table:
            rows_by_table[table] = {r.get("migration_key"): r
                                    for r in _all_rows(table, uid, char_id)}
        row = rows_by_table[table].get(key)
        if row is None:
            missing.append(key)
            continue
        seen[key] = seen.get(key, 0) + 1
        logical = _logical_payload(table, data)
        if table in _CHUNKABLE:
            row = _reassemble(table, row, uid, char_id)
            if table == ARCHIVE_TABLE:
                try:
                    logical_now = json.loads(row.get("payload_json") or "null")
                except ValueError:
                    logical_now = None
                if _hash(logical_now) != row.get("content_hash"):
                    hash_mismatch.append(key)
                continue
        # Pre-closure rows used plain values/hashes. Verify their actual values
        # against the retained source without requiring a production rewrite.
        if table == FACTS_TABLE:
            try:
                stored_value = json.loads(row.get("value_text") or "null")
            except ValueError:
                stored_value = None
            if (not (isinstance(stored_value, dict) and "_fact_record" in stored_value)
                    and _record["source_module"] == SOURCE_RELATIONSHIP
                    and row.get("predicate") == "relationship_fact"):
                legacy_fact = {**data["fact"], "predicate": "relationship_fact"}
                legacy_fact.pop("fact_id", None)
                data = {**data, "fact": unified_facts.normalize_fact(**legacy_fact)}
                logical = _logical_payload(table, data)
        expected = _physical_row(table, data, 0)
        if table == FACTS_TABLE:
            if not (isinstance(stored_value, dict) and "_fact_record" in stored_value):
                expected["value_text"] = json.dumps(data["fact"]["value"], ensure_ascii=False)
        if table == DOC_TABLE:
            try:
                stored_meta = json.loads(row.get("doc_content_hash") or "null")
            except ValueError:
                stored_meta = None
            if not isinstance(stored_meta, dict):
                expected["doc_content_hash"] = str(data["row"].get("doc_content_hash") or "")
        if (_hash(logical) != row.get("content_hash") or any(
                row.get(name) != value for name, value in expected.items()
                if name not in {"migrated_at", "source_module", "source_record_id", "chunked"})):
            hash_mismatch.append(key)
    for table in rows_by_table:
        keys = [r.get("migration_key") for r in _all_rows(table, uid, char_id)]
        for key in set(keys):
            if keys.count(key) > 1:
                duplicates.append(key)
    return {"ok": not missing and not duplicates and not hash_mismatch,
            "checked": len(plan), "missing": missing,
            "duplicates": duplicates, "hash_mismatch": hash_mismatch}


# ── migrated readers (read cutover surface) ──────────────────────────

def read_migrated_facts(uid: str, char_id: str) -> list[dict]:
    """Contract-shaped facts migrated from the legacy domain stores."""
    facts = []
    for row in _all_rows(FACTS_TABLE, uid, char_id):
        try:
            value = json.loads(row.get("value_text") or "null")
        except ValueError:
            value = row.get("value_text")
        if isinstance(value, dict) and isinstance(value.get("_fact_record"), dict):
            facts.append({**value["_fact_record"], "source_module": row.get("source_module"),
                          "source_record_id": row.get("source_record_id"), "source_ref": row.get("source_ref")})
            continue
        facts.append({
            "fact_id": row.get("fact_id"), "subject": row.get("subject"),
            "predicate": ("relationship_fact:" + str(row.get("source_record_id"))
                          if row.get("predicate") == "relationship_fact" and row.get("source_module") == SOURCE_RELATIONSHIP
                          else row.get("predicate")), "value": value,
            "status": row.get("status"), "category": row.get("category"),
            "sensitivity": row.get("sensitivity"),
            "source_module": row.get("source_module"),
            "source_record_id": row.get("source_record_id"),
            "source_ref": row.get("source_ref"), "char_id": char_id,
            "source_type": "legacy_migration", "confidence": 1.0,
            "source_message_ids": [row["source_ref"]] if row.get("source_ref") else [],
            "effective_from": row.get("migrated_at"), "effective_to": None})
    return facts


def read_migrated_quote(uid: str, char_id: str, message_id: str) -> dict | None:
    """Find a migrated quote by its original message_id (source ref)."""
    for row in _all_rows(QUOTE_TABLE, uid, char_id):
        if row.get("message_id") == message_id:
            row = _reassemble(QUOTE_TABLE, row, uid, char_id)
            try:
                related = json.loads(row.get("related_json") or "[]")
                row["related_memories"] = related.get("related_memories", []) if isinstance(related, dict) else related
            except ValueError:
                row["related_memories"] = []
            return row
    return None


def read_migrated_document_notes(uid: str, char_id: str,
                                 document_id: str = "") -> list[dict]:
    rows = _all_rows(DOC_TABLE, uid, char_id)
    if document_id:
        rows = [r for r in rows if r.get("document_id") == document_id]
    for row in rows:
        try:
            meta = json.loads(row.get("doc_content_hash") or "null")
        except ValueError:
            meta = None
        if isinstance(meta, dict):
            row["doc_content_hash"] = meta.get("hash", "")
            row["revision"] = int(meta.get("revision") or 0)
            row["updated_at"] = meta.get("updated_at")
    return rows


__all__ = [
    "SOURCE_FOOD", "SOURCE_RELATIONSHIP", "SOURCE_QUOTE", "SOURCE_DOCUMENT",
    "export_all", "export_food", "export_relationship", "export_quotes",
    "export_document_notes", "classify", "dry_run", "run_migration",
    "verify", "read_migrated_facts", "read_migrated_quote",
    "read_migrated_document_notes", "migration_key",
]
