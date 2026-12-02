"""Retained day files need offline canonical import; runtime must never invent evidence."""
import pytest
from unittest.mock import AsyncMock

from tests.fixtures.public_assets import TEST_CHAR_ID
from tests.test_n2_fetch_context_side_effects import chars_tree, registry, _make_pipeline, _write_active


@pytest.mark.asyncio
async def test_retained_day_is_shared_by_reality_and_agent_only_after_offline_import(sandbox, registry, monkeypatch):
    from core.agent_runtime.agent_context import build_agent_context
    from core.agent_runtime.models import TaskPrincipal
    from core.memory import embedding, event_migration, event_store, lineage, episodic_memory
    from core.memory.path_resolver import resolve_path
    from core.memory.scope import MemoryScope

    scope = MemoryScope.reality_scope('retained-owner', TEST_CHAR_ID)
    folder = resolve_path(scope, 'event_log')
    folder.mkdir(parents=True, exist_ok=True)
    day = folder / '2026-11-01.md'
    day.write_text('## 09:30\n**用户**：coffee retained canonical history\n'
        '> speaker:user turn_id:retained-original\n---\n'
        '## 10:30\n**未知**：coffee UNKNOWN SOURCE\n---\n', encoding='utf-8', newline='\n')
    original = day.read_bytes()
    episodic_memory._save_memories(scope.uid, [{'id': 'unlinked', 'timestamp': 1000,
        'narrative_summary': 'coffee UNLINKED NARRATIVE', 'topic_keywords': ['coffee'], 'strength': .9}],
        char_id=TEST_CHAR_ID)
    monkeypatch.setattr(embedding, 'embed', AsyncMock(return_value=[None]))
    pipeline = _make_pipeline(TEST_CHAR_ID, registry)
    _write_active(sandbox, TEST_CHAR_ID)
    actor = TaskPrincipal.reality(scope.uid, TEST_CHAR_ID)

    before = await pipeline.context.fetch(scope.uid, 'coffee')
    before_agent = await build_agent_context(actor, 'coffee')
    assert before['event_search_result'] == before_agent['related_reality_history'] == ''
    assert not resolve_path(scope, 'event_store').exists()
    plan = event_migration.scan_legacy(scope)
    assert plan['would_write'] == 1 and plan['legacy_unknown'] == 1
    # Same offline APIs used by scripts/migrate_event_recall.py; synthetic backup receipt.
    event_store.initialize(scope)
    plan = event_migration.scan_legacy(scope)
    progress = event_migration.apply_batch(scope, plan, batch_size=100, backup={'verified': True})
    assert progress['status'] == 'completed' and progress['written'] == 1
    assert lineage.migrate_retained_lineage(scope, backup={'verified': True})['quarantined'] == 1
    after = await pipeline.context.fetch(scope.uid, 'coffee')
    after_agent = await build_agent_context(actor, 'coffee')
    assert 'coffee retained canonical history' in after['event_search_result']
    assert 'coffee retained canonical history' in after_agent['related_reality_history']
    for text in [after['event_search_result'], after['episodic_result'], after_agent['related_reality_history']]:
        assert 'UNKNOWN SOURCE' not in text and 'UNLINKED NARRATIVE' not in text
    assert event_store.migration_preservation_status(scope)['held_records'] >= 2
    assert day.read_bytes() == original
    again = event_migration.scan_legacy(scope)
    assert again['would_write'] == 0
