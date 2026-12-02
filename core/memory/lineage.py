"""Deterministic lineage helpers for derived memory products.

Lineage is evidence-only: this module never matches summaries or invents an
event relationship. Missing or legacy evidence is reported as
``legacy_unknown``.
"""
from __future__ import annotations

from typing import Any, Iterable

from core.memory import episodic_memory, event_query, mid_term, storyline
from core.memory.scope import MemoryScope

MAX_SOURCE_EVENT_IDS = 200


def migrate_retained_lineage(scope: MemoryScope, *, backup: dict) -> dict[str, int]:
    """Backfill only exact retained turn/mid references; preserve every preimage.

    This is an explicit offline migration, never called by a query. Unresolved,
    isolated or withdrawn lineage stays quarantined rather than becoming fact.
    """
    import json,hashlib
    from core.memory import event_store, provenance_log
    from core.memory.source_policy import role_source_allowed
    from core.memory.path_resolver import resolve_path
    from core.safe_write import safe_write_json
    if backup.get('verified') is not True:
        raise ValueError('backup_not_verified')
    with event_query.read_session(scope):
        inventory = event_query.recall_inventory(scope)
        live = {row['event_id'] for row in inventory}
        turns = {}
        for row in inventory:
            turns.setdefault(row['turn_id'], []).append(row['event_id'])
        mids = {}
        counts = {'backfilled':0, 'quarantined':0, 'already_resolved':0}
        for artifact in ('mid_term','episodic'):
            path = resolve_path(scope, artifact)
            if not path.is_file():
                continue
            original = path.read_bytes()
            data = json.loads(original.decode('utf-8'))
            records = data.get('events',[]) if isinstance(data,dict) else data
            if not isinstance(records,list):
                raise ValueError('invalid_derived_store')
            changed = False
            for offset, record in enumerate(records):
                if not isinstance(record,dict):
                    raise ValueError('invalid_derived_record')
                key = str(record.get('mid_id') or record.get('id') or 'record:'+str(offset))
                existing = record.get('source_event_ids')
                malformed = existing is not None and (not isinstance(existing,list) or
                    any(not isinstance(value,str) or not value for value in existing))
                ids = list(dict.fromkeys(existing)) if isinstance(existing,list) and not malformed else []
                if not ids and not malformed:
                    turn_id = record.get('source_turn_id')
                    if turn_id:
                        ids = list(turns.get(str(turn_id), []))
                    elif artifact == 'episodic' and record.get('source_mid_ids'):
                        refs = record['source_mid_ids']
                        if all(str(mid) in mids and mids[str(mid)] for mid in refs):
                            ids = list(dict.fromkeys(event_id for mid in refs for event_id in mids[str(mid)]))
                owned = (role_source_allowed(record.get('source')) and
                         record.get('char_id',scope.character_id)==scope.character_id and
                         str(record.get('uid',scope.uid))==scope.uid and not record.get('unknown_time') and
                         not record.get('unknown_source'))
                if owned and not malformed and ids and all(event_id in live for event_id in ids):
                    if existing != ids:
                        record['source_event_ids'] = ids
                        counts['backfilled'] += 1
                        changed = True
                    else:
                        counts['already_resolved'] += 1
                    if artifact == 'mid_term':
                        mids[key] = ids
                else:
                    counts['quarantined'] += 1
                    marker=record.get('lineage_preservation') or {}
                    if not isinstance(marker,dict):
                        marker={}
                    record_digest=hashlib.sha256(json.dumps({k:v for k,v in record.items() if k!='lineage_preservation'},
                        sort_keys=True,ensure_ascii=False).encode()).hexdigest()
                    retained=(record.get('invalidated') is True and record.get('lineage_status')=='legacy_unknown' and
                        (artifact!='episodic' or record.get('status') in {'invalidated','forgotten','resolved','elapsed'}) and
                        marker.get('record_sha256')==record_digest and
                        event_store.has_migration_preservation(scope,artifact=artifact,digest=marker.get('source_sha256',''),
                            reference=key,reason='unresolved_or_withdrawn_lineage'))
                    if not retained:
                        event_store.preserve_migration_source(scope,artifact=artifact,source_name=path.name,
                            content=original,reference=key,reason='unresolved_or_withdrawn_lineage')
                        record['invalidated']=True
                        record['lineage_status']='legacy_unknown'
                        if artifact=='episodic' and record.get('status','open') not in {'invalidated','forgotten','resolved','elapsed'}:
                            record['status']='invalidated'
                        post_digest=hashlib.sha256(json.dumps({k:v for k,v in record.items() if k!='lineage_preservation'},
                            sort_keys=True,ensure_ascii=False).encode()).hexdigest()
                        record['lineage_preservation']={'source_sha256':hashlib.sha256(original).hexdigest(),
                                                       'record_sha256':post_digest}
                        changed=True
            if changed:
                event_store.preserve_migration_source(scope,artifact=artifact,source_name=path.name,
                    content=original,reference='preimage',reason='lineage_preimage')
                # CAS: an explicit offline owner must not overwrite a changed file.
                if path.read_bytes() != original:
                    raise ValueError('derived_source_changed')
                if not safe_write_json(path,data,keep_bak=True):
                    raise OSError('derived_lineage_write_failed')
                provenance_log.append(scope.uid,scope.character_id,artifact=artifact,field='lineage',
                    before_gist='retained source revision',after_gist='exact references or preserved inactive projection',
                    trigger_signal='event_recall_isolated_migration',origin={'kind':'offline_migration'})
        return counts


def normalize_source_event_ids(value: object) -> list[str]:
    if not isinstance(value, (list, tuple, set)):
        return []
    result: list[str] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, str):
            continue
        item = item.strip()
        if item and item not in seen:
            seen.add(item)
            result.append(item)
            if len(result) >= MAX_SOURCE_EVENT_IDS:
                break
    return result


def event_ids_for_turn(turn_id: str, *, is_trigger_turn: bool = False) -> list[str]:
    """Return the stable event IDs emitted by ``capture_turn``."""
    if not turn_id:
        return []
    return [f"{turn_id}:assistant"] if is_trigger_turn else [
        f"{turn_id}:user", f"{turn_id}:assistant"
    ]


def _resolve_events(scope: MemoryScope, source_ids: Iterable[str]) -> tuple[list[dict], str]:
    ids = normalize_source_event_ids(list(source_ids))
    if not ids:
        return [], "legacy_unknown"
    events: list[dict] = []
    missing = False
    for event_id in ids:
        event = event_query.get_event(scope, event_id)
        if event is None:
            missing = True
            events.append({"event_id": event_id, "status": "missing"})
        else:
            events.append(event)
    return events, "legacy_unknown" if missing else "resolved"


def resolve_episode(uid: str, episode_id: str, *, char_id: str) -> dict[str, Any] | None:
    episode = next((e for e in episodic_memory._load_memories(uid, char_id=char_id)
                    if e.get("id") == episode_id), None)
    if episode is None:
        return None
    source_ids = normalize_source_event_ids(episode.get("source_event_ids"))
    events, status = _resolve_events(MemoryScope.reality_scope(str(uid), char_id), source_ids)
    return {
        "artifact": "episodic",
        "id": episode_id,
        "source_event_ids": source_ids,
        "events": events,
        "lineage_status": status,
    }


def resolve_storyline_node(uid: str, arc_id: str, node_id: str, *, char_id: str) -> dict[str, Any] | None:
    data = storyline.load(uid, char_id=char_id)
    arc = next((a for a in data.get("arcs", []) if a.get("arc_id") == arc_id), None)
    node = next((n for n in (arc or {}).get("nodes", []) if n.get("node_id") == node_id), None)
    if arc is None or node is None:
        return None
    source_ids = normalize_source_event_ids(node.get("source_ids"))
    events, status = _resolve_events(MemoryScope.reality_scope(str(uid), char_id), source_ids)
    return {
        "artifact": "storyline_node",
        "arc_id": arc_id,
        "node_id": node_id,
        "source_event_ids": source_ids,
        "events": events,
        "lineage_status": status,
    }


def dry_run(uid: str, *, char_id: str) -> dict[str, Any]:
    """Report deterministic backfill candidates without modifying any file."""
    scope = MemoryScope.reality_scope(str(uid), char_id)
    mids = mid_term.load(uid, char_id=char_id)
    episodes = episodic_memory._load_memories(uid, char_id=char_id)
    mid_candidates = 0
    episode_candidates = 0
    legacy_unknown = 0
    for entry in mids:
        if entry.get("source_event_ids"):
            continue
        ids = event_ids_for_turn(str(entry.get("source_turn_id") or ""),
                                 is_trigger_turn=bool(entry.get("is_trigger_turn")))
        if ids and all(event_query.get_event(scope, event_id) is not None for event_id in ids):
            mid_candidates += 1
        else:
            legacy_unknown += 1
    mid_by_id = {str(e.get("mid_id")): e for e in mids if e.get("mid_id")}
    for episode in episodes:
        if episode.get("source_event_ids"):
            continue
        ids: list[str] = []
        unknown = False
        for mid_id in episode.get("source_mid_ids") or []:
            source = mid_by_id.get(str(mid_id))
            if source is None:
                unknown = True
                break
            ids.extend(event_ids_for_turn(str(source.get("source_turn_id") or ""),
                                          is_trigger_turn=bool(source.get("is_trigger_turn"))))
        ids = normalize_source_event_ids(ids)
        if not unknown and ids and all(event_query.get_event(scope, event_id) is not None for event_id in ids):
            episode_candidates += 1
        else:
            legacy_unknown += 1
    return {
        "uid": str(uid),
        "char_id": char_id,
        "dry_run": True,
        "mid_term_backfill_candidates": mid_candidates,
        "episodic_backfill_candidates": episode_candidates,
        "legacy_unknown": legacy_unknown,
        "storyline_nodes": "append_only_no_backfill",
    }
