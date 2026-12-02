"""Agent uses every admitted history layer, preserving redaction and canonical visibility."""
import pytest

from tests.fixtures.public_assets import TEST_CHAR_ID
from tests.test_n2_fetch_context_side_effects import chars_tree, registry
from tests.test_t7c1_layer_audit import layered_history


@pytest.mark.asyncio
@pytest.mark.parametrize('layers', ['event', 'dossier', 'episode', 'mixed'])
async def test_agent_retains_admitted_layers(layered_history, layers):
    from core.agent_runtime.agent_context import build_agent_context
    from core.agent_runtime.models import TaskPrincipal
    from core.memory import episodic_memory
    scope, pipeline, config, _ = layered_history
    query = 'coffee'
    if layers in {'event', 'episode'}:
        config['memory_dossiers']['prompt_injection'] = False
    if layers == 'event':
        episodic_memory._save_memories(scope.uid, [], char_id=TEST_CHAR_ID)
    elif layers == 'episode':
        query = 'azure'
        episodic_memory._save_memories(scope.uid, [{'id': 'azure-episode', 'timestamp': 1002,
            'topic_keywords': ['azure'], 'strength': .9, 'narrative_summary': 'AZURE EPISODE',
            'source_event_ids': ['episode:user']}], char_id=TEST_CHAR_ID)
    elif layers == 'dossier':
        config['memory_dossiers']['suppression'] = 'global'
    context = await build_agent_context(TaskPrincipal.reality(scope.uid, TEST_CHAR_ID), query)
    history = context['related_reality_history']
    expected = {
        'event': ['raw canonical proof'], 'dossier': ['DOSSIER UNDERSTANDING'],
        'episode': ['AZURE EPISODE'], 'mixed': ['DOSSIER UNDERSTANDING', 'raw canonical proof', 'EPISODE NARRATIVE'],
    }
    assert all(marker in history for marker in expected[layers]), history
    assert len(history) <= 1100
    if layers == 'dossier':
        assert 'raw canonical proof' not in history and 'EPISODE NARRATIVE' not in history


@pytest.mark.asyncio
async def test_agent_derived_history_redacts_and_honors_withdrawal(layered_history):
    from core.agent_runtime.agent_context import build_agent_context
    from core.agent_runtime.models import TaskPrincipal
    from core.memory import episodic_memory, event_store
    scope, _, config, _ = layered_history
    config['memory_dossiers']['prompt_injection'] = False
    episodic_memory._save_memories(scope.uid, [{'id': 'private-episode', 'timestamp': 1002,
        'topic_keywords': ['azure'], 'strength': .9,
        'narrative_summary': 'AZURE PRIVATE EPISODE password=synthetic-agent-only ' + 'tail ' * 400,
        'source_event_ids': ['episode:user']}], char_id=TEST_CHAR_ID)
    actor = TaskPrincipal.reality(scope.uid, TEST_CHAR_ID)
    history = (await build_agent_context(actor, 'azure'))['related_reality_history']
    assert 'AZURE PRIVATE EPISODE' in history and '[REDACTED]' in history
    assert 'synthetic-agent-only' not in history and len(history) <= 1100
    assert event_store.tombstone_event(scope, 'episode:user').ok
    assert (await build_agent_context(actor, 'azure'))['related_reality_history'] == ''
