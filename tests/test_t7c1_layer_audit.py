"""State audit follows rendered layers, including dossier suppression."""
import re
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from tests.fixtures.public_assets import TEST_CHAR_ID
from tests.test_n2_fetch_context_side_effects import chars_tree, registry, _make_pipeline, _write_active


@pytest.fixture
def layered_history(sandbox, registry, monkeypatch):
    from core import config_loader, state_composer
    from core.memory import dossiers, embedding, episodic_memory, event_store
    from core.memory.scope import MemoryScope
    scope = MemoryScope.reality_scope('layered-owner', TEST_CHAR_ID)
    for index, key in enumerate(['dossier', 'raw', 'episode']):
        assert event_store.append_event(scope, {'event_id': key + ':user', 'turn_id': key,
            'occurred_at': 1000 + index, 'actor': 'user', 'kind': 'user_message',
            'memory_text': 'coffee ' + key + ' canonical proof'}).ok
    dossier_id, occurrence_id = uuid4().hex, uuid4().hex
    dossiers.apply_operations(scope, [
        {'action': 'create_dossier', 'dossier_id': dossier_id, 'title': 'coffee'},
        {'action': 'create_occurrence', 'occurrence_id': occurrence_id, 'participants': [],
         'time_certainty': 'unknown', 'assertion_kind': 'user_stated',
         'evidence': [{'reference_kind': 'event', 'source_id': 'dossier:user', 'source_revision': '1'}]},
        {'action': 'attach_occurrence', 'dossier_id': dossier_id, 'occurrence_id': occurrence_id, 'expected_revision': 1},
        {'action': 'revise_understanding', 'dossier_id': dossier_id, 'expected_revision': 2,
         'summary': 'coffee DOSSIER UNDERSTANDING', 'supporting_occurrence_ids': [occurrence_id],
         'counterexample_occurrence_ids': [], 'coverage_ingest_seq': 3},
    ], operation_id=uuid4().hex, actor='character', chain='owner_chat')
    episodic_memory._save_memories(scope.uid, [{'id': 'layer-episode', 'timestamp': 1002,
        'topic_keywords': ['coffee'], 'strength': .9, 'narrative_summary': 'coffee EPISODE NARRATIVE',
        'source_event_ids': ['episode:user']}], char_id=TEST_CHAR_ID)
    config = dict(config_loader.get_config())
    config['memory_dossiers'] = {'suppression': 'overlap'}
    monkeypatch.setattr(config_loader, 'get_config', lambda *a, **kw: config)
    monkeypatch.setattr(state_composer, 'enabled_for', lambda *a: True)
    monkeypatch.setattr(embedding, 'embed', AsyncMock(return_value=[[0.0] * 1024]))
    pipeline = _make_pipeline(TEST_CHAR_ID, registry)
    _write_active(sandbox, TEST_CHAR_ID)
    return scope, pipeline, config, dossier_id


@pytest.mark.asyncio
@pytest.mark.parametrize('mode', ['global', 'overlap'])
async def test_audit_only_attributes_rendered_evidence(layered_history, mode):
    from core import config_loader
    from core.state_composer import compose_shadow_packet
    scope, pipeline, config, dossier_id = layered_history
    config['memory_dossiers']['suppression'] = mode
    assert config_loader.get_config()['memory_dossiers']['suppression'] == mode
    context = await pipeline.context.fetch(scope.uid, 'coffee')
    assert 'DOSSIER UNDERSTANDING' in context['memory_dossier_context']
    assert bool(context['event_search_result']) == (mode == 'overlap'), context
    trace = context['_state_trace']
    rendered_raw = re.findall(r'\[event_id=(\S+)', context['event_search_result'])
    assert set(trace['event_log_event_ids']) == set(rendered_raw)
    assert set(trace['event_log_ids']) == {value.removesuffix(':user') for value in rendered_raw}
    assert trace['dossier_ids'] == [dossier_id] and trace['dossier_event_ids'] == ['dossier:user']
    assert trace['episodic_event_ids'] == (['episode:user'] if mode == 'overlap' else [])
    result = pipeline.build_prompt(scope.uid, 'coffee', context)
    messages = result[0] if isinstance(result, tuple) else result
    packet = compose_shadow_packet(context, {'messages': messages, 'debug_info': {}}, query='coffee')
    by_layer = {item['layer']: item for item in packet['layers']}
    assert by_layer['6b_memory_dossiers']['item_ids'] == [dossier_id]
    if mode == 'global':
        assert context['event_search_result'] == context['episodic_result'] == ''
        assert '6b_event_search' not in by_layer
    else:
        assert 'EPISODE NARRATIVE' in context['episodic_result']
        assert set(by_layer['6b_event_search']['item_ids']) == {'raw', 'episode'}
    assert 'DOSSIER UNDERSTANDING' not in str(packet)
