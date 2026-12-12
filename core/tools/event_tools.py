"""Bounded, read-only Memory Event tools for the owner Path C loop."""
from __future__ import annotations

from datetime import datetime
import json
import math
from typing import Any

from core import turn_evidence
from core.memory import event_query
from core.memory import source_policy
from core.memory.scope import MemoryScope
from core.tools.tool_result import ToolResult

MAX_EVENTS = 20
MAX_TEXT_CHARS = 12_000
MAX_EVIDENCE_CHARS = 1_200
MAX_RELATION_DEPTH = 1
_WEEKDAYS = ("一", "二", "三", "四", "五", "六", "日")


def _scope(user_id: str, char_id: str) -> MemoryScope:
    return MemoryScope.reality_scope(str(user_id), char_id)


def _format_event_time(ts: object) -> str:
    if ts is None:
        return ""
    try:
        val = float(ts)
    except (TypeError, ValueError):
        return ""
    if not math.isfinite(val) or val < 86400:
        return ""
    try:
        dt = datetime.fromtimestamp(val)
    except (OSError, ValueError, OverflowError):
        return ""
    return f"{dt:%Y-%m-%d %H:%M}(周{_WEEKDAYS[dt.weekday()]})"


def _event_item(event: dict[str, Any] | None, *, relation: dict[str, Any] | None = None) -> dict[str, Any] | None:
    if not event:
        return None
    evidence = str(event.get("memory_text") or event.get("visible_text") or "")[:MAX_EVIDENCE_CHARS]
    item = {
        "event_id": str(event.get("event_id") or ""),
        "occurred_at": event.get("occurred_at"),
        "actor": str(event.get("actor") or ""),
        "topic": list(event.get("topics") or [])[:20],
        "kind": str(event.get("kind") or ""),
        "source": str(event.get("source") or ""),
        "turn_id": str(event.get("turn_id") or ""),
        "evidence_text": evidence,
    }
    time_text = _format_event_time(event.get("occurred_at"))
    if time_text:
        item["occurred_at_text"] = time_text
    if relation is not None:
        item["relation"] = relation
    for extra_key in ("category", "importance", "confidence_status", "evidence_refs"):
        if extra_key in event:
            item[extra_key] = event[extra_key]
    return item


def _encode(payload: dict[str, Any]) -> str:
    """Keep tool output bounded even when the ledger contains long text."""
    payload = dict(payload)
    serialized = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    if len(serialized) <= MAX_TEXT_CHARS:
        return serialized
    for key in ("events", "before", "after", "items"):
        values = payload.get(key)
        if isinstance(values, list):
            while values and len(json.dumps(payload, ensure_ascii=False, separators=(",", ":"))) > MAX_TEXT_CHARS:
                values.pop()
            payload["truncated"] = True
            break
    serialized = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return serialized[:MAX_TEXT_CHARS]


def _unknown(reason: str, *, event_id: str = "", detail: str = "") -> ToolResult:
    payload = {"status": "outcome_unknown", "reason": reason}
    if event_id:
        payload["event_id"] = event_id
    if detail:
        payload["detail"] = detail[:160]
    text = _encode(payload)
    return ToolResult(
        raw_data=text,
        safe_summary=text,
        meta={"validity": "outcome_unknown", "execution_status": "outcome_unknown", "failure_reason": reason},
    )


def _success(payload: dict[str, Any], *, refs=None) -> ToolResult:
    text = _encode(payload)
    projected = turn_evidence.visible_payload(refs, payload) if refs else None
    if projected and (len(projected.get("items") or []) > 1 or projected.get("next_cursor")):
        projected["selection"] = "choose_by_reference"
        for item in projected.get("items") or []:
            if item and "evidence_text" in item:
                item["evidence_text"] = item["evidence_text"][:96]
    return ToolResult(
        raw_data=text,
        safe_summary=_encode(projected) if projected else text,
        meta={"validity": "current_turn", "truncated": bool(payload.get("truncated"))},
    )


def _query_error(exc: Exception, *, event_id: str = "") -> ToolResult:
    reason = getattr(exc, "code", "query_failed")
    return _unknown(str(reason), event_id=event_id)


def _bad_reference(code):
    # Invalid/expired selectors have a known outcome (no operation), not an
    # uncertain write. Return the reason to the model instead of ending the turn.
    text = _encode({"status": "failed", "reason": code})
    return ToolResult(raw_data=text, safe_summary=text, meta={
        "execution_status": "failed", "validity": "execution_failed", "failure_code": code,
        "failure_reason": f"{code}: 请按日期或关键词重新查询，不能猜测过期编号。",
    })


def _choices(uid, char_id, ids, refs):
    if not ids or not refs:
        return _bad_reference("reference_expired_search_again")
    try:
        # Re-check live visibility even for a reference issued a moment ago.
        events = [event_query.window(_scope(uid, char_id), key, before=0, after=0)
                  for key in ids[:MAX_EVENTS]]
    except event_query.EventQueryError as exc:
        return _query_error(exc)
    items = [_event_item(row["event"]) for row in events if row and row.get("event")]
    if not items:
        return _bad_reference("event_not_found")
    return _success({"status": "ok", "items": items, "truncated": len(ids) > MAX_EVENTS},
                    refs=refs)


async def expand_event_window_wrapper(
    user_id: str,
    event_id: str,
    before: int = 10,
    after: int = 10,
    *,
    char_id: str,
) -> str | ToolResult:
    if not isinstance(event_id, str) or not 1 <= len(event_id) <= 256:
        return _unknown("invalid_event_id")
    public_id = event_id
    refs = turn_evidence.current(user_id, char_id)
    selected = turn_evidence.resolve(user_id, char_id, event_id)
    if selected is not None and not refs and "-" not in event_id:
        selected = None
    if selected is not None and len(selected) != 1:
        return _choices(user_id, char_id, selected, refs)
    event_id = selected[0] if selected else event_id
    if before < 0 or after < 0 or before > MAX_EVENTS or after > MAX_EVENTS:
        return _unknown("limit_exceeded", event_id=public_id)
    try:
        result = event_query.window(_scope(user_id, char_id), event_id, before=before, after=after)
    except event_query.EventQueryError as exc:
        return _query_error(exc, event_id=public_id)
    if result is None:
        return _bad_reference("event_not_found") if selected else _unknown("event_not_found", event_id=public_id)
    return _success({
        "status": "ok",
        "event": _event_item(result.get("event"), relation={"type": "target"}),
        "before": [_event_item(item, relation={"type": "temporal_window", "direction": "before"}) for item in result.get("before", [])],
        "after": [_event_item(item, relation={"type": "temporal_window", "direction": "after"}) for item in result.get("after", [])],
        "truncation_reason": result.get("truncation_reason", ""),
    }, refs=refs)


async def get_related_events_wrapper(
    user_id: str,
    event_id: str,
    relation_types: list[str] | None = None,
    cursor: str = "",
    limit: int = 20,
    depth: int = 1,
    *,
    char_id: str,
) -> str | ToolResult:
    if not isinstance(event_id, str) or not 1 <= len(event_id) <= 256:
        return _unknown("invalid_event_id")
    public_id = event_id
    refs = turn_evidence.current(user_id, char_id)
    selected = turn_evidence.resolve(user_id, char_id, event_id)
    if selected is not None and not refs and "-" not in event_id:
        selected = None
    if selected is not None and len(selected) != 1:
        return _choices(user_id, char_id, selected, refs)
    event_id = selected[0] if selected else event_id
    if len(cursor) > 1024 or limit < 1 or limit > MAX_EVENTS or depth != MAX_RELATION_DEPTH:
        return _unknown("limit_or_depth_exceeded", event_id=public_id)
    allowed = {str(value) for value in (relation_types or []) if str(value)}
    if len(allowed) > 20 or any(len(value) > 64 for value in allowed):
        return _unknown("relation_filter_exceeded", event_id=public_id)
    try:
        result = event_query.related(
            _scope(user_id, char_id), event_id, cursor=cursor, limit=limit,
            relation_types=allowed or None,
        )
    except event_query.EventQueryError as exc:
        return _query_error(exc, event_id=public_id)
    if result is None:
        return _bad_reference("event_not_found") if selected else _unknown("event_not_found", event_id=public_id)
    items = []
    for item in result.get("items", []):
        if allowed and str(item.get("edge_type") or "") not in allowed:
            continue
        related = _event_item(item.get("event"), relation={
            "type": item.get("edge_type", ""),
            "direction": item.get("direction", ""),
            "edge_id": item.get("edge_id"),
            "relations": [
                {"type": relation.get("relation_type") or relation.get("edge_type", ""),
                 "direction": relation.get("direction", ""), "edge_id": relation.get("edge_id")}
                for relation in item.get("relations", [])
            ],
        })
        if related:
            items.append(related)
    return _success({
        "status": "ok",
        "event_id": event_id,
        "depth": depth,
        "items": items,
        "next_cursor": result.get("next_cursor", ""),
        "truncation_reason": result.get("truncation_reason", ""),
    }, refs=refs)


def _matches_event_filters(
    event: dict[str, Any],
    *,
    actor: str,
    kind: str,
    source: str,
    occurred_after: float | None,
    occurred_before: float | None,
) -> bool:
    if actor and str(event.get("actor") or "") != actor:
        return False
    if kind and str(event.get("kind") or "") != kind:
        return False
    if source and str(event.get("source") or "") != source:
        return False
    ts = event.get("occurred_at")
    if occurred_after is not None and (ts is None or float(ts) < occurred_after):
        return False
    if occurred_before is not None and (ts is None or float(ts) > occurred_before):
        return False
    return True


async def _supplement_search_items(
    scope: MemoryScope,
    *,
    query: str,
    actor: str,
    kind: str,
    source: str,
    occurred_after: float | None,
    occurred_before: float | None,
    limit: int,
    existing_items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Fail-open lexical n-gram + semantic vector fallback for search_events."""
    items = list(existing_items)
    seen_ids = {str(item.get("event_id") or "") for item in items if item.get("event_id")}

    def _add(event: dict[str, Any]) -> bool:
        eid = str(event.get("event_id") or "")
        if not eid or eid in seen_ids:
            return False
        if not _matches_event_filters(
            event, actor=actor, kind=kind, source=source,
            occurred_after=occurred_after, occurred_before=occurred_before,
        ):
            return False
        seen_ids.add(eid)
        items.append(event)
        return True

    try:
        seeds = event_query.recall_seeds(
            scope,
            text=query[:256],
            occurred_after=occurred_after,
            occurred_before=occurred_before,
            limit=limit,
            busy_timeout_ms=100,
        )
        for ev in seeds.get("items") or []:
            _add(ev)
            if len(items) >= limit:
                return items[:limit]
    except Exception:
        pass

    if len(items) < limit:
        try:
            from core.config_loader import get_config
            from core.memory import embedding, vector_store

            floor = float((get_config().get("recall") or {}).get("semantic_min_similarity") or 0.0)
            vectors = await embedding.embed([query])
            if vectors and vectors[0]:
                vec = vectors[0]
                fetch_k = min(20, max(limit * 3, 6))
                turn_hits = await vector_store.query_async(
                    scope.uid, scope.character_id, vec, k=fetch_k,
                    sources=["event_log"], since_ts=occurred_after,
                )
                for turn_id, dist, _ts in turn_hits:
                    if vector_store.dist_to_sim(dist) < floor:
                        continue
                    for ev in event_query.recall_turn_events(scope, str(turn_id)):
                        _add(ev)
                        if len(items) >= limit:
                            return items[:limit]
                ev_hits = await vector_store.query_async(
                    scope.uid, scope.character_id, vec, k=fetch_k,
                    sources=["event"], since_ts=occurred_after,
                )
                ev_ids = [
                    str(eid) for eid, dist, _ts in ev_hits
                    if vector_store.dist_to_sim(dist) >= floor
                ]
                if ev_ids:
                    for ev in event_query.recall_events_by_id(scope, ev_ids):
                        _add(ev)
                        if len(items) >= limit:
                            return items[:limit]
        except Exception:
            pass
    return items[:limit]


def _life_event_as_event_dict(le: dict[str, Any]) -> dict[str, Any]:
    return {
        "event_id": str(le.get("event_id") or ""),
        "occurred_at": le.get("occurred_at"),
        "actor": "life_event",
        "topics": [str(le.get("category") or "")],
        "kind": "life_event",
        "source": "life_event",
        "turn_id": "",
        "memory_text": f"[{le.get('category', '')}] {le.get('summary', '')}".strip(),
        "category": le.get("category"),
        "importance": le.get("importance"),
        "confidence_status": le.get("confidence_status"),
        "evidence_refs": list(le.get("evidence_refs") or []),
    }


async def _search_life_event_items(
    scope: MemoryScope,
    *,
    query: str,
    occurred_after: float | None,
    occurred_before: float | None,
    limit: int,
) -> list[dict[str, Any]]:
    from core.memory import life_events

    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    try:
        for le in life_events.search_life_events(
            scope, query=query, occurred_after=occurred_after, occurred_before=occurred_before, limit=limit,
        ):
            eid = str(le.get("event_id") or "")
            if eid and eid not in seen:
                seen.add(eid)
                items.append(_life_event_as_event_dict(le))
    except Exception:
        pass
    if query.strip() and len(items) < limit:
        try:
            from core.config_loader import get_config
            from core.memory import embedding, vector_store

            floor = float((get_config().get("recall") or {}).get("semantic_min_similarity") or 0.0)
            vectors = await embedding.embed([query])
            if vectors and vectors[0]:
                hits = await vector_store.query_async(
                    scope.uid, scope.character_id or "", vectors[0],
                    k=min(20, max(limit * 2, 6)), sources=["life_event"], since_ts=occurred_after,
                )
                hit_ids = [
                    str(eid) for eid, dist, _ts in hits
                    if str(eid) not in seen and vector_store.dist_to_sim(dist) >= floor
                ]
                for le in life_events.get_life_events_by_id(scope, hit_ids):
                    ts = le.get("occurred_at")
                    if occurred_before is not None and (ts is None or float(ts) > occurred_before):
                        continue
                    eid = str(le.get("event_id") or "")
                    if eid and eid not in seen:
                        seen.add(eid)
                        items.append(_life_event_as_event_dict(le))
                        if len(items) >= limit:
                            break
        except Exception:
            pass
    return items[:limit]


async def search_events_wrapper(
    user_id: str,
    query: str = "",
    actor: str = "",
    kind: str = "",
    source: str = "",
    occurred_after: float | None = None,
    occurred_before: float | None = None,
    cursor: str = "",
    limit: int = 20,
    *,
    char_id: str,
) -> str | ToolResult:
    if len(query) > 256 or len(actor) > 64 or len(kind) > 64 or len(source) > 128 or len(cursor) > 1024:
        return _unknown("argument_length_exceeded")
    if limit < 1 or limit > MAX_EVENTS:
        return _unknown("limit_exceeded")
    if source and not source_policy.role_source_allowed(source):
        source_policy.record_filtered_query()
        return _unknown("source_not_available")
    scope = _scope(user_id, char_id)
    refs = turn_evidence.current(user_id, char_id)
    selected = turn_evidence.resolve(user_id, char_id, query.strip())
    if selected is not None and (refs or "-" in query):
        if actor or kind or source or cursor or occurred_before is not None or occurred_after is not None:
            return _bad_reference("reference_with_filters")
        return _choices(user_id, char_id, selected, refs)
    if refs:
        try:
            bounds = turn_evidence.day_bounds(query.strip())
        except (ValueError, OSError, OverflowError):
            return _bad_reference("invalid_date")
        if bounds:
            if occurred_before is not None or occurred_after is not None:
                return _bad_reference("conflicting_time_ranges")
            occurred_after, occurred_before = bounds
            query = ""
    if source == "life_event":
        le_items = await _search_life_event_items(
            scope, query=query, occurred_after=occurred_after, occurred_before=occurred_before, limit=limit,
        )
        return _success({
            "status": "ok",
            "items": [_event_item(item) for item in le_items],
            "next_cursor": "",
            "truncation_reason": "",
        }, refs=refs)
    try:
        result = event_query.search(
            scope, text=query, actor=actor, kind=kind, source=source,
            occurred_after=occurred_after, occurred_before=occurred_before,
            cursor=cursor, limit=limit,
        )
    except event_query.EventQueryError as exc:
        return _query_error(exc)
    raw_items = list(result.get("items", []))
    if not cursor and not result.get("next_cursor") and query.strip() and len(raw_items) < limit:
        raw_items = await _supplement_search_items(
            scope,
            query=query,
            actor=actor,
            kind=kind,
            source=source,
            occurred_after=occurred_after,
            occurred_before=occurred_before,
            limit=limit,
            existing_items=raw_items,
        )
    if not cursor and not result.get("next_cursor") and not actor and not kind and not source and len(raw_items) < limit:
        seen_ids = {str(item.get("event_id") or "") for item in raw_items}
        for le_item in await _search_life_event_items(
            scope, query=query, occurred_after=occurred_after, occurred_before=occurred_before,
            limit=limit - len(raw_items),
        ):
            if le_item["event_id"] not in seen_ids:
                seen_ids.add(le_item["event_id"])
                raw_items.append(le_item)
                if len(raw_items) >= limit:
                    break
    return _success({
        "status": "ok",
        "items": [_event_item(item) for item in raw_items],
        "next_cursor": result.get("next_cursor", ""),
        "truncation_reason": result.get("truncation_reason", ""),
    }, refs=refs)
