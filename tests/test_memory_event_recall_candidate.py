"""Event-only candidate goes through the real prompt boundary, never legacy recall."""
import asyncio
import pytest
from tests.fixtures.public_assets import TEST_CHAR_ID,TEST_PEER_CHAR_ID
from core.memory.scope import MemoryScope


@pytest.fixture
def evidence(sandbox):
    from core.memory.event_store import append_event
    scope=MemoryScope.reality_scope('candidate_owner',TEST_CHAR_ID)
    for event_id,turn,ts,source,body in (
        ('earlier:user','earlier',1000,'user_chat','coffee evidence earlier'),
        ('latest:user','latest',2000,'user_chat','coffee evidence latest'),
        ('outside:user','outside',3000,'user_chat','coffee outside time'),
        ('isolated:user','isolated',1500,'web','coffee isolated secret'),
    ):
        assert append_event(scope,{'event_id':event_id,'turn_id':turn,'occurred_at':ts,'actor':'user',
            'kind':'user_message','source':source,'memory_text':body}).ok
    peer=MemoryScope.reality_scope(scope.uid,TEST_PEER_CHAR_ID)
    assert append_event(peer,{'event_id':'peer:user','turn_id':'peer','occurred_at':1800,
        'actor':'user','kind':'user_message','memory_text':'coffee foreign role'}).ok
    return scope


def test_candidate_scope_time_order_and_existing_prompt_layer(evidence,monkeypatch):
    from core.memory.event_recall import build_candidate_context
    from core.memory import event_log,episodic_memory
    from core.character_loader import load
    from core.prompt_builder import build
    def forbidden(*args,**kwargs):raise AssertionError('legacy recall cannot be a candidate fallback')
    monkeypatch.setattr(event_log,'search',forbidden)
    monkeypatch.setattr(episodic_memory,'retrieve_mixed',forbidden)
    result=build_candidate_context(evidence,'coffee evidence',occurred_after=1000,occurred_before=2000)
    assert result['event_ids'][:2]==['latest:user','earlier:user']
    assert 'isolated secret' not in result['prompt_text'] and 'foreign role' not in result['prompt_text']
    assert 'outside time' not in result['prompt_text']
    messages=build(load(TEST_CHAR_ID),evidence.uid,'remember coffee',[],{}, {},[],
        event_search_result=result['prompt_text'],char_id=TEST_CHAR_ID)
    if isinstance(messages,tuple):messages=messages[0]
    layer=next(m for m in messages if m.get('_layer')=='6b_event_search')
    assert result['prompt_text'] in layer['content']
    assert not any(m.get('_layer') in {'6c_episodic','6c.1_episodic_fallback'} for m in messages)
    assert result['semantic_vector_parity']=='not_verified'


def test_candidate_char_and_estimated_token_limits(evidence):
    from core.memory.event_recall import build_candidate_context
    result=build_candidate_context(evidence,'coffee evidence',max_chars=200,token_budget=30)
    assert len(result['prompt_text'])<=120
    assert result['estimated_tokens']<=30 and result['truncated']


@pytest.mark.asyncio
async def test_candidate_withdrawal_restore_cycle_keeps_real_ids(evidence,monkeypatch):
    from core import conversation_recovery as recovery
    from core.memory.event_recall import build_candidate_context
    with monkeypatch.context() as patch:
        patch.setattr(recovery,'_apply',lambda *args:(_ for _ in ()).throw(OSError('fixture projection failure')))
        deleted=await recovery.delete(evidence,turn_id='latest',operation_id='candidate_delete',label='desktop_fixture')
    hidden=build_candidate_context(evidence,'coffee evidence')
    assert 'latest:user' not in hidden['event_ids']
    await recovery.repair(evidence,deleted['deletion_id'])
    await recovery.restore(evidence,deletion_id=deleted['deletion_id'],operation_id='candidate_restore',expected_revision=deleted['revision'])
    assert 'latest:user' in build_candidate_context(evidence,'coffee evidence')['event_ids']


def test_recall_distinct_scores_incremental_append_and_snapshot(evidence):
    """Long queries cannot alias score bits, duplicate rows, or leak future rows."""
    from core.memory import event_query, event_store
    query = 'coffee evidence and an unrelated long query with many tokens'
    def recall():
        return event_query.recall_seeds(evidence, text=query, limit=8)['items']
    initial = recall()
    ids = [row['event_id'] for row in initial]
    assert len(ids) == len(set(ids))
    assert ids.index('latest:user') < ids.index('outside:user')
    assert event_store.append_event(evidence, {
        'event_id': 'appended:user', 'turn_id': 'appended', 'occurred_at': 4000,
        'actor': 'user', 'kind': 'user_message', 'source': 'user_chat',
        'memory_text': query,
    }).ok
    assert recall()[0]['event_id'] == 'appended:user'
    with event_query.read_session(evidence, as_of_ingested=3500):
        assert not event_query.recall_seeds(evidence, text=query, limit=8)['items']


@pytest.mark.asyncio
async def test_first_index_build_after_completed_withdrawal_can_restore(evidence):
    """A cache first built on tombstones must index the formally restored text."""
    from core import conversation_recovery as recovery
    from core.memory.event_recall import build_candidate_context
    deleted = await recovery.delete(evidence, turn_id='latest',
        operation_id='first_build_delete', label='desktop_fixture')
    assert 'latest:user' not in build_candidate_context(evidence, 'coffee evidence')['event_ids']
    await recovery.restore(evidence, deletion_id=deleted['deletion_id'],
        operation_id='first_build_restore', expected_revision=deleted['revision'])
    assert 'latest:user' in build_candidate_context(evidence, 'coffee evidence')['event_ids']
