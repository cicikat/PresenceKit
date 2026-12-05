"""ABCD batch 03: domain migration & retirement acceptance.

Covers work order §9 / §13 / §23 / §26:
- legacy food / relationship / quote / document data migrates onto
  generic carriers (unified facts + character self DB tables);
- migration is idempotent (source_module + source_record_id keys),
  verifiable (counts + content hashes), and classifies conservatively
  (pending / rejected / unclassifiable -> read-only archive, never a
  confirmed fact);
- the generic self DB alone can run a pantry-style inventory flow
  (B1) with per-character isolation and recoverable table drops;
- retired surfaces stay retired: no food extraction pipeline, no
  food prompt layer, no relationship suggester, no food tool.
"""
from __future__ import annotations

import json

import pytest

from core import character_self_db as self_db
from core.memory import domain_migration as dm
from tests.fixtures.public_assets import TEST_CHAR_ID

UID = "owner-b03"
CHAR = TEST_CHAR_ID


def _seed_food():
    from core import food_memory as food
    job = {"message_id": "m1", "text": "我喜欢水饺，午餐吃了水饺", "ts": 1000.0}
    food.apply(UID, CHAR, job, [
        {"name": "水饺", "quote": "我喜欢水饺", "kind": "rating", "value": "like"},
        {"name": "水饺", "quote": "午餐吃了水饺", "kind": "ate", "value": "confirmed"},
    ])
    job2 = {"message_id": "m2", "text": "我不喜欢辣", "ts": 2000.0}
    food.apply(UID, CHAR, job2, [
        {"name": "辣", "quote": "我不喜欢辣", "kind": "taste", "value": "dislike"},
    ])


def _seed_relationship():
    from core import relationship_facts as rf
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
    assert rf.save(UID, facts, char_id=CHAR)


def _seed_quote(sandbox, long_text: bool = False):
    from core import quote_notebook as store
    from core.memory import event_store
    from core.memory.scope import MemoryScope
    text = "原话内容" * (1500 if long_text else 1)
    scope = MemoryScope.reality_scope(UID, CHAR)
    event_store.append_event(scope, dict(
        event_id="b03:user", turn_id="b03", actor="user",
        kind="user_message", occurred_at=1700000000,
        visible_text=text, source="user_chat"))
    return store.save(UID, CHAR, "b03:user", "我的笔记")


def _seed_document(sandbox):
    from core import character_document_library as library
    from core import document_notes as notes
    text = "# 标题\n原文正文"
    doc = library.store_upload(uid=UID, char_id=CHAR, filename="reading.md",
                               media_type="text/markdown", sha256="b" * 64,
                               searchable_text=text, source="upload_file")
    created = notes.write(UID, CHAR, doc, "角色观察", 0, len(text))
    assert created["ok"]
    return doc


def test_dry_run_writes_nothing(sandbox):
    _seed_food()
    stats = dm.dry_run(UID, CHAR)
    assert stats["totals"]["exported"] == 3
    assert stats["totals"]["facts"] == 2
    assert stats["totals"]["space_records"] == 1
    tables = json.loads(self_db.db_tables(user_id=UID, char_id=CHAR))
    assert tables["tables"] == []


def test_migration_is_idempotent_and_verified(sandbox):
    _seed_food()
    _seed_relationship()
    first = dm.run_migration(UID, CHAR)
    assert first["verification"]["ok"], first["verification"]
    assert first["totals"]["facts"] == 3  # 2 food + 1 relationship
    assert first["totals"]["archived"] == 2  # pending + archived relationship
    second = dm.run_migration(UID, CHAR)
    assert second["verification"]["ok"], second["verification"]
    assert second["totals"]["duplicates_skipped"] == \
        second["totals"]["exported"]
    facts = dm.read_migrated_facts(UID, CHAR)
    assert len(facts) == 3
    assert all(f["status"] == "confirmed" for f in facts)


def test_unclassifiable_and_pending_never_become_facts(sandbox):
    _seed_relationship()
    result = dm.run_migration(UID, CHAR)
    assert result["modules"]["relationship_facts"]["archived"] == 2
    facts = dm.read_migrated_facts(UID, CHAR)
    values = [str(f["value"]) for f in facts]
    assert not any("哥哥" in v or "旧称呼" in v for v in values)


def test_quote_migration_keeps_message_ref_and_snapshot(sandbox):
    _seed_quote(sandbox, long_text=True)
    result = dm.run_migration(UID, CHAR)
    assert result["verification"]["ok"], result["verification"]
    quote = dm.read_migrated_quote(UID, CHAR, "b03:user")
    assert quote is not None
    assert quote["text"] == "原话内容" * 1500
    assert quote["note"] == "我的笔记"
    assert quote["author"] == "user"


def test_document_notes_migration_keeps_anchor_and_hash(sandbox):
    doc = _seed_document(sandbox)
    result = dm.run_migration(UID, CHAR)
    assert result["verification"]["ok"], result["verification"]
    rows = dm.read_migrated_document_notes(UID, CHAR, doc)
    assert len(rows) == 1
    row = rows[0]
    assert row["start_offset"] == 0 and row["end_offset"] == len("# 标题\n原文正文")
    assert row["text_revision"] and row["doc_content_hash"]
    assert row["content"] == "角色观察"


def test_migration_scope_isolation(sandbox):
    _seed_food()
    dm.run_migration(UID, CHAR)
    other = dm.dry_run("someone-else", CHAR)
    assert other["totals"]["exported"] == 0
    assert dm.read_migrated_facts("someone-else", CHAR) == []


def test_pantry_flow_on_generic_self_db(sandbox):
    kw = {"user_id": UID, "char_id": CHAR}
    cols = [{"name": "name", "type": "text"}, {"name": "quantity", "type": "number"},
            {"name": "unit", "type": "text"}, {"name": "expires_at", "type": "date"}]
    created = json.loads(self_db.db_create_table("pantry_inventory", cols,
                                                 "食材库存（示例）", **kw))
    assert created["ok"]
    assert json.loads(self_db.db_insert("pantry_inventory", [
        {"name": "鸡蛋", "quantity": 12, "unit": "个", "expires_at": "2026-12-20"},
        {"name": "牛奶", "quantity": 2, "unit": "盒", "expires_at": "2026-12-10"},
    ], **kw))["rows_affected"] == 2
    # consume + correct
    assert json.loads(self_db.db_update(
        "pantry_inventory", {"name": "鸡蛋"}, {"quantity": 9}, **kw))["rows_affected"] == 1
    rows = json.loads(self_db.db_query(
        "pantry_inventory", {"name": "鸡蛋"}, **kw))["rows"]
    assert rows[0]["quantity"] == 9
    # another character cannot read this space
    other = json.loads(self_db.db_query("pantry_inventory", None,
                                        user_id=UID, char_id="other-char"))
    assert other["ok"] is False
    # dropping a table is recoverable (goes to trash, not physical delete)
    dropped = json.loads(self_db.db_drop_table("pantry_inventory", **kw))
    assert dropped["ok"] and dropped["recoverable"] is True
    tables = json.loads(self_db.db_tables(**kw))
    assert tables["trash_count"] == 1


def test_retired_food_pipeline_and_prompt_layer(sandbox):
    from core import food_memory as food
    assert not hasattr(food, "process_pending")
    assert not hasattr(food, "enqueue")
    # read-only compat remains for legacy data inspection
    assert food.snapshot(UID, CHAR)["items"] == []
    from core.tools import memory_definitions
    registry: dict = {}
    memory_definitions.register_tools(registry)
    assert "read_food_preferences" not in registry


def test_relationship_suggester_retired(sandbox):
    from core import relationship_facts as rf
    assert not hasattr(rf, "run_address_suggester")
    # confirmed-only match contract is unchanged for the read path
    _seed_relationship()
    hits = rf.match(UID, "主人，你在吗", char_id=CHAR)
    assert hits and "主人" in hits[0]
    assert rf.match(UID, "哥哥，你在吗", char_id=CHAR) == []
