"""
tests/test_relationship_facts.py

MVP acceptance tests for relationship_facts (dynamic lorebook):
  1. Manual confirmed entry -> keyword match -> appears in lore_entries
  2. Address suggester produces pending entries with evidence source
  3. pending entries are NEVER returned by match() (never injected)
  4. confirm -> injectable; reject -> archived, not injectable
  5. path_resolver returns correct S6 path for relationship_facts
"""

import datetime
import yaml
import pytest


# ── sandbox fixture ──────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    import core.data_paths as dp
    import core.sandbox as sb

    instance = dp.DataPaths.__new__(dp.DataPaths)
    instance.mode = "test"
    instance.test_session_id = "pytest"
    instance._base = tmp_path

    monkeypatch.setattr(sb, "_instance", instance)
    monkeypatch.setattr(dp, "_DEFAULT_CHAR_ID", "testchar")

    assets_path = tmp_path / "runtime" / "active_prompt_assets.json"
    assets_path.parent.mkdir(parents=True, exist_ok=True)
    import json
    assets_path.write_text(
        json.dumps({"active_character": "testchar", "enabled_lorebooks": []}),
        encoding="utf-8",
    )
    return tmp_path


# ── helpers ──────────────────────────────────────────────────────────────────

def _write_event_log(tmp_path, uid, char_id, date_str, user_messages):
    d = tmp_path / "runtime" / "memory" / char_id / uid / "event_log"
    d.mkdir(parents=True, exist_ok=True)
    lines = [f"**用户**：{msg}" for msg in user_messages]
    (d / f"{date_str}.md").write_text("\n".join(lines), encoding="utf-8")


# ── 1. path_resolver ─────────────────────────────────────────────────────────

def test_path_resolver_returns_s6_path(sandbox):
    from core.memory.scope import MemoryScope
    from core.memory.path_resolver import resolve_path

    scope = MemoryScope.reality_scope("u123", "testchar")
    p = resolve_path(scope, "relationship_facts")
    assert p == sandbox / "runtime" / "memory" / "testchar" / "u123" / "relationship_facts.yaml"


def test_path_resolver_rejects_unknown_artifact(sandbox):
    from core.memory.scope import MemoryScope
    from core.memory.path_resolver import resolve_path

    scope = MemoryScope.reality_scope("u1", "testchar")
    with pytest.raises(ValueError, match="unknown artifact"):
        resolve_path(scope, "no_such_artifact_xyz")


# ── 2. load / save ───────────────────────────────────────────────────────────

def test_load_returns_empty_when_missing(sandbox):
    from core.relationship_facts import load

    assert load("u1", char_id="testchar") == []


def test_save_and_load_roundtrip(sandbox):
    from core.relationship_facts import load, save

    facts = [
        {
            "keywords": ["owner"],
            "content":  "User calls char 'owner'.",
            "enabled":  True,
            "status":   "confirmed",
            "confidence": 0.9,
            "source":   "manual",
            "first_seen": "2026-01-01",
            "last_seen":  "2026-06-20",
            "hit_count":  10,
            "insertion_order": 60,
        }
    ]
    save("u1", facts, char_id="testchar")
    loaded = load("u1", char_id="testchar")
    assert len(loaded) == 1
    assert loaded[0]["keywords"] == ["owner"]
    assert loaded[0]["status"] == "confirmed"


# ── 3. match() — confirmed entries ───────────────────────────────────────────

def test_match_confirmed_entry_hits(sandbox):
    from core.relationship_facts import save, match

    save("u1", [
        {
            "keywords": ["zuoren"],
            "content":  "hit content here",
            "enabled":  True,
            "status":   "confirmed",
            "insertion_order": 60,
        }
    ], char_id="testchar")

    results = match("u1", "zuoren nice to meet you", char_id="testchar")
    assert results == ["hit content here"]


def test_match_returns_empty_when_no_keyword_hit(sandbox):
    from core.relationship_facts import save, match

    save("u1", [
        {
            "keywords": ["specialkw"],
            "content":  "special content",
            "enabled":  True,
            "status":   "confirmed",
            "insertion_order": 60,
        }
    ], char_id="testchar")

    results = match("u1", "totally unrelated message", char_id="testchar")
    assert results == []


def test_match_multiple_confirmed_sorted_by_insertion_order(sandbox):
    from core.relationship_facts import save, match

    save("u1", [
        {"keywords": ["bbb"], "content": "B content", "enabled": True, "status": "confirmed", "insertion_order": 80},
        {"keywords": ["aaa"], "content": "A content", "enabled": True, "status": "confirmed", "insertion_order": 40},
    ], char_id="testchar")

    results = match("u1", "aaa bbb hello", char_id="testchar")
    assert results == ["A content", "B content"]


# ── 4. pending / archived never injected (core safety rule) ──────────────────

def test_pending_entry_never_injected(sandbox):
    from core.relationship_facts import save, match

    save("u1", [
        {
            "keywords": ["secretkw"],
            "content":  "should not appear",
            "enabled":  False,    # 实际闸门：建议器写 enabled:false
            "status":   "pending",
            "insertion_order": 60,
        }
    ], char_id="testchar")

    results = match("u1", "secretkw hello", char_id="testchar")
    assert results == [], "pending entries (enabled:false) must never be injected"


def test_archived_entry_never_injected(sandbox):
    from core.relationship_facts import save, match

    save("u1", [
        {
            "keywords": ["oldkw"],
            "content":  "archived content",
            "enabled":  False,    # archived 也关闸
            "status":   "archived",
            "insertion_order": 60,
        }
    ], char_id="testchar")

    results = match("u1", "oldkw hello", char_id="testchar")
    assert results == [], "archived entries must never be injected"


# ── 5. confirm / reject semantics ────────────────────────────────────────────

def test_confirm_makes_pending_entry_injectable(sandbox):
    from core.relationship_facts import load, save, match

    save("u1", [
        {"keywords": ["newkw"], "content": "new content",
         "enabled": False, "status": "pending", "insertion_order": 60}
    ], char_id="testchar")

    # simulate confirm: set enabled:true + status:confirmed
    facts = load("u1", char_id="testchar")
    facts[0]["enabled"] = True
    facts[0]["status"] = "confirmed"
    save("u1", facts, char_id="testchar")

    results = match("u1", "newkw here", char_id="testchar")
    assert len(results) == 1
    assert results[0] == "new content"


def test_reject_archives_and_stops_injection(sandbox):
    from core.relationship_facts import load, save, match

    save("u1", [
        {"keywords": ["removekw"], "content": "removable content",
         "enabled": True, "status": "confirmed", "insertion_order": 60}
    ], char_id="testchar")

    # simulate reject: enabled:false + status:archived
    facts = load("u1", char_id="testchar")
    facts[0]["enabled"] = False
    facts[0]["status"] = "archived"
    save("u1", facts, char_id="testchar")

    results = match("u1", "removekw here", char_id="testchar")
    assert results == []

    # entry still exists for audit trail
    remaining = load("u1", char_id="testchar")
    assert remaining[0]["status"] == "archived"


# ── 6. address suggester — RETIRED (ABCD batch 03) ────────────────────
# The dedicated scanner/statistics suggester was removed with its
# tests; pending relationship suggestions now only ever arrive via
# explicit admin/manual entry and migrate to the migration archive,
# never into prompts (see test_memory_abcd_b03).

def test_suggester_retired_batch03(sandbox):
    import core.relationship_facts as rf
    assert not hasattr(rf, "run_address_suggester")
