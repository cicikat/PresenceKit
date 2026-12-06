"""Offline migration, dry-run, inventory, and verification for the four retired domain stores.

Moves/verifies legacy data from:
- food_memory (`food_memory/records.sqlite3`) -> Unified Facts (`migrated_facts` in character_self_db) + `food_history`
- relationship_facts (`memory/{char}/{uid}/relationship_facts.yaml`) -> Unified Facts (`migrated_facts`) + `migration_archive`
- quote_notebook (`quote_notebook/records.sqlite3`) -> generic Character Space (`studio_spaces` `quote_collection` template)
- document_notes (legacy `self_db` `document_annotations` or unhashed notes) -> `character_document_library`

This script must remain offline-only and must NOT be imported by runtime request
paths (`core/`, `admin/`, `channels/`, `main.py`).  All reads from legacy stores
are strictly read-only; `--apply` is required to write to target owners.
"""
from __future__ import annotations

import argparse
from contextlib import closing
import hashlib
import json
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import character_document_library as library  # noqa: E402
from core import character_self_db as self_db  # noqa: E402
from core import studio_spaces  # noqa: E402
from core.backup_state import (  # noqa: E402
    BackupError,
    PROTECTION_MODE_PROTECTED_VOLUME,
    create_snapshot,
    verify_snapshot,
)
from core.document_reading import revision as doc_revision  # noqa: E402
from core.memory import unified_facts  # noqa: E402
from core.sandbox import get_paths  # noqa: E402


class MigrationError(RuntimeError):
    """Explicit failure during domain migration source read, preflight, or verification."""

    def __init__(self, message: str, *, code: str = "migration_error"):
        super().__init__(message)
        self.code = code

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
QUOTE_SPACE_NAME = "收藏原话"
QUOTE_TEMPLATE = "quote_collection"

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
_CHUNK_SIZE = 3900


def _hash(payload: Any) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _scope_id_hash(uid: str) -> str:
    return hashlib.sha256(str(uid).encode("utf-8")).hexdigest()[:12]


def migration_key(source_module: str, source_record_id: str) -> str:
    return f"{source_module}:{source_record_id}"


def _read_sqlite_rows(path: Path, table: str) -> list[dict]:
    if not path.exists():
        return []
    try:
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            quick = db.execute("PRAGMA quick_check(1)").fetchone()
            if not quick or str(quick[0]).lower() != "ok":
                raise MigrationError(f"sqlite_corrupt:{path.name}", code="sqlite_corrupt")
            exists = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (table,),
            ).fetchone()
            if not exists:
                return []
            return [dict(r) for r in db.execute(f'SELECT * FROM "{table}"')]
    except MigrationError:
        raise
    except (sqlite3.Error, OSError) as exc:
        raise MigrationError(
            f"sqlite_read_failed:{path.name}:{type(exc).__name__}",
            code="sqlite_read_failed",
        ) from exc


def _all_self_db_rows(table: str, uid: str, char_id: str) -> list[dict]:
    path = get_paths().character_self_db(uid, char_id=char_id)
    if not path.exists():
        return []
    return _read_sqlite_rows(path, table)


def _reassemble_chunks(row: dict, chunks: list[dict], key_field: str = "migration_key") -> dict:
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
    key = row.get(key_field)
    mine = [c for c in chunks if c.get("chunk_key") == key]
    for field in fields:
        parts = sorted((c for c in mine if c.get("field") == field), key=lambda c: c.get("part") or 0)
        row[field] = "".join(str(c.get("chunk") or "") for c in parts)
    return row


def discover_scopes() -> list[tuple[str, str]]:
    """Discover all (uid, char_id) scopes with legacy or migration state."""
    paths = get_paths()
    scopes: set[tuple[str, str]] = set()
    for row in _read_sqlite_rows(paths.food_memory_db(), "events"):
        if row.get("uid") and row.get("char_id"):
            scopes.add((str(row["uid"]), str(row["char_id"])))
    for row in _read_sqlite_rows(paths.quote_notebook_db(), "quotes"):
        if row.get("uid") and row.get("char_id"):
            scopes.add((str(row["uid"]), str(row["char_id"])))
    runtime_root = paths.food_memory_db().parent.parent
    mem_root = runtime_root / "memory"
    if mem_root.exists():
        for f in mem_root.rglob("relationship_facts.yaml"):
            rel = f.relative_to(mem_root).parts
            if len(rel) >= 3:
                scopes.add((str(rel[1]), str(rel[0])))
    lib_root = runtime_root / "character_library"
    if lib_root.exists():
        for f in lib_root.rglob("index.json"):
            rel = f.relative_to(lib_root).parts
            if len(rel) >= 3:
                scopes.add((str(rel[1]), str(rel[0])))
    sdb_root = runtime_root / "self_db"
    if sdb_root.exists():
        for f in sdb_root.rglob("*.sqlite3"):
            rel = f.relative_to(sdb_root).parts
            if len(rel) >= 2:
                scopes.add((str(Path(rel[1]).stem), str(rel[0])))
    return sorted(scopes, key=lambda pair: (pair[1], _scope_id_hash(pair[0])))


def _load_legacy_relationship_yaml(uid: str, char_id: str) -> list[dict]:
    paths = get_paths()
    yaml_path = paths.user_memory_root(uid, char_id=char_id) / "relationship_facts.yaml"
    if not yaml_path.exists():
        return []
    try:
        raw_text = yaml_path.read_text(encoding="utf-8")
        data = yaml.safe_load(raw_text)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise MigrationError(
            f"yaml_read_failed:{yaml_path.name}:{type(exc).__name__}",
            code="yaml_read_failed",
        ) from exc
    if data is None:
        return []
    if not isinstance(data, list):
        raise MigrationError(
            f"yaml_invalid_root:{yaml_path.name}",
            code="yaml_invalid_root",
        )
    return [item for item in data if isinstance(item, dict)]


def _load_precutover_relationship_snapshot(uid: str, char_id: str) -> list[dict] | None:
    chunks = _all_self_db_rows(CHUNK_TABLE, uid, char_id)
    for row in _all_self_db_rows(ARCHIVE_TABLE, uid, char_id):
        if row.get("migration_key") == "domain_current:relationship_facts":
            full = _reassemble_chunks(row, chunks)
            try:
                parsed = json.loads(full.get("payload_json") or "null")
            except ValueError as exc:
                raise MigrationError("archive_snapshot_corrupt", code="archive_snapshot_corrupt") from exc
            if isinstance(parsed, list):
                return [item for item in parsed if isinstance(item, dict)]
            raise MigrationError("archive_snapshot_corrupt", code="archive_snapshot_corrupt")
    return None


def _load_document_library_rows(uid: str, char_id: str) -> list[dict]:
    path = get_paths().character_document_index(uid, char_id=char_id)
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise MigrationError(
            f"library_index_read_failed:{path.name}:{type(exc).__name__}",
            code="library_index_read_failed",
        ) from exc
    if not isinstance(data, list):
        raise MigrationError(
            f"library_index_invalid_root:{path.name}",
            code="library_index_invalid_root",
        )
    return [row for row in data if isinstance(row, dict)]


def export_food(uid: str, char_id: str) -> list[dict]:
    rows = _read_sqlite_rows(get_paths().food_memory_db(), "events")
    out = []
    for row in rows:
        if str(row.get("uid")) != str(uid) or row.get("char_id") != char_id:
            continue
        out.append({
            "source_module": SOURCE_FOOD,
            "source_record_id": str(row.get("event_id") or ""),
            "payload": row,
        })
    return out


def export_relationship(uid: str, char_id: str) -> list[dict]:
    entries = _load_precutover_relationship_snapshot(uid, char_id)
    if entries is None:
        entries = _load_legacy_relationship_yaml(uid, char_id)
    out = []
    for entry in entries:
        record_id = _hash(entry)[:20]
        out.append({
            "source_module": SOURCE_RELATIONSHIP,
            "source_record_id": record_id,
            "payload": {**entry, "char_id": char_id},
        })
    return out


def export_quotes(uid: str, char_id: str) -> list[dict]:
    paths = get_paths()
    records: dict[str, dict] = {}
    changes_by_quote: dict[str, list[dict]] = {}
    for ch in _read_sqlite_rows(paths.quote_notebook_db(), "note_changes"):
        if str(ch.get("uid")) == str(uid) and ch.get("char_id") == char_id:
            qid = str(ch.get("quote_id") or "")
            changes_by_quote.setdefault(qid, []).append({"ts": ch.get("ts"), "note": ch.get("note")})
    for row in _read_sqlite_rows(paths.quote_notebook_db(), "quotes"):
        if str(row.get("uid")) != str(uid) or row.get("char_id") != char_id:
            continue
        qid = str(row.get("quote_id") or "")
        payload = dict(row)
        payload["note_changes"] = sorted(changes_by_quote.get(qid, []), key=lambda item: float(item.get("ts") or 0))[-10:]
        records[qid] = {"source_module": SOURCE_QUOTE, "source_record_id": qid, "payload": payload}

    # Include any pre-closure rows written to self_db QUOTE_TABLE
    chunks = _all_self_db_rows(CHUNK_TABLE, uid, char_id)
    for row in _all_self_db_rows(QUOTE_TABLE, uid, char_id):
        full = _reassemble_chunks(row, chunks)
        qid = str(full.get("source_record_id") or "").strip()
        if not qid and str(full.get("migration_key") or "").startswith(f"{SOURCE_QUOTE}:"):
            qid = str(full["migration_key"]).split(":", 1)[1]
        if not qid:
            continue
        try:
            rel = json.loads(full.get("related_json") or "[]")
        except ValueError:
            rel = []
        if isinstance(rel, dict) and rel.get("_deleted"):
            records.pop(qid, None)
            continue
        related_memories = rel.get("related_memories", []) if isinstance(rel, dict) else (rel if isinstance(rel, list) else [])
        note_changes = rel.get("note_changes", []) if isinstance(rel, dict) else []
        note_updated_at = rel.get("note_updated_at", full.get("saved_at")) if isinstance(rel, dict) else full.get("saved_at")
        is_native = isinstance(rel, dict) and bool(rel.get("_native"))
        if qid not in records or is_native:
            records[qid] = {
                "source_module": SOURCE_QUOTE,
                "source_record_id": qid,
                "payload": {
                    "uid": str(uid), "char_id": char_id, "quote_id": qid,
                    "message_id": full.get("message_id"), "author": full.get("author"),
                    "message_ts": full.get("message_ts"), "saved_at": full.get("saved_at"),
                    "text": full.get("text"), "note": full.get("note"),
                    "note_updated_at": note_updated_at,
                    "related_json": json.dumps(related_memories, ensure_ascii=False),
                    "related_memories": related_memories,
                    "note_changes": note_changes,
                },
            }
    return list(records.values())


def export_document_notes(uid: str, char_id: str) -> list[dict]:
    out = []
    # Check any pre-closure rows in self_db DOC_TABLE
    self_db_by_key: dict[str, dict] = {}
    for row in _all_self_db_rows(DOC_TABLE, uid, char_id):
        key = f"{row.get('document_id')}:{row.get('note_id')}"
        try:
            meta = json.loads(row.get("doc_content_hash") or "null")
        except ValueError:
            meta = None
        parsed = dict(row)
        if isinstance(meta, dict):
            parsed["doc_content_hash"] = meta.get("hash", "")
            parsed["revision"] = int(meta.get("revision") or 0)
            parsed["updated_at"] = meta.get("updated_at")
        else:
            parsed["revision"] = int(parsed.get("revision") or 0)
        self_db_by_key[key] = parsed

    for doc_row in _load_document_library_rows(uid, char_id):
        if doc_row.get("deleted_at") or str(doc_row.get("uid")) != str(uid) or doc_row.get("char_id") != char_id:
            continue
        doc_id = str(doc_row.get("document_id") or "")
        text = str(doc_row.get("searchable_text") or "")
        text_rev = doc_revision(text)
        doc_hash = _hash(text)
        notes_by_id: dict[str, dict] = {}
        for part in (doc_row.get("overview") or {}).get("parts", []):
            nid = f"auto_{part['start']}_{part['end']}"
            notes_by_id[nid] = {
                "note_id": nid, "source": "summary_model", "revision": 0,
                "text_revision": text_rev, "start_offset": int(part["start"]),
                "end_offset": int(part["end"]), "content": str(part.get("summary") or "")[:600],
            }
        for note in (doc_row.get("notes") or []):
            if isinstance(note, dict) and note.get("note_id"):
                notes_by_id[note["note_id"]] = dict(note)
        for key, srow in self_db_by_key.items():
            if not key.startswith(doc_id + ":"):
                continue
            nid = str(srow.get("note_id") or "")
            if not nid:
                continue
            existing = notes_by_id.get(nid)
            if existing is None or int(srow.get("revision") or 0) > int(existing.get("revision") or 0):
                notes_by_id[nid] = {
                    "note_id": nid,
                    "source": srow.get("source") or "character",
                    "revision": int(srow.get("revision") or 0),
                    "text_revision": srow.get("text_revision") or text_rev,
                    "start_offset": int(srow.get("start_offset") or 0),
                    "end_offset": int(srow.get("end_offset") or 0),
                    "content": str(srow.get("content") or ""),
                    "updated_at": srow.get("updated_at"),
                }
        for note in notes_by_id.values():
            payload = {
                **note,
                "start_offset": int(note.get("start_offset") or 0),
                "end_offset": int(note.get("end_offset") or 0),
                "document_id": doc_id,
                "filename": str(doc_row.get("filename") or ""),
                "doc_content_hash": doc_hash,
            }
            out.append({
                "source_module": SOURCE_DOCUMENT,
                "source_record_id": f"{doc_id}:{note.get('note_id')}",
                "payload": payload,
            })
    return out


def export_all(uid: str, char_id: str) -> list[dict]:
    return (
        export_food(uid, char_id)
        + export_relationship(uid, char_id)
        + export_quotes(uid, char_id)
        + export_document_notes(uid, char_id)
    )


def classify(record: dict) -> tuple[str, dict]:
    module = record["source_module"]
    payload = record["payload"]
    key = migration_key(module, record["source_record_id"])
    if module == SOURCE_FOOD:
        kind, value = payload.get("kind"), payload.get("value")
        if kind in ("taste", "rating") and value in ("like", "dislike"):
            fact = unified_facts.normalize_fact(
                subject=f"food:{payload.get('name', '')}",
                predicate=kind,
                value=value,
                category="dietary_constraint",
                status="confirmed",
                scope="user",
                source_message_ids=[payload.get("message_id", "")],
                source_type="legacy_migration",
                confidence=1.0,
                effective_from=payload.get("ts"),
                last_verified_at=payload.get("ts"),
                sensitivity="personal",
                char_id=payload.get("char_id", ""),
            )
            return FACTS_TABLE, {
                "fact": fact, "migration_key": key,
                "source_ref": str(payload.get("message_id") or ""),
            }
        if kind in ("ate", "temporary"):
            return FOOD_HISTORY_TABLE, {"row": payload, "migration_key": key}
        return ARCHIVE_TABLE, {"reason": "food_unclassifiable", "payload": payload, "migration_key": key}
    if module == SOURCE_RELATIONSHIP:
        status = str(payload.get("status") or "")
        if status == "confirmed" and payload.get("enabled", True) is not False:
            fact = unified_facts.normalize_fact(
                subject="user",
                predicate="relationship_fact:" + record["source_record_id"],
                value=str(payload.get("content") or ""),
                category="relationship",
                status="confirmed",
                scope="user",
                source_message_ids=[],
                source_type="legacy_migration",
                confidence=float(payload.get("confidence") or 1.0),
                sensitivity="personal",
                char_id=payload.get("char_id", ""),
            )
            return FACTS_TABLE, {
                "fact": fact, "migration_key": key,
                "source_ref": str(payload.get("source") or ""),
            }
        reason = (
            "relationship_pending_not_fact"
            if status == "pending"
            else "relationship_not_prompt_eligible"
        )
        return ARCHIVE_TABLE, {"reason": reason, "payload": payload, "migration_key": key}
    if module == SOURCE_QUOTE:
        if not payload.get("message_id") or not payload.get("text"):
            return ARCHIVE_TABLE, {"reason": "quote_missing_source", "payload": payload, "migration_key": key}
        return "studio_spaces:quote_collection", {"row": payload, "migration_key": key}
    if module == SOURCE_DOCUMENT:
        return "character_document_library:notes", {"row": payload, "migration_key": key}
    return ARCHIVE_TABLE, {"reason": "unknown_module", "payload": payload, "migration_key": key}


def _plan(uid: str, char_id: str) -> list[tuple[dict, str, dict]]:
    return [(rec, *classify(rec)) for rec in export_all(uid, char_id)]


def _stats(uid: str, char_id: str, plan: list[tuple[dict, str, dict]], *, written: dict | None = None) -> dict:
    stats: dict[str, dict[str, int]] = {}
    for record, target, _data in plan:
        bucket = stats.setdefault(record["source_module"], {
            "exported": 0, "facts": 0, "space_records": 0, "document_notes": 0,
            "archived": 0, "duplicates_skipped": 0,
        })
        bucket["exported"] += 1
        if target == FACTS_TABLE:
            bucket["facts"] += 1
        elif target == ARCHIVE_TABLE:
            bucket["archived"] += 1
        elif target == "character_document_library:notes":
            bucket["document_notes"] += 1
        else:
            bucket["space_records"] += 1
    if written:
        for module, dups in written.get("duplicates", {}).items():
            if module in stats:
                stats[module]["duplicates_skipped"] = dups
    totals = {
        k: sum(b[k] for b in stats.values())
        for k in ("exported", "facts", "space_records", "document_notes", "archived", "duplicates_skipped")
    }
    return {
        "scope": {"uid_hash": _scope_id_hash(uid), "char_id": char_id},
        "modules": stats,
        "totals": totals,
    }


def _ensure_self_db_table(table: str, uid: str, char_id: str) -> None:
    result = json.loads(self_db.db_create_table(
        table, _TABLE_COLUMNS[table], "P1-E domain migration", user_id=uid, char_id=char_id,
    ))
    if not result.get("ok") and result.get("code") != "table_exists":
        raise RuntimeError(f"ensure_table {table}: {result.get('code')}")


def _physical_self_db_row(table: str, data: dict, now: float) -> dict:
    key = data["migration_key"]
    if table == FACTS_TABLE:
        fact = data["fact"]
        return {
            "migration_key": key, "fact_id": fact["fact_id"],
            "subject": fact["subject"], "predicate": fact["predicate"],
            "value_text": json.dumps({"_fact_record": fact}, ensure_ascii=False),
            "status": fact["status"], "category": fact["category"],
            "sensitivity": fact["sensitivity"],
            "source_module": "", "source_record_id": "",
            "source_ref": data.get("source_ref", ""),
            "content_hash": _hash(fact), "migrated_at": now,
        }
    if table == FOOD_HISTORY_TABLE:
        row = data["row"]
        return {
            "migration_key": key, "source_record_id": "",
            "message_id": str(row.get("message_id") or ""),
            "ts": float(row.get("ts") or 0), "name": str(row.get("name") or ""),
            "kind": str(row.get("kind") or ""), "value": str(row.get("value") or ""),
            "quote": str(row.get("quote") or ""),
            "content_hash": _hash(row), "migrated_at": now,
        }
    payload = data["payload"]
    return {
        "migration_key": key, "source_module": "", "source_record_id": "",
        "reason": data.get("reason", ""),
        "payload_json": json.dumps(payload, ensure_ascii=False, default=str),
        "chunked": "", "content_hash": _hash(payload), "migrated_at": now,
    }


def _split_archive_chunks(key: str, row: dict) -> list[dict]:
    chunk_rows = []
    chunked = []
    val = row.get("payload_json")
    if isinstance(val, str) and len(val) > _CHUNK_SIZE:
        for i in range(0, len(val), _CHUNK_SIZE):
            chunk_rows.append({"chunk_key": key, "field": "payload_json", "part": i // _CHUNK_SIZE, "chunk": val[i:i + _CHUNK_SIZE]})
        row["payload_json"] = ""
        chunked.append("payload_json")
    if "chunked" in row:
        row["chunked"] = json.dumps(chunked)
    return chunk_rows


def _quote_space_payload(uid: str, char_id: str, row: dict, key: str) -> dict:
    related = row.get("related_memories")
    if related is None:
        try:
            parsed = json.loads(row.get("related_json") or "[]")
            related = parsed.get("related_memories", []) if isinstance(parsed, dict) else parsed
        except ValueError:
            related = []
    return {
        "kind": "structured",
        "template": QUOTE_TEMPLATE,
        "value": {
            "migration_key": key,
            "quote_id": str(row.get("quote_id") or ""),
            "message_id": str(row.get("message_id") or ""),
            "owner_id": str(uid),
            "char_id": char_id,
            "session_id": f"reality:{uid}:{char_id}",
            "author": str(row.get("author") or ""),
            "message_ts": float(row.get("message_ts") or 0),
            "saved_at": float(row.get("saved_at") or 0),
            "text": str(row.get("text") or ""),
            "note": str(row.get("note") or ""),
            "note_updated_at": float(row.get("note_updated_at") or row.get("saved_at") or 0),
            "note_changes": list(row.get("note_changes") or []),
            "related_memories": list(related or []),
            "content_hash": _hash(row),
            "source_origin": "legacy_migration_snapshot",
            "source_verified": False,
        },
    }


def _preflight_and_backup(installation: Path, output: Path) -> dict[str, Any]:
    created = create_snapshot(installation, output, protection_mode=PROTECTION_MODE_PROTECTED_VOLUME)
    verified = verify_snapshot(output)
    if not verified.get("ok"):
        raise BackupError("backup_verify_failed", "migration backup verification failed")
    checksum = (output / "manifest.sha256").read_text(encoding="ascii").strip()
    if len(checksum) != 64:
        raise BackupError("backup_verify_failed", "migration backup checksum is invalid")
    return {
        "backup_id": created["backup_id"],
        "file_count": created["file_count"],
        "verified": True,
        "manifest_sha256": checksum,
        "protection_mode": created["protection_mode"],
    }


def _fact_row_matches_expected(row: dict, expected_fact: dict) -> bool:
    try:
        raw_val = json.loads(row.get("value_text") or "null")
    except ValueError:
        return False
    if isinstance(raw_val, dict) and isinstance(raw_val.get("_fact_record"), dict):
        stored_fact = raw_val["_fact_record"]
        return (
            row.get("content_hash") == _hash(expected_fact)
            and row.get("fact_id") == expected_fact.get("fact_id")
            and row.get("subject") == expected_fact.get("subject")
            and row.get("predicate") == expected_fact.get("predicate")
            and row.get("status") == expected_fact.get("status")
            and row.get("category") == expected_fact.get("category")
            and row.get("sensitivity") == expected_fact.get("sensitivity")
            and stored_fact == expected_fact
        )
    return _matches_legacy_fact_row(row, expected_fact)


def _food_row_matches_expected(row: dict, expected_row: dict) -> bool:
    return (
        row.get("content_hash") == _hash(expected_row)
        and str(row.get("message_id") or "") == str(expected_row.get("message_id") or "")
        and float(row.get("ts") or 0) == float(expected_row.get("ts") or 0)
        and str(row.get("name") or "") == str(expected_row.get("name") or "")
        and str(row.get("kind") or "") == str(expected_row.get("kind") or "")
        and str(row.get("value") or "") == str(expected_row.get("value") or "")
        and str(row.get("quote") or "") == str(expected_row.get("quote") or "")
    )


def _strip_runtime_related_fields(entries: Any) -> list[dict]:
    out = []
    for entry in (entries or []):
        if isinstance(entry, dict):
            cleaned = {k: v for k, v in entry.items() if k not in {"source_available", "source_verified"}}
            out.append(cleaned)
        else:
            out.append(entry)
    return out


def _quote_value_matches_expected(val: dict, expected_row: dict) -> bool:
    related_expected = expected_row.get("related_memories")
    if related_expected is None:
        try:
            parsed = json.loads(expected_row.get("related_json") or "[]")
            related_expected = parsed.get("related_memories", []) if isinstance(parsed, dict) else parsed
        except ValueError:
            related_expected = []
    return (
        val.get("content_hash") == _hash(expected_row)
        and str(val.get("message_id") or "") == str(expected_row.get("message_id") or "")
        and str(val.get("author") or "") == str(expected_row.get("author") or "")
        and float(val.get("message_ts") or 0) == float(expected_row.get("message_ts") or 0)
        and str(val.get("text") or "") == str(expected_row.get("text") or "")
        and str(val.get("note") or "") == str(expected_row.get("note") or "")
        and list(val.get("note_changes") or []) == list(expected_row.get("note_changes") or [])
        and _strip_runtime_related_fields(val.get("related_memories")) == _strip_runtime_related_fields(related_expected)
    )


def _doc_note_matches_expected(existing: dict, expected: dict) -> bool:
    return (
        str(existing.get("content") or "") == str(expected.get("content") or "")
        and int(existing.get("start_offset") or 0) == int(expected.get("start_offset") or 0)
        and int(existing.get("end_offset") or 0) == int(expected.get("end_offset") or 0)
        and str(existing.get("source") or "character") == str(expected.get("source") or "character")
        and str(existing.get("text_revision") or "") == str(expected.get("text_revision") or "")
        and str(existing.get("doc_content_hash") or "") == str(expected.get("doc_content_hash") or "")
        and int(existing.get("revision") or 0) == int(expected.get("revision") or 0)
    )


def dry_run(uid: str, char_id: str) -> dict:
    """Export + classify only; writes nothing anywhere."""
    plan = _plan(uid, char_id)
    report = _stats(uid, char_id, plan)
    report["records"] = [
        {
            "source_module": rec["source_module"],
            "source_record_id": rec["source_record_id"],
            "target": target,
            "content_hash": _hash(data.get("fact") or data.get("payload") or data.get("row")),
        }
        for rec, target, data in plan
    ]
    return report


def run_migration(
    uid: str,
    char_id: str,
    *,
    backup_output: Path | None = None,
    installation_root: Path | None = None,
) -> dict:
    """Apply idempotent, non-destructive migration onto formal owners for one scope."""
    plan = _plan(uid, char_id)
    backup_info: dict[str, Any] | None = None
    if backup_output is not None:
        backup_info = _preflight_and_backup(installation_root or ROOT, backup_output)
    now = time.time()
    duplicates: dict[str, int] = {}
    conflicts: list[dict[str, str]] = []

    self_db_items = [(r, t, d) for r, t, d in plan if t in _TABLE_COLUMNS]
    quote_items = [(r, t, d) for r, t, d in plan if t == "studio_spaces:quote_collection"]
    doc_items = [(r, t, d) for r, t, d in plan if t == "character_document_library:notes"]

    # 1. Self DB items (Unified Facts, Food History, Migration Archive)
    if self_db_items:
        for table in _TABLE_COLUMNS:
            _ensure_self_db_table(table, uid, char_id)

        def commit(conn, principal):
            existing_chunks = [
                dict(c) for c in conn.execute(
                    f'SELECT chunk_key, field, part, chunk FROM "{CHUNK_TABLE}"'
                ).fetchall()
            ]
            for record, table, data in self_db_items:
                key = data["migration_key"]
                row = _physical_self_db_row(table, data, now)
                cols = {c["name"] for c in _TABLE_COLUMNS[table]}
                for col in ("source_module", "source_record_id"):
                    if col in cols:
                        row[col] = record[col]
                chunks = _split_archive_chunks(key, row) if table == ARCHIVE_TABLE else []
                prior = conn.execute(f'SELECT * FROM "{table}" WHERE migration_key=?', (key,)).fetchone()
                if prior is not None:
                    prior_dict = dict(prior)
                    mod = record["source_module"]
                    repair_incomplete = False
                    if table == FACTS_TABLE:
                        matches = _fact_row_matches_expected(prior_dict, data["fact"])
                    elif table == FOOD_HISTORY_TABLE:
                        matches = _food_row_matches_expected(prior_dict, data["row"])
                    else:
                        full_prior = _reassemble_chunks(prior_dict, existing_chunks)
                        try:
                            logical_now = json.loads(full_prior.get("payload_json") or "null")
                        except ValueError:
                            logical_now = None
                        if prior_dict.get("content_hash") == row["content_hash"]:
                            if _hash(logical_now) == row["content_hash"]:
                                matches = True
                            else:
                                matches = False
                                repair_incomplete = True
                        else:
                            matches = False
                    if matches:
                        duplicates[mod] = duplicates.get(mod, 0) + 1
                        continue
                    if not repair_incomplete:
                        conflicts.append({
                            "migration_key": key,
                            "target": table,
                            "reason": "target_modified_conflict",
                            "source_hash": str(row.get("content_hash") or ""),
                            "target_hash": str(prior_dict.get("content_hash") or ""),
                        })
                        continue
                    conn.execute(f'DELETE FROM "{table}" WHERE migration_key=?', (key,))
                conn.execute(f'DELETE FROM "{CHUNK_TABLE}" WHERE chunk_key=?', (key,))
                for target, values in [(table, row)] + [(CHUNK_TABLE, c) for c in chunks]:
                    names = list(values)
                    c_sql = ",".join(f'"{n}"' for n in names)
                    marks = ",".join("?" for _ in names)
                    conn.execute(f'INSERT INTO "{target}" ({c_sql}) VALUES ({marks})', [values[n] for n in names])
            return {"result": "migrated", "row_count": len(self_db_items)}

        res = json.loads(self_db._execute(uid, char_id, "db_insert", FACTS_TABLE, "tool", commit, write=True))
        if not res.get("ok"):
            raise RuntimeError("migration_transaction_failed:" + str(res.get("code")))

    # 2. Quote Notebook -> Studio Spaces (generic character space template)
    if quote_items:
        spaces = studio_spaces.list_spaces(user_id=uid, char_id=char_id)
        existing_by_key: dict[str, tuple[dict, dict]] = {}
        target_space: dict | None = None
        for s in spaces:
            full_s = studio_spaces.get_space(s["id"], user_id=uid, char_id=char_id)
            if full_s.get("name") == QUOTE_SPACE_NAME and target_space is None:
                target_space = full_s
            for item in full_s.get("items") or []:
                d = item.get("data") or {}
                if d.get("template") == QUOTE_TEMPLATE:
                    mk = (d.get("value") or {}).get("migration_key")
                    if mk:
                        existing_by_key[mk] = (full_s, item)
        if target_space is None:
            target_space = studio_spaces.create_space(user_id=uid, char_id=char_id, name=QUOTE_SPACE_NAME, layout="list")
        for _record, _target, data in quote_items:
            key = data["migration_key"]
            payload = _quote_space_payload(uid, char_id, data["row"], key)
            title = str(data["row"].get("text") or "")[:60]
            if key in existing_by_key:
                _item_space, item = existing_by_key[key]
                existing_val = ((item.get("data") or {}).get("value") or {})
                if _quote_value_matches_expected(existing_val, data["row"]) and (item.get("title") or "") == title:
                    duplicates[SOURCE_QUOTE] = duplicates.get(SOURCE_QUOTE, 0) + 1
                else:
                    conflicts.append({
                        "migration_key": key,
                        "target": "studio_spaces:quote_collection",
                        "reason": "target_modified_conflict",
                        "source_hash": str(payload["value"].get("content_hash") or ""),
                        "target_hash": str(existing_val.get("content_hash") or ""),
                    })
            else:
                studio_spaces.add_migrated_quote_item(
                    target_space["id"], user_id=uid, char_id=char_id,
                    title=title, data=payload,
                )

    # 3. Document Notes -> character_document_library
    if doc_items:
        with library.scope_lock(uid, char_id):
            rows = _load_document_library_rows(uid, char_id)
            by_doc = {r.get("document_id"): r for r in rows if not r.get("deleted_at")}
            dirty = False
            for _record, _target, data in doc_items:
                note_row = data["row"]
                doc_id = note_row["document_id"]
                doc = by_doc.get(doc_id)
                if doc is None:
                    continue
                if note_row.get("source") == "summary_model":
                    continue
                doc_notes = list(doc.get("notes") or [])
                idx = next((i for i, n in enumerate(doc_notes) if n.get("note_id") == note_row["note_id"]), None)
                normalized = {
                    "note_id": note_row["note_id"],
                    "source": note_row.get("source") or "character",
                    "revision": int(note_row.get("revision") or 1),
                    "text_revision": note_row.get("text_revision") or doc_revision(str(doc.get("searchable_text") or "")),
                    "start_offset": int(note_row.get("start_offset") or 0),
                    "end_offset": int(note_row.get("end_offset") or 0),
                    "content": str(note_row.get("content") or ""),
                    "updated_at": note_row.get("updated_at") or library._now(),
                    "doc_content_hash": note_row.get("doc_content_hash") or _hash(str(doc.get("searchable_text") or "")),
                }
                if idx is not None:
                    if _doc_note_matches_expected(doc_notes[idx], normalized):
                        duplicates[SOURCE_DOCUMENT] = duplicates.get(SOURCE_DOCUMENT, 0) + 1
                    else:
                        conflicts.append({
                            "migration_key": data["migration_key"],
                            "target": "character_document_library:notes",
                            "reason": "target_modified_conflict",
                            "source_hash": str(normalized.get("doc_content_hash") or ""),
                            "target_hash": str(doc_notes[idx].get("doc_content_hash") or ""),
                        })
                else:
                    doc_notes.append(normalized)
                    doc["notes"] = doc_notes
                    dirty = True
            if dirty and not library._write(uid, char_id, rows):
                raise RuntimeError("document_library_migration_write_failed")

    out = _stats(uid, char_id, plan, written={"duplicates": duplicates})
    out["conflicts"] = conflicts
    if backup_info is not None:
        out["backup"] = backup_info
    out["verification"] = verify(uid, char_id, plan=plan)
    return out


def _matches_legacy_fact_row(row: dict, expected_fact: dict) -> bool:
    try:
        raw_val = json.loads(row.get("value_text") or "null")
    except ValueError:
        return False
    if isinstance(raw_val, dict) and "_fact_record" in raw_val:
        return False
    if (
        raw_val != expected_fact.get("value")
        or row.get("subject") != expected_fact.get("subject")
        or row.get("status") != expected_fact.get("status")
        or row.get("category") != expected_fact.get("category")
    ):
        return False
    pred = str(row.get("predicate") or "")
    if pred != expected_fact.get("predicate") and not (
        str(expected_fact.get("predicate") or "").startswith(f"{pred}:")
    ):
        return False
    rebuilt_kwargs = {k: v for k, v in expected_fact.items() if k != "fact_id"}
    rebuilt_kwargs["predicate"] = pred
    rebuilt = unified_facts.normalize_fact(**rebuilt_kwargs)
    return (
        rebuilt.get("fact_id") == row.get("fact_id")
        and _hash(rebuilt) == row.get("content_hash")
    )


def verify(uid: str, char_id: str, *, plan: list[tuple[dict, str, dict]] | None = None) -> dict:
    plan = _plan(uid, char_id) if plan is None else plan
    missing, duplicates, hash_mismatch = [], [], []
    rows_by_table: dict[str, dict[str, dict]] = {}
    space_quotes: dict[str, dict] | None = None
    doc_notes_by_key: dict[str, dict] | None = None
    chunks: list[dict] | None = None

    for record, target, data in plan:
        key = data["migration_key"]
        if target in _TABLE_COLUMNS:
            if target not in rows_by_table:
                rows_by_table[target] = {r.get("migration_key"): r for r in _all_self_db_rows(target, uid, char_id)}
            row = rows_by_table[target].get(key)
            if row is None:
                missing.append(key)
                continue
            if target == ARCHIVE_TABLE:
                if chunks is None:
                    chunks = _all_self_db_rows(CHUNK_TABLE, uid, char_id)
                row = _reassemble_chunks(row, chunks)
                try:
                    logical_now = json.loads(row.get("payload_json") or "null")
                except ValueError:
                    logical_now = None
                if _hash(logical_now) != row.get("content_hash") or _hash(data["payload"]) != row.get("content_hash"):
                    hash_mismatch.append(key)
            elif target == FACTS_TABLE:
                if not _fact_row_matches_expected(row, data["fact"]):
                    hash_mismatch.append(key)
            elif target == FOOD_HISTORY_TABLE:
                if not _food_row_matches_expected(row, data["row"]):
                    hash_mismatch.append(key)
        elif target == "studio_spaces:quote_collection":
            if space_quotes is None:
                space_quotes = {}
                for s in studio_spaces.list_spaces(user_id=uid, char_id=char_id):
                    full_s = studio_spaces.get_space(s["id"], user_id=uid, char_id=char_id)
                    for item in full_s.get("items") or []:
                        d = item.get("data") or {}
                        if d.get("template") == QUOTE_TEMPLATE:
                            val = d.get("value") or {}
                            mk = val.get("migration_key")
                            if mk:
                                if mk in space_quotes:
                                    duplicates.append(mk)
                                space_quotes[mk] = val
            val = space_quotes.get(key)
            if val is None:
                missing.append(key)
                continue
            if not _quote_value_matches_expected(val, data["row"]):
                hash_mismatch.append(key)
        elif target == "character_document_library:notes":
            if doc_notes_by_key is None:
                doc_notes_by_key = {}
                for doc_row in _load_document_library_rows(uid, char_id):
                    if doc_row.get("deleted_at") or doc_row.get("uid") != uid or doc_row.get("char_id") != char_id:
                        continue
                    doc_id = str(doc_row.get("document_id") or "")
                    text_rev = doc_revision(str(doc_row.get("searchable_text") or ""))
                    doc_hash = _hash(str(doc_row.get("searchable_text") or ""))
                    for part in (doc_row.get("overview") or {}).get("parts", []):
                        nid = f"auto_{part['start']}_{part['end']}"
                        doc_notes_by_key[migration_key(SOURCE_DOCUMENT, f"{doc_id}:{nid}")] = {
                            "content": str(part.get("summary") or "")[:600],
                            "source": "summary_model",
                            "revision": 0,
                            "start_offset": int(part["start"]),
                            "end_offset": int(part["end"]),
                            "doc_content_hash": doc_hash,
                            "text_revision": text_rev,
                        }
                    for note in (doc_row.get("notes") or []):
                        if isinstance(note, dict) and note.get("note_id"):
                            doc_notes_by_key[migration_key(SOURCE_DOCUMENT, f"{doc_id}:{note['note_id']}")] = {
                                **note,
                                "doc_content_hash": note.get("doc_content_hash") or doc_hash,
                                "text_revision": note.get("text_revision") or text_rev,
                            }
            stored = doc_notes_by_key.get(key)
            if stored is None:
                missing.append(key)
                continue
            expected = data["row"]
            if not _doc_note_matches_expected(stored, expected):
                hash_mismatch.append(key)

    for table in rows_by_table:
        keys = [r.get("migration_key") for r in _all_self_db_rows(table, uid, char_id)]
        for key in set(keys):
            if keys.count(key) > 1:
                duplicates.append(key)

    return {
        "ok": not missing and not duplicates and not hash_mismatch,
        "checked": len(plan),
        "missing": missing,
        "duplicates": sorted(set(duplicates)),
        "hash_mismatch": hash_mismatch,
        "conflicts": sorted(set(hash_mismatch)),
    }


def inventory() -> list[dict]:
    scopes = discover_scopes()
    return [dry_run(uid, char_id) for uid, char_id in scopes]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--inventory", action="store_true", help="Read-only scope inventory and dry-run totals")
    mode.add_argument("--dry-run", action="store_true", help="Read-only dry-run (default)")
    mode.add_argument("--apply", action="store_true", help="Execute migration for one explicit --uid and --char-id after verified backup")
    mode.add_argument("--verify", action="store_true", help="Verify migrated targets against read-only sources")
    parser.add_argument("--uid", default="", help="Owner UID (required for --apply)")
    parser.add_argument("--char-id", default="", help="Character ID (required for --apply)")
    parser.add_argument("--backup-output", type=Path, default=None, help="New protected-volume backup directory (required with --apply)")
    args = parser.parse_args(argv)

    if args.apply:
        if not args.uid or not args.char_id:
            parser.error("--apply requires both --uid and --char-id")
        if args.backup_output is None:
            parser.error("--apply requires --backup-output")
        try:
            out = run_migration(args.uid, args.char_id, backup_output=args.backup_output, installation_root=ROOT)
        except (BackupError, MigrationError, RuntimeError, ValueError) as exc:
            print(json.dumps({"ok": False, "error": getattr(exc, "code", type(exc).__name__)}, ensure_ascii=False), file=sys.stderr)
            return 2
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if out["verification"]["ok"] and not out.get("conflicts") else 1

    try:
        if args.verify:
            targets = [(args.uid, args.char_id)] if args.uid and args.char_id else discover_scopes()
            out = [{"scope": {"uid_hash": _scope_id_hash(u), "char_id": c}, "verification": verify(u, c)} for u, c in targets]
            print(json.dumps(out, ensure_ascii=False, indent=2))
            return 0 if all(item["verification"]["ok"] for item in out) else 1

        if args.uid and args.char_id:
            out = dry_run(args.uid, args.char_id)
        else:
            out = inventory()
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    except (MigrationError, RuntimeError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": getattr(exc, "code", type(exc).__name__)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
