"""C: exact live history withdrawal, fail-closed recovery and conflict-safe undo."""
import json
from datetime import datetime
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from core import conversation_control as control, conversation_recovery as recovery
from core.memory.scope import MemoryScope
from core.memory.path_resolver import resolve_path
from core.safe_write import safe_write_json


@pytest.fixture(params=["character_fixture", "角色测试"])
def seeded(sandbox, request):
    from core.memory import event_store,short_term,event_log
    from core.mobile_realtime import remember_final
    scope=MemoryScope.reality_scope('owner_fixture',request.param)
    now=time.time();turn='turn_fixture';other='other_fixture'
    entries=[]
    for tid in (turn,other):
        for actor in ('user','assistant'):
            content='same text' if actor=='user' else 'same answer'
            result=event_store.append_event(scope,event_store.EventRecord(event_id=tid+':'+actor,turn_id=tid,occurred_at=now,
                actor=actor,kind='user_message' if actor=='user' else 'assistant_message',raw_text=content,visible_text=content,memory_text=content))
            assert result.ok
            entries.append({'role':actor,'content':content,'_turn_id':tid})
        remember_final(uid=scope.uid,char_id=scope.character_id,turn_id=tid,request_id=tid+'_request',content='same answer',display_text='same answer')
    safe_write_json(short_term._history_write_path(scope.uid,char_id=scope.character_id),entries)
    root=event_log._event_log_read_dir(scope.uid,char_id=scope.character_id);root.mkdir(parents=True,exist_ok=True)
    day=datetime.fromtimestamp(now).strftime('%Y-%m-%d')
    log=root/(day+'.md')
    log.write_text('\n'.join(f'## 12:00\n**用户**：same text\n> speaker:user turn_id:{tid}\n**Fixture**：same answer\n> emotion:neutral speaker:assistant turn_id:{tid}\n---\n' for tid in (turn,other)),encoding='utf-8')
    safe_write_json(resolve_path(scope,'mid_term'),{'events':[{'mid_id':'mid_fixture','summary':'derived','source_turn_id':turn,'source_event_ids':[turn+':user']}]})
    safe_write_json(resolve_path(scope,'episodic'),[{'id':'ep_fixture','raw_facts':['derived'],'status':'open','source_event_ids':[turn+':user',other+':user']}])
    return scope,turn,other,day


@pytest.mark.asyncio
async def test_exact_delete_restore_keeps_other_identical_turn_and_new_memory(seeded):
    """IDs, not equal prose, select a round; restore cannot replace later data."""
    from core.memory import short_term,event_log,event_query
    from core.mobile_realtime import history
    scope,turn,other,day=seeded
    result=await recovery.delete(scope,turn_id=turn,operation_id='delete_fixture',label='mobile_fixture')
    assert result['state']=='completed'
    assert control.snapshot(scope)['withdrawn_requests']==[turn+'_request']
    assert {item['_turn_id'] for item in short_term.load(scope.uid,char_id=scope.character_id)}=={other}
    assert 'turn_id:'+turn not in event_log.get_recent_days(scope.uid,days=1,char_id=scope.character_id)
    assert event_query.get_event(scope,turn+':assistant',include_isolated=True)['tombstoned']
    assert [row['turn_id'] for row in history(scope)['messages']]==[other]
    assert recovery.blocked(scope,'ep_fixture')
    mid=resolve_path(scope,'mid_term');data=json.loads(mid.read_text(encoding='utf-8'))
    data['events'].append({'mid_id':'later_fixture','summary':'later independent'})
    safe_write_json(mid,data)
    restored=await recovery.restore(scope,deletion_id=result['deletion_id'],operation_id='restore_fixture',expected_revision=result['revision'])
    assert restored['state']=='restored'
    assert {item['_turn_id'] for item in short_term.load(scope.uid,char_id=scope.character_id)}=={turn,other}
    assert not event_query.get_event(scope,turn+':assistant',include_isolated=True)['tombstoned']
    assert {row['turn_id'] for row in history(scope)['messages']}=={turn,other}
    assert json.loads(mid.read_text(encoding='utf-8'))['events'][-1]['summary']=='later independent'
    assert 'invalidated' not in json.loads(mid.read_text(encoding='utf-8'))['events'][0]
    assert not recovery.blocked(scope,'ep_fixture')


@pytest.mark.asyncio
async def test_withdrawn_event_topics_stay_hidden_until_restore(seeded):
    """Payload masking also covers rule topics, including a pending deletion repair."""
    from core.memory import event_store, event_query
    scope,turn,other,_=seeded
    assert event_store.append_topics(scope,turn+':assistant',['private_topic_fixture'])
    deleted=await recovery.delete(scope,turn_id=turn,operation_id='topic_delete',label='desktop_fixture')
    hidden=event_query.get_event(scope,turn+':assistant')
    assert hidden['tombstoned']
    assert hidden['topics']==[]
    await recovery.restore(scope,deletion_id=deleted['deletion_id'],operation_id='topic_restore',expected_revision=deleted['revision'])
    assert event_query.get_event(scope,turn+':assistant')['topics']==['private_topic_fixture']


@pytest.mark.asyncio
async def test_recall_never_surfaces_withdrawn_events_while_projection_repair_is_pending(seeded,monkeypatch):
    """A durable visibility fence must apply before primary recall seeds/rendering."""
    from core.memory.event_recall import fetch
    scope,turn,other,_=seeded
    with monkeypatch.context() as patch:
        patch.setattr(recovery,'_write',lambda *args:(_ for _ in ()).throw(OSError('projection unavailable')))
        deleted=await recovery.delete(scope,turn_id=turn,operation_id='recall_delete',label='desktop_fixture')
    assert deleted['state']=='repair_pending'
    result=await fetch(scope,'same',char_name='Public character')
    assert result['trace']['status']=='ok'
    assert not {turn+':user',turn+':assistant'} & set(result['event_ids'])
    assert set(result['event_ids'])=={other+':user',other+':assistant'}
    # SQL excludes withdrawn candidates before recall can encounter them.
    assert result['trace']['withdrawn_event_count']==0


@pytest.mark.asyncio
async def test_unknown_snapshot_version_cannot_unhide_a_turn(seeded):
    """A future/corrupt archive must not be interpreted as a known v1 snapshot."""
    scope,turn,other,_=seeded
    deleted=await recovery.delete(scope,turn_id=turn,operation_id='version_delete',label='desktop_fixture')
    with control.connection(scope) as db:
        snapshot=json.loads(db.execute('SELECT snapshot FROM deletions WHERE deletion_id=?',(deleted['deletion_id'],)).fetchone()[0])
        assert snapshot['version']==recovery.ARCHIVE_VERSION
        snapshot['version']=999
        db.execute('UPDATE deletions SET snapshot=? WHERE deletion_id=?',(json.dumps(snapshot),deleted['deletion_id']))
    with pytest.raises(control.ControlError) as exc:
        await recovery.restore(scope,deletion_id=deleted['deletion_id'],operation_id='version_restore',expected_revision=deleted['revision'])
    assert exc.value.code=='unsupported_archive_version'
    assert recovery.hidden(scope,turn)


@pytest.mark.asyncio
@pytest.mark.parametrize('corruption',['payload','scope'])
async def test_v2_archive_integrity_and_scope_are_checked_before_restore(seeded,corruption):
    import hashlib
    from core.memory import event_query
    scope,turn,other,_=seeded
    deleted=await recovery.delete(scope,turn_id=turn,operation_id='sealed_delete',label='desktop_fixture')
    assert recovery.detail(scope,deleted['deletion_id'])['archive']=={'version':2,'integrity':'verified','scope_bound':True}
    with control.connection(scope) as db:
        raw=db.execute('SELECT snapshot FROM deletions WHERE deletion_id=?',(deleted['deletion_id'],)).fetchone()[0]
        snapshot=json.loads(raw)
        if corruption=='payload':
            snapshot['history'][0]['entry']['content']='tampered'
        else:
            snapshot.pop('sha256')
            snapshot['scope']['uid']='another_owner'
            snapshot['sha256']=hashlib.sha256(json.dumps(snapshot,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
        db.execute('UPDATE deletions SET snapshot=? WHERE deletion_id=?',(json.dumps(snapshot),deleted['deletion_id']))
    with pytest.raises(control.ControlError) as exc:
        await recovery.restore(scope,deletion_id=deleted['deletion_id'],operation_id='sealed_restore',expected_revision=deleted['revision'])
    assert exc.value.code==('archive_checksum_mismatch' if corruption=='payload' else 'archive_scope_mismatch')
    assert recovery.hidden(scope,turn)
    assert event_query.get_event(scope,turn+':assistant')['memory_text']==''
    with control.connection(scope) as db:
        db.execute('UPDATE deletions SET snapshot=? WHERE deletion_id=?',(raw,deleted['deletion_id']))
    restored=await recovery.restore(scope,deletion_id=deleted['deletion_id'],operation_id='sealed_restore',expected_revision=deleted['revision'])
    assert restored['state']=='restored'


@pytest.mark.asyncio
async def test_legal_v1_archive_remains_recoverable_without_automatic_conversion(seeded):
    """V1 is a real archive contract, not a fallback recall source."""
    from core.memory import event_query
    scope,turn,other,_=seeded
    deleted=await recovery.delete(scope,turn_id=turn,operation_id='v1_delete',label='desktop_fixture')
    with control.connection(scope) as db:
        snapshot=json.loads(db.execute('SELECT snapshot FROM deletions WHERE deletion_id=?',(deleted['deletion_id'],)).fetchone()[0])
        snapshot.pop('scope');snapshot.pop('sha256');snapshot['version']=1
        raw=json.dumps(snapshot)
        db.execute('UPDATE deletions SET snapshot=? WHERE deletion_id=?',(raw,deleted['deletion_id']))
    assert recovery.detail(scope,deleted['deletion_id'])['archive']=={'version':1,'integrity':'legacy_unsealed','scope_bound':False}
    restored=await recovery.restore(scope,deletion_id=deleted['deletion_id'],operation_id='v1_restore',expected_revision=deleted['revision'])
    assert restored['state']=='restored' and restored['index_state']=='index_pending'
    assert event_query.get_event(scope,turn+':assistant')['memory_text']=='same answer'
    with control.connection(scope) as db:
        assert db.execute('SELECT snapshot FROM deletions WHERE deletion_id=?',(deleted['deletion_id'],)).fetchone()[0]==raw


@pytest.mark.asyncio
@pytest.mark.parametrize('version',[1,2])
@pytest.mark.parametrize('corruption',['cross_scope_log','data_file','bad_date','wrong_block','long_message','final','final_scope','patch','patch_lineage','vector'])
async def test_archive_references_are_validated_before_any_projection_write(seeded,monkeypatch,version,corruption):
    """A resealed or unsealed archive cannot use recovery authority for foreign writes."""
    from core.memory import event_log,short_term
    scope,turn,other,day=seeded
    deleted=await recovery.delete(scope,turn_id=turn,operation_id='reference_delete',label='desktop_fixture')
    foreign=MemoryScope.reality_scope('foreign_owner','foreign_role')
    foreign_path=event_log._event_log_read_dir(foreign.uid,char_id=foreign.character_id)/(day+'.md')
    foreign_path.parent.mkdir(parents=True,exist_ok=True);foreign_path.write_bytes(b'foreign sentinel')
    before=foreign_path.read_bytes()
    history=short_term._history_path(scope.uid,char_id=scope.character_id);history_before=history.read_bytes()
    with control.connection(scope) as db:
        snapshot=json.loads(db.execute('SELECT snapshot FROM deletions WHERE deletion_id=?',(deleted['deletion_id'],)).fetchone()[0])
        snapshot.pop('sha256');snapshot['version']=version
        if version==1:snapshot.pop('scope')
        if corruption=='cross_scope_log':snapshot['logs'][0]['relative']=foreign_path.relative_to(recovery.get_paths()._base).as_posix()
        elif corruption=='data_file':snapshot['logs'][0]['relative']=history.relative_to(recovery.get_paths()._base).as_posix()
        elif corruption=='bad_date':snapshot['logs'][0]['relative']=snapshot['logs'][0]['relative'].replace(day,'2026-99-99')
        elif corruption=='wrong_block':snapshot['logs'][0]['blocks'][0]=[line.replace(turn,other) for line in snapshot['logs'][0]['blocks'][0]]
        elif corruption=='long_message':snapshot['long_messages']={'99':{'turn_id':other,'content':'foreign'}}
        elif corruption=='final':snapshot['finals'][0]['assistant_event_id']=other+':assistant'
        elif corruption=='final_scope':
            envelope=json.loads(snapshot['finals'][0]['envelope']);envelope['user_id']='foreign_owner'
            snapshot['finals'][0]['envelope']=json.dumps(envelope)
        elif corruption=='patch':snapshot['patches'][0]['artifact']='user_identity'
        elif corruption=='patch_lineage':
            snapshot['patches'][0]['before'].pop('source_turn_id',None)
            snapshot['patches'][0]['before']['source_event_ids']=[other+':user']
        elif corruption=='vector':snapshot['vectors'].append('foreign_vector')
        raw=recovery._seal_snapshot(snapshot) if version==2 else json.dumps(snapshot)
        db.execute('UPDATE deletions SET snapshot=? WHERE deletion_id=?',(raw,deleted['deletion_id']))
    control_path=control._path(scope);control_before=control_path.read_bytes()
    def forbidden_write(*args,**kwargs):
        pytest.fail('invalid archive reached projection writes')
    monkeypatch.setattr(recovery,'_write',forbidden_write)
    with pytest.raises(control.ControlError):
        await recovery.restore(scope,deletion_id=deleted['deletion_id'],operation_id='reference_restore',expected_revision=deleted['revision'])
    assert recovery.hidden(scope,turn)
    assert control_path.read_bytes()==control_before
    assert foreign_path.read_bytes()==before and history.read_bytes()==history_before


@pytest.mark.asyncio
@pytest.mark.parametrize('legacy',[False,True,'dual'])
async def test_v1_windows_log_reference_restores_only_canonical_day(seeded,legacy):
    """A legitimate old separator/root is scoped, never an arbitrary path mapping."""
    from core.memory import event_log,event_query
    scope,turn,other,day=seeded
    deleted=await recovery.delete(scope,turn_id=turn,operation_id='old_path_delete',label='desktop_fixture')
    retired=event_log._legacy_event_log_dir(scope.uid)
    if legacy:event_log._freeze_legacy_owner(scope.uid,scope.character_id)
    with control.connection(scope) as db:
        snapshot=json.loads(db.execute('SELECT snapshot FROM deletions WHERE deletion_id=?',(deleted['deletion_id'],)).fetchone()[0])
        snapshot.pop('scope');snapshot.pop('sha256');snapshot['version']=1
        if legacy=='dual':snapshot['logs'].append(dict(snapshot['logs'][0]))
        if legacy:snapshot['logs'][-1]['relative']=(retired/(day+'.md')).relative_to(recovery.get_paths()._base).as_posix()
        snapshot['logs'][0]['relative']=snapshot['logs'][0]['relative'].replace('/','\\')
        db.execute('UPDATE deletions SET snapshot=? WHERE deletion_id=?',(json.dumps(snapshot),deleted['deletion_id']))
    await recovery.restore(scope,deletion_id=deleted['deletion_id'],operation_id='old_path_restore',expected_revision=deleted['revision'])
    assert event_query.get_event(scope,turn+':assistant')['memory_text']=='same answer'
    assert 'turn_id:'+turn in (event_log._event_log_read_dir(scope.uid,char_id=scope.character_id)/(day+'.md')).read_text(encoding='utf-8')
    assert not retired.exists()


@pytest.mark.asyncio
async def test_repair_rejects_corrupt_log_reference_before_reapplying_projection(seeded,monkeypatch):
    scope,turn,other,_=seeded
    with monkeypatch.context() as patch:
        patch.setattr(recovery,'_apply',lambda *args:(_ for _ in ()).throw(OSError('projection failed')))
        deleted=await recovery.delete(scope,turn_id=turn,operation_id='invalid_repair_delete',label='desktop_fixture')
    with control.connection(scope) as db:
        snapshot=json.loads(db.execute('SELECT snapshot FROM deletions WHERE deletion_id=?',(deleted['deletion_id'],)).fetchone()[0]);snapshot.pop('sha256')
        snapshot['logs'][0]['relative']='other.json'
        db.execute('UPDATE deletions SET snapshot=? WHERE deletion_id=?',(recovery._seal_snapshot(snapshot),deleted['deletion_id']))
    monkeypatch.setattr(recovery,'_write',lambda *args:pytest.fail('repair reached projection writes'))
    with pytest.raises(control.ControlError,match='invalid_archive_reference'):
        await recovery.repair(scope,deleted['deletion_id'])
    assert recovery.hidden(scope,turn)


@pytest.mark.asyncio
@pytest.mark.parametrize('reader',['prompt','maintenance','late_commit'])
async def test_pending_delete_cannot_leak_dossier_prose_or_maintenance_input(seeded,monkeypatch,reader):
    """Projection cleanup failure must not expose stale understanding or requeue evidence."""
    from uuid import uuid4
    from core.memory import dossiers
    scope,turn,other,_=seeded
    created={}
    if reader!='maintenance':
        for tid,summary in ((turn,'withdrawn conclusion'),(other,'independent conclusion')):
            dossier_id,occurrence_id=uuid4().hex,uuid4().hex
            created[tid]=(dossier_id,occurrence_id)
            dossiers.apply_operations(scope,[
                {'action':'create_dossier','dossier_id':dossier_id,'title':'FixtureTopic'},
                {'action':'create_occurrence','occurrence_id':occurrence_id,'participants':[],
                 'time_certainty':'unknown','assertion_kind':'user_stated',
                 'evidence':[{'reference_kind':'event','source_id':tid+':user','source_revision':'1'}]},
                {'action':'attach_occurrence','dossier_id':dossier_id,'occurrence_id':occurrence_id,'expected_revision':1},
                {'action':'revise_understanding','dossier_id':dossier_id,'expected_revision':2,
                 'summary':summary,'supporting_occurrence_ids':[occurrence_id],'counterexample_occurrence_ids':[]},
            ],operation_id=uuid4().hex,actor='character',chain='owner_chat')
    with monkeypatch.context() as patch:
        patch.setattr(recovery,'_apply',lambda *args:(_ for _ in ()).throw(OSError('projection failed')))
        deleted=await recovery.delete(scope,turn_id=turn,operation_id='dossier_pending_delete',label='desktop_fixture')
    assert deleted['state']=='repair_pending'
    if reader=='prompt':
        context=dossiers.build_recall_context(scope,'FixtureTopic')
        assert 'withdrawn conclusion' not in context['text']
        assert 'independent conclusion' in context['text']
        assert len(dossiers.search(scope,'FixtureTopic',limit=1))==1
    elif reader=='maintenance':
        candidates=dossiers.maintenance_candidates(scope,limit=1)
        assert candidates and candidates[0]['source_id'].startswith(other+':')
    else:
        dossier_id,occurrence_id=created[turn]
        with pytest.raises(dossiers.DossierError,match='evidence_tombstoned'):
            dossiers.apply_operations(scope,[{'action':'revise_understanding','dossier_id':dossier_id,
                'expected_revision':3,'summary':'late withdrawn conclusion','supporting_occurrence_ids':[occurrence_id]}],
                operation_id=uuid4().hex,actor='worker',chain='maintenance')
    await recovery.repair(scope,deleted['deletion_id'])
    if reader=='late_commit':
        with pytest.raises(dossiers.DossierError,match='evidence_tombstoned'):
            dossiers.apply_operations(scope,[{'action':'revise_understanding','dossier_id':dossier_id,
                'expected_revision':4,'summary':'late completed deletion','supporting_occurrence_ids':[occurrence_id]}],
                operation_id=uuid4().hex,actor='worker',chain='maintenance')
        await recovery.restore(scope,deletion_id=deleted['deletion_id'],operation_id='dossier_restore',expected_revision=deleted['revision'])
        state=dossiers.read(scope,dossier_id)
        assert state['needs_recompute'] and state['understanding'] is None


@pytest.mark.asyncio
async def test_old_log_reimport_and_delayed_vector_write_cannot_revive_deleted_turn(seeded,tmp_path,monkeypatch):
    """The real importer and public vector writer reuse the recovery visibility fence."""
    from core.memory import event_log,event_migration,event_query,vector_store,embedding
    scope,turn,other,day=seeded
    source=event_log._event_log_read_dir(scope.uid,char_id=scope.character_id)/(day+'.md')
    old=tmp_path/'old-backup-input';old.mkdir()
    (old/(day+'.md')).write_bytes(source.read_bytes())
    async def forbid_embedding(*args,**kwargs):
        pytest.fail('withdrawn source must be rejected before embedding/outbound work')
    monkeypatch.setattr(embedding,'embed',forbid_embedding)
    for generation in range(2):
        deleted=await recovery.delete(scope,turn_id=turn,operation_id='migration_delete_'+str(generation),label='desktop_fixture')
        plan=event_migration.scan_legacy(scope,source_dir=old)
        assert any(entry.turn_id==turn for entry in plan['entries'])
        for _ in range(2):
            event_migration.apply_batch(scope,plan,batch_size=100,backup={'verified':True})
        await vector_store.upsert(scope.uid,scope.character_id,'event_log',turn+':user',time.time(),'late import')
        await vector_store.upsert(scope.uid,scope.character_id,'episodic','ep_fixture',time.time(),'mixed lineage')
        withdrawn=event_query.get_event(scope,turn+':user')
        assert withdrawn['tombstoned'] and withdrawn['raw_text']==withdrawn['memory_text']==''
        assert event_query.get_event(scope,other+':user')['raw_text']=='same text'
        if generation==0:
            await recovery.restore(scope,deletion_id=deleted['deletion_id'],operation_id='migration_restore',expected_revision=deleted['revision'])


@pytest.mark.asyncio
async def test_history_without_reliable_turn_ids_cannot_be_deleted_by_prose(sandbox):
    """Unlinked historical text is retained for manual review, never guessed into a turn."""
    from core.memory import short_term
    scope=MemoryScope.reality_scope('unlinked_owner','unlinked_role')
    path=short_term._history_write_path(scope.uid,char_id=scope.character_id)
    safe_write_json(path,[{'role':'user','content':'same text'},{'role':'assistant','content':'same answer'}])
    raw=path.read_bytes()
    with pytest.raises(control.ControlError) as exc:
        await recovery.delete(scope,turn_id='same text',operation_id='unlinked_delete',label='desktop_fixture')
    assert exc.value.code=='turn_not_found'
    assert path.read_bytes()==raw


@pytest.mark.asyncio
async def test_vector_rebuild_and_inflight_embedding_cannot_revive_deleted_sources(seeded,monkeypatch):
    """Actual vector persistence rejects a write that finishes embedding after deletion."""
    import asyncio
    from core.memory import vector_store,embedding
    scope,turn,other,_=seeded
    episodes=resolve_path(scope,'episodic')
    records=json.loads(episodes.read_text(encoding='utf-8'))
    records.append({'id':'independent_fixture','summary':'independent evidence','status':'open','source_event_ids':[other+':user']})
    safe_write_json(episodes,records)
    vector=[0.1,0.2,0.3,0.4]
    monkeypatch.setattr(vector_store,'_configured_dim',lambda:4)
    started=asyncio.Event();release=asyncio.Event();seen=[]
    async def delayed_embed(texts):
        started.set()
        await release.wait()
        return [vector for _ in texts]
    monkeypatch.setattr(embedding,'embed',delayed_embed)
    pending=asyncio.create_task(vector_store.upsert(scope.uid,scope.character_id,'episodic','ep_fixture',time.time(),'derived'))
    try:
        await asyncio.wait_for(started.wait(),timeout=5)
        deleted=await recovery.delete(scope,turn_id=turn,operation_id='vector_delete',label='desktop_fixture')
    finally:
        release.set()
        await asyncio.wait_for(pending,timeout=5)
    assert not vector_store._db_path(scope.uid,scope.character_id).exists()
    async def local_embed(texts):
        seen.extend(texts)
        return [vector for _ in texts]
    monkeypatch.setattr(embedding,'embed',local_embed)
    await vector_store.rebuild(scope.uid,scope.character_id)
    assert seen and 'derived' not in seen
    assert all('turn_id:'+turn not in text for text in seen)
    ids={source_id for source_id,_,_ in vector_store.query(scope.uid,scope.character_id,vector,k=20)}
    assert 'ep_fixture' not in ids
    assert 'independent_fixture' in ids
    await recovery.restore(scope,deletion_id=deleted['deletion_id'],operation_id='vector_restore',expected_revision=deleted['revision'])
    await vector_store.rebuild(scope.uid,scope.character_id)
    assert 'ep_fixture' in {source_id for source_id,_,_ in vector_store.query(scope.uid,scope.character_id,vector,k=20)}


@pytest.mark.asyncio
async def test_delete_restore_delete_uses_new_operation_without_replaying_old_delete(seeded):
    """A restored round needs a new delete operation; old retries remain idempotent."""
    from core.mobile_realtime import history
    scope, turn, other, _ = seeded
    first = await recovery.delete(scope, turn_id=turn, operation_id='first_delete', label='desktop_fixture')
    await recovery.restore(scope, deletion_id=first['deletion_id'], operation_id='first_restore',
                           expected_revision=first['revision'])
    replay = await recovery.delete(scope, turn_id=turn, operation_id='first_delete', label='desktop_fixture')
    assert replay['deletion_id'] == first['deletion_id']
    assert not recovery.hidden(scope, turn)
    second = await recovery.delete(scope, turn_id=turn, operation_id='second_delete', label='desktop_fixture')
    assert second['deletion_id'] != first['deletion_id']
    assert second['state'] == 'completed'
    assert recovery.hidden(scope, turn)
    assert [row['turn_id'] for row in history(scope)['messages']] == [other]


@pytest.mark.asyncio
async def test_archive_failure_changes_nothing(seeded,monkeypatch):
    """A failed archive serialization must precede every destructive operation."""
    from core.memory import short_term,event_query
    scope,turn,other,day=seeded
    def unavailable(*args):
        raise OSError('archive unavailable')
    monkeypatch.setattr(recovery,'_dump',unavailable)
    with pytest.raises(OSError):
        await recovery.delete(scope,turn_id=turn,operation_id='delete_fail',label='mobile_fixture')
    assert not recovery.hidden(scope,turn)
    assert not event_query.get_event(scope,turn+':assistant',include_isolated=True)['tombstoned']
    assert {item['_turn_id'] for item in short_term.load(scope.uid,char_id=scope.character_id)}=={turn,other}


@pytest.mark.asyncio
async def test_partial_delete_is_hidden_and_retryable_not_false_success(seeded,monkeypatch):
    """Disk failure after the fence cannot expose raw history fallback; repair resumes."""
    from core.memory import short_term,event_query
    scope,turn,other,day=seeded
    with monkeypatch.context() as patch:
        patch.setattr(recovery,'_write',lambda *args:(_ for _ in ()).throw(OSError('disk failed')))
        result=await recovery.delete(scope,turn_id=turn,operation_id='delete_partial',label='mobile_fixture')
    assert result['state']=='repair_pending'
    assert {item['_turn_id'] for item in short_term.load(scope.uid,char_id=scope.character_id)}=={other}
    assert event_query.get_event(scope,turn+':assistant',include_isolated=True)['tombstoned']
    assert 'turn_id:'+turn not in recovery.filter_log(scope,f'## 12:00\n> turn_id:{turn}\nprivate\n')
    repaired=await recovery.repair(scope,result['deletion_id'])
    assert repaired['state']=='completed'


@pytest.mark.asyncio
async def test_restore_conflict_never_overwrites_edited_derived_record(seeded):
    scope,turn,other,day=seeded
    result=await recovery.delete(scope,turn_id=turn,operation_id='delete_fixture',label='mobile_fixture')
    path=resolve_path(scope,'mid_term');data=json.loads(path.read_text(encoding='utf-8'))
    data['events'][0]['summary']='independent edit'
    safe_write_json(path,data)
    with pytest.raises(control.ControlError,match='restore_conflict'):
        await recovery.restore(scope,deletion_id=result['deletion_id'],operation_id='restore_fixture',expected_revision=result['revision'])
    assert recovery.hidden(scope,turn)
    assert json.loads(path.read_text(encoding='utf-8'))['events'][0]['summary']=='independent edit'


@pytest.mark.asyncio
async def test_real_routes_mobile_can_delete_but_cannot_read_or_restore_archive(seeded,monkeypatch):
    """Recovery authorization is on the server, not a hidden phone menu."""
    from pathlib import Path
    import httpx
    from admin import auth
    from admin.routers import conversation
    from tests.fixtures.session_grants import issue
    scope,turn,other,day=seeded
    contract=json.loads((Path(__file__).parent/'protocol_fixtures/v1/conversation_control.json').read_text(encoding='utf-8'))
    monkeypatch.setattr(auth,'resolve_token',lambda token:auth.TokenInfo(token,frozenset({'chat','chat.recovery'} if token=='desktop_fixture' else {'chat'})))
    mobile=issue(monkeypatch,owner=scope.uid,char=scope.character_id,label='mobile_fixture')
    desktop=issue(monkeypatch,owner=scope.uid,char=scope.character_id,label='desktop_fixture')
    app=FastAPI();app.include_router(conversation.router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://fixture') as client:
        headers={'Authorization':'Bearer mobile_fixture','X-Presence-Session':mobile.session_id}
        result=(await client.post(f'/conversation/turns/{turn}/delete',json=contract['delete']['body'],headers=headers)).json()
        assert result['state']==contract['delete']['expected_state']
        assert (await client.get('/conversation/deletions',headers=headers)).status_code==contract['permissions']['mobile_archive']
        restore_body={'operation_id':contract['restore']['operation_id'],'expected_revision':result['revision']}
        assert (await client.post(f"/conversation/deletions/{result['deletion_id']}/restore",json=restore_body,headers=headers)).status_code==contract['permissions']['mobile_restore']
        headers={'Authorization':'Bearer desktop_fixture','X-Presence-Session':desktop.session_id}
        assert (await client.get('/conversation/deletions',headers=headers)).json()['deletions'][0]['turn_id']==turn
        response=await client.post(f"/conversation/deletions/{result['deletion_id']}/restore",json=restore_body,headers=headers)
        assert response.status_code==contract['permissions']['desktop_restore']
        assert response.json()['state']==contract['restore']['expected_state']

@pytest.mark.asyncio
async def test_late_writers_cannot_resurrect_deleted_history_or_memory(seeded):
    """Slow summary and capture retries must respect the persistent tombstone."""
    from core.memory import event_store,short_term,mid_term
    scope,turn,other,day=seeded
    result=await recovery.delete(scope,turn_id=turn,operation_id='delete_fixture',label='mobile_fixture')
    assert result['state']=='completed'
    late=event_store.append_event(scope,event_store.EventRecord(event_id=turn+':late',turn_id=turn,actor='assistant',kind='assistant_message',memory_text='late'))
    assert not late.ok and late.error_code=='turn_deleted'
    mid_term.append(scope.uid,'late summary',source_turn_id=turn,mid_id='late_fixture',char_id=scope.character_id)
    assert not any(item.get('mid_id')=='late_fixture' for item in json.loads(resolve_path(scope,'mid_term').read_text(encoding='utf-8'))['events'])
    short_term._save(scope.uid,[{'role':'assistant','content':'late','_turn_id':turn}],char_id=scope.character_id)
    assert short_term.load(scope.uid,char_id=scope.character_id)==[]


@pytest.mark.asyncio
async def test_restore_failure_stays_hidden_and_same_operation_resumes(seeded,monkeypatch):
    """A partially restored file must not leak until all projections commit."""
    from core.memory import short_term,event_query
    scope,turn,other,day=seeded
    deleted=await recovery.delete(scope,turn_id=turn,operation_id='delete_fixture',label='mobile_fixture')
    original=recovery._apply_patches
    def fail(scope,patches,*,restore=False,dry=False):
        if restore and not dry:
            raise OSError('restore failed')
        return original(scope,patches,restore=restore,dry=dry)
    with monkeypatch.context() as patch:
        patch.setattr(recovery,'_apply_patches',fail)
        with pytest.raises(control.ControlError,match='restore_pending'):
            await recovery.restore(scope,deletion_id=deleted['deletion_id'],operation_id='restore_fixture',expected_revision=deleted['revision'])
    assert {item['_turn_id'] for item in short_term.load(scope.uid,char_id=scope.character_id)}=={other}
    assert event_query.get_event(scope,turn+':assistant',include_isolated=True)['tombstoned']
    result=await recovery.restore(scope,deletion_id=deleted['deletion_id'],operation_id='restore_fixture',expected_revision=deleted['revision'])
    assert result['state']=='restored'
    with pytest.raises(control.ControlError,match='operation_payload_conflict'):
        await recovery.restore(scope,deletion_id=deleted['deletion_id'],operation_id='restore_fixture',expected_revision=deleted['revision']+1)


@pytest.mark.asyncio
async def test_stopped_display_round_can_be_deleted_and_restored_without_learning(sandbox,monkeypatch):
    from core import conversation_execution as execution
    from tests.fixtures.session_grants import issue
    from core.memory import short_term
    scope=MemoryScope.reality_scope('owner_fixture','character_fixture')
    grant=issue(monkeypatch,owner=scope.uid,char=scope.character_id,label='mobile_fixture')
    execution.stop_request(scope,label=grant.token_label,request_id='req_fixture')
    async def forbidden():
        pytest.fail('cancelled model must not execute')
    stopped=await execution.execute(grant=grant,request_id='req_fixture',payload={'message':'question'},executor=forbidden)
    result=await recovery.delete(scope,turn_id=stopped['turn_id'],operation_id='delete_fixture',label='mobile_fixture')
    assert execution.stopped_turns(scope)==[]
    with pytest.raises(control.ControlError,match='turn_deleted'):
        await execution.execute(grant=grant,request_id='req_fixture',payload={'message':'question'},executor=forbidden)
    assert execution.stopped_turns(scope)==[]
    await recovery.restore(scope,deletion_id=result['deletion_id'],operation_id='restore_fixture',expected_revision=result['revision'])
    assert execution.stopped_turns(scope)[0]['user_text']=='question'
    assert short_term.load(scope.uid,char_id=scope.character_id)==[]


@pytest.mark.asyncio
async def test_partial_delete_fence_survives_fresh_process(seeded,sandbox,monkeypatch,tmp_path):
    """Restore/redelete/restart and reimport cannot bypass a pending visibility fence."""
    import subprocess
    import sys
    scope,turn,other,day=seeded
    from core.memory import event_log
    old=tmp_path/'restart-backup-input';old.mkdir()
    (old/(day+'.md')).write_bytes((event_log._event_log_read_dir(scope.uid,char_id=scope.character_id)/(day+'.md')).read_bytes())
    first=await recovery.delete(scope,turn_id=turn,operation_id='before_restart_delete',label='desktop_fixture')
    await recovery.restore(scope,deletion_id=first['deletion_id'],operation_id='before_restart_restore',expected_revision=first['revision'])
    with monkeypatch.context() as patch:
        def fail(*args):
            raise OSError('fixture projection failure')
        patch.setattr(recovery,'_apply',fail)
        result=await recovery.delete(scope,turn_id=turn,operation_id='delete_restart',label='mobile_fixture')
    assert result['state']=='repair_pending'
    code="""
import sys,json
from pathlib import Path
import core.sandbox as sandbox
paths=sandbox.DataPaths(mode='test',test_session_id='restart_fixture')
paths._base=Path(sys.argv[1]);paths._project_root=paths._base
sandbox._instance=paths
from core.memory import short_term,event_query,event_migration
from core.memory.scope import MemoryScope
from core.conversation_recovery import hidden
scope=MemoryScope.reality_scope('owner_fixture',sys.argv[2])
assert hidden(scope,'turn_fixture')
assert {item['_turn_id'] for item in short_term.load(scope.uid,char_id=scope.character_id)}=={'other_fixture'}
plan=event_migration.scan_legacy(scope,source_dir=Path(sys.argv[3]))
for _ in range(2):
    event_migration.apply_batch(scope,plan,batch_size=100,backup={'verified':True})
assert event_query.get_event(scope,'turn_fixture:user')['memory_text']==''
assert event_query.get_event(scope,'other_fixture:user')['memory_text']=='same text'
"""
    result=subprocess.run([sys.executable,'-c',code,str(sandbox._base),scope.character_id,str(old)],capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stderr
    assert (await recovery.repair(scope,(recovery.list_deleted(scope)['deletions'][0]['deletion_id'])))['state']=='completed'
