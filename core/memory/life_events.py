"""Life events ledger helpers layered on dossiers.sqlite3 (P1 Memory Curator).

Stores low-threshold daily life events (purchase, food_try, body_note,
outing_schedule, preference_shift, small_commitment) in the existing
``memory_dossiers.sqlite3`` database so they share ``_visibility_guard``,
``maintenance_runs`` auditability, and tombstone cascade invalidation.
"""
from __future__ import annotations

import logging
import math
import sqlite3
import time
from datetime import datetime
from typing import Any, Iterable

from core.memory import dossiers
from core.memory.scope import MemoryScope

logger = logging.getLogger(__name__)

_CATEGORY_LABELS: dict[str, str] = {
    "purchase": "消费",
    "food_try": "饮食",
    "body_note": "身体",
    "outing_schedule": "出行",
    "preference_shift": "偏好",
    "small_commitment": "约定",
}


def _visible_sql(connection: sqlite3.Connection, withdrawn: set[str], *, alias: str = "le") -> str:
    connection.create_function(
        "life_event_source_visible", 1, lambda source_id: source_id not in withdrawn
    )
    prefix = f"{alias}." if alias else ""
    return (
        f"NOT EXISTS (SELECT 1 FROM life_event_evidence lee "
        f"WHERE lee.life_event_id={prefix}event_id "
        f"AND (lee.valid=0 OR NOT life_event_source_visible(lee.source_id)))"
    )


def _format_short_date(ts: object) -> str:
    try:
        val = float(ts)
    except (TypeError, ValueError):
        return ""
    if not math.isfinite(val) or val < 86400:
        return ""
    try:
        return datetime.fromtimestamp(val).strftime("%m-%d")
    except (OSError, ValueError, OverflowError):
        return ""


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    import json

    item = dict(row)
    try:
        refs = json.loads(item.pop("evidence_refs_json") or "[]")
    except (TypeError, ValueError, json.JSONDecodeError):
        refs = []
    item["evidence_refs"] = refs if isinstance(refs, list) else []
    item["occurred_at_text"] = dossiers._format_dossier_time(item.get("occurred_at"))
    return item


@dossiers._visibility_guard
def search_life_events(
    scope: MemoryScope,
    *,
    query: str = "",
    category: str = "",
    occurred_after: float | None = None,
    occurred_before: float | None = None,
    min_importance: int = 1,
    include_expired: bool = False,
    limit: int = 20,
    now: float | None = None,
) -> list[dict[str, Any]]:
    """Search active, visible life events within the given scope."""
    scope = dossiers._scope(scope)
    limit = min(50, max(1, int(limit)))
    path = dossiers._path(scope)
    if not path.exists():
        return []
    from core.memory.event_query import withdrawn_event_ids

    withdrawn = withdrawn_event_ids(scope)
    current_ts = time.time() if now is None else float(now)
    filters = ["le.status='active'", "le.importance>=?"]
    params: list[Any] = [max(1, int(min_importance))]
    if category:
        filters.append("le.category=?")
        params.append(str(category))
    if occurred_after is not None:
        filters.append("le.occurred_at>=?")
        params.append(float(occurred_after))
    if occurred_before is not None:
        filters.append("le.occurred_at<=?")
        params.append(float(occurred_before))
    if not include_expired:
        filters.append("(le.valid_until IS NULL OR le.valid_until>?)")
        params.append(current_ts)

    with dossiers._lock(path), dossiers._connect(path, readonly=True) as connection:
        tables = {str(r[0]) for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "life_events" not in tables or "life_event_evidence" not in tables:
            return []
        vis_sql = _visible_sql(connection, withdrawn)
        rows = connection.execute(
            f"""SELECT le.* FROM life_events le
                WHERE {vis_sql} AND {' AND '.join(filters)}
                ORDER BY le.occurred_at DESC, le.importance DESC LIMIT 200""",
            params,
        ).fetchall()

    items = [_row_to_dict(row) for row in rows]
    clean_query = str(query or "").strip()
    if not clean_query:
        return items[:limit]

    from core.text_match import ngram_tokens

    q_lower = clean_query.casefold()
    terms = [t for t in ngram_tokens(clean_query) if len(t) >= 2]
    scored: list[tuple[float, dict[str, Any]]] = []
    for item in items:
        haystack = f"{item['summary']} {item['category']} {_CATEGORY_LABELS.get(item['category'], '')}".casefold()
        score = 0.0
        if q_lower in haystack:
            score += 5.0
        for term in terms:
            if term in haystack:
                score += 1.0 + 0.1 * len(term)
        if score > 0:
            imp_boost = 1.0 + 0.05 * int(item.get("importance") or 1)
            scored.append((score * imp_boost, item))
    scored.sort(key=lambda pair: (pair[0], pair[1].get("occurred_at") or 0.0), reverse=True)
    return [item for _score, item in scored[:limit]]


@dossiers._visibility_guard
def get_life_events_by_id(
    scope: MemoryScope,
    event_ids: Iterable[str],
    *,
    include_expired: bool = False,
    now: float | None = None,
) -> list[dict[str, Any]]:
    """Hydrate visible active life events by event_id, preserving caller order."""
    scope = dossiers._scope(scope)
    ids = [str(eid).strip() for eid in event_ids if str(eid or "").strip()]
    if not ids:
        return []
    path = dossiers._path(scope)
    if not path.exists():
        return []
    from core.memory.event_query import withdrawn_event_ids

    withdrawn = withdrawn_event_ids(scope)
    current_ts = time.time() if now is None else float(now)
    placeholders = ",".join("?" for _ in ids)
    expiry_sql = "" if include_expired else " AND (le.valid_until IS NULL OR le.valid_until>?)"
    params: list[Any] = list(ids)
    if not include_expired:
        params.append(current_ts)

    with dossiers._lock(path), dossiers._connect(path, readonly=True) as connection:
        tables = {str(r[0]) for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "life_events" not in tables or "life_event_evidence" not in tables:
            return []
        vis_sql = _visible_sql(connection, withdrawn)
        rows = connection.execute(
            f"""SELECT le.* FROM life_events le
                WHERE le.event_id IN ({placeholders})
                  AND le.status='active'{expiry_sql} AND {vis_sql}""",
            params,
        ).fetchall()
    by_id = {row["event_id"]: _row_to_dict(row) for row in rows}
    return [by_id[eid] for eid in ids if eid in by_id]


@dossiers._visibility_guard
def list_life_events(
    scope: MemoryScope,
    *,
    run_id: str = "",
    limit: int = 50,
    include_inactive: bool = False,
) -> list[dict[str, Any]]:
    """List life events for admin observability or timeline construction."""
    scope = dossiers._scope(scope)
    limit = min(100, max(1, int(limit)))
    path = dossiers._path(scope)
    if not path.exists():
        return []
    from core.memory.event_query import withdrawn_event_ids

    withdrawn = withdrawn_event_ids(scope)
    filters = ["1=1"]
    params: list[Any] = []
    if not include_inactive:
        filters.append("le.status='active'")
    if run_id:
        filters.append("le.run_id=?")
        params.append(str(run_id))

    with dossiers._lock(path), dossiers._connect(path, readonly=True) as connection:
        tables = {str(r[0]) for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "life_events" not in tables or "life_event_evidence" not in tables:
            return []
        vis_sql = "1=1" if include_inactive else _visible_sql(connection, withdrawn)
        rows = connection.execute(
            f"""SELECT le.* FROM life_events le
                WHERE {vis_sql} AND {' AND '.join(filters)}
                ORDER BY le.occurred_at DESC, le.created_at DESC LIMIT ?""",
            (*params, limit),
        ).fetchall()
    return [_row_to_dict(row) for row in rows]


@dossiers._visibility_guard
def has_life_event_for_sources(scope: MemoryScope, source_ids: Iterable[str]) -> bool:
    """Return True if any active visible life_event already cites one of source_ids."""
    scope = dossiers._scope(scope)
    clean_ids = [str(sid).strip() for sid in source_ids if str(sid or "").strip()]
    if not clean_ids:
        return False
    path = dossiers._path(scope)
    if not path.exists():
        return False
    from core.memory.event_query import withdrawn_event_ids

    withdrawn = withdrawn_event_ids(scope)
    placeholders = ",".join("?" for _ in clean_ids)
    with dossiers._lock(path), dossiers._connect(path, readonly=True) as connection:
        tables = {str(r[0]) for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "life_events" not in tables or "life_event_evidence" not in tables:
            return False
        vis_sql = _visible_sql(connection, withdrawn)
        row = connection.execute(
            f"""SELECT 1 FROM life_events le
                JOIN life_event_evidence lee ON lee.life_event_id=le.event_id
                WHERE le.status='active' AND lee.valid=1
                  AND lee.reference_kind='event' AND lee.source_id IN ({placeholders})
                  AND {vis_sql}
                LIMIT 1""",
            clean_ids,
        ).fetchone()
    return row is not None


@dossiers._visibility_guard
def rollback_life_events_by_run(
    scope: MemoryScope,
    run_id: str,
    *,
    now: float | None = None,
) -> dict[str, Any]:
    """Roll back all active life_events created by ``run_id`` and prune vectors."""
    scope = dossiers._scope(scope)
    clean_run_id = dossiers._id(run_id, "run_id")
    path = dossiers._path(scope)
    if not path.exists():
        return {"ok": True, "run_id": clean_run_id, "rolled_back": 0, "event_ids": []}
    timestamp = time.time() if now is None else float(now)
    with dossiers._lock(path), dossiers._connect(path) as connection:
        dossiers._initialize(connection)
        connection.execute("BEGIN IMMEDIATE")
        try:
            all_rows = connection.execute(
                "SELECT event_id, status FROM life_events WHERE run_id=?",
                (clean_run_id,),
            ).fetchall()
            all_ids = [str(r[0]) for r in all_rows]
            event_ids = [str(r[0]) for r in all_rows if r[1] == "active"]
            if event_ids:
                connection.execute(
                    "UPDATE life_events SET status='rolled_back', updated_at=? WHERE run_id=? AND status='active'",
                    (timestamp, clean_run_id),
                )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
    for eid in all_ids:
        try:
            from core.memory import vector_store

            vector_store.delete(scope.uid, scope.character_id or "", "life_event", eid)
        except Exception:
            pass
    if event_ids:
        try:
            from core.memory import provenance_log

            provenance_log.append(
                scope.uid, scope.character_id or "",
                artifact="life_events", field="rollback",
                after_gist=f"rolled_back={len(event_ids)}",
                trigger_signal="run_rollback",
                origin={"run_id": clean_run_id},
            )
        except Exception:
            pass
    return {"ok": True, "run_id": clean_run_id, "rolled_back": len(event_ids), "event_ids": event_ids}


def life_events_stats(scope: MemoryScope) -> dict[str, Any]:
    """Return content-free counts and recent run_ids for observability."""
    scope = dossiers._scope(scope)
    path = dossiers._path(scope)
    empty = {"counts": {"active": 0, "superseded": 0, "rolled_back": 0, "invalidated": 0}, "recent_run_ids": []}
    if not path.exists():
        return empty
    try:
        with dossiers._lock(path), dossiers._connect(path, readonly=True) as connection:
            tables = {str(r[0]) for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "life_events" not in tables:
                return empty
            counts = dict(empty["counts"])
            for status, count in connection.execute("SELECT status, COUNT(*) FROM life_events GROUP BY status"):
                counts[str(status)] = int(count)
            runs = [
                str(r[0]) for r in connection.execute(
                    "SELECT DISTINCT run_id FROM life_events WHERE run_id!='' ORDER BY created_at DESC LIMIT 10"
                )
            ]
        return {"counts": counts, "recent_run_ids": runs}
    except (OSError, sqlite3.Error):
        return empty


def pending_backlog_counts(scope: MemoryScope) -> dict[str, int]:
    """Read-only count of visible, allowed events & turns after maintenance checkpoint."""
    from core.memory import event_store, source_policy
    from core.memory.path_resolver import resolve_path

    scope = dossiers._scope(scope)
    checkpoint = dossiers.maintenance_checkpoint(scope)
    event_path = resolve_path(scope, "event_store")
    if not event_path.exists():
        return {"events": 0, "turns": 0}
    source_clause, source_params = source_policy.sql_predicate()
    try:
        with event_store._lock_for(event_path), sqlite3.connect(
            f"{event_path.resolve().as_uri()}?mode=ro", uri=True, timeout=0.25,
        ) as connection:
            row = connection.execute(
                "SELECT COUNT(*), COUNT(DISTINCT turn_id) FROM events "
                "WHERE uid=? AND char_id=? AND realm=? AND rowid>? "
                "AND COALESCE(redaction_state,'')!='tombstoned'" + source_clause,
                (scope.uid, scope.character_id, scope.domain, checkpoint, *source_params),
            ).fetchone()
        return {"events": int(row[0] or 0), "turns": int(row[1] or 0)}
    except (OSError, sqlite3.Error):
        return {"events": 0, "turns": 0}


async def index_life_events(scope: MemoryScope, committed_results: Iterable[dict[str, Any]]) -> int:
    """Sync newly committed life_events to vector_store and prune superseded ones."""
    from core.memory import vector_store

    indexed = 0
    for item in committed_results:
        if not isinstance(item, dict):
            continue
        action = item.get("action")
        if action == "supersede_life_event" and item.get("superseded"):
            old_id = str(item.get("event_id") or "").strip()
            if old_id:
                try:
                    vector_store.delete(scope.uid, scope.character_id or "", "life_event", old_id)
                except Exception:
                    pass
            continue
        if action != "record_life_event":
            continue
        for old_id in item.get("superseded_ids") or []:
            try:
                vector_store.delete(scope.uid, scope.character_id or "", "life_event", str(old_id))
            except Exception:
                pass
        event_id = str(item.get("event_id") or "").strip()
        summary = str(item.get("summary") or "").strip()
        occurred_at = float(item.get("occurred_at") or time.time())
        if not event_id or not summary:
            continue
        try:
            await vector_store.upsert(
                scope.uid, scope.character_id or "", "life_event", event_id, occurred_at, summary
            )
            indexed += 1
        except Exception as exc:
            logger.debug("[life_events] vector upsert skip id=%s: %s", event_id, exc)
    return indexed


def format_life_event_line(item: dict[str, Any]) -> str:
    """Render one life event into a compact, readable prompt line."""
    label = _CATEGORY_LABELS.get(str(item.get("category") or ""), str(item.get("category") or "日常"))
    md = _format_short_date(item.get("occurred_at"))
    prefix = f"{md} " if md else ""
    inferred_mark = "（推测）" if item.get("confidence_status") == "inferred" else ""
    return f"- {prefix}[{label}] {item.get('summary', '')}{inferred_mark}"


async def recall_life_events_context(
    scope: MemoryScope,
    *,
    query: str = "",
    query_vec: list[float] | None = None,
    occurred_after: float | None = None,
    occurred_before: float | None = None,
    limit: int = 5,
    max_chars: int = 500,
) -> dict[str, Any]:
    """Retrieve and render bounded life_events for Reality prompt injection."""
    scope = dossiers._scope(scope)
    if not dossiers._path(scope).exists():
        return {"text": "", "event_ids": [], "evidence_refs": []}

    sem_scores: dict[str, float] = {}
    sem_items: list[dict[str, Any]] = []
    if query_vec is not None:
        try:
            from core.config_loader import get_config
            from core.memory import vector_store

            floor = float((get_config().get("recall") or {}).get("semantic_min_similarity") or 0.0)
            hits = await vector_store.query_async(
                scope.uid, scope.character_id or "", query_vec,
                k=max(limit * 2, 6), sources=["life_event"], since_ts=occurred_after,
            )
            hit_ids: list[str] = []
            for eid, dist, _ts in hits:
                sim = vector_store.dist_to_sim(dist)
                if sim < floor:
                    continue
                sem_scores[str(eid)] = sim
                hit_ids.append(str(eid))
            if hit_ids:
                sem_items = get_life_events_by_id(scope, hit_ids)
        except Exception as exc:
            logger.debug("[life_events] semantic recall skip: %s", exc)

    lex_items = search_life_events(
        scope, query=query, occurred_after=occurred_after, occurred_before=occurred_before, limit=max(limit * 2, 6)
    )
    lex_ids = {item["event_id"] for item in lex_items}

    merged: dict[str, dict[str, Any]] = {}
    for item in (*sem_items, *lex_items):
        eid = item["event_id"]
        if occurred_after is not None and float(item.get("occurred_at") or 0) < occurred_after:
            continue
        if occurred_before is not None and float(item.get("occurred_at") or 0) >= occurred_before:
            continue
        merged[eid] = item

    if not merged:
        return {"text": "", "event_ids": [], "evidence_refs": []}

    def _rank_key(item: dict[str, Any]) -> tuple[float, float]:
        eid = item["event_id"]
        sem = sem_scores.get(eid, 0.0)
        lex = 1.0 if eid in lex_ids else 0.0
        imp = int(item.get("importance") or 1)
        score = (sem * 2.0 + lex) * (0.7 + 0.06 * imp)
        return (score, float(item.get("occurred_at") or 0.0))

    ranked = sorted(merged.values(), key=_rank_key, reverse=True)[:limit]
    lines: list[str] = []
    selected_ids: list[str] = []
    evidence_refs: list[str] = []
    used = 0
    for item in ranked:
        line = format_life_event_line(item)
        cost = len(line) + (1 if lines else 0)
        if used + cost > max_chars:
            break
        lines.append(line)
        used += cost
        selected_ids.append(item["event_id"])
        evidence_refs.extend(item.get("evidence_refs") or [])

    return {
        "text": "\n".join(lines),
        "event_ids": selected_ids,
        "evidence_refs": list(dict.fromkeys(evidence_refs)),
    }
