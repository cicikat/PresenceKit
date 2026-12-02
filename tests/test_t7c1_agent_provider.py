"""Work-session goals must stay inside the approved local recall boundary."""
from unittest.mock import AsyncMock

import pytest

from tests.fixtures.public_assets import TEST_CHAR_ID
from tests.test_n2_fetch_context_side_effects import chars_tree, registry


@pytest.mark.asyncio
async def test_sensitive_agent_goal_never_reaches_embedding_provider(sandbox, monkeypatch, registry):
    from core.agent_runtime.agent_context import build_agent_context
    from core.agent_runtime.models import TaskPrincipal
    from core.memory import embedding, event_store
    from core.memory.scope import MemoryScope

    scope = MemoryScope.reality_scope('local-agent', TEST_CHAR_ID)
    assert event_store.append_event(scope, {'event_id': 'local:user', 'turn_id': 'local',
        'actor': 'user', 'kind': 'user_message', 'memory_text': 'coffee agreed notebook'}).ok
    provider = AsyncMock(return_value=[[1., 0.]])
    monkeypatch.setattr(embedding, 'embed', provider)
    result = await build_agent_context(TaskPrincipal.reality(scope.uid, TEST_CHAR_ID),
        'coffee PRIVATE TASK INSTRUCTION')
    assert 'coffee agreed notebook' in result['related_reality_history']
    provider.assert_not_awaited()
