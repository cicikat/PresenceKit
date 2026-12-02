"""Scheduler subjects stay anchored; spontaneous episodes only fill a separate empty layer."""
import time
from unittest.mock import AsyncMock

import pytest

from tests.fixtures.public_assets import TEST_CHAR_ID
from tests.test_n2_fetch_context_side_effects import chars_tree, registry, _make_pipeline, _write_active


@pytest.fixture
def proactive_history(sandbox, monkeypatch, registry):
    from core.memory import embedding, episodic_memory, event_store
    from core.memory.scope import MemoryScope
    scope = MemoryScope.reality_scope('proactive-owner', TEST_CHAR_ID)
    now = time.time()
    for key, age, body in [('coffee', 1, 'coffee topic evidence'), ('hiking', 60, 'hiking older evidence')]:
        assert event_store.append_event(scope, {'event_id': key + ':user', 'turn_id': key,
            'occurred_at': now - age * 86400, 'actor': 'user', 'kind': 'user_message',
            'memory_text': body}).ok
    episodic_memory._save_memories(scope.uid, [
        {'id': 'coffee-episode', 'timestamp': now - 86400, 'topic_keywords': ['coffee'],
         'narrative_summary': 'coffee TOPICAL NARRATIVE', 'strength': .8, 'source_event_ids': ['coffee:user']},
        {'id': 'hiking-episode', 'timestamp': now - 60 * 86400, 'topic_keywords': ['hiking'],
         'narrative_summary': 'hiking SPONTANEOUS NARRATIVE', 'strength': .9, 'source_event_ids': ['hiking:user']},
    ], char_id=TEST_CHAR_ID)
    monkeypatch.setattr(embedding, 'embed', AsyncMock(return_value=[[0.0] * 1024]))
    pipeline = _make_pipeline(TEST_CHAR_ID, registry)
    _write_active(sandbox, TEST_CHAR_ID)
    return scope, pipeline


@pytest.mark.asyncio
@pytest.mark.parametrize('entry', ['send', 'compose'])
@pytest.mark.parametrize('query', ['coffee', '我们认识多久了'])
async def test_scheduler_preserves_topic_and_longterm(proactive_history, monkeypatch, entry, query):
    from core import pipeline_registry
    from core.scheduler import loop
    from tests.test_pipeline_send_gate import _setup_pipeline_send, _allow_dream_guard
    scope, pipeline = proactive_history
    monkeypatch.setattr(pipeline_registry, '_pipeline', pipeline)
    _setup_pipeline_send(monkeypatch, owner_id=scope.uid, pipeline=pipeline)
    _allow_dream_guard(monkeypatch)
    seen = []
    original_build = pipeline.build_prompt
    def build(uid, content, context, **kw):
        seen.append(context)
        return original_build(uid, content, context, **kw)
    monkeypatch.setattr(pipeline, 'build_prompt', build)
    monkeypatch.setattr(pipeline.generation, 'run_llm', AsyncMock(return_value='generated reply'))
    if entry == 'compose':
        result = await loop._compose_trigger_reply(scope.uid, TEST_CHAR_ID, 'director prompt', search_query=query)
    else:
        result = await loop._pipeline_send('director prompt', search_query=query,
            trigger_name='legacy_topic_fixture', char_id=TEST_CHAR_ID, write_trigger_stub=False)
    assert result == 'generated reply'
    assert seen
    if query == 'coffee':
        assert 'coffee TOPICAL NARRATIVE' in seen[-1]['episodic_result']
        assert 'coffee topic evidence' in seen[-1]['event_search_result']
    else:
        assert seen[-1]['long_term_query']
        assert 'hiking SPONTANEOUS NARRATIVE' in seen[-1]['episodic_result']
    assert seen[-1]['episodic_fallback_result'] == ''


@pytest.mark.asyncio
async def test_no_episode_match_puts_spontaneous_in_its_own_layer(proactive_history):
    scope, pipeline = proactive_history
    result = await pipeline.context.fetch(scope.uid, 'unrelated astronomy', query_free_fallback=True)
    assert result['episodic_result'] == ''
    assert 'hiking SPONTANEOUS NARRATIVE' in result['episodic_fallback_result']
