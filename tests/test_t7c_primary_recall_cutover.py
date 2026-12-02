"""T7-C primary recall cutover regressions: RealityContextReader, agent_context, and observability."""
from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from tests.fixtures.public_assets import TEST_CHAR_ID, TEST_PEER_CHAR_ID


def _write_card(root, char_id: str, name: str) -> None:
    cards = root / "userdata/characters/cards"
    cards.mkdir(parents=True, exist_ok=True)
    (cards / f"{char_id}.json").write_text(
        json.dumps({"name": name, "description": "test", "world_book": []}),
        encoding="utf-8",
    )


@pytest.mark.asyncio
async def test_agent_context_uses_event_recall_with_scope_and_tombstone_isolation(sandbox, monkeypatch, tmp_path):
    """build_agent_context must read scoped canonical events via event_recall without event_log.search."""
    import core.asset_registry as _reg_mod
    from core.asset_registry import AssetRegistry
    from core.agent_runtime import agent_context
    from core.agent_runtime.models import TaskPrincipal
    from core.memory import event_log, event_store
    from core.memory.scope import MemoryScope

    assert not hasattr(event_log, "search")
    _write_card(tmp_path, TEST_CHAR_ID, "PrimaryRole")
    _write_card(tmp_path, TEST_PEER_CHAR_ID, "PeerRole")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(_reg_mod, "_registry", AssetRegistry())

    primary = MemoryScope.reality_scope("owner-agent", TEST_CHAR_ID)
    peer = MemoryScope.reality_scope("owner-agent", TEST_PEER_CHAR_ID)
    assert event_store.append_event(primary, {
        "event_id": "ac-keep:user", "turn_id": "ac-keep", "occurred_at": 1000,
        "actor": "user", "kind": "user_message", "memory_text": "coffee notebook schedule",
    }).ok
    assert event_store.append_event(primary, {
        "event_id": "ac-tomb:user", "turn_id": "ac-tomb", "occurred_at": 1001,
        "actor": "user", "kind": "user_message", "memory_text": "coffee deleted secret",
    }).ok
    assert event_store.tombstone_event(primary, "ac-tomb:user").ok
    assert event_store.append_event(peer, {
        "event_id": "ac-peer:user", "turn_id": "ac-peer", "occurred_at": 1002,
        "actor": "user", "kind": "user_message", "memory_text": "coffee foreign peer secret",
    }).ok

    ctx = await agent_context.build_agent_context(
        TaskPrincipal.reality("owner-agent", TEST_CHAR_ID),
        "coffee",
    )
    assert "coffee notebook schedule" in ctx["related_reality_history"]
    assert "coffee deleted secret" not in ctx["related_reality_history"]
    assert "coffee foreign peer secret" not in ctx["related_reality_history"]


@pytest.mark.asyncio
async def test_reality_context_shares_single_embedding_with_web_recall(sandbox, monkeypatch, tmp_path):
    """RealityContextReader.fetch embeds query once and shares the vector with event_recall and web_recall."""
    import core.asset_registry as _reg_mod
    from core.asset_registry import AssetRegistry
    from core.character_loader import load as load_character
    from core.lore_engine import LoreEngine
    from core.memory import embedding, event_store, vector_store
    from core.memory.scope import MemoryScope
    from core.pipeline import Pipeline
    import core.recall_trace as _trace

    _write_card(tmp_path, TEST_CHAR_ID, "PrimaryRole")
    jb = tmp_path / "userdata/characters/reality/jailbreaks"
    jb.mkdir(parents=True)
    (jb / "base.json").write_text(json.dumps({"entries": []}), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(_reg_mod, "_registry", AssetRegistry())
    p = sandbox.active_prompt_assets()
    p.write_text(json.dumps({"active_character": TEST_CHAR_ID, "enabled_lorebooks": [], "enabled_jailbreaks": []}), encoding="utf-8")

    scope = MemoryScope.reality_scope("owner-embed", TEST_CHAR_ID)
    assert event_store.append_event(scope, {
        "event_id": "emb-ev:user", "turn_id": "emb-ev", "occurred_at": 1000,
        "actor": "user", "kind": "user_message", "memory_text": "coffee beans roasted",
    }).ok
    monkeypatch.setattr(vector_store, "_configured_dim", lambda: 2)
    vector_store._upsert_sync(scope.uid, TEST_CHAR_ID, "event", "emb-ev:user", 1000, "unused", [1.0, 0.0])
    vector_store._upsert_sync(scope.uid, TEST_CHAR_ID, "web", "https://example.test/coffee", 1000, "roast guide", [1.0, 0.0])

    embed_calls = 0

    async def _embed_once(texts):
        nonlocal embed_calls
        embed_calls += 1
        return [[1.0, 0.0] for _ in texts]

    monkeypatch.setattr(embedding, "embed", _embed_once)
    traces: list[dict] = []
    monkeypatch.setattr(_trace, "write_trace", lambda _u, _c, rec: traces.append(rec))

    lore = MagicMock(spec=LoreEngine)
    lore.match.return_value = ([], [])
    pipeline = Pipeline(load_character(TEST_CHAR_ID), lore_engine=lore, active_character_id=TEST_CHAR_ID)
    ctx = await pipeline.context.fetch(user_id=scope.uid, content="azure beans")

    assert embed_calls == 1
    assert "coffee beans roasted" in ctx["event_search_result"]
    assert "roast guide" in ctx["web_recall_result"]
    assert ctx["episodic_fallback_result"] == ""
    assert traces[-1]["event_recall"]["semantic_status"] == "ok"
    assert traces[-1]["event_recall"]["history_state"] == "canonical_recallable"
    assert "event_shadow_recall" not in traces[-1]


def test_observability_routes_after_t7c_retirement(sandbox, monkeypatch):
    """Observability drops shadow-recall/retirement_draft cleanly without breaking surviving routes."""
    secret = "t7c-observability-admin-secret"
    monkeypatch.setattr("admin.auth.get_admin_secret", lambda: secret)
    from admin.admin_server import app

    client = TestClient(app, raise_server_exceptions=False)
    headers = {"Authorization": f"Bearer {secret}"}

    mig = client.get("/observability/memory-event-migration", params={"uid": "u1", "char_id": TEST_CHAR_ID}, headers=headers)
    assert mig.status_code == 200
    assert "retirement_draft" not in mig.json()

    ledger = client.get("/observability/memory-event-ledger", headers=headers)
    assert ledger.status_code == 200

    shadow = client.get("/observability/memory-event-shadow-recall", params={"uid": "u1", "char_id": TEST_CHAR_ID}, headers=headers)
    assert shadow.status_code == 404

    shadow_cfg = client.get("/settings/event-shadow-recall", headers=headers)
    assert shadow_cfg.status_code == 404
