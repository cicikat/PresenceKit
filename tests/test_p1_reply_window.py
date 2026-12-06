"""Old references restore bounded canonical neighbors through the real pipeline."""
import time
from unittest.mock import AsyncMock
import pytest

from core.memory import event_store
from core.memory.scope import MemoryScope
from core.memory.working_recall import reply_event_ids, render_fused_events
from core.memory.session_working_memory import SessionWorkingMemory, MessageRecord
from tests.fixtures.public_assets import TEST_CHAR_ID
from tests.test_fetch_context_lowinfo_gate import (
    chars_tree, registry, _apply_base_stubs, _make_pipeline, _write_active,
)


def seed(scope):
    base = time.time() - 3 * 86400
    for i in range(-5, 6):
        assert event_store.append_event(scope, dict(
            event_id=f"old-{i}", turn_id=f"turn-{i}", actor="assistant", kind="assistant_message",
            occurred_at=base + i, visible_text=f"CANONICAL-{i} " + "原文" * 120,
            memory_text=f"CANONICAL-{i} " + "原文" * 120)).ok


@pytest.mark.asyncio
async def test_three_day_reference_restores_original_and_four_neighbors(sandbox, registry, monkeypatch):
    from core.reply_context import resolve_reply_context
    scope = MemoryScope.reality_scope("owner", TEST_CHAR_ID)
    seed(scope)
    pipeline = _make_pipeline(TEST_CHAR_ID, registry)
    _write_active(sandbox, TEST_CHAR_ID)
    _apply_base_stubs(monkeypatch)
    monkeypatch.setattr("core.memory.embedding.embed", AsyncMock(return_value=[None]))
    reply = resolve_reply_context({"message_id": "old-0", "text": "client guess", "ts": 0},
                                  user_id=scope.uid, char_id=scope.character_id)
    context = await pipeline.context.fetch(scope.uid, "这个呢", reply_context=reply)
    ids = context["working_memory_diag"]["recall"]["channels"]["Q2_reply"]["ids"]
    assert ids == ["old-0", "old--1", "old-1", "old--2", "old-2"]
    text = context["event_search_result"]
    assert "CANONICAL-0" in text and "client guess" not in text
    assert "CANONICAL--5" not in text and "CANONICAL-5" not in text
    assert len(text) <= 2000
    messages, debug = pipeline.build_prompt(scope.uid, "这个呢", context)
    evidence = next(m for m in messages if m.get("_layer") == "6b_event_search")
    assert "CANONICAL-0" in evidence["content"]


def test_tombstone_and_cross_character_never_supply_neighbor_window(sandbox):
    scope = MemoryScope.reality_scope("owner", TEST_CHAR_ID)
    seed(scope)
    assert reply_event_ids(MemoryScope.reality_scope("owner", "other"), "old-0") == []
    assert reply_event_ids(scope, "missing-id") == []
    event_store.tombstone_event(scope, "old-0")
    assert reply_event_ids(scope, "old-0") == []


def test_withdrawn_neighbor_and_current_history_are_deduped(sandbox):
    scope = MemoryScope.reality_scope("owner", TEST_CHAR_ID)
    seed(scope)
    event_store.tombstone_event(scope, "old--1")
    ids = reply_event_ids(scope, "old-0", history=[
        {"role": "assistant", "_turn_id": "turn-1"}])
    assert "old--1" not in ids and "old-1" not in ids and "old-0" in ids
    assert len(ids) <= 5


def test_explicit_reference_wins_budget_and_dossier_overlap(sandbox):
    scope = MemoryScope.reality_scope("owner", TEST_CHAR_ID)
    seed(scope)
    memory = SessionWorkingMemory()
    def searcher(channel, query_text, **kwargs):
        if channel == "Q2_reply":
            return reply_event_ids(scope, query_text)
        return ["old--5", "old-5"]
    result = memory.recall(owner_id=scope.uid, character_id=scope.character_id, session_id="session",
        message=MessageRecord("", "这个呢"), reply_context={"message_id": "old-0", "text": "guess"},
        searcher=searcher, dossier_covered_ids=["old-0"], limit=1)
    assert result["candidates"][0]["source_id"] == "old-0"
    rendered = render_fused_events(scope, result["candidates"], max_chars=300)
    assert "CANONICAL-0" in rendered["text"] and len(rendered["text"]) <= 300
    assert rendered["event_ids"] == ["old-0"]
