"""Offline migration resolves exact lineage and preserves unknown bytes, never events."""
import json
import sqlite3

from core.memory.scope import MemoryScope
from tests.fixtures.public_assets import TEST_CHAR_ID


def test_isolated_lineage_backfill_and_quarantine_is_reentrant(sandbox):
    from core.memory import event_store, lineage
    from core.memory.path_resolver import resolve_path
    from core.safe_write import safe_write_json
    scope=MemoryScope.reality_scope('isolated_owner',TEST_CHAR_ID)
    assert event_store.append_event(scope,{'event_id':'retained:user','turn_id':'retained',
        'actor':'user','kind':'user_message','memory_text':'public retained evidence'}).ok
    mid=resolve_path(scope,'mid_term')
    episodes=resolve_path(scope,'episodic')
    assert safe_write_json(mid,{'events':[{'mid_id':'mid-public','source_turn_id':'retained','ts':1}]})
    assert safe_write_json(episodes,[
        {'id':'episode-public','source_mid_ids':['mid-public'],'timestamp':1,'summary':'public narrative'},
        {'id':'episode-unknown','source_mid_ids':['missing-mid'],'timestamp':1,'summary':'unresolved prose'},
    ])
    original=episodes.read_bytes()
    result=lineage.migrate_retained_lineage(scope,backup={'verified':True})
    assert result=={'backfilled':2,'quarantined':1,'already_resolved':0}
    rows=json.loads(episodes.read_text(encoding='utf-8'))
    assert rows[0]['source_event_ids']==['retained:user']
    assert 'source_event_ids' not in rows[1]
    assert rows[1]['status']=='invalidated' and rows[1]['invalidated']
    with sqlite3.connect(resolve_path(scope,'event_store')) as db:
        assert db.execute('SELECT count(*) FROM events').fetchone()[0]==1
        assert original in [row[0] for row in db.execute('SELECT content FROM memory_migration_sources')]
    before=event_store.migration_preservation_status(scope)['held_records']
    again=lineage.migrate_retained_lineage(scope,backup={'verified':True})
    assert again['backfilled']==0 and again['already_resolved']==2
    # A changed derived-file revision gets its own original, never replaces evidence.
    after=event_store.migration_preservation_status(scope)['held_records']
    assert after==before
    lineage.migrate_retained_lineage(scope,backup={'verified':True})
    assert event_store.migration_preservation_status(scope)['held_records']==after
    assert 'event_recall_isolated_migration' in resolve_path(scope,'provenance_log').read_text(encoding='utf-8')


def test_malformed_existing_lineage_cannot_be_replaced_by_an_easier_turn(sandbox):
    from core.memory import event_store,lineage
    from core.memory.path_resolver import resolve_path
    from core.safe_write import safe_write_json
    scope=MemoryScope.reality_scope('contradictory_owner',TEST_CHAR_ID)
    assert event_store.append_event(scope,{'event_id':'known:user','turn_id':'known',
        'actor':'user','kind':'user_message','memory_text':'known evidence'}).ok
    path=resolve_path(scope,'episodic')
    assert safe_write_json(path,[{'id':'contradictory','source_turn_id':'known','source_event_ids':['known:user',12]}])
    original=path.read_bytes()
    result=lineage.migrate_retained_lineage(scope,backup={'verified':True})
    assert result['quarantined']==1 and result['backfilled']==0
    migrated=json.loads(path.read_text(encoding='utf-8'))[0]
    assert migrated['source_event_ids']==['known:user',12] and migrated['invalidated']
    with sqlite3.connect(resolve_path(scope,'event_store')) as db:
        assert original in [row[0] for row in db.execute('SELECT content FROM memory_migration_sources')]


def test_conflicting_variants_preserve_both_source_files_without_new_events(sandbox,tmp_path):
    from core.memory import event_migration,event_store
    from core.memory.path_resolver import resolve_path
    scope=MemoryScope.reality_scope('variant_owner',TEST_CHAR_ID)
    source=tmp_path/'variants';source.mkdir()
    originals=set()
    for day,text in (('2026-11-01','first retained variant'),('2026-11-02','different retained variant')):
        path=source/(day+'.md')
        path.write_text('## 09:30\n**用户**：'+text+'\n> speaker:user turn_id:same-original\n---\n',encoding='utf-8')
        originals.add(path.read_bytes())
    plan=event_migration.scan_legacy(scope,source_dir=source)
    assert plan['plan_conflict']==1
    event_migration.preserve_conflicts(scope,plan,backup={'verified':True})
    with sqlite3.connect(resolve_path(scope,'event_store')) as db:
        assert {row[0] for row in db.execute('SELECT content FROM memory_migration_sources')}==originals
        assert db.execute('SELECT count(*) FROM events').fetchone()[0]==0


def test_installation_apply_refuses_a_live_service_before_any_migration(tmp_path):
    """The real CLI enforces the existing offline backup boundary."""
    import os,sys,subprocess
    from pathlib import Path
    from core.sandbox import paths_for_installation
    root=tmp_path/'installation';root.mkdir()
    config=root/'config.yaml'
    config.write_text('mode: production\nstandalone_mode: true\n',encoding='utf-8')
    paths=paths_for_installation(root)
    marker=paths.service_state();marker.parent.mkdir(parents=True,exist_ok=True)
    marker.write_text(json.dumps({'pid':os.getpid(),'installation_root':str(root.resolve())}),encoding='utf-8')
    output=tmp_path/'protected-snapshot'
    environment={**os.environ,'PRESENCEKIT_CONFIG_PATH':str(config)}
    result=subprocess.run([sys.executable,'-B',str(Path(__file__).resolve().parents[1]/'scripts/migrate_event_recall.py'),
        '--installation-root',str(root),'--apply','--backup-output',str(output)],capture_output=True,text=True,env=environment)
    assert result.returncode==1 and json.loads(result.stdout)['code']=='service_running'
    assert not output.exists() and not list(paths.memory_char_root().parent.glob('*/*/event_store.sqlite3'))
