"""P1.1 closure acceptance tests:
01. Unified fact prompt injection (working_recall -> reality_context -> pipeline -> prompt)
02. Domain migration safety (fail-loud SQLite/YAML, idempotency, conflict protection, recovery, backup gate)
03. Quote Collection Event Store source truth (forgery, cross-char, tombstoned, related, legacy distinction)
04. Health fact routing & dietary allergy admission without leaking unrelated health facts
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
import yaml

from core import backup_state
from core import character_document_library as library
from core import studio_spaces
from core import task_routing as routing
from core.memory import event_store, unified_facts, user_profile
from core.memory.scope import MemoryScope
from core.sandbox import get_paths
from core.studio_spaces import SpaceError
from core.tools.studio_space_tools import space_add_item_tool
from scripts import migrate_domain_stores as dm
from tests.fixtures.public_assets import TEST_CHAR_ID, install_public_character_cards
from tests.test_fetch_context_lowinfo_gate import (
    _apply_base_stubs,
    _make_pipeline,
    _write_active,
    chars_tree,
    registry,
)

UID = "owner-p1-1"
CHAR = TEST_CHAR_ID


def _embedding_stub(query_category_map: dict[str, str]):
    categories = sorted({kind for kind, _ in routing._FACT_ROUTE_ANCHORS})
    basis = {
        kind: [float(i == j) for i in range(len(categories))]
        for j, kind in enumerate(categories)
    }

    async def _embed(texts: list[str]):
        query = texts[0]
        cat = query_category_map.get(query, "general")
        out = [basis[cat]]
        if len(texts) > 1:
            out.extend(basis[kind] for kind, _ in routing._FACT_ROUTE_ANCHORS)
        return out

    return _embed


# ── 01. Unified fact prompt injection ────────────────────────────────────────


@pytest.mark.asyncio
async def test_food_fact_reaches_final_prompt_end_to_end(sandbox, registry, monkeypatch):
    install_public_character_cards(sandbox)
    _write_active(sandbox, CHAR)
    monkeypatch.setattr(routing, "_fact_route_cache", {})
    monkeypatch.setattr(routing, "get_config", lambda: {"embedding": {"model": "test-p11"}})

    pipeline = _make_pipeline(CHAR, registry)
    _apply_base_stubs(monkeypatch)

    profile_data = {
        "important_facts": [
            {"text": "我家没有冰箱", "tag": "pref.food", "source_type": "user_statement"},
            {"text": "项目使用 Python 3.12", "tag": "status.project", "source_type": "user_statement"},
        ]
    }
    monkeypatch.setattr(user_profile, "load", lambda *a, **kw: dict(profile_data))
    monkeypatch.setattr(
        "core.memory.embedding.embed",
        _embedding_stub({"推荐几种晚餐": "food", "今天天气怎么样": "general"}),
    )

    ctx = await pipeline.context.fetch(UID, "推荐几种晚餐")
    assert "我家没有冰箱" in ctx["fact_text"]
    assert "Python" not in ctx["fact_text"]

    messages, debug = pipeline.build_prompt(UID, "推荐几种晚餐", ctx)
    facts_layers = [m for m in messages if m.get("_layer") == "5.1_user_facts"]
    assert facts_layers
    assert "我家没有冰箱" in facts_layers[0]["content"]
    assert "Python" not in facts_layers[0]["content"]
    pref_layers = [m for m in messages if m.get("_layer") == "5_profile_pref"]
    assert not any("我家没有冰箱" in m["content"] for m in pref_layers)

    by_layer = {entry["layer"]: entry for entry in debug["assembly"]["entries"]}
    assert by_layer["5.1_user_facts"]["category"] == "user_facts"
    assert any(ref["source_type"] == "fact" for ref in by_layer["5.1_user_facts"]["typed_refs"])


@pytest.mark.asyncio
async def test_unrelated_facts_not_unconditionally_injected_in_prompt(sandbox, registry, monkeypatch):
    install_public_character_cards(sandbox)
    _write_active(sandbox, CHAR)
    monkeypatch.setattr(routing, "_fact_route_cache", {})
    monkeypatch.setattr(routing, "get_config", lambda: {"embedding": {"model": "test-p11"}})

    pipeline = _make_pipeline(CHAR, registry)
    _apply_base_stubs(monkeypatch)
    monkeypatch.setattr(
        user_profile,
        "load",
        lambda *a, **kw: {
            "important_facts": [
                {"text": "我家没有冰箱", "tag": "pref.food", "source_type": "user_statement"},
                {"text": "项目使用 Python 3.12", "tag": "status.project", "source_type": "user_statement"},
            ]
        },
    )
    monkeypatch.setattr("core.memory.embedding.embed", _embedding_stub({"今天天气怎么样": "general"}))

    ctx = await pipeline.context.fetch(UID, "今天天气怎么样")
    assert ctx["fact_text"] == ""
    messages, _ = pipeline.build_prompt(UID, "今天天气怎么样", ctx)
    joined = "\n".join(m.get("content", "") for m in messages)
    assert "我家没有冰箱" not in joined
    assert "Python 3.12" not in joined


@pytest.mark.asyncio
async def test_fact_prompt_injection_isolated_across_characters(sandbox, registry, monkeypatch):
    from core.asset_registry import reload_registry

    install_public_character_cards(sandbox)
    _write_active(sandbox, CHAR)
    monkeypatch.setattr(routing, "_fact_route_cache", {})
    monkeypatch.setattr(routing, "get_config", lambda: {"embedding": {"model": "test-p11"}})

    other_card = sandbox._project_root / "userdata/characters/cards/character_b.json"
    other_card.write_text(json.dumps({"name": "OtherChar", "description": "other", "world_book": []}), encoding="utf-8")
    reload_registry()

    pipeline = _make_pipeline(CHAR, registry)
    real_load = user_profile.load
    _apply_base_stubs(monkeypatch)
    monkeypatch.setattr(user_profile, "load", real_load)
    user_profile.save(
        UID,
        {"important_facts": [{"text": "我家没有冰箱", "tag": "pref.food", "source_type": "user_statement"}]},
        char_id=CHAR,
    )
    monkeypatch.setattr("core.memory.embedding.embed", _embedding_stub({"推荐几种晚餐": "food"}))

    other_scope = MemoryScope.reality_scope(UID, "character_b")
    ctx = await pipeline.context.fetch(UID, "推荐几种晚餐", frozen_scope=other_scope)
    assert ctx["fact_text"] == ""
    messages, _ = pipeline.build_prompt(UID, "推荐几种晚餐", ctx, char_id="character_b")
    assert not any("我家没有冰箱" in m.get("content", "") for m in messages)


@pytest.mark.asyncio
async def test_tombstoned_and_expired_facts_excluded_from_final_prompt(sandbox, registry, monkeypatch):
    install_public_character_cards(sandbox)
    _write_active(sandbox, CHAR)
    monkeypatch.setattr(routing, "_fact_route_cache", {})
    monkeypatch.setattr(routing, "get_config", lambda: {"embedding": {"model": "test-p11"}})

    scope = MemoryScope.reality_scope(UID, CHAR)
    assert event_store.append_event(scope, dict(
        event_id="ev-fridge", turn_id="t1", actor="user", kind="user_message",
        occurred_at=1700000100.0, visible_text="我家没有冰箱", source="user_chat",
    )).ok
    assert event_store.append_event(scope, dict(
        event_id="ev-seafood", turn_id="t2", actor="user", kind="user_message",
        occurred_at=1700000200.0, visible_text="我不能吃海鲜", source="user_chat",
    )).ok
    event_store.tombstone_event(scope, "ev-seafood")

    pipeline = _make_pipeline(CHAR, registry)
    _apply_base_stubs(monkeypatch)
    monkeypatch.setattr(
        user_profile,
        "load",
        lambda *a, **kw: {
            "important_facts": [
                {"text": "我家没有冰箱", "tag": "pref.food", "source_type": "user_statement", "source_message_ids": ["ev-fridge"]},
                {"text": "我不能吃海鲜", "tag": "pref.food", "source_type": "user_statement", "source_message_ids": ["ev-seafood"]},
                {"text": "这周在轻断食", "tag": "pref.food", "source_type": "user_statement", "effective_to": 100.0},
            ]
        },
    )
    monkeypatch.setattr("core.memory.embedding.embed", _embedding_stub({"推荐几种晚餐": "food"}))

    ctx = await pipeline.context.fetch(UID, "推荐几种晚餐")
    assert "我家没有冰箱" in ctx["fact_text"]
    assert "我不能吃海鲜" not in ctx["fact_text"]
    assert "这周在轻断食" not in ctx["fact_text"]

    messages, _ = pipeline.build_prompt(UID, "推荐几种晚餐", ctx)
    facts_layers = [m for m in messages if m.get("_layer") == "5.1_user_facts"]
    assert facts_layers
    assert "我家没有冰箱" in facts_layers[0]["content"]
    assert "我不能吃海鲜" not in facts_layers[0]["content"]
    assert "这周在轻断食" not in facts_layers[0]["content"]


@pytest.mark.asyncio
async def test_facts_not_starved_when_many_events_exist(sandbox, registry, monkeypatch):
    install_public_character_cards(sandbox)
    _write_active(sandbox, CHAR)
    monkeypatch.setattr(routing, "_fact_route_cache", {})
    monkeypatch.setattr(routing, "get_config", lambda: {"embedding": {"model": "test-p11"}})

    scope = MemoryScope.reality_scope(UID, CHAR)
    for i in range(15):
        assert event_store.append_event(scope, dict(
            event_id=f"ev-dyn-{i}", turn_id=f"td-{i}", actor="user", kind="user_message",
            occurred_at=1700001000.0 + i,
            visible_text=f"晚餐吃过第{i}道家常菜记录 " + ("补充细节" * 40),
            memory_text=f"晚餐吃过第{i}道家常菜记录 " + ("补充细节" * 40),
            source="user_chat",
        )).ok

    pipeline = _make_pipeline(CHAR, registry)
    _apply_base_stubs(monkeypatch)
    monkeypatch.setattr(
        user_profile,
        "load",
        lambda *a, **kw: {
            "important_facts": [
                {"text": "我家没有冰箱", "tag": "pref.food", "source_type": "user_statement"},
            ]
        },
    )
    monkeypatch.setattr("core.memory.embedding.embed", _embedding_stub({"推荐几种晚餐": "food"}))

    ctx = await pipeline.context.fetch(UID, "推荐几种晚餐")
    assert "我家没有冰箱" in ctx["fact_text"]
    messages, _ = pipeline.build_prompt(UID, "推荐几种晚餐", ctx)
    facts_layers = [m for m in messages if m.get("_layer") == "5.1_user_facts"]
    assert facts_layers and "我家没有冰箱" in facts_layers[0]["content"]


# ── 02. Domain migration safety ──────────────────────────────────────────────


def _seed_all_domains(sandbox):
    from tests.test_memory_abcd_b03 import UID as B03_UID, CHAR as B03_CHAR, _seed_food, _seed_relationship, _seed_quote, _seed_document
    _seed_food()
    _seed_relationship()
    _seed_quote(sandbox)
    doc = _seed_document(sandbox)
    return B03_UID, B03_CHAR, doc


def test_corrupt_sqlite_and_yaml_raise_explicitly(sandbox):
    db_path = get_paths().food_memory_db()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db_path.write_bytes(b"not-a-valid-sqlite-database")

    with pytest.raises(dm.MigrationError, match="sqlite"):
        dm.discover_scopes()
    with pytest.raises(dm.MigrationError, match="sqlite"):
        dm.dry_run(UID, CHAR)
    assert dm.main(["--dry-run", "--uid", UID, "--char-id", CHAR]) == 2

    db_path.unlink()
    yaml_path = get_paths().user_memory_root(UID, char_id=CHAR) / "relationship_facts.yaml"
    yaml_path.parent.mkdir(parents=True, exist_ok=True)
    yaml_path.write_text(":::\n  [unclosed", encoding="utf-8")
    with pytest.raises(dm.MigrationError, match="yaml"):
        dm.dry_run(UID, CHAR)

    yaml_path.write_text("not_a_list: true\n", encoding="utf-8")
    with pytest.raises(dm.MigrationError, match="yaml_invalid_root"):
        dm.verify(UID, CHAR)


def test_idempotent_rerun_does_not_bump_space_revision(sandbox):
    uid, char_id, _doc = _seed_all_domains(sandbox)
    first = dm.run_migration(uid, char_id)
    assert first["verification"]["ok"]
    assert first["conflicts"] == []

    space_before = studio_spaces.get_space(
        studio_spaces.list_spaces(user_id=uid, char_id=char_id)[0]["id"],
        user_id=uid, char_id=char_id,
    )
    second = dm.run_migration(uid, char_id)
    assert second["verification"]["ok"]
    assert second["conflicts"] == []
    assert second["totals"]["duplicates_skipped"] == second["totals"]["exported"]
    space_after = studio_spaces.get_space(space_before["id"], user_id=uid, char_id=char_id)
    assert space_after["revision"] == space_before["revision"]
    assert space_after["items"][0]["revision"] == space_before["items"][0]["revision"]


def test_target_modified_by_character_is_not_overwritten_and_verify_detects_conflict(sandbox):
    from core import character_self_db as self_db

    uid, char_id, doc = _seed_all_domains(sandbox)
    assert dm.run_migration(uid, char_id)["verification"]["ok"]

    # 1) Character modifies migrated fact row in self_db
    self_db.db_update(
        dm.FACTS_TABLE,
        {"migration_key": f"{dm.SOURCE_FOOD}:fe-1"},
        {"status": "superseded"},
        user_id=uid, char_id=char_id,
    )
    # 2) Character updates quote note in Studio Space
    space = studio_spaces.get_space(
        studio_spaces.list_spaces(user_id=uid, char_id=char_id)[0]["id"],
        user_id=uid, char_id=char_id,
    )
    qitem = space["items"][0]
    studio_spaces.update_item(
        space["id"], qitem["id"], user_id=uid, char_id=char_id,
        data={**qitem["data"], "value": {**qitem["data"]["value"], "note": "角色修改后的新笔记"}},
        expected_revision=qitem["revision"],
    )
    # 3) Character updates document note in library
    orig_note = library.read_notes(uid, char_id, doc)["notes"][0]
    assert library.write_note(
        uid, char_id, doc, "角色修改后的文档批注",
        orig_note["start_offset"], orig_note["end_offset"],
        note_id=orig_note["note_id"], expected_revision=orig_note["revision"],
    )["ok"]

    v = dm.verify(uid, char_id)
    assert v["ok"] is False
    assert f"{dm.SOURCE_FOOD}:fe-1" in v["hash_mismatch"]
    assert any(k.startswith(f"{dm.SOURCE_QUOTE}:") for k in v["hash_mismatch"])

    rerun = dm.run_migration(uid, char_id)
    assert len(rerun["conflicts"]) >= 2
    assert rerun["verification"]["ok"] is False

    # Confirm character modifications were NOT overwritten
    fact_rows = json.loads(self_db.db_query(
        dm.FACTS_TABLE, {"migration_key": f"{dm.SOURCE_FOOD}:fe-1"},
        user_id=uid, char_id=char_id,
    ))["rows"]
    assert fact_rows[0]["status"] == "superseded"
    qafter = studio_spaces.get_space(space["id"], user_id=uid, char_id=char_id)["items"][0]["data"]["value"]
    assert qafter["note"] == "角色修改后的新笔记"
    assert library.read_notes(uid, char_id, doc)["notes"][0]["content"] == "角色修改后的文档批注"


def test_partial_failure_recovery_resumes_safely(sandbox, monkeypatch):
    from tests.test_memory_abcd_b03 import UID as B03_UID, CHAR as B03_CHAR, _seed_food

    _seed_food()
    scope = MemoryScope.reality_scope(B03_UID, B03_CHAR)
    for idx in (1, 2):
        eid = f"msg-rec-{idx}"
        event_store.append_event(scope, dict(
            event_id=eid, turn_id=f"tr-{idx}", actor="user", kind="user_message",
            occurred_at=1700000100.0 + idx, visible_text=f"原话{idx}", source="user_chat",
        ))
    qpath = get_paths().quote_notebook_db()
    qpath.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(qpath) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS quotes(
                uid TEXT, char_id TEXT, quote_id TEXT, message_id TEXT, author TEXT, message_ts REAL,
                saved_at REAL, text TEXT, related_json TEXT, note TEXT, note_updated_at REAL,
                PRIMARY KEY(uid, char_id, quote_id), UNIQUE(uid, char_id, message_id)
            );
            CREATE TABLE IF NOT EXISTS note_changes(uid TEXT, char_id TEXT, quote_id TEXT, ts REAL, note TEXT);
        """)
        for idx in (1, 2):
            db.execute(
                "INSERT OR REPLACE INTO quotes VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (B03_UID, B03_CHAR, f"q-rec-{idx}", f"msg-rec-{idx}", "user", 1700000100.0 + idx,
                 1700000200.0, f"原话{idx}", "[]", f"笔记{idx}", 1700000200.0),
            )

    orig_add = studio_spaces.add_migrated_quote_item
    calls = {"n": 0}

    def flaky_add(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("simulated mid-migration crash")
        return orig_add(*args, **kwargs)

    monkeypatch.setattr(studio_spaces, "add_migrated_quote_item", flaky_add)
    with pytest.raises(RuntimeError, match="simulated mid-migration crash"):
        dm.run_migration(B03_UID, B03_CHAR)

    monkeypatch.setattr(studio_spaces, "add_migrated_quote_item", orig_add)
    resumed = dm.run_migration(B03_UID, B03_CHAR)
    assert resumed["verification"]["ok"]
    assert resumed["conflicts"] == []
    spaces = studio_spaces.list_spaces(user_id=B03_UID, char_id=B03_CHAR)
    assert len(spaces) == 1
    items = studio_spaces.get_space(spaces[0]["id"], user_id=B03_UID, char_id=B03_CHAR)["items"]
    assert len(items) == 2


def test_cli_apply_requires_verified_backup_and_preflight(sandbox, tmp_path, monkeypatch):
    from tests.test_memory_abcd_b03 import UID as B03_UID, CHAR as B03_CHAR, _seed_food

    inst = tmp_path / "inst"
    (inst / "data").mkdir(parents=True)
    (inst / "config.yaml").write_text("standalone_mode: true\n", encoding="utf-8")
    (inst / "data" / "layout_version.json").write_text(
        json.dumps({"data_layout_schema_version": 1, "product_baseline": "test"}),
        encoding="utf-8",
    )
    _seed_food()

    with pytest.raises(SystemExit):
        dm.main(["--apply", "--uid", B03_UID, "--char-id", B03_CHAR])

    monkeypatch.setattr(dm, "ROOT", inst)
    orig_create = backup_state.create_snapshot
    monkeypatch.setattr(
        dm,
        "create_snapshot",
        lambda root, out, *, protection_mode: orig_create(
            root, out, protection_mode=protection_mode, get_service_state=lambda _: backup_state.ServiceState.OFFLINE
        ),
    )

    bak = tmp_path / "bak-ok"
    rc = dm.main(["--apply", "--uid", B03_UID, "--char-id", B03_CHAR, "--backup-output", str(bak)])
    assert rc == 0
    assert backup_state.verify_snapshot(bak)["ok"]


# ── 03. Quote Collection source truth ────────────────────────────────────────


@pytest.mark.asyncio
async def test_quote_collection_enforces_event_store_truth_and_rejects_forgery(sandbox):
    scope = MemoryScope.reality_scope(UID, CHAR)
    other_char_scope = MemoryScope.reality_scope(UID, "character_b")
    assert event_store.append_event(scope, dict(
        event_id="ev-real", turn_id="t1", actor="user", kind="user_message",
        occurred_at=1700000100.0, visible_text="今晚月色真美", source="user_chat",
    )).ok
    assert event_store.append_event(scope, dict(
        event_id="ev-rel", turn_id="t0", actor="assistant", kind="assistant_message",
        occurred_at=1700000050.0, visible_text="嗯，我也看到了", source="user_chat",
    )).ok
    assert event_store.append_event(scope, dict(
        event_id="ev-dead", turn_id="t2", actor="user", kind="user_message",
        occurred_at=1700000200.0, visible_text="撤回的原话", source="user_chat",
    )).ok
    event_store.tombstone_event(scope, "ev-dead")
    assert event_store.append_event(other_char_scope, dict(
        event_id="ev-other-char", turn_id="t3", actor="user", kind="user_message",
        occurred_at=1700000300.0, visible_text="别的角色的对话", source="user_chat",
    )).ok

    space = studio_spaces.create_space(user_id=UID, char_id=CHAR, name="原话收藏", layout="list")

    # 1) Forged text with real message_id must be rejected
    with pytest.raises(SpaceError) as exc:
        studio_spaces.add_item(
            space["id"], user_id=UID, char_id=CHAR, item_type="widget",
            data={"kind": "structured", "template": "quote_collection", "value": {
                "message_id": "ev-real", "text": "伪造的正文",
            }},
        )
    assert exc.value.code == "quote_source_mismatch"

    # Tool layer also rejects forged text
    tool_res = json.loads(await space_add_item_tool(
        space["id"], "widget",
        data={"kind": "structured", "template": "quote_collection", "value": {
            "message_id": "ev-real", "text": "伪造正文",
        }},
        user_id=UID, char_id=CHAR,
    ))
    assert tool_res["ok"] is False and tool_res["code"] == "quote_source_mismatch"

    # 2) Cross-character message_id must be rejected
    with pytest.raises(SpaceError) as exc2:
        studio_spaces.add_item(
            space["id"], user_id=UID, char_id=CHAR, item_type="widget",
            data={"kind": "structured", "template": "quote_collection", "value": {
                "message_id": "ev-other-char",
            }},
        )
    assert exc2.value.code == "quote_source_unavailable"

    # 3) Tombstoned event must be rejected (both main quote and related_memories)
    with pytest.raises(SpaceError) as exc3:
        studio_spaces.add_item(
            space["id"], user_id=UID, char_id=CHAR, item_type="widget",
            data={"kind": "structured", "template": "quote_collection", "value": {
                "message_id": "ev-dead",
            }},
        )
    assert exc3.value.code == "quote_source_unavailable"

    with pytest.raises(SpaceError) as exc4:
        studio_spaces.add_item(
            space["id"], user_id=UID, char_id=CHAR, item_type="widget",
            data={"kind": "structured", "template": "quote_collection", "value": {
                "message_id": "ev-real",
                "related_memories": [{"event_id": "ev-dead"}],
            }},
        )
    assert exc4.value.code == "quote_related_unavailable"

    # 4) Forged related_memories text must be rejected
    with pytest.raises(SpaceError) as exc5:
        studio_spaces.add_item(
            space["id"], user_id=UID, char_id=CHAR, item_type="widget",
            data={"kind": "structured", "template": "quote_collection", "value": {
                "message_id": "ev-real",
                "related_memories": [{"event_id": "ev-rel", "text": "伪造关联记忆"}],
            }},
        )
    assert exc5.value.code == "quote_related_mismatch"

    # 5) Valid creation without text/author/ts populates from Event Store
    ok_res = json.loads(await space_add_item_tool(
        space["id"], "widget", title="月色",
        data={"kind": "structured", "template": "quote_collection", "value": {
            "message_id": "ev-real",
            "note": "第一次一起看月亮",
            "related_memories": [{"event_id": "ev-rel"}],
        }},
        user_id=UID, char_id=CHAR,
    ))
    assert ok_res["ok"] is True
    val = ok_res["item"]["data"]["value"]
    assert val["text"] == "今晚月色真美"
    assert val["author"] == "user"
    assert val["message_ts"] == 1700000100.0
    assert val["source_origin"] == "event_store"
    assert val["source_verified"] is True
    assert val["related_memories"][0]["text"] == "嗯，我也看到了"


def test_migrated_legacy_quote_readable_and_distinguished(sandbox):
    # Legacy quote whose source event is absent from Event Store (historical snapshot)
    qpath = get_paths().quote_notebook_db()
    qpath.parent.mkdir(parents=True, exist_ok=True)
    qid = hashlib.sha256(b"legacy-pre-es").hexdigest()[:24]
    with sqlite3.connect(qpath) as db:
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
            (UID, CHAR, qid, "legacy-pre-es", "user", 1600000000.0, 1600000010.0, "很早以前的老原话", "[]", "旧笔记", 1600000010.0),
        )

    assert dm.run_migration(UID, CHAR)["verification"]["ok"]
    spaces = studio_spaces.list_spaces(user_id=UID, char_id=CHAR)
    detail = studio_spaces.get_space(spaces[0]["id"], user_id=UID, char_id=CHAR)
    item = detail["items"][0]
    val = item["data"]["value"]
    assert val["text"] == "很早以前的老原话"
    assert val["source_origin"] == "legacy_migration_snapshot"
    assert val["source_available"] is False
    assert val["source_verified"] is False

    # Tampering with snapshot text is blocked, while updating note is allowed
    with pytest.raises(SpaceError) as exc:
        studio_spaces.update_item(
            detail["id"], item["id"], user_id=UID, char_id=CHAR,
            data={**item["data"], "value": {**val, "text": "篡改快照"}},
            expected_revision=item["revision"],
        )
    assert exc.value.code == "quote_source_immutable"

    updated = studio_spaces.update_item(
        detail["id"], item["id"], user_id=UID, char_id=CHAR,
        data={**item["data"], "value": {**val, "note": "补充后的笔记"}},
        expected_revision=item["revision"],
    )
    assert updated["data"]["value"]["note"] == "补充后的笔记"
    assert updated["data"]["value"]["source_origin"] == "legacy_migration_snapshot"


# ── 04. Health fact routing & dietary allergy admission ──────────────────────


def test_health_routing_and_allergy_admission_without_leaking(monkeypatch):
    monkeypatch.setattr(routing, "_fact_route_cache", {})
    monkeypatch.setattr(routing, "get_config", lambda: {"embedding": {"model": "test-p11"}})

    categories = sorted({kind for kind, _ in routing._FACT_ROUTE_ANCHORS})
    assert "health" in categories
    basis = {kind: [float(i == j) for i in range(len(categories))] for j, kind in enumerate(categories)}
    batch, key = routing.fact_embedding_plan("最近头疼")
    vectors = [basis["health"]] + [basis[kind] for kind, _ in routing._FACT_ROUTE_ANCHORS]
    assert len(batch) == len(vectors)
    assert routing.fact_route_from_embedding(vectors, key)["task_category"] == "health"
    assert routing.fact_route_from_embedding([], (), task_context={"task_category": "health"})["task_category"] == "health"

    facts = unified_facts.adapt_profile_dict({
        "important_facts": [
            {"text": "我对花生过敏，不能吃海鲜", "tag": "health"},
            {"text": "最近经常失眠、颈椎酸痛", "tag": "health"},
            {"text": "我家没有冰箱", "tag": "pref.food"},
            {"text": "项目用 Python", "tag": "status.project"},
        ]
    }, uid=UID, char_id=CHAR)

    food_vals = [f["value"] for f in unified_facts.select_for_task(facts, "food")]
    assert "我对花生过敏，不能吃海鲜" in food_vals
    assert "我家没有冰箱" in food_vals
    assert "最近经常失眠、颈椎酸痛" not in food_vals
    assert "项目用 Python" not in food_vals

    health_vals = [f["value"] for f in unified_facts.select_for_task(facts, "health")]
    assert "我对花生过敏，不能吃海鲜" in health_vals
    assert "最近经常失眠、颈椎酸痛" in health_vals
    assert "我家没有冰箱" not in health_vals

    code_vals = [f["value"] for f in unified_facts.select_for_task(facts, "code")]
    assert code_vals == ["项目用 Python"]
    assert unified_facts.select_for_task(facts, None) == []
