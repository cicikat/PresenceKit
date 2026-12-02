"""Read-only historical replay on a fully restored copy; never a cutover gate.

No model/provider, memory writes, synthetic conversations or ID inference.
Missing historical episode lineage stays unknown. Output contains no query prose.
"""
from __future__ import annotations
import argparse
import asyncio
from collections import Counter
from datetime import date,timedelta,datetime,timezone
import hashlib
import json
import os
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[1]


def replay(root: Path, as_of: date, max_samples: int = 0, query_vectors: Path | None = None) -> dict:
    if root==ROOT or not (root/'.presencekit-recovery/recovery-report.json').is_file():
        raise ValueError('verified_restore_required')
    receipt=json.loads((root/'.presencekit-recovery/recovery-report.json').read_text(encoding='utf-8'))
    if receipt.get('overall_status')!='ok':raise ValueError('full_restore_required')
    preparation_path=root/'.presencekit-recovery/query-index-preparation.json'
    query_preparation=json.loads(preparation_path.read_text(encoding='utf-8')) if preparation_path.exists() else None
    if query_preparation is not None and query_preparation.get('canonical_rows_unchanged') is not True:
        raise ValueError('prepared_copy_evidence_changed')
    os.chdir(root);sys.path.insert(0,str(ROOT))
    os.environ['PRESENCEKIT_CONFIG_PATH']=str(root/'config.yaml')
    # Windows asyncio creates an internal self-pipe. Establish it before denying
    # all business socket connects; no provider has been imported or called.
    runner=asyncio.Runner() if hasattr(asyncio,'Runner') else None
    loop=runner.get_loop() if runner else asyncio.new_event_loop()
    supplied=json.loads(query_vectors.read_text(encoding='utf-8')) if query_vectors else {}
    vectors=supplied.get('vectors',{})
    from core.memory.event_recall import prepare_runtime
    prepare_runtime()  # Empty in-memory extension initialization, before business read-only audit.
    denied=[]
    def audit(event,args):
        if event=='open' and isinstance(args[0],(str,bytes,os.PathLike)):
            if (isinstance(args[1],str) and any(c in args[1] for c in 'wax+')) or (isinstance(args[2],int) and args[2] & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC)):
                denied.append(event);raise PermissionError('read_only_replay')
        if event in {'os.mkdir','os.remove','os.rename','os.rmdir','subprocess.Popen','socket.connect'}:
            denied.append(event);raise PermissionError('replay_boundary')
        if event=='sqlite3.connect' and 'mode=ro' not in str(args[0]):
            denied.append(event);raise PermissionError('read_only_sqlite')
    sys.addaudithook(audit)
    from core.memory import event_query,event_shadow_recall as shadow,event_store
    from core.memory.scope import MemoryScope
    from core.memory.path_resolver import resolve_path
    from core.sandbox import get_paths
    assert get_paths().root_dir().resolve().is_relative_to(root)
    first_day=as_of-timedelta(days=30)
    cases=[];scope_counts=Counter();unknown_refs=0
    for folder in (root/'data/runtime/memory').glob('*/*'):
        if not folder.is_dir():continue
        try:scope=MemoryScope.reality_scope(folder.name,folder.parent.name)
        except ValueError:continue
        if not resolve_path(scope,'event_store').is_file():continue
        episodes_path=resolve_path(scope,'episodic')
        episodes=json.loads(episodes_path.read_text(encoding='utf-8')) if episodes_path.exists() else []
        episodes={str(row['id']):row for row in episodes if isinstance(row,dict) and row.get('id')}
        for path in sorted(resolve_path(scope,'recall_trace').glob('*.jsonl')):
            try:day=date.fromisoformat(path.stem)
            except ValueError:continue
            if not first_day<=day<=as_of:continue
            rows=[]
            for line in reversed(path.read_text(encoding='utf-8').splitlines()):
                try:row=json.loads(line)
                except ValueError:continue
                old=row.get('event_shadow_recall',{})
                if not isinstance(old,dict) or old.get('status')=='disabled':continue
                rows.append(row)
                if len(rows)==20:break  # Same daily cap as existing observability.
            for row in reversed(rows):
                old=row.get('event_shadow_recall',{})
                if old.get('status') not in {'ok','timeout','busy','cancelled','error'} or not row.get('query'):continue
                refs=[];missing=0
                for item in row.get('event_log_hits',[]):
                    if isinstance(item,dict) and item.get('turn_id'):refs.append({'turn_id':item['turn_id']})
                for key in ('episodic_hits','episodic_fallback_hits'):
                    for item in row.get(key,[]):
                        if not isinstance(item,dict) or item.get('selected') is False:continue
                        episode=episodes.get(str(item.get('id') or ''))
                        if episode is None:missing+=1;continue
                        refs.append({'source_event_ids':episode.get('source_event_ids') or [],
                                     'source_turn_id':episode.get('source_turn_id') or ''})
                cases.append((scope,row,refs,missing));unknown_refs+=missing
                scope_counts[hashlib.sha256(f'{scope.uid}:{scope.character_id}'.encode()).hexdigest()]+=1
    if max_samples:cases=cases[:max_samples]
    outputs=[]
    async def run():
        for scope,row,refs,missing in cases:
            time_range=row.get('parsed_time_range') or [None,None]
            kwargs={'occurred_after':time_range[0],'occurred_before':time_range[1]}
            snapshot_time=datetime.fromisoformat(row['ts'])
            if snapshot_time.tzinfo is None:snapshot_time=snapshot_time.replace(tzinfo=timezone.utc)
            ingested_before=snapshot_time.timestamp()
            with event_query.read_session(scope,as_of_ingested=ingested_before):
                literal=event_query.search(scope,text=str(row['query'])[:256],actor='',kind='',source='',cursor='',limit=3,**kwargs)
            started=time.perf_counter()
            query_digest=hashlib.sha256(row['query'].encode()).hexdigest()
            result=await shadow.run_shadow_recall(scope,row['query'],old_results=refs,
                settings={'enabled':True,'as_of_ingested':ingested_before,'query_vec':vectors.get(query_digest),'exclusive_until':True},**kwargs)
            outputs.append({'scope_digest':hashlib.sha256(f'{scope.uid}:{scope.character_id}'.encode()).hexdigest(),
                'query_digest':hashlib.sha256(row['query'].encode()).hexdigest(),
                'recorded_status':row['event_shadow_recall']['status'],'status':result['status'],
                'wall_ms':round((time.perf_counter()-started)*1000,3),'literal_seed_count':len(literal['items']),
                'candidate_seed_count':len(result.get('seed_event_ids',[])),
                'semantic_status':result.get('semantic_status'),
                'derived_rejections':result.get('derived_rejections'),
                'historical_old_mapped_event_count':row['event_shadow_recall'].get('old_mapped_event_count'),
                'reconstructible_old_mapped_event_count':result.get('old_mapped_event_count',0),
                'reconstructible_event_coverage':result.get('event_coverage'),
                'missing_historical_episode_references':missing})
            def idle():
                gate=shadow._scope_lock(scope)
                with gate:pass
            await asyncio.to_thread(idle)  # Drain cancelled worker before next sample.
    try:
        if runner:runner.run(run())
        else:loop.run_until_complete(run())
    finally:
        if runner:runner.close()
        else:loop.run_until_complete(loop.shutdown_default_executor());loop.close()
    return {'mode':'offline_historical_replay','production_gate':False,'read_only':True,
        'production_config_changed':False,'scope_count':len({r['scope_digest'] for r in outputs}),
        'sample_count':len(outputs),'sampling':'last_20_non_disabled_per_day_31_dates',
        'max_samples':max_samples,'timeout_ms':shadow.config()['timeout_ms'],
        'index_preparation':'writer_maintained; queries never build indexes',
        'derived_narrative_revision':'retained_copy_current; historical_revision_unverified',
        'query_index_preparation':query_preparation,
        'comparison_lineage_snapshot':'current_retained_copy; not a historical denominator',
        'historical_mapping_equivalence_verified':False,
        'supplied_query_vector_count':len(vectors),
        'embedding_calls_during_replay':0,
        'candidate_source_sha256':{name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest()
            for name in ('core/memory/event_query.py','core/memory/event_recall.py',
                         'core/memory/event_recall_index.py','core/memory/event_shadow_recall.py')},
        'naive_trace_timezone_assumption':'UTC; must match the historical deployment',
        'sqlite_timeout_ms':shadow.config()['sqlite_timeout_ms'],
        'recorded_status_counts':dict(Counter(r['recorded_status'] for r in outputs)),
        'candidate_status_counts':dict(Counter(r['status'] for r in outputs)),
        'literal_zero_seed_count':sum(not r['literal_seed_count'] for r in outputs),
        'candidate_nonempty_seed_count':sum(bool(r['candidate_seed_count']) for r in outputs),
        'missing_historical_episode_references':sum(r['missing_historical_episode_references'] for r in outputs),
        'write_or_outbound_attempts':len(denied),'records':outputs}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--restored-root',type=Path,required=True)
    parser.add_argument('--as-of',type=date.fromisoformat,required=True)
    parser.add_argument('--max-samples',type=int,default=0)
    parser.add_argument('--query-vectors',type=Path,help='explicit precomputed vectors keyed by real query digest; no provider calls during replay')
    args=parser.parse_args()
    try:
        vectors=args.query_vectors.resolve() if args.query_vectors else None
        result=replay(args.restored_root.resolve(),args.as_of,max(0,args.max_samples),vectors)
        print(json.dumps(result,ensure_ascii=False));return 0
    except Exception as exc:
        print(json.dumps({'ok':False,'error_type':type(exc).__name__}));return 1


if __name__=='__main__':raise SystemExit(main())
