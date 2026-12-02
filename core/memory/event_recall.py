"""Event Store-only recall candidate; production cutover remains separately gated.

The business query engine is shared by shadow diagnostics and offline candidate
validation. It never reads legacy logs, episodes, vectors or deletion archives.
"""
from __future__ import annotations
from contextlib import ExitStack
import threading
import time
from typing import Any
from core.memory import event_query
from core.memory.scope import MemoryScope

DEFAULTS: dict[str, Any] = {
    'enabled':False,'uids':[],'char_ids':[],
    'seed_limit':3,'window_before':2,'window_after':2,'max_related_per_seed':4,
    'timeout_ms':120,'sqlite_timeout_ms':40,'max_trace_ids':24,
}
def _text_size(event: dict[str, Any]) -> int:
    return len(str(event.get("memory_text") or event.get("visible_text") or ""))

def _in_scope(event: dict[str, Any], scope: MemoryScope) -> bool:
    return (
        str(event.get("uid") or "") == scope.uid
        and str(event.get("char_id") or "") == str(scope.character_id or "")
        and str(event.get("realm") or "") == scope.domain
    )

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
    withdrawn_ids: set[str] = set()
    expanded_count = 0
    related_count = 0
    rejected_count = 0
    chars = 0
    truncation_reason = ""
    reads=ExitStack()
    try:
        reads.enter_context(event_query.read_session(scope,busy_timeout_ms=int(settings['sqlite_timeout_ms']),as_of_ingested=settings.get('as_of_ingested')))
        seeds = event_query.recall_seeds(
            scope, text=str(query or "")[:256],
            occurred_after=occurred_after, occurred_before=occurred_before,
            limit=int(settings["seed_limit"]),
            busy_timeout_ms=int(settings["sqlite_timeout_ms"]),
            cancelled=cancelled,
        )
        if cancelled.is_set():
            return {'status':'cancelled','timeout_reason':'cancelled','lexical_index_ready':False,
                    'indexed_event_count':seeds.get('indexed_event_count',0)}
        candidates = seeds.get("items", [])
        seen: set[str] = set()

        def _add(item: dict[str, Any]) -> bool:
            nonlocal chars
            if not _in_scope(item, scope):
                return False
            timestamp=float(item.get('occurred_at') or 0)
            if occurred_after is not None and timestamp<occurred_after:
                return False
            if occurred_before is not None and timestamp>occurred_before:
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
            chars += _text_size(item)
            return True

        for item in candidates:
            if cancelled.is_set():
                return {"status": "cancelled", "timeout_reason": "cancelled"}
            if not _in_scope(item, scope):
                rejected_count += 1
                continue
            if _add(item):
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
                _add(event)

        if seeds.get("truncation_reason"):
            truncation_reason = truncation_reason or str(seeds["truncation_reason"])
        return {
            "status": "ok",
            "events": events,
            "seed_event_ids": seed_ids,
            "new_event_ids": new_ids,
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
            "seed_order": "lexical_score_then_temporal",
            "lexical_index_ready": seeds.get('lexical_index_ready',True),
            "indexed_event_count": seeds.get('indexed_event_count',0),
        }
    finally:
        reads.close()


def build_candidate_context(scope: MemoryScope, query: str, *, settings=None,
                            occurred_after=None, occurred_before=None,
                            max_chars: int = 2000, token_budget: int = 512) -> dict[str, Any]:
    """Offline Event Store-only primary candidate; never activates a live route.

    Token counts use the existing four-character estimate, explicitly labelled.
    Semantic-vector parity is a separate unmet acceptance requirement.
    """
    cfg=dict(DEFAULTS)
    if settings:cfg.update(settings)
    for key,low,high in (('seed_limit',1,8),('window_before',0,8),('window_after',0,8),
                         ('max_related_per_seed',0,8),('max_trace_ids',1,64),('sqlite_timeout_ms',5,100)):
        cfg[key]=min(high,max(low,int(cfg[key])))
    budget=min(max(0,int(max_chars)),4*max(0,int(token_budget)))
    # Keep selection and final rendering under the same visibility snapshot.
    with event_query.read_session(scope,busy_timeout_ms=cfg['sqlite_timeout_ms']):
        result=collect_recall_events(scope,query,cfg,threading.Event(),occurred_after,occurred_before)
        lines=[];ids=[];used=0;truncated=False
        for event in result.get('events',[]):
            header=f"[event_id={event['event_id']} turn_id={event['turn_id']} actor={event['actor']} at={event['occurred_at']}] "
            text=str(event.get('memory_text') or event.get('visible_text') or '')
            remaining=budget-used-(1 if lines else 0)
            if remaining<=len(header):
                truncated=True;break
            line=(header+text)[:remaining]
            truncated=truncated or len(line)<len(header+text)
            lines.append(line);ids.append(event['event_id']);used+=len(line)+(1 if len(lines)>1 else 0)
        prompt='\n'.join(lines)
        return {'prompt_text':prompt,'event_ids':ids,'chars':len(prompt),'estimated_tokens':(len(prompt)+3)//4,
                'truncated':truncated,'activation':'offline_candidate_only',
                'retrieval_mode':'event_ngram_windows','semantic_vector_parity':'not_verified'}
