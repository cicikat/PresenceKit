"""Backchannels keep bounded mixed episodes without raw, web or spontaneous recall."""
from unittest.mock import AsyncMock

import pytest

from tests.fixtures.public_assets import TEST_CHAR_ID
from tests.test_n2_fetch_context_side_effects import chars_tree, registry, _make_pipeline, _write_active


@pytest.mark.asyncio
@pytest.mark.parametrize('query,policy,visible,expected', [
    ('收到', 'seed', True, True), ('coffee', 'seed', True, True),
    ('收到', 'none', True, False), ('收到', 'seed', False, False),
    ('嗯', 'seed', True, False),
])
async def test_low_information_retains_only_qualified_mixed_episode(sandbox, registry, monkeypatch,
                                                                   query, policy, visible, expected):
    from core.memory import embedding, episodic_memory, event_store
    from core.memory.scope import MemoryScope
    scope = MemoryScope.reality_scope('backchannel-owner', TEST_CHAR_ID)
    assert event_store.append_event(scope, {'event_id': 'ack:user', 'turn_id': 'ack',
        'occurred_at': 1000, 'actor': 'user', 'kind': 'user_message',
        'memory_text': '收到 coffee raw canonical body'}).ok
    episodic_memory._save_memories(scope.uid, [{'id': 'ack-episode', 'timestamp': 1000,
        'topic_keywords': ['收到', 'coffee'], 'strength': .9,
        'narrative_summary': 'ACKNOWLEDGEMENT EPISODE',
        'source_event_ids': ['ack:user'] if visible else ['missing:user']}], char_id=TEST_CHAR_ID)
    provider = AsyncMock(return_value=[None])
    monkeypatch.setattr(embedding, 'embed', provider)
    pipeline = _make_pipeline(TEST_CHAR_ID, registry)
    _write_active(sandbox, TEST_CHAR_ID)
    context = await pipeline.context.fetch(scope.uid, query, recall_policy=policy, query_free_fallback=True)
    assert ('ACKNOWLEDGEMENT EPISODE' in context['episodic_result']) == expected
    if query != 'coffee':
        provider.assert_not_awaited()
        assert context['event_search_result'] == context['memory_dossier_context'] == ''
        assert context['web_recall_result'] == context['episodic_fallback_result'] == ''
