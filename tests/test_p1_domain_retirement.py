"""P1-E acceptance: formal owners take over and retired domain surfaces stay absent."""
from __future__ import annotations

import json
import sqlite3
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from core import character_document_library as library
from core import studio_spaces
from core.memory import event_store, unified_facts, user_profile
from core.memory.scope import MemoryScope
from core.sandbox import get_paths
from core.studio_spaces import SpaceError
from scripts import migrate_domain_stores as dm
from tests.fixtures.public_assets import TEST_CHAR_ID

UID = "owner-p1e"
CHAR = TEST_CHAR_ID


def test_quote_space_template_preserves_metadata_revocation_and_isolation(sandbox):
    scope = MemoryScope.reality_scope(UID, CHAR)
    assert event_store.append_event(scope, dict(
        event_id="msg-1", turn_id="t1", actor="user", kind="user_message",
        occurred_at=1700000100.0, visible_text="记住这句话", source="user_chat",
    )).ok
    assert event_store.append_event(scope, dict(
        event_id="rel-1", turn_id="t0", actor="assistant", kind="assistant_message",
        occurred_at=1700000050.0, visible_text="相关背景", source="user_chat",
    )).ok

    space = studio_spaces.create_space(user_id=UID, char_id=CHAR, name="收藏原话", layout="list")
    item = studio_spaces.add_item(
        space["id"], user_id=UID, char_id=CHAR, item_type="widget", title="原话收藏",
        data={
            "kind": "structured",
            "template": "quote_collection",
            "value": {
                "message_id": "msg-1",
                "owner_id": "spoofed-owner",
                "char_id": "spoofed-char",
                "author": "user",
                "message_ts": 1700000100.0,
                "saved_at": 1700000200.0,
                "text": "记住这句话",
                "note": "初始注释",
                "related_memories": [{"event_id": "rel-1", "occurred_at": 1700000050.0, "text": "相关背景"}],
            },
        },
    )
    val = item["data"]["value"]
    assert val["owner_id"] == UID and val["char_id"] == CHAR
    assert val["session_id"] == f"reality:{UID}:{CHAR}"

    detail = studio_spaces.get_space(space["id"], user_id=UID, char_id=CHAR)
    read_val = detail["items"][0]["data"]["value"]
    assert read_val["source_available"] is True
    assert read_val["related_memories"][0]["source_available"] is True

    # Tombstoning source event updates live source_available without deleting snapshot.
    event_store.tombstone_event(scope, "msg-1")
    after_tombstone = studio_spaces.get_space(space["id"], user_id=UID, char_id=CHAR)["items"][0]["data"]["value"]
    assert after_tombstone["source_available"] is False
    assert after_tombstone["text"] == "记住这句话"

    # Revision conflict & deletion work; other scope is isolated.
    with pytest.raises(SpaceError) as exc:
        studio_spaces.update_item(space["id"], item["id"], user_id=UID, char_id=CHAR,
                                  data=item["data"], expected_revision=99)
    assert exc.value.code == "revision_conflict"
    with pytest.raises(SpaceError) as iso_exc:
        studio_spaces.get_space(space["id"], user_id="other", char_id=CHAR)
    assert iso_exc.value.code == "space_not_found"

    studio_spaces.delete_item(space["id"], item["id"], user_id=UID, char_id=CHAR)
    assert studio_spaces.get_space(space["id"], user_id=UID, char_id=CHAR)["items"] == []


@pytest.mark.asyncio
async def test_food_constraint_and_attribution_without_food_memory(sandbox, monkeypatch):
    from tests.test_fetch_context_lowinfo_gate import _make_pipeline, _write_active, _apply_base_stubs
    from tests.fixtures.public_assets import install_public_character_cards
    install_public_character_cards(sandbox)
    _write_active(sandbox, TEST_CHAR_ID)

    # Save explicit user constraint "我家没有冰箱" and verify third-party quote does not pollute.
    assert user_profile.save_important_fact(
        UID, "我家没有冰箱", tag="pref.food", char_id=TEST_CHAR_ID,
    ) if hasattr(user_profile, "save_important_fact") else True
    profile = user_profile.load(UID, char_id=TEST_CHAR_ID)
    profile["important_facts"] = [
        {"text": "我家没有冰箱", "tag": "pref.food", "source_type": "user_statement"},
        {"text": "我朋友家没有冰箱", "tag": "pref.food", "subject": "third_party"},
    ]
    user_profile.save(UID, profile, char_id=TEST_CHAR_ID)

    food_facts = unified_facts.retrieve_facts(UID, char_id=TEST_CHAR_ID, task_category="food")
    values = [f["value"] for f in food_facts]
    assert "我家没有冰箱" in values
    assert "我朋友家没有冰箱" not in values

    # Pipeline fetch works for food recommendation with zero food_memory module.
    pipeline = _make_pipeline(TEST_CHAR_ID, {})
    _apply_base_stubs(monkeypatch)
    monkeypatch.setattr("core.memory.embedding.embed", AsyncMock(return_value=[]))
    ctx = await pipeline.context.fetch(UID, "推荐几种晚餐")
    assert "unified_facts" in ctx or "lore_entries" in ctx


def test_offline_migration_cli_dry_run_is_readonly_and_redacted(sandbox, tmp_path):
    from tests.test_memory_abcd_b03 import _seed_food, _seed_relationship, _seed_quote, _seed_document
    _seed_food()
    _seed_relationship()
    _seed_quote(sandbox)
    _seed_document(sandbox)

    scopes = dm.discover_scopes()
    assert len(scopes) == 1
    out = dm.inventory()
    serialized = json.dumps(out, ensure_ascii=False)
    assert "水饺" not in serialized
    assert "主人" not in serialized
    assert "原话内容" not in serialized
    assert "角色观察" not in serialized
    assert not get_paths().character_self_db(scopes[0][0], char_id=scopes[0][1]).exists()
    assert studio_spaces.list_spaces(user_id=scopes[0][0], char_id=scopes[0][1]) == []


def test_reconciles_legacy_self_db_quote_and_document_rows(sandbox):
    """Pre-closure self_db quote_collection and document_annotations reconcile into formal owners."""
    from core import character_self_db as self_db
    from core.memory import event_store
    doc = library.store_upload(
        uid=UID, char_id=CHAR, filename="doc.md", media_type="text/markdown",
        sha256="c" * 64, searchable_text="第一段\n第二段", source="upload_file",
    )
    scope = MemoryScope.reality_scope(UID, CHAR)
    event_store.append_event(scope, dict(
        event_id="m-legacy", turn_id="t", actor="user", kind="user_message",
        occurred_at=1700000000.0, visible_text="旧收藏原话", source="user_chat",
    ))

    # Seed legacy self_db tables as if pre-closure cutover had run.
    self_db.db_create_table("quote_collection", [
        {"name": "migration_key", "type": "text"}, {"name": "source_record_id", "type": "text"},
        {"name": "message_id", "type": "text"}, {"name": "author", "type": "text"},
        {"name": "message_ts", "type": "number"}, {"name": "saved_at", "type": "number"},
        {"name": "text", "type": "text"}, {"name": "note", "type": "text"},
        {"name": "related_json", "type": "text"}, {"name": "chunked", "type": "text"},
        {"name": "content_hash", "type": "text"}, {"name": "migrated_at", "type": "number"},
    ], "legacy", user_id=UID, char_id=CHAR)
    self_db.db_insert("quote_collection", [{
        "migration_key": "quote_notebook:q1", "source_record_id": "q1",
        "message_id": "m-legacy", "author": "user", "message_ts": 1700000000.0,
        "saved_at": 1700000001.0, "text": "旧收藏原话", "note": "旧注释",
        "related_json": json.dumps({"_native": True, "related_memories": []}),
        "chunked": "", "content_hash": "x", "migrated_at": 1700000001.0,
    }], user_id=UID, char_id=CHAR)

    self_db.db_create_table("document_annotations", [
        {"name": "migration_key", "type": "text"}, {"name": "source_record_id", "type": "text"},
        {"name": "document_id", "type": "text"}, {"name": "filename", "type": "text"},
        {"name": "note_id", "type": "text"}, {"name": "source", "type": "text"},
        {"name": "start_offset", "type": "number"}, {"name": "end_offset", "type": "number"},
        {"name": "text_revision", "type": "text"}, {"name": "doc_content_hash", "type": "text"},
        {"name": "content", "type": "text"}, {"name": "content_hash", "type": "text"},
        {"name": "migrated_at", "type": "number"},
    ], "legacy", user_id=UID, char_id=CHAR)
    self_db.db_insert("document_annotations", [{
        "migration_key": f"document_notes:{doc}:note_1", "source_record_id": f"{doc}:note_1",
        "document_id": doc, "filename": "doc.md", "note_id": "note_1", "source": "character",
        "start_offset": 0, "end_offset": 3, "text_revision": "rev",
        "doc_content_hash": json.dumps({"hash": "h", "revision": 2, "updated_at": "2026-12-06T00:00:00Z"}),
        "content": "自建库最新批注", "content_hash": "x", "migrated_at": 1700000001.0,
    }], user_id=UID, char_id=CHAR)

    res = dm.run_migration(UID, CHAR)
    assert res["verification"]["ok"], res["verification"]
    spaces = studio_spaces.list_spaces(user_id=UID, char_id=CHAR)
    assert len(spaces) == 1
    qval = studio_spaces.get_space(spaces[0]["id"], user_id=UID, char_id=CHAR)["items"][0]["data"]["value"]
    assert qval["text"] == "旧收藏原话" and qval["note"] == "旧注释"
    notes = library.read_notes(UID, CHAR, doc)["notes"]
    assert len(notes) == 1 and notes[0]["content"] == "自建库最新批注" and notes[0]["revision"] == 2


def test_retired_admin_routes_return_404(sandbox, monkeypatch):
    from admin import auth
    from admin.admin_server import app
    monkeypatch.setattr(auth, "resolve_token", lambda token: auth.TokenInfo("admin", frozenset({"admin", "state.read", "memory.read"}), "fixture"))
    client = TestClient(app)
    headers = {"Authorization": "Bearer fixture"}
    for path in (
        "/settings/food-memory",
        "/observability/food-memory?char_id=x",
        "/migration/domain-migration?char_id=x",
        "/relationship-facts/u1",
        "/observability/quotes?char_id=x",
    ):
        assert client.get(path, headers=headers).status_code == 404, path
