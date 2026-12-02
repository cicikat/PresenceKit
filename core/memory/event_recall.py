"""Event Store unified recall engine (T7-C primary Reality recall).

The business query engine serves Reality primary recall and explicit read
evaluation. Derived narratives and semantic indexes are candidates only; every
piece of their lineage must resolve to visible canonical evidence.
"""
from __future__ import annotations
from contextlib import ExitStack
import asyncio
import sqlite3
import math
import threading
import time
import logging
from typing import Any
from core.memory import event_query
from core.memory.scope import MemoryScope

logger = logging.getLogger(__name__)

DEFAULTS: dict[str, Any] = {
    'enabled':False,'uids':[],'char_ids':[],
    'seed_limit':3,'window_before':2,'window_after':2,'max_related_per_seed':4,
    'timeout_ms':120,'sqlite_timeout_ms':40,'max_trace_ids':24,
}


def prepare_runtime() -> dict[str, Any]:
    """Startup-owned dependencies/key metadata; no model call or evidence corpus scan."""
    from core.memory import episodic_memory, vector_store, dossiers
    try:
        import sqlite_vec
        with sqlite3.connect(':memory:') as connection:
            connection.enable_load_extension(True)
            try:
                sqlite_vec.load(connection)
            finally:
                connection.enable_load_extension(False)
    except (ImportError,sqlite3.Error,OSError):
        return {'semantic_extension':'unavailable'}
    return {'semantic_extension':'ready',**vector_store.prepare_evidence_metadata()}
def _text_size(event: dict[str, Any]) -> int:
    return len(str(event.get("memory_text") or event.get("visible_text") or ""))

def _in_scope(event: dict[str, Any], scope: MemoryScope) -> bool:
    return (
        str(event.get("uid") or "") == scope.uid
        and str(event.get("char_id") or "") == str(scope.character_id or "")
        and str(event.get("realm") or "") == scope.domain
    )


def _select_derived(scope, query, settings, after, before):
    from core.memory import episodic_memory as episodes, vector_store
    from core.memory.source_policy import role_source_allowed
    memories = episodes._load_memories(scope.uid, char_id=scope.character_id,
                                      withdrawn_turns=event_query.recall_withdrawn_turns(scope))
    active=[]
    inactive_count=0
    for memory in memories:
        if (memory.get('invalidated') or memory.get('status','open') in {'invalidated','forgotten','resolved','elapsed'}
                or memory.get('unknown_time') or memory.get('unknown_source')):
            inactive_count+=1
        else:
            active.append(memory)
    memories=active
    query_vec = settings.get('query_vec')
    if not memories and query_vec is None:
        return [], [], [], 'not_requested', 0
    semantic_ids, episode_hits = [], []
    semantic_status = 'not_requested'
    rejected = inactive_count
    with ExitStack() as resources:
        metadata, rank = {}, None
        if query_vec is not None:
            try:
                metadata, rank = resources.enter_context(vector_store.evidence_index(
                    scope.uid, scope.character_id, query_vec))
                semantic_status = 'ok'
            except (ValueError, ImportError, sqlite3.Error) as exc:
                semantic_status = str(exc) if isinstance(exc,ValueError) else type(exc).__name__
        needed = {event_id for memory in memories for event_id in (memory.get('source_event_ids') or [])
                  if isinstance(event_id,str)}
        live = event_query.visible_evidence_ids(scope,needed)
        admitted = []
        for memory in memories:
            ids = memory.get('source_event_ids')
            if (not isinstance(ids,list) or not ids or not all(isinstance(value,str) and value in live for value in ids)
                    or not role_source_allowed(memory.get('source'))
                    or memory.get('char_id',scope.character_id)!=scope.character_id
                    or str(memory.get('uid',scope.uid))!=scope.uid):
                rejected += 1
                continue
            occurred = memory.get('occurred_at') or memory.get('timestamp') or 0
            if ((after is not None and occurred<after) or (before is not None and
                    (occurred>before or (occurred==before and settings.get('exclusive_until'))))):
                continue
            item=dict(memory)
            admitted.append(item)
        if rank is not None:
            from core.config_loader import get_config
            floor=float((get_config().get('recall') or {}).get('semantic_min_similarity') or 0)
            eligible_rows=event_query.semantic_index_rows(scope,metadata,after=after,before=before,
                                                        exclusive_until=settings.get('exclusive_until',False))
            for source,key,distance in rank(eligible_rows,k=8):
                if vector_store.dist_to_sim(distance)<floor:
                    continue
                event_id = key if source=='event' else event_query.recall_turn_anchor(scope,key,after=after,before=before,
                                                        exclusive_until=settings.get('exclusive_until',False))
                if event_id:
                    semantic_ids.append(event_id)
                    if len(semantic_ids)>=int(settings['seed_limit']):
                        break
            episode_ids={memory['id'] for memory in admitted}
            episode_rows={rowid for rowid,(source,key) in metadata.items() if source=='episodic' and key in episode_ids}
            episode_hits=[(key,distance,0) for _,key,distance in rank(episode_rows,k=10)]
    index = {}
    for memory in admitted:
        for keyword in memory.get('topic_keywords') or memory.get('tags',[]):
            index.setdefault(keyword,[]).append(memory['id'])
    if settings.get('spontaneous'):
        selected,trace=episodes.select_spontaneous(admitted,user_id=scope.uid,
            recent_history=settings.get('history') or [],top_k=1,return_trace=True)
        selected=[{**memory,'_bucket':episodes._bucket_of(memory,time.time())} for memory in selected]
    else:
        selected,trace=episodes.select_mixed(admitted,index,user_id=scope.uid,topic=query,
            char_id=scope.character_id,char_name=settings.get('char_name',''),history=settings.get('history') or [],
            long_term=bool(settings.get('long_term')),query_vec=query_vec,sem_hits=episode_hits,
            since_ts=after,until_ts=(math.nextafter(before,math.inf) if before is not None and
                not settings.get('exclusive_until') else before),return_trace=True)
        if not selected and settings.get('query_free_fallback') and not settings.get('long_term'):
            selected,trace=episodes.select_spontaneous(admitted,user_id=scope.uid,
                recent_history=settings.get('history') or [],top_k=1,return_trace=True)
            selected=[{**memory, '_fallback':True, '_bucket':episodes._bucket_of(memory,time.time())}
                      for memory in selected]
    selected_ids={event_id for memory in selected for event_id in memory['source_event_ids']}
    turns={row['event_id']:row['turn_id'] for row in
           event_query.recall_inventory(scope,event_ids=selected_ids)} if selected_ids else {}
    for memory in selected:
        memory['_source_turns']={event_id:turns[event_id] for event_id in memory['source_event_ids']}
    return selected,trace,list(dict.fromkeys(semantic_ids)),semantic_status,rejected


def collect_recall_events(
    scope: MemoryScope,
    query: str,
    settings: dict[str, Any],
    cancelled: threading.Event,
    occurred_after: float | None,
    occurred_before: float | None,
) -> dict[str, Any]:
    started = time.perf_counter()
    seed_ids: list[str] = []
    new_ids: list[str] = []
    event_turns: dict[str, str] = {}
    events: list[dict[str, Any]] = []
    raw_hits: list[dict[str, Any]] = []
    withdrawn_ids: set[str] = set()
    expanded_count = 0
    related_count = 0
    rejected_count = 0
    chars = 0
    truncation_reason = ""
    reads=ExitStack()
    try:
        reads.enter_context(event_query.read_session(scope,busy_timeout_ms=int(settings['sqlite_timeout_ms']),
            as_of_ingested=settings.get('as_of_ingested'),cancelled=cancelled))
        seeds = {'items':[],'lexical_index_ready':None} if settings.get('spontaneous') or settings.get('low_information') else event_query.recall_seeds(
            scope, text=str(query or "")[:256],
            occurred_after=occurred_after, occurred_before=occurred_before,
            limit=int(settings["seed_limit"]),
            busy_timeout_ms=int(settings["sqlite_timeout_ms"]),
            cancelled=cancelled,
            exclusive_until=settings.get('exclusive_until',False),
        )
        if cancelled.is_set():
            return {'status':'cancelled','timeout_reason':'cancelled','lexical_index_ready':False,
                    'indexed_event_count':seeds.get('indexed_event_count',0)}
        candidates = seeds.get("items", [])
        derived, derived_trace, semantic_ids, semantic_status, rejected_derived = _select_derived(
            scope, query, settings, occurred_after, occurred_before)
        if semantic_ids:
            semantic = event_query.recall_events_by_id(scope, semantic_ids[:int(settings['seed_limit'])])
            combined = {item['event_id']: item for item in [
                *({**item, '_recall_match':'semantic'} for item in semantic), *candidates]}
            candidates = list(combined.values())[:int(settings['seed_limit'])]
        seen: set[str] = set()

        def _add(item: dict[str, Any], reason: str = 'window') -> bool:
            nonlocal chars
            if not _in_scope(item, scope):
                return False
            timestamp=float(item.get('occurred_at') or 0)
            if occurred_after is not None and timestamp<occurred_after:
                return False
            if occurred_before is not None and (timestamp>occurred_before or
                    (timestamp==occurred_before and settings.get('exclusive_until'))):
                return False
            event_id = str(item.get("event_id") or "")
            if item.get("tombstoned") or item.get("redaction_state") == "tombstoned":
                if event_id:
                    withdrawn_ids.add(event_id)
                return False
            if not event_id or event_id in seen or len(new_ids) >= int(settings["max_trace_ids"]):
                return False
            seen.add(event_id)
            new_ids.append(event_id)
            events.append(item)
            event_turns[event_id] = str(item.get("turn_id") or "")
            raw_hits.append({'id':event_id, 'turn_id':event_turns[event_id],
                'score':item.get('_recall_score'), 'bucket':'event',
                'match':item.get('_recall_match') or reason})
            chars += _text_size(item)
            return True

        for item in candidates:
            if cancelled.is_set():
                return {"status": "cancelled", "timeout_reason": "cancelled"}
            if not _in_scope(item, scope):
                rejected_count += 1
                continue
            if _add(item, 'seed'):
                seed_ids.append(str(item["event_id"]))
            if len(new_ids) >= int(settings["max_trace_ids"]):
                truncation_reason = "trace_id_limit"
                break

        for event_id in list(seed_ids):
            if cancelled.is_set():
                return {"status": "cancelled", "timeout_reason": "cancelled"}
            if len(new_ids) >= int(settings["max_trace_ids"]):
                truncation_reason = truncation_reason or "trace_id_limit"
                break
            window = event_query.window(
                scope, event_id, before=int(settings["window_before"]),
                after=int(settings["window_after"]),
                busy_timeout_ms=int(settings["sqlite_timeout_ms"]),
            )
            if window:
                for item in [*window.get("before", []), *window.get("after", [])]:
                    if cancelled.is_set():
                        return {"status": "cancelled", "timeout_reason": "cancelled"}
                    if not _in_scope(item, scope):
                        rejected_count += 1
                        continue
                    expanded_count += 1
                    _add(item)
            if int(settings["max_related_per_seed"]) <= 0 or cancelled.is_set():
                continue
            related = event_query.related(
                scope, event_id, cursor="", limit=int(settings["max_related_per_seed"]),
                relation_types=None, busy_timeout_ms=int(settings["sqlite_timeout_ms"]),
            )
            for item in related.get("items", []) if related else []:
                event = item.get("event")
                if not event:
                    continue
                if not _in_scope(event, scope):
                    rejected_count += 1
                    continue
                related_count += 1
                _add(event, 'related')

        if seeds.get("truncation_reason"):
            truncation_reason = truncation_reason or str(seeds["truncation_reason"])
        # Narrative lineage is real evidence, not an opaque episodic/vector ID.
        evidence_ids = list(dict.fromkeys([*new_ids, *(event_id for memory in derived
                            for event_id in memory['source_event_ids'])]))
        for memory in derived:
            chars += len(str(memory.get('narrative_summary') or memory.get('summary') or ''))
            event_turns.update(memory.get('_source_turns') or {})
        return {
            "status": "ok",
            "events": events,
            "seed_event_ids": seed_ids,
            "new_event_ids": evidence_ids,
            "derived_memories": derived,
            "derived_trace": derived_trace,
            "raw_hits": raw_hits,
            "derived_rejections": rejected_derived,
            "semantic_status": semantic_status,
            "trace_id_limit": int(settings['max_trace_ids']),
            "expand_count": expanded_count,
            "related_count": related_count,
            "candidate_count": len(new_ids),
            "chars": chars,
            "tokens": (chars + 3) // 4,
            "new_turn_ids": sorted({turn_id for turn_id in event_turns.values() if turn_id}),
            "new_event_turns": event_turns,
            "scope_rejections": rejected_count,
            "withdrawn_event_count": len(withdrawn_ids),
            "truncation_reason": truncation_reason,
            "timeout_reason": "",
            "elapsed_ms": int((time.perf_counter() - started) * 1000),
            "seed_order": "semantic_then_lexical" if semantic_ids else "lexical_score_then_temporal",
            "lexical_index_ready": seeds.get('lexical_index_ready',True),
            "indexed_event_count": seeds.get('indexed_event_count',0),
        }
    finally:
        reads.close()


def build_candidate_context(scope: MemoryScope, query: str, *, settings=None,
                            occurred_after=None, occurred_before=None,
                            max_chars: int = 2000, token_budget: int = 512, cancelled=None) -> dict[str, Any]:
    """Event Store unified primary context builder.

    Token counts use the existing four-character estimate, explicitly labelled.
    Uses the existing semantic ranker and derived selection, gated by evidence.
    """
    started=time.perf_counter()
    cfg=dict(DEFAULTS)
    if settings:cfg.update(settings)
    for key,low,high in (('seed_limit',1,8),('window_before',0,8),('window_after',0,8),
                         ('max_related_per_seed',0,8),('max_trace_ids',1,64),('sqlite_timeout_ms',5,100)):
        cfg[key]=min(high,max(low,int(cfg[key])))
    budget=min(max(0,int(max_chars)),4*max(0,int(token_budget)))
    # Keep selection and final rendering under the same visibility snapshot.
    cancelled=cancelled or threading.Event()
    with event_query.read_session(scope,busy_timeout_ms=cfg['sqlite_timeout_ms'],
                                 as_of_ingested=cfg.get('as_of_ingested'),cancelled=cancelled):
        result=collect_recall_events(scope,query,cfg,cancelled,occurred_after,occurred_before)
        if result.get('status')!='ok':
            return {'prompt_text':'','event_search_result':'','episodic_result':'','memory_dossier_context':'',
                    'event_ids':[],'episode_ids':[],'episodic_top_bucket':'',
                    'chars':0,'estimated_tokens':0,'trace':result}
        from core.config_loader import get_config
        from core.memory import dossiers
        dossier_cfg=get_config().get('memory_dossiers') or {}
        dossier_text=''; dossier_refs=set(); dossier_ids=[]; dossier_suppression=None
        if not cfg.get('low_information') and dossier_cfg.get('prompt_injection',True) is not False:
            try:
                dossier=dossiers.build_recall_context(scope,'' if cfg.get('long_term') else query)
            except Exception:
                dossier={}
            refs=set(dossier.get('event_ids') or [])
            visible=event_query.visible_evidence_ids(scope,refs)
            if refs and refs==visible:
                dossier_text=str(dossier.get('text') or '')[:budget]
                if dossier_text:
                    dossier_refs=refs
                    dossier_ids=list(dossier.get('dossier_ids') or [])
            if dossier_text:
                dos_mode=str(dossier_cfg.get('suppression') or 'global').strip().lower()
                if dos_mode not in ('global','overlap'):
                    dos_mode='global'
                if dos_mode=='global':
                    result['events']=[];result['derived_memories']=[]
                    dossier_suppression={'mode':'global','removed_episode_ids':[],'removed_event_ids':[],
                                         'kept_count':0,'suppression_fallback':False}
                else:
                    kept_events=[event for event in result.get('events',[]) if event['event_id'] not in refs]
                    removed_events=[event['event_id'] for event in result.get('events',[]) if event['event_id'] in refs]
                    kept_derived=[memory for memory in result.get('derived_memories',[])
                                  if not refs.intersection(memory['source_event_ids'])]
                    removed_derived=[memory.get('id') for memory in result.get('derived_memories',[])
                                     if refs.intersection(memory['source_event_ids'])]
                    result['events']=kept_events
                    result['derived_memories']=kept_derived
                    dossier_suppression={'mode':'overlap','removed_episode_ids':removed_derived,
                                         'removed_event_ids':removed_events,
                                         'kept_count':len(kept_events)+len(kept_derived),
                                         'suppression_fallback':False}
        from core.text_match import ngram_tokens
        excerpt_terms=[query[:256],*sorted(ngram_tokens(query[:256]),key=lambda term:(-len(term),term))[:64]]
        excerpt_terms=[term.casefold() for term in excerpt_terms if term]
        lines=[];ids=[];used=0;truncated=False
        budget_left=max(0,budget-len(dossier_text)-(1 if dossier_text else 0))
        raw_budget=budget_left//2 if result.get('derived_memories') else budget_left
        for event in result.get('events',[]):
            header=f"[event_id={event['event_id']} turn_id={event['turn_id']} actor={event['actor']} at={event['occurred_at']}] "
            text=str(event.get('memory_text') or event.get('visible_text') or '')
            remaining=raw_budget-used-(1 if lines else 0)
            if remaining<=len(header):
                truncated=True;break
            # Reserve room for the other seeds; long evidence cannot crowd them out.
            allowance=min(remaining,max(len(header)+1,raw_budget//max(1,min(3,len(result['events'])))))
            body_budget=allowance-len(header)
            start=0
            if len(text)>body_budget:
                folded=text.casefold()
                position=next((position for term in excerpt_terms if (position:=folded.find(term))>=0),0)
                start=max(0,min(len(text)-body_budget,position-body_budget//4))
            line=header+text[start:start+body_budget]
            truncated=truncated or len(line)<len(header+text)
            lines.append(line);ids.append(event['event_id']);used+=len(line)+(1 if len(lines)>1 else 0)
        prompt='\n'.join(lines)
        raw_event_ids=list(ids)
        from core.memory.episodic_memory import format_for_prompt
        narrative_lines=[];fallback_lines=[];episode_ids=[];derived_event_ids=[]
        fallback_ids=[];fallback_event_ids=[]
        for memory in result.get('derived_memories', []):
            rendered = format_for_prompt([memory], char_name=cfg.get('char_name') or '',
                current_emotion=cfg.get('current_emotion', 'neutral'),
                user_pronoun=cfg.get('user_pronoun', ''))
            all_lines = narrative_lines + fallback_lines
            available = budget_left-len(prompt)-sum(map(len,all_lines))-len(all_lines)-(1 if prompt else 0)
            if available <= 0:
                truncated=True
                break
            if memory.get('_fallback'):
                fallback_lines.append(rendered[:available])
                fallback_ids.append(memory['id'])
                fallback_event_ids.extend(memory['source_event_ids'])
            else:
                narrative_lines.append(rendered[:available])
                episode_ids.append(memory['id'])
                derived_event_ids.extend(memory['source_event_ids'])
            ids.extend(memory['source_event_ids'])
            truncated=truncated or len(rendered)>available
        narrative='\n'.join(narrative_lines)
        fallback='\n'.join(fallback_lines)
        text='\n'.join(value for value in (dossier_text,prompt,narrative,fallback) if value)
        ids.extend(dossier_refs)
        ids=list(dict.fromkeys(ids))
        turns=dict(result.get('new_event_turns') or {})
        if dossier_refs:
            turns.update({row['event_id']:row['turn_id'] for row in event_query.recall_inventory(scope,event_ids=dossier_refs)})
        # Audit only rendered, admitted hits. Never export summaries or keywords.
        hit_fields=('id','score','hop','bucket','match','sim','strength')
        selected_trace={item['id']: {key:item[key] for key in hit_fields if key in item}
                        for item in (result.get('derived_trace') or [])
                        if isinstance(item,dict) and item.get('selected')}
        episode_hits=[selected_trace[key] for key in episode_ids if key in selected_trace]
        fallback_hits=[selected_trace[key] for key in fallback_ids if key in selected_trace]
        derived_matches=[item['match'] for item in episode_hits if item.get('match')]
        trace={key:value for key,value in result.items() if key not in {'events','derived_memories','derived_trace','raw_hits'}}
        trace.update(new_event_ids=ids,new_event_turns={key:turns[key] for key in ids if key in turns},
            new_turn_ids=sorted({turns[key] for key in ids if key in turns}),
            chars=len(text),tokens=(len(text)+3)//4,candidate_count=len(ids),
            elapsed_ms=int((time.perf_counter()-started)*1000))
        trace['episode_ids']=episode_ids
        trace['raw_event_ids']=raw_event_ids
        trace['raw_turn_ids']=sorted({turns[key] for key in raw_event_ids if key in turns})
        trace['derived_event_ids']=list(dict.fromkeys(derived_event_ids))
        trace['derived_matches']=derived_matches
        trace['episodic_hits']=episode_hits
        trace['episodic_fallback_hits']=fallback_hits
        trace['event_log_hits']=[item for item in result.get('raw_hits',[]) if item['id'] in raw_event_ids]
        trace['fallback_ids']=fallback_ids
        trace['fallback_event_ids']=list(dict.fromkeys(fallback_event_ids))
        trace['dossier_ids']=dossier_ids
        trace['dossier_event_ids']=sorted(dossier_refs)
        trace['dossier_suppression']=dossier_suppression
        return {'prompt_text':text,'event_search_result':prompt,'episodic_result':narrative,
                'episodic_fallback_result':fallback,
                'memory_dossier_context':dossier_text,
                'event_ids':ids,'episode_ids':episode_ids, 'chars':len(text),'estimated_tokens':(len(text)+3)//4,
                'truncated':truncated,'activation':'active',
                'retrieval_mode':'event_evidence_unified', 'semantic_status':result.get('semantic_status'),
                'derived_rejections':result.get('derived_rejections',0),
                'episodic_top_bucket':(result.get('derived_memories') or [{}])[0].get('_bucket','') if episode_ids else '',
                'trace':trace}


async def fetch(scope: MemoryScope, query: str, *, char_name: str, history=(), long_term=None,
                occurred_after=None, occurred_before=None, query_vec=None,
                embed_if_missing: bool = True, semantic_status_override: str = '',
                max_chars=2000, token_budget=512, recall_policy='seed', query_free_fallback=False) -> dict[str, Any]:
    """Isolate recall failures; independent context remains available to all callers."""
    if recall_policy not in {'seed', 'none', 'spontaneous'}:
        raise ValueError('invalid_recall_policy')
    try:
        return await _fetch(scope, query, char_name=char_name, history=history, long_term=long_term,
            occurred_after=occurred_after, occurred_before=occurred_before, query_vec=query_vec,
            embed_if_missing=embed_if_missing, semantic_status_override=semantic_status_override,
            max_chars=max_chars, token_budget=token_budget, recall_policy=recall_policy,
            query_free_fallback=query_free_fallback)
    except Exception as exc:
        # Exception messages can contain provider input, SQL parameters or memory text.
        error_type = type(exc).__name__
        logger.warning('primary recall failed boundary=canonical_context error_type=%s', error_type)
        return {'prompt_text': '', 'event_search_result': '', 'episodic_result': '',
            'memory_dossier_context': '', 'event_ids': [], 'episode_ids': [],
            'chars': 0, 'estimated_tokens': 0, 'episodic_top_bucket': '',
            'retrieval_mode': 'event_evidence_unified', 'history_state': 'not_evaluated',
            'semantic_status': 'not_evaluated',
            'trace': {'status': 'failed', 'failure_boundary': 'canonical_context', 'error_type': error_type}}


async def _fetch(scope: MemoryScope, query: str, *, char_name: str, history=(), long_term=None,
                 occurred_after=None, occurred_before=None, query_vec=None,
                 embed_if_missing=True, semantic_status_override='',
                 max_chars=2000, token_budget=512, recall_policy='seed', query_free_fallback=False) -> dict[str, Any]:
    """Unified primary reader for Reality recall.

    Only the existing embedding provider is external; all local selection and
    rendering uses one canonical evidence snapshot and existing derived skills.
    """
    from core.recall_gate import is_low_information
    if recall_policy not in {'seed','none','spontaneous'}:
        raise ValueError('invalid_recall_policy')
    low_information=is_low_information(query)
    skipped=recall_policy=='none'
    if skipped or not await asyncio.to_thread(event_query.has_recallable_evidence,scope):
        history_state='not_evaluated'
        if not skipped:
            from core.memory import event_store
            from core.memory.path_resolver import resolve_path
            preservation=event_store.migration_preservation_status(scope)
            if preservation['held_records']:
                history_state='retained_sources_preserved'
            elif any(resolve_path(scope,key).exists() for key in ('event_store','history','episodic','mid_term','storyline','identity')):
                history_state='retained_material_without_visible_evidence'
            else:
                history_state='no_retained_activity_observed'
        return {'prompt_text':'','event_search_result':'','episodic_result':'','memory_dossier_context':'',
                'event_ids':[],'episode_ids':[],'chars':0,'estimated_tokens':0,'episodic_top_bucket':'',
                'activation':'active','retrieval_mode':'event_evidence_unified',
                'history_state':history_state,
                'semantic_status':'not_requested' if skipped else 'not_needed_no_evidence',
                'trace':{'status':'skipped' if skipped else 'empty'}}
    from core.memory.temporal_query import parse_query_time_range
    if occurred_after is None and occurred_before is None:
        interval=parse_query_time_range(query,time.time())
        if interval:
            occurred_after,occurred_before=interval
    if long_term is None:
        from core.tag_rules import get_tags
        long_term='query.relationship_longterm' in get_tags(query)
    semantic_error = ''
    if low_information or recall_policy=='spontaneous':
        query_vec=None
    elif query_vec is None:
        if semantic_status_override:
            semantic_error = semantic_status_override
        elif embed_if_missing:
            from core.memory.embedding import embed
            try:
                query_vec=(await embed([query]))[0]
            except Exception as exc:
                semantic_error='embedding_unavailable'
                logger.warning('primary recall failed boundary=embedding error_type=%s', type(exc).__name__)
    from core.memory.user_facts import get_user_pronoun
    from core.memory.mood_state import get_current
    settings={'query_vec':query_vec,'char_name':char_name,
        'history':[item.get('content','') if isinstance(item,dict) else str(item) for item in list(history)[-10:]],
        'long_term':long_term and not low_information,'exclusive_until':True,
        'spontaneous':recall_policy=='spontaneous' and not low_information,
        'low_information':low_information,
        'query_free_fallback':bool(query_free_fallback) and not low_information,
        'user_pronoun':get_user_pronoun(scope.uid,char_id=scope.character_id),
        'current_emotion':get_current(char_id=scope.character_id)}
    result=await asyncio.to_thread(build_candidate_context,scope,query,settings=settings,
        occurred_after=occurred_after,occurred_before=occurred_before,max_chars=max_chars,token_budget=token_budget)
    if semantic_error:
        result['semantic_status']=semantic_error
        result['trace']['semantic_status']=semantic_error
    result['history_state']='canonical_recallable'
    return result
