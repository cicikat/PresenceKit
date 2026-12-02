"""Real query-free selection remains identifiable through rendering and state audit."""
import pytest

from tests.test_t7c1_proactive_recall import chars_tree, registry, proactive_history


@pytest.mark.asyncio
async def test_spontaneous_selection_has_query_free_reason(proactive_history, monkeypatch):
    from core import state_composer
    from core.memory import event_recall
    scope, pipeline = proactive_history
    monkeypatch.setattr(state_composer, 'enabled_for', lambda *a: True)
    selected = await event_recall.fetch(scope, 'unrelated astronomy', char_name='Public character',
        recall_policy='spontaneous', embed_if_missing=False)
    assert 'hiking SPONTANEOUS NARRATIVE' in selected['episodic_result']
    assert selected['trace']['derived_matches'] == ['query_free']
    context = await pipeline.context.fetch(scope.uid, 'unrelated astronomy', query_free_fallback=True)
    result = pipeline.build_prompt(scope.uid, 'unrelated astronomy', context)
    messages = result[0] if isinstance(result, tuple) else result
    assert any('hiking SPONTANEOUS NARRATIVE' in m.get('content', '') for m in messages)
    packet = state_composer.compose_shadow_packet(context, {'messages': messages}, query='unrelated astronomy')
    layer = next(item for item in packet['layers'] if item['layer'] == '6c_episodic_fallback')
    assert layer['reason'] == 'query_free' and layer['source'] != 'unknown'
    assert layer['item_ids'] == ['hiking-episode']
    assert 'SPONTANEOUS NARRATIVE' not in str(packet)
