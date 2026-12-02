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
    assert result['retrieval_mode']=='event_evidence_unified'
    assert result['semantic_status']=='not_requested'


def test_candidate_char_and_estimated_token_limits(evidence):
    from core.memory.event_recall import build_candidate_context
    result=build_candidate_context(evidence,'coffee evidence',max_chars=200,token_budget=30)
    assert len(result['prompt_text'])<=120
    assert result['estimated_tokens']<=30 and result['truncated']


def test_long_canonical_events_keep_each_seed_and_relevant_passage(sandbox):
    """One long first hit must not consume the entire evidence prompt budget."""
    from core.memory import event_store
    from core.memory.event_recall import build_candidate_context
    scope=MemoryScope.reality_scope('excerpt_owner',TEST_CHAR_ID)
    expected=set()
    for index in range(3):
        event_id=f'excerpt-{index}:user';expected.add(event_id)
        assert event_store.append_event(scope,{'event_id':event_id,'turn_id':f'excerpt-{index}',
            'actor':'user','kind':'user_message','occurred_at':1000+index,
            'memory_text':'unrelated preamble '*150+f'coffee repair decision {index} retained.'}).ok
    result=build_candidate_context(scope,'coffee repair decision')
    assert set(result['event_ids'])==expected
    assert all(f'coffee repair decision {index} retained.' in result['prompt_text'] for index in range(3))
    assert result['chars']<=2000 and result['estimated_tokens']<=512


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


def test_unified_semantics_and_derived_lineage_precede_limits(evidence, monkeypatch):
    """Pure semantic hits reuse the index; closer foreign/orphan rows cannot crowd them out."""
    from core.memory import episodic_memory, vector_store
    from core.memory.event_recall import build_candidate_context
    monkeypatch.setattr(vector_store, '_configured_dim', lambda: 2)
    episodic_memory._save_memories(evidence.uid, [
        {'id':'valid-narrative','timestamp':1000,'strength':0.9,'status':'open',
         'narrative_summary':'public semantic narrative','raw_facts':['unrelated public fact'],
         'source_event_ids':['earlier:user']},
        {'id':'orphan-narrative','timestamp':1000,'strength':1,'status':'open',
         'narrative_summary':'orphan private prose','source_event_ids':['absent-evidence']},
        {'id':'isolated-narrative','timestamp':1000,'strength':1,'status':'open',
         'narrative_summary':'isolated narrative prose','source_event_ids':['isolated:user']},
    ], char_id=evidence.character_id)
    for number in range(20):
        vector_store._upsert_sync(evidence.uid,evidence.character_id,'event','unowned-'+str(number),0,'untrusted preview',[1,0])
    vector_store._upsert_sync(evidence.uid,evidence.character_id,'episodic','orphan-narrative',0,'orphan preview',[1,0])
    vector_store._upsert_sync(evidence.uid,evidence.character_id,'episodic','valid-narrative',0,'wrong preview must not render',[0.99,0.01])
    vector_store._upsert_sync(evidence.uid,evidence.character_id,'event','latest:user',0,'wrong event preview',[0.99,0.01])
    def forbidden(*args,**kwargs):
        raise AssertionError('runtime legacy reader is forbidden')
    from core.memory import event_log
    monkeypatch.setattr(event_log,'search',forbidden)
    monkeypatch.setattr(episodic_memory,'retrieve_mixed',forbidden)
    result=build_candidate_context(evidence,'azure mammals',settings={'query_vec':[1,0], 'char_name':'Public character'})
    assert result['semantic_status']=='ok'
    assert 'latest:user' in result['event_ids'] and 'earlier:user' in result['event_ids']
    assert 'public semantic narrative' in result['episodic_result']
    assert result['derived_rejections']==2
    assert all(value not in result['prompt_text'] for value in ('orphan private','isolated narrative','wrong preview','wrong event preview'))


def test_persistent_lexical_index_survives_process_restart_without_rebuild(evidence, sandbox):
    """A fresh process reads prepared FTS directly and cannot tokenize evidence."""
    import json
    import subprocess
    import sys
    from pathlib import Path
    worker = '''import sys,json
from pathlib import Path
import core.sandbox as sandbox
paths=sandbox.DataPaths(mode='production')
paths._base=Path(sys.argv[1]);paths._project_root=Path(sys.argv[1])
sandbox._instance=paths
from core.memory import event_recall_index,event_query
from core.memory.scope import MemoryScope
def forbidden(*args):raise AssertionError('query rebuilt corpus')
event_recall_index.ngram_tokens=forbidden
scope=MemoryScope.reality_scope(sys.argv[2],sys.argv[3])
print(json.dumps([item['event_id'] for item in event_query.recall_seeds(scope,text='coffee evidence',limit=3)['items']]))
'''
    result=subprocess.run([sys.executable,'-B','-c',worker,str(sandbox._base),evidence.uid,evidence.character_id],
        cwd=Path(__file__).resolve().parents[1],capture_output=True,text=True,check=True)
    assert json.loads(result.stdout)[:2]==['latest:user','earlier:user']


@pytest.mark.asyncio
async def test_unified_primary_entry_builds_existing_prompt_layers(evidence, monkeypatch):
    """The new reader's actual async entry reuses embedding and prompt contracts."""
    from core.memory import episodic_memory, vector_store, embedding
    from core.memory.event_recall import fetch
    from core.character_loader import load
    from core.prompt_builder import build
    monkeypatch.setattr(vector_store,'_configured_dim',lambda:2)
    async def embed_query(texts):
        assert texts==['azure mammals']
        return [[1,0]]
    monkeypatch.setattr(embedding,'embed',embed_query)
    episodic_memory._save_memories(evidence.uid,[{
        'id':'primary-narrative','timestamp':1000,'strength':0.9,'status':'open',
        'narrative_summary':'public primary narrative','source_event_ids':['earlier:user'],
    }],char_id=evidence.character_id)
    vector_store._upsert_sync(evidence.uid,evidence.character_id,'episodic','primary-narrative',0,'unused preview',[1,0])
    result=await fetch(evidence,'azure mammals',char_name='Public character')
    assert result['semantic_status']=='ok' and 'earlier:user' in result['event_ids']
    messages=build(load(TEST_CHAR_ID),evidence.uid,'azure mammals',[],{},{},[],
        event_search_result=result['event_search_result'],episodic_result=result['episodic_result'],
        memory_dossier_context=result['memory_dossier_context'],char_id=TEST_CHAR_ID)
    if isinstance(messages,tuple):messages=messages[0]
    assert any('public primary narrative' in message['content'] for message in messages)
    assert 'unused preview' not in str(messages)


@pytest.mark.asyncio
async def test_primary_inactive_scope_and_explicit_skip_never_call_embedding(sandbox,monkeypatch):
    from core.memory import embedding
    from core.memory.event_recall import fetch
    def forbidden(*args,**kwargs):raise AssertionError('no evidence or explicit skip needs no model')
    monkeypatch.setattr(embedding,'embed',forbidden)
    scope=MemoryScope.reality_scope('inactive_owner',TEST_CHAR_ID)
    empty=await fetch(scope,'a specific historical question',char_name='Public character')
    assert empty['semantic_status']=='not_needed_no_evidence' and not empty['event_ids']
    skipped=await fetch(scope,'a specific historical question',char_name='Public character',recall_policy='none')
    assert skipped['trace']['status']=='skipped'


@pytest.mark.asyncio
async def test_primary_half_open_time_bounds_exclude_expanded_end_event(evidence,monkeypatch):
    from core.memory.event_recall import fetch
    from core.memory import vector_store
    monkeypatch.setattr(vector_store,'_configured_dim',lambda:2)
    vector_store._upsert_sync(evidence.uid,evidence.character_id,'event','earlier:user',1000,'unused',[1,0])
    vector_store._upsert_sync(evidence.uid,evidence.character_id,'event','latest:user',2000,'unused',[1,0])
    result=await fetch(evidence,'coffee evidence',char_name='Public character',
        occurred_after=1000,occurred_before=2000,query_vec=[1,0])
    assert 'earlier:user' in result['event_ids']
    assert 'latest:user' not in result['event_ids'] and 'outside:user' not in result['event_ids']


def test_read_batch_rebinds_if_sandbox_owner_changes(evidence,sandbox,monkeypatch,tmp_path):
    from core.memory import event_query,event_store
    import core.sandbox as storage
    with event_query.read_session(evidence):
        assert event_query.get_event(evidence,'latest:user')['memory_text']=='coffee evidence latest'
        other=storage.DataPaths(mode='production')
        other._base=tmp_path/'other-root';other._project_root=tmp_path/'other-root'
        with monkeypatch.context() as patch:
            patch.setattr(storage,'_instance',other)
            assert event_store.append_event(evidence,{'event_id':'latest:user','turn_id':'latest','actor':'user',
                'kind':'user_message','memory_text':'independent scope owner'}).ok
            assert event_query.get_event(evidence,'latest:user')['memory_text']=='independent scope owner'
        assert event_query.get_event(evidence,'latest:user')['memory_text']=='coffee evidence latest'


@pytest.mark.asyncio
async def test_shadow_counts_actual_narrative_lineage_before_bounding_id_trace(sandbox,monkeypatch):
    from core.memory import event_store,episodic_memory,vector_store,event_shadow_recall
    scope=MemoryScope.reality_scope('lineage_budget_owner',TEST_CHAR_ID)
    ids=['proof-'+str(index)+':user' for index in range(40)]
    for index,event_id in enumerate(ids):
        assert event_store.append_event(scope,{'event_id':event_id,'turn_id':'proof-'+str(index),
            'actor':'user','kind':'user_message','memory_text':'public canonical witness','occurred_at':1000+index}).ok
    episodic_memory._save_memories(scope.uid,[{'id':'proof-narrative','timestamp':1000,'strength':0.9,
        'narrative_summary':'public evidence-backed narrative','source_event_ids':ids}],char_id=TEST_CHAR_ID)
    monkeypatch.setattr(vector_store,'_configured_dim',lambda:2)
    vector_store._upsert_sync(scope.uid,TEST_CHAR_ID,'episodic','proof-narrative',1000,'untrusted preview',[1,0])
    settings={'enabled':True,'query_vec':[1,0],'timeout_ms':300,'max_trace_ids':24}
    result=await event_shadow_recall.run_shadow_recall(scope,'银紫色海豚迁徙',settings=settings,
        old_results=[{'source_event_ids':ids}])
    assert result['status']=='ok' and result['event_coverage']==1
    assert result['old_mapped_event_count']==40 and result['new_event_count']==40
    assert len(result['new_event_ids'])==24 and result['trace_ids_truncated']
    assert 'public evidence-backed narrative' not in str(result)
    assert event_store.tombstone_event(scope,ids[0]).ok
    hidden=await event_shadow_recall.run_shadow_recall(scope,'银紫色海豚迁徙',settings=settings,
        old_results=[{'source_event_ids':ids}])
    assert hidden['event_coverage']==0 and not hidden['new_event_ids']


@pytest.mark.asyncio
async def test_spontaneous_mode_reuses_existing_proactive_selection_without_embedding(evidence,monkeypatch):
    from core.memory import episodic_memory,embedding
    from core.memory.event_recall import fetch
    episodic_memory._save_memories(evidence.uid,[{'id':'proactive-public','timestamp':1000,'strength':0.9,
        'narrative_summary':'public proactive memory','source_event_ids':['earlier:user']}],char_id=TEST_CHAR_ID)
    def forbidden(*args,**kwargs):raise AssertionError('explicit proactive selection needs no query embedding')
    monkeypatch.setattr(embedding,'embed',forbidden)
    expected=episodic_memory.retrieve_fallback(evidence.uid,[],char_id=TEST_CHAR_ID)
    result=await fetch(evidence,'a deliberate proactive memory cue',char_name='Public character',recall_policy='spontaneous')
    assert result['episode_ids']==[memory['id'] for memory in expected]==['proactive-public']
    assert 'public proactive memory' in result['episodic_result'] and result['semantic_status']=='not_requested'


def test_unified_derived_selection_equals_existing_ranker_on_admitted_evidence(evidence):
    from core.memory import episodic_memory
    from core.memory.event_recall import build_candidate_context
    memories=[{'id':'derived-coffee','timestamp':1000,'strength':0.9,'topic_keywords':['coffee'],
        'raw_facts':['coffee evidence'],'narrative_summary':'public coffee narrative',
        'source_event_ids':['earlier:user']}]
    episodic_memory._save_memories(evidence.uid,memories,char_id=TEST_CHAR_ID)
    expected=episodic_memory.retrieve_mixed(evidence.uid,'coffee evidence',char_id=TEST_CHAR_ID,char_name='Public character')
    result=build_candidate_context(evidence,'coffee evidence',settings={'char_name':'Public character'})
    assert result['episode_ids']==[memory['id'] for memory in expected]==['derived-coffee']


@pytest.mark.asyncio
async def test_shadow_rechecks_an_early_platform_timer_against_the_actual_deadline(evidence,monkeypatch):
    """An early loop clock tick cannot cancel a real query before its budget expires."""
    from core.memory import event_shadow_recall,event_recall
    from concurrent.futures import ThreadPoolExecutor
    import threading
    event_recall.prepare_runtime()
    loop=asyncio.get_running_loop();original=loop.call_later;early=False
    released=threading.Event()
    search=event_shadow_recall.event_query.recall_seeds
    def controlled_search(*args,**kwargs):
        assert released.wait(1)
        return search(*args,**kwargs)
    monkeypatch.setattr(event_shadow_recall.event_query,'recall_seeds',controlled_search)
    def call_later(delay,callback,*args,**kwargs):
        nonlocal early
        if delay>0 and not early:
            early=True
            released.set()
            return original(0,callback,*args,**kwargs)
        return original(delay,callback,*args,**kwargs)
    monkeypatch.setattr(loop,'call_later',call_later)
    with ThreadPoolExecutor(max_workers=1) as executor:
        monkeypatch.setattr(event_shadow_recall,'_SHADOW_EXECUTOR',executor)
        try:
            result=await event_shadow_recall.run_shadow_query(evidence,'coffee evidence',settings={'enabled':True,'timeout_ms':120})
        finally:
            released.set()
    assert early and result['status']=='ok'
    assert 'latest:user' in result['new_event_ids']
