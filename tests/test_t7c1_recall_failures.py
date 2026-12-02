"""Recall outages must leave independent Reality/Agent context usable without secrets in logs."""
import sqlite3
from unittest.mock import AsyncMock

import pytest

from tests.test_n2_fetch_context_side_effects import (
    chars_tree, registry, _make_pipeline, _write_active,
)
from tests.fixtures.public_assets import TEST_CHAR_ID


@pytest.mark.asyncio
@pytest.mark.parametrize('boundary', ['visibility', 'sqlite', 'episodic', 'embedding'])
@pytest.mark.parametrize('caller', ['chat', 'proactive', 'agent'])
async def test_recall_failure_keeps_independent_context(sandbox, monkeypatch, registry, boundary, caller, caplog):
    from core.memory import event_store, event_query, episodic_memory, embedding, user_facts, user_identity
    from core.memory.scope import MemoryScope
    from core.agent_runtime.agent_context import build_agent_context
    from core.agent_runtime.models import TaskPrincipal
    import core.recall_trace as recall_trace

    scope = MemoryScope.reality_scope('failure-owner', TEST_CHAR_ID)
    assert event_store.append_event(scope, {'event_id': 'known:user', 'turn_id': 'known',
        'actor': 'user', 'kind': 'user_message', 'memory_text': 'coffee canonical evidence'}).ok
    pipeline = _make_pipeline(TEST_CHAR_ID, registry)
    _write_active(sandbox, TEST_CHAR_ID)
    monkeypatch.setattr(user_facts, 'format_for_prompt', lambda *a, **kw: 'independent user fact')
    monkeypatch.setattr(user_identity, 'format_for_prompt', AsyncMock(return_value='independent relationship'))
    monkeypatch.setattr(embedding, 'embed', AsyncMock(return_value=[[1., 0.]]))

    def fail(*a, **kw):
        raise sqlite3.OperationalError('PRIVATE QUERY BODY')

    if boundary == 'visibility':
        monkeypatch.setattr(event_query, 'has_recallable_evidence', fail)
    elif boundary == 'sqlite':
        monkeypatch.setattr(event_query, 'read_session', fail)
    elif boundary == 'episodic':
        monkeypatch.setattr(episodic_memory, '_load_memories', fail)
    else:
        monkeypatch.setattr(embedding, 'embed', AsyncMock(side_effect=RuntimeError('PRIVATE QUERY BODY')))
    traces = []
    monkeypatch.setattr(recall_trace, 'write_trace', lambda u, c, trace: traces.append(trace))
    if caller == 'agent':
        result = await build_agent_context(TaskPrincipal.reality(scope.uid, TEST_CHAR_ID), 'coffee')
        assert result['user_facts'] == 'independent user fact'
        assert result['relationship_observations'] == 'independent relationship'
    else:
        result = await pipeline.context.fetch(scope.uid, 'coffee', query_free_fallback=caller == 'proactive')
        assert result['user_facts_text'] == 'independent user fact'
        assert result['user_identity_text'] == 'independent relationship'
        assert traces[-1]['event_recall']['status'] == ('ok' if boundary == 'embedding' else 'failed')
        assert traces[-1]['query'] == ''
    if caller == 'agent' and boundary == 'embedding':
        # Agent policy prevents this provider fault from being reached at all.
        embedding.embed.assert_not_awaited()
    else:
        assert 'primary recall failed boundary=' in caplog.text
    assert 'PRIVATE QUERY BODY' not in caplog.text
