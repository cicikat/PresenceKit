"""The formal observation route exposes metadata for rendered hits, without memory text."""
import json

import pytest

from tests.fixtures.public_assets import TEST_CHAR_ID
from tests.test_observability_endpoints import _client, _headers
from tests.test_t7c1_proactive_recall import chars_tree, registry, proactive_history
from tests.test_t7c1_layer_audit import layered_history


def observed_trace(scope, monkeypatch):
    response = _client(monkeypatch).get(
        f'/observe/recall/{scope.uid}?char_id={TEST_CHAR_ID}', headers=_headers())
    assert response.status_code == 200
    return response.json()['records'][-1]


@pytest.mark.asyncio
@pytest.mark.parametrize('query,fallback', [('coffee', False), ('unrelated astronomy', True)])
async def test_per_hit_metadata_survives_real_trace_route(proactive_history, monkeypatch, query, fallback):
    scope, pipeline = proactive_history
    context = await pipeline.context.fetch(scope.uid, query, query_free_fallback=True)
    field = 'episodic_fallback_hits' if fallback else 'episodic_hits'
    assert 'NARRATIVE' in context['episodic_fallback_result' if fallback else 'episodic_result']
    record = observed_trace(scope, monkeypatch)
    hits = record[field]
    assert hits and all(isinstance(hit, dict) for hit in hits), hits
    hit = hits[0]
    assert hit['id'] == ('hiking-episode' if fallback else 'coffee-episode')
    assert hit['bucket'] == ('long' if fallback else 'recent')
    assert hit['match'] == ('query_free' if fallback else 'keyword')
    assert isinstance(hit['score'], (int, float)) and hit['score'] > 0
    assert record['episodic_fallback_used'] == fallback
    if fallback:
        assert record['episodic_hits'] == []
        # Working-thread evidence remains independently available alongside
        # query-free episodic fallback; it is now actually injected and audited.
        raw_ids = {row['id'] for row in record['event_log_hits']}
        assert all(event_id in context['event_search_result'] for event_id in raw_ids)
        assert 'sim' not in hit
    else:
        raw = record['event_log_hits']
        assert raw and all(isinstance(row, dict) for row in raw)
        assert raw[0]['id'] == 'coffee:user' and raw[0]['turn_id'] == 'coffee'
        assert raw[0]['score'] > 0 and raw[0]['match'] == 'keyword'
    metadata = json.dumps([record[name] for name in ('episodic_hits', 'episodic_fallback_hits', 'event_log_hits')])
    assert 'NARRATIVE' not in metadata and 'topic evidence' not in metadata
    assert 'older evidence' not in metadata and 'summary' not in metadata and 'kw' not in hit


@pytest.mark.asyncio
async def test_suppressed_hits_do_not_appear_in_formal_audit(layered_history, monkeypatch):
    scope, pipeline, config, _ = layered_history
    config['memory_dossiers']['suppression'] = 'global'
    context = await pipeline.context.fetch(scope.uid, 'coffee')
    assert context['memory_dossier_context'] and context['event_search_result']
    assert 'dossier:user' not in context['event_search_result']
    assert 'EPISODE NARRATIVE' in context['episodic_result']
    record = observed_trace(scope, monkeypatch)
    assert record['episodic_hits'] and record['event_log_hits']
    assert record['episodic_fallback_hits'] == []
    assert 'dossier:user' not in {hit['id'] for hit in record['event_log_hits']}


@pytest.mark.asyncio
async def test_trace_redacts_sensitive_query_and_omits_unrendered_hits(proactive_history, monkeypatch):
    from core.memory import event_recall
    scope, pipeline = proactive_history
    await pipeline.context.fetch(scope.uid, 'coffee password=synthetic-query-secret')
    record = observed_trace(scope, monkeypatch)
    assert 'coffee' in record['query'] and '[REDACTED]' in record['query']
    assert 'synthetic-query-secret' not in json.dumps(record)
    tiny = await event_recall.fetch(scope, 'coffee', char_name='Public character',
        embed_if_missing=False, max_chars=0)
    assert tiny['prompt_text'] == ''
    assert tiny['trace']['episodic_hits'] == tiny['trace']['event_log_hits'] == []
