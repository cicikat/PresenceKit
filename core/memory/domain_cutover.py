"""Scoped cutover adapters using the existing character-space migration tables.

Legacy files stay untouched. A migrated scope writes only to its new carrier;
unmigrated scopes keep their original authority until an explicit migration.
"""
import json
import time
from core.memory import domain_migration as dm
from core import character_self_db as db


def active(uid, char_id):
    return any(_query(table, uid, char_id) for table in
               (dm.FACTS_TABLE, dm.QUOTE_TABLE, dm.DOC_TABLE, dm.ARCHIVE_TABLE, dm.FOOD_HISTORY_TABLE))


def _query(table, uid, char_id, where=None):
    result = json.loads(db.db_query(table, where=where, limit=1, _lossless=True, user_id=uid, char_id=char_id))
    if result.get("ok"):
        return result.get("rows", [])
    if result.get("code") == "table_not_found":
        return []
    raise RuntimeError("domain_cutover_read_failed:" + str(result.get("code")))


def put(uid, char_id, module, record_id, payload):
    if module == dm.SOURCE_QUOTE:
        meta = json.loads(payload.get("related_json") or "[]")
        if not isinstance(meta, dict):
            meta = {"related_memories": meta}
        meta["_native"] = True
        meta.setdefault("note_updated_at", payload.get("note_updated_at", payload.get("saved_at", 0)))
        payload = {name: payload.get(name) for name in (
            "quote_id", "message_id", "author", "message_ts", "saved_at", "text", "note")}
        payload.update(uid=str(uid), char_id=char_id, quote_id=record_id,
            related_json=json.dumps(meta, ensure_ascii=False), note_updated_at=meta["note_updated_at"])
    record = {"source_module": module, "source_record_id": record_id, "payload": payload}
    table, data = dm.classify(record)
    for target in (table, dm.CHUNK_TABLE):
        dm._ensure_table(target, uid, char_id)
    row = dm._physical_row(table, data, time.time())
    for name in ("source_module", "source_record_id"):
        if name in row:
            row[name] = record[name]
    chunks = dm._split_chunks(table, data["migration_key"], row)
    def body(conn, principal):
        conn.execute(f'DELETE FROM "{table}" WHERE migration_key=?', (data["migration_key"],))
        conn.execute(f'DELETE FROM "{dm.CHUNK_TABLE}" WHERE chunk_key=?', (data["migration_key"],))
        for target, values in [(table, row)] + [(dm.CHUNK_TABLE, chunk) for chunk in chunks]:
            cols = ','.join('"' + name + '"' for name in values)
            conn.execute(f'INSERT INTO "{target}" ({cols}) VALUES ({",".join("?" for _ in values)})', list(values.values()))
        return {"result": "stored", "row_count": 1}
    result = json.loads(db._execute(uid, char_id, "db_insert", table, "tool", body, write=True))
    if not result.get("ok"):
        raise RuntimeError("domain_cutover_write_failed:" + str(result.get("code")))
    if table == dm.FACTS_TABLE:
        from core.memory.provenance_log import append
        append(str(uid), char_id, artifact="unified_facts", field=record_id,
               trigger_signal="domain_cutover", source_event_ids=data["fact"].get("source_message_ids"))


def snapshot(uid, char_id, name):
    key = dm.migration_key("domain_current", name)
    for row in _query(dm.ARCHIVE_TABLE, uid, char_id, {"migration_key": key}):
        if row.get("migration_key") == key:
            return json.loads(dm._reassemble(dm.ARCHIVE_TABLE, row, uid, char_id)["payload_json"])
    return None


def save_snapshot(uid, char_id, name, value):
    put(uid, char_id, "domain_current", name, value)


def quotes(uid, char_id):
    result = []
    for row in dm._all_rows(dm.QUOTE_TABLE, uid, char_id):
        row = dm._reassemble(dm.QUOTE_TABLE, row, uid, char_id)
        related = json.loads(row.get("related_json") or "[]")
        meta = related if isinstance(related, dict) else {"related_memories": related}
        result.append({**row, **meta, "quote_id": row["source_record_id"],
                       "note_updated_at": meta.get("note_updated_at", row.get("saved_at", 0)),
                       "related_json": row.get("related_json") or "[]"})
    return result
