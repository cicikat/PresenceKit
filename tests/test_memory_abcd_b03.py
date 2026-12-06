"""ABCD batch 03 + P1-E: domain migration & retirement acceptance.

Covers work order §9 / §12 / §16 / §23 / §26:
- legacy food / relationship / quote / document data migrates onto
  formal owners (unified facts, character self DB, studio_spaces,
  and character_document_library);
- migration is idempotent (source_module + source_record_id keys),
  verifiable (counts + content hashes), and classifies conservatively
  (pending / rejected / unclassifiable -> read-only archive, never a
  confirmed fact);
- the generic self DB alone can run a pantry-style inventory flow
  with per-character isolation and recoverable table drops;
- retired runtime modules, routes, model categories, and dedicated
  domain tools stay completely retired.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import sqlite3

import yaml

from core import character_document_library as library
from core import character_self_db as self_db
from core import studio_spaces
from core.sandbox import get_paths
from scripts import migrate_domain_stores as dm
from tests.fixtures.public_assets import TEST_CHAR_ID

UID = "owner-b03"
CHAR = TEST_CHAR_ID


def _seed_food():
    path = get_paths().food_memory_db()
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS events (
                uid TEXT, char_id TEXT, event_id TEXT, message_id TEXT, ts REAL,
                name TEXT, kind TEXT, value TEXT, quote TEXT, meal_key TEXT DEFAULT '',
                PRIMARY KEY(uid, char_id, event_id)
            );
        """)
        rows = [
            (UID, CHAR, "fe-1", "m1", 1000.0, "水饺", "rating", "like", "我喜欢水饺", ""),
            (UID, CHAR, "fe-2", "m1", 1000.0, "水饺", "ate", "confirmed", "午餐吃了水饺", "1970-01-01:午餐"),
            (UID, CHAR, "fe-3", "m2", 2000.0, "辣", "taste", "dislike", "我不喜欢辣", ""),
        ]
        db.executemany("INSERT OR REPLACE INTO events VALUES(?,?,?,?,?,?,?,?,?,?)", rows)


def _seed_relationship():
    path = get_paths().user_memory_root(UID, char_id=CHAR) / "relationship_facts.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    facts = [
        {"keywords": ["主人"], "content": "用户习惯称呼角色为「主人」。",
         "enabled": True, "status": "confirmed", "confidence": 0.9,
         "source": "manual", "first_seen": "2026-05-21",
         "last_seen": "2026-06-20", "hit_count": 10, "insertion_order": 60},
        {"keywords": ["哥哥"], "content": "建议：用户可能称呼角色为「哥哥」。",
         "enabled": False, "status": "pending", "confidence": 0.5,
         "source": "event_log:哥哥×20/30天", "first_seen": "2026-06-01",
         "last_seen": "2026-06-20", "hit_count": 20, "insertion_order": 60},
        {"keywords": ["旧称呼"], "content": "已拒绝的称呼建议。",
         "enabled": False, "status": "archived", "confidence": 0.4,
         "source": "event_log:旧称呼×16/30天", "first_seen": "2026-05-01",
         "last_seen": "2026-05-20", "hit_count": 16, "insertion_order": 60},
    ]
    path.write_text(yaml.safe_dump(facts, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return path


def _seed_quote(sandbox, long_text: bool = False):
    from core.memory import event_store
    from core.memory.scope import MemoryScope
    text = "原话内容" * (1500 if long_text else 1)
    scope = MemoryScope.reality_scope(UID, CHAR)
    event_store.append_event(scope, dict(
        event_id="b03:user", turn_id="b03", actor="user",
        kind="user_message", occurred_at=1700000000,
        visible_text=text, source="user_chat"))
    quote_id = hashlib.sha256(b"b03:user").hexdigest()[:24]
    path = get_paths().quote_notebook_db()
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS quotes(
                uid TEXT, char_id TEXT, quote_id TEXT, message_id TEXT, author TEXT, message_ts REAL,
                saved_at REAL, text TEXT, related_json TEXT, note TEXT, note_updated_at REAL,
                PRIMARY KEY(uid, char_id, quote_id), UNIQUE(uid, char_id, message_id)
            );
            CREATE TABLE IF NOT EXISTS note_changes(uid TEXT, char_id TEXT, quote_id TEXT, ts REAL, note TEXT);
        """)
        db.execute(
            "INSERT OR REPLACE INTO quotes VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (UID, CHAR, quote_id, "b03:user", "user", 1700000000, 1700000010, text, "[]", "我的笔记", 1700000010),
        )
    return {"quote_id": quote_id, "message_id": "b03:user", "text": text}


def _seed_document(sandbox):
    text = "# 标题\n原文正文"
    doc = library.store_upload(
        uid=UID, char_id=CHAR, filename="reading.md",
        media_type="text/markdown", sha256="b" * 64,
        searchable_text=text, source="upload_file",
    )
    created = library.write_note(UID, CHAR, doc, "角色观察", 0, len(text))
    assert created["ok"]
    return doc


def test_dry_run_writes_nothing(sandbox):
    _seed_food()
    stats = dm.dry_run(UID, CHAR)
    assert stats["totals"]["exported"] == 3
    assert stats["totals"]["facts"] == 2
    assert stats["totals"]["space_records"] == 1
    assert not get_paths().character_self_db(UID, char_id=CHAR).exists()
    tables = json.loads(self_db.db_tables(user_id=UID, char_id=CHAR))
    assert tables["tables"] == []


def test_migration_is_idempotent_and_verified(sandbox):
    from core.memory import unified_facts
    _seed_food()
    _seed_relationship()
    first = dm.run_migration(UID, CHAR)
    assert first["verification"]["ok"], first["verification"]
    assert first["totals"]["facts"] == 3  # 2 food + 1 relationship
    assert first["totals"]["archived"] == 2  # pending + archived relationship
    second = dm.run_migration(UID, CHAR)
    assert second["verification"]["ok"], second["verification"]
    assert second["totals"]["duplicates_skipped"] == second["totals"]["exported"]
    facts = unified_facts._read_migrated_facts(UID, CHAR)
    assert len(facts) == 3
    assert all(f["status"] == "confirmed" for f in facts)


def test_unclassifiable_and_pending_never_become_facts(sandbox):
    from core.memory import unified_facts
    _seed_relationship()
    result = dm.run_migration(UID, CHAR)
    assert result["modules"]["relationship_facts"]["archived"] == 2
    facts = unified_facts._read_migrated_facts(UID, CHAR)
    values = [str(f["value"]) for f in facts]
    assert not any("哥哥" in v or "旧称呼" in v for v in values)


def test_quote_migration_keeps_message_ref_and_snapshot(sandbox):
    _seed_quote(sandbox, long_text=True)
    result = dm.run_migration(UID, CHAR)
    assert result["verification"]["ok"], result["verification"]
    spaces = studio_spaces.list_spaces(user_id=UID, char_id=CHAR)
    assert len(spaces) == 1
    space = studio_spaces.get_space(spaces[0]["id"], user_id=UID, char_id=CHAR)
    val = space["items"][0]["data"]["value"]
    assert val["message_id"] == "b03:user"
    assert val["text"] == "原话内容" * 1500
    assert val["note"] == "我的笔记"
    assert val["author"] == "user"
    assert val["source_available"] is True


def test_document_notes_migration_keeps_anchor_and_hash(sandbox):
    doc = _seed_document(sandbox)
    result = dm.run_migration(UID, CHAR)
    assert result["verification"]["ok"], result["verification"]
    rows = library.read_notes(UID, CHAR, doc)["notes"]
    assert len(rows) == 1
    row = rows[0]
    assert row["start_offset"] == 0 and row["end_offset"] == len("# 标题\n原文正文")
    assert row["text_revision"] and row["doc_content_hash"]
    assert row["content"] == "角色观察"


def test_migration_scope_isolation(sandbox):
    from core.memory import unified_facts
    _seed_food()
    dm.run_migration(UID, CHAR)
    other = dm.dry_run("someone-else", CHAR)
    assert other["totals"]["exported"] == 0
    assert unified_facts._read_migrated_facts("someone-else", CHAR) == []


def test_pantry_flow_on_generic_self_db(sandbox):
    kw = {"user_id": UID, "char_id": CHAR}
    cols = [{"name": "name", "type": "text"}, {"name": "quantity", "type": "number"},
            {"name": "unit", "type": "text"}, {"name": "expires_at", "type": "date"}]
    created = json.loads(self_db.db_create_table("pantry_inventory", cols, "食材库存（示例）", **kw))
    assert created["ok"]
    assert json.loads(self_db.db_insert("pantry_inventory", [
        {"name": "鸡蛋", "quantity": 12, "unit": "个", "expires_at": "2026-12-20"},
        {"name": "牛奶", "quantity": 2, "unit": "盒", "expires_at": "2026-12-10"},
    ], **kw))["rows_affected"] == 2
    assert json.loads(self_db.db_update("pantry_inventory", {"name": "鸡蛋"}, {"quantity": 9}, **kw))["rows_affected"] == 1
    rows = json.loads(self_db.db_query("pantry_inventory", {"name": "鸡蛋"}, **kw))["rows"]
    assert rows[0]["quantity"] == 9
    other = json.loads(self_db.db_query("pantry_inventory", None, user_id=UID, char_id="other-char"))
    assert other["ok"] is False
    dropped = json.loads(self_db.db_drop_table("pantry_inventory", **kw))
    assert dropped["ok"] and dropped["recoverable"] is True
    tables = json.loads(self_db.db_tables(**kw))
    assert tables["trash_count"] == 1


def test_retired_domain_modules_and_tools_absent(sandbox):
    for mod in ("core.food_memory", "core.relationship_facts", "core.quote_notebook",
                "core.document_notes", "core.memory.domain_cutover", "core.memory.domain_migration"):
        assert importlib.util.find_spec(mod) is None, mod
    from core.tools import memory_definitions
    registry: dict = {}
    memory_definitions.register_tools(registry)
    for name in ("read_food_preferences", "save_quote", "search_quotes", "read_quote", "write_quote_note"):
        assert name not in registry, name
    assert "read_document_notes" in registry and "write_document_note" in registry
