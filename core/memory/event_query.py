"""Read-only scoped queries for the Memory Event evidence ledger.

The module deliberately does not share the event-store write initialization
path: an absent ledger remains absent, and a broken ledger fails closed for
the caller without affecting chat or memory writes.
"""

from __future__ import annotations

import base64
import json
import os
import sqlite3
import time
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from core.memory import event_store
from core.memory import source_policy
from core.memory.scope import MemoryScope
from core.safe_write import safe_append_jsonl

MAX_EVENT_TEXT_CHARS = 20_000
TRACE_LIMIT = 100
_ACTIVE_READ: ContextVar[tuple | None] = ContextVar('memory_event_read_session',default=None)


class EventQueryError(Exception):
    """A stable, content-free query failure code."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _path(scope: MemoryScope) -> Path:
    if scope.domain != "reality":
        raise EventQueryError("invalid_scope")
    try:
        return event_store.resolve_path(scope, "event_store")
    except (TypeError, ValueError) as exc:
        raise EventQueryError("invalid_scope") from exc


def _connect(scope: MemoryScope, *, busy_timeout_ms: int = 5000) -> tuple[Path, sqlite3.Connection] | None:
    active=_ACTIVE_READ.get()
    if active is not None and active[0]==scope and len(active)>5 and active[5]==_paths_token():
        return active[1],active[2]
    path = _path(scope)
    if active is not None and active[0]==scope and active[1]==path:
        return path,active[2]
    if not path.exists():
        return None
    try:
        connection = sqlite3.connect(
            f"{path.resolve().as_uri()}?mode=ro",
            uri=True,
            timeout=max(0.001, busy_timeout_ms / 1000.0),
            check_same_thread=False,
        )
        connection.execute(f"PRAGMA busy_timeout={max(1, int(busy_timeout_ms))}")
        connection.execute("PRAGMA query_only=ON")
        connection.execute('PRAGMA mmap_size=268435456')
        connection.row_factory = sqlite3.Row
        version = int(connection.execute("PRAGMA user_version").fetchone()[0])
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        if version != event_store.SCHEMA_VERSION or not {"events", "event_edges", "event_topics"} <= tables:
            connection.close()
            raise EventQueryError("schema_mismatch")
        return path, connection
    except sqlite3.Error as exc:
        raise EventQueryError("database_error") from exc


def _paths_token():
    """Cheap ownership check for an already validated, open batch descriptor."""
    from core.sandbox import get_paths
    paths=get_paths()
    return (id(paths), paths._base, getattr(paths,'_project_root',None),
            os.getcwd() if not paths._base.is_absolute() else None)


def _safe_text(value: object) -> tuple[str, bool]:
    text = str(value or "")
    return text[:MAX_EVENT_TEXT_CHARS], len(text) > MAX_EVENT_TEXT_CHARS


def _safe_media_refs(raw: object) -> list[dict[str, str]]:
    try:
        value = json.loads(str(raw or "[]"))
    except (TypeError, ValueError, json.JSONDecodeError):
        return []
    if not isinstance(value, list):
        return []
    refs: list[dict[str, str]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        projected = {
            key: str(item[key])[:512]
            for key in ("kind", "filename", "sha256", "availability")
            if item.get(key) not in (None, "")
        }
        source_ref = str(item.get("source_ref") or "")
        if item.get("kind") == "activity_record" and source_ref.startswith("activity:") and len(source_ref) <= 256 and not any(c in source_ref for c in ("/", "\\")):
            projected["source_ref"] = source_ref
        if projected:
            refs.append(projected)
    return refs


@contextmanager
def _query_guard(scope, path, connection):
    """One durable visibility snapshot, in recovery -> ledger lock order.

    The runtime owns one state directory. Offline writers must stop that runtime;
    this process lock does not authorize concurrent cross-process mutation.
    """
    active=_ACTIVE_READ.get()
    if active is not None and active[0]==scope and active[2] is connection:
        yield active[3]
        return
    from core.conversation_recovery import read_visibility
    from core.conversation_control import ControlError
    try:
        with read_visibility(scope) as withdrawn, event_store._lock_for(path):
            withdrawn = set(withdrawn)
            hidden_json=json.dumps(list(withdrawn))
            connection.create_function('conversation_hidden_json',0,lambda:hidden_json,deterministic=True)
            connection.create_function('event_snapshot_cutoff',0,lambda:1e30,deterministic=True)
            yield withdrawn
    except ControlError as exc:
        raise EventQueryError('visibility_unavailable') from exc
    except sqlite3.Error as exc:
        raise EventQueryError('database_error') from exc
    finally:
        _close_read(connection)


def _close_read(connection):
    active=_ACTIVE_READ.get()
    if active is None or active[2] is not connection:
        connection.close()


@contextmanager
def read_session(scope: MemoryScope, *, busy_timeout_ms: int = 40, as_of_ingested: float | None = None, cancelled=None):
    """One scoped, read-only connection/visibility snapshot for a bounded batch."""
    opened=_connect(scope,busy_timeout_ms=busy_timeout_ms)
    if opened is None:
        yield
        return
    path,connection=opened
    with _query_guard(scope,path,connection) as withdrawn:
        previous=_ACTIVE_READ.get()
        cutoff=previous[4] if previous is not None and previous[0]==scope and previous[1]==path else None
        if as_of_ingested is not None:cutoff=min(cutoff,as_of_ingested) if cutoff is not None else as_of_ingested
        connection.create_function('event_snapshot_cutoff',0,lambda:cutoff if cutoff is not None else 1e30,deterministic=True)
        previous_cancelled=previous[6] if previous is not None and previous[2] is connection and len(previous)>6 else None
        effective_cancelled=cancelled if cancelled is not None else previous_cancelled
        token=_ACTIVE_READ.set((scope,path,connection,withdrawn,cutoff,_paths_token(),effective_cancelled))
        if effective_cancelled is not None:
            connection.set_progress_handler(lambda: int(effective_cancelled.is_set()), 1000)
        try:
            yield
        finally:
            if previous_cancelled is not None:
                connection.set_progress_handler(lambda: int(previous_cancelled.is_set()), 1000)
            elif effective_cancelled is not None:
                connection.set_progress_handler(None, 0)
            _ACTIVE_READ.reset(token)
            previous_cutoff=previous[4] if previous is not None and len(previous)>4 else None
            connection.create_function('event_snapshot_cutoff',0,lambda:previous_cutoff if previous_cutoff is not None else 1e30,deterministic=True)


def _visible_sql(alias=""):
    prefix = alias + "." if alias else ""
    return f"COALESCE({prefix}redaction_state, '') != 'tombstoned' AND {prefix}turn_id NOT IN (SELECT value FROM json_each(conversation_hidden_json())) AND {prefix}ingested_at <= event_snapshot_cutoff() AND {prefix}occurred_at <= event_snapshot_cutoff()"


def recall_withdrawn_turns(scope: MemoryScope):
    """Reuse this batch's owner snapshot; absent ledgers keep the owner's normal read."""
    active=_ACTIVE_READ.get()
    if active is None or active[0]!=scope or active[5]!=_paths_token():
        return None
    return frozenset(active[3])


def _event_projection(row: sqlite3.Row, withdrawn=None) -> dict[str, Any]:
    from core.conversation_recovery import hidden
    if (row['turn_id'] in withdrawn if withdrawn is not None else hidden(MemoryScope.reality_scope(str(row["uid"]), str(row["char_id"])), row["turn_id"])):
        row = dict(row)
        row.update(redaction_state="tombstoned",raw_payload_json="",raw_text="",visible_text="",memory_text="",media_refs_json="[]")
    try:
        input_meta = json.loads(row["raw_payload_json"] or "{}")
        if not isinstance(input_meta, dict): input_meta = {}
    except (ValueError, TypeError):
        input_meta = {}
    tombstoned = row["redaction_state"] == "tombstoned"
    media_refs = [ref for ref in _safe_media_refs(row["media_refs_json"])
                  if ref.get("kind") in {"image", "audio", "video", "file"}]
    if media_refs and not tombstoned:
        from core.memory.media_resource_refs import ref_from_event_media_ref, resolve_resource_ref
        if any(not resolve_resource_ref(ref_from_event_media_ref(ref, character_id=row["char_id"]),
                uid=row["uid"], char_id=row["char_id"])["accessible"] for ref in media_refs):
            row = dict(row)
            row["memory_text"] = "[media evidence unavailable for current scope]"
    raw_text, raw_truncated = _safe_text("" if tombstoned else row["raw_text"])
    visible_text, visible_truncated = _safe_text("" if tombstoned else row["visible_text"])
    memory_text, memory_truncated = _safe_text("" if tombstoned else row["memory_text"])
    projected = {
        "event_id": row["event_id"],
        "turn_id": row["turn_id"],
        "seq": row["seq"],
        "occurred_at": row["occurred_at"],
        "ingested_at": row["ingested_at"],
        "uid": row["uid"],
        "char_id": row["char_id"],
        "realm": row["realm"],
        "kind": row["kind"],
        "actor": row["actor"],
        "channel": row["channel"],
        "stream": row["stream"] if "stream" in row.keys() else row["channel"],
        "source": row["source"],
        "redaction_state": row["redaction_state"],
        "tombstoned": tombstoned,
        "input_modality": input_meta.get("input_modality") if input_meta.get("input_modality") in ("text", "voice", "image", "video") else "",
        "asr_low_confidence": bool(input_meta.get("asr_low_confidence")),
        "raw_text": raw_text,
        "visible_text": visible_text,
        "memory_text": memory_text,
        "media_refs": [] if tombstoned else _safe_media_refs(row["media_refs_json"]),
        "truncated_fields": [
            name
            for name, truncated in (
                ("raw_text", raw_truncated),
                ("visible_text", visible_truncated),
                ("memory_text", memory_truncated),
            )
            if truncated
        ],
    }
    # 引用回复 sidecar（user_event.raw_payload_json["reply_to"]）：结构化
    # 透出供 /chat-log 投影下发；tombstone 后 payload 已清空，天然不带。
    _reply_to_meta = input_meta.get("reply_to")
    if isinstance(_reply_to_meta, dict) and not tombstoned:
        projected["reply_to"] = _reply_to_meta
    return projected


def _event_projection_with_topics(
    connection: sqlite3.Connection,
    scope: MemoryScope,
    row: sqlite3.Row,
    withdrawn=None,
) -> dict[str, Any]:
    projected = _event_projection(row, withdrawn)
    if projected["tombstoned"]:
        projected["topics"] = []
        return projected
    try:
        topic_rows = connection.execute(
            "SELECT topic FROM event_topics WHERE uid = ? AND char_id = ? AND event_id = ? ORDER BY topic ASC LIMIT 20",
            (scope.uid, scope.character_id, row["event_id"]),
        ).fetchall()
        projected["topics"] = [str(item[0])[:128] for item in topic_rows]
    except sqlite3.Error:
        projected["topics"] = []
    return projected


def _observe_default_source_filter() -> None:
    """Count filtered queries, not the current inventory of isolated rows."""
    source_policy.record_filtered_query()


def _find(
    connection: sqlite3.Connection,
    scope: MemoryScope,
    event_id: str,
    *,
    source: str = "",
    include_isolated: bool = False,
) -> sqlite3.Row | None:
    where = ["+uid = ?", "+char_id = ?", "+realm = ?", "event_id = ?"]
    params: list[Any] = [scope.uid, scope.character_id, scope.domain, event_id]
    if source:
        where.append("source = ?")
        params.append(source)
    else:
        predicate, policy_params = source_policy.sql_predicate(include_isolated=include_isolated)
        if predicate:
            where.append(predicate.removeprefix(" AND "))
            params.extend(policy_params)
    return connection.execute(
        f"SELECT * FROM events WHERE {' AND '.join(where)}", params,
    ).fetchone()


def get_event(
    scope: MemoryScope,
    event_id: str,
    *,
    source: str = "",
    include_isolated: bool = False,
    busy_timeout_ms: int = 5000,
) -> dict[str, Any] | None:
    opened = _connect(scope, busy_timeout_ms=busy_timeout_ms)
    if opened is None:
        return None
    path, connection = opened
    with _query_guard(scope, path, connection) as withdrawn:
        try:
            if not source and not include_isolated:
                _observe_default_source_filter()
            row = _find(connection, scope, event_id, source=source, include_isolated=include_isolated)
            return _event_projection_with_topics(connection, scope, row, withdrawn) if row is not None else None
        except sqlite3.Error as exc:
            raise EventQueryError("database_error") from exc
        finally:
            _close_read(connection)


def window(
    scope: MemoryScope,
    event_id: str,
    *,
    before: int,
    after: int,
    source: str = "",
    include_isolated: bool = False,
    busy_timeout_ms: int = 5000,
    messages_only: bool = False,
) -> dict[str, Any] | None:
    opened = _connect(scope, busy_timeout_ms=busy_timeout_ms)
    if opened is None:
        return None
    path, connection = opened
    with _query_guard(scope, path, connection) as withdrawn:
        try:
            if not source and not include_isolated:
                _observe_default_source_filter()
            target = _find(connection, scope, event_id, source=source, include_isolated=include_isolated or messages_only)
            if target is None:
                return None
            if target['turn_id'] in withdrawn or target['redaction_state']=='tombstoned':
                return None
            if messages_only and target['source'] in source_policy.ISOLATED_SOURCES - {'tool_pin'}:
                return None
            message_kinds = ('user_message', 'assistant_message', 'trigger_assistant')
            if messages_only and (target['kind'] not in message_kinds or target['redaction_state'] == 'tombstoned'):
                return None
            source_where, source_params = source_policy.sql_predicate(include_isolated=include_isolated)
            if messages_only and not include_isolated:
                excluded=tuple(sorted(source_policy.ISOLATED_SOURCES-{'tool_pin'}))
                source_where=" AND COALESCE(source,'') NOT IN ("+','.join('?' for _ in excluded)+')'
                source_params=excluded
            exact_source = source or None
            source_clause = " AND source = ?" if exact_source else source_where
            source_values: tuple[Any, ...] = (exact_source,) if exact_source else source_params
            source_clause += " AND " + _visible_sql()
            if messages_only:
                source_clause += " AND kind IN ('user_message','assistant_message','trigger_assistant') AND redaction_state != 'tombstoned'"
            params = (scope.uid, scope.character_id, scope.domain, *source_values, target["occurred_at"], target["occurred_at"], target["seq"], target["seq"], target["event_id"])
            before_rows = connection.execute(
                """SELECT * FROM events WHERE uid = ? AND char_id = ? AND realm = ?
                """ + source_clause + """
                AND (occurred_at < ? OR (occurred_at = ? AND (seq < ? OR (seq = ? AND event_id < ?))))
                ORDER BY occurred_at DESC, seq DESC, event_id DESC LIMIT ?""",
                (*params, before + 1),
            ).fetchall()
            after_rows = connection.execute(
                """SELECT * FROM events WHERE uid = ? AND char_id = ? AND realm = ?
                """ + source_clause + """
                AND (occurred_at > ? OR (occurred_at = ? AND (seq > ? OR (seq = ? AND event_id > ?))))
                ORDER BY occurred_at ASC, seq ASC, event_id ASC LIMIT ?""",
                (*params, after + 1),
            ).fetchall()
            has_more_before = len(before_rows) > before
            has_more_after = len(after_rows) > after
            before_rows = before_rows[:before]
            after_rows = after_rows[:after]
            return {
                "event": _event_projection_with_topics(connection, scope, target, withdrawn),
                "before": [_event_projection_with_topics(connection, scope, row, withdrawn) for row in reversed(before_rows)],
                "after": [_event_projection_with_topics(connection, scope, row, withdrawn) for row in after_rows],
                "truncation_reason": "window_limit" if has_more_before or has_more_after else "",
            }
        except sqlite3.Error as exc:
            raise EventQueryError("database_error") from exc
        finally:
            _close_read(connection)


def _encode_cursor(payload: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii").rstrip("=")


def _decode_cursor(cursor: str, expected_kind: str, event_id: str = "") -> dict[str, Any] | None:
    if not cursor:
        return None
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        decoded = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
        raise EventQueryError("invalid_cursor") from None
    if not isinstance(decoded, dict) or decoded.get("v") != 1 or decoded.get("kind") != expected_kind:
        raise EventQueryError("invalid_cursor")
    if event_id and decoded.get("event_id") != event_id:
        raise EventQueryError("invalid_cursor")
    return decoded


def related(
    scope: MemoryScope,
    event_id: str,
    *,
    cursor: str,
    limit: int,
    relation_types: set[str] | None = None,
    source: str = "",
    include_isolated: bool = False,
    busy_timeout_ms: int = 5000,
) -> dict[str, Any] | None:
    decoded = _decode_cursor(cursor, "related", event_id)
    edge_after = int(decoded.get("edge_id", 0)) if decoded else 0
    if edge_after < 0:
        raise EventQueryError("invalid_cursor")
    opened = _connect(scope, busy_timeout_ms=busy_timeout_ms)
    if opened is None:
        return None
    path, connection = opened
    with _query_guard(scope, path, connection) as withdrawn:
        try:
            if not source and not include_isolated:
                _observe_default_source_filter()
            target = _find(connection, scope, event_id, source=source, include_isolated=include_isolated)
            if target is None or target['turn_id'] in withdrawn or target['redaction_state']=='tombstoned':
                return None
            relation_types = relation_types or set()
            relation_sql = ""
            relation_params: tuple[Any, ...] = ()
            if relation_types:
                placeholders = ", ".join("?" for _ in relation_types)
                relation_sql = f" AND COALESCE(NULLIF(e.relation_type, ''), e.edge_type) IN ({placeholders})"
                relation_params = tuple(sorted(relation_types))
            exact_source = source or None
            if exact_source:
                source_clause = " AND related.source = ?"
                source_values: tuple[Any, ...] = (exact_source,)
            else:
                source_clause, source_values = source_policy.sql_predicate(
                    "related.source", include_isolated=include_isolated,
                )
            source_clause += " AND (related.event_id IS NULL OR (" + _visible_sql("related") + "))"
            rows = connection.execute(
                """SELECT e.edge_id, e.edge_type,
                   COALESCE(NULLIF(e.relation_type, ''), e.edge_type) AS relation_type,
                   e.origin, e.confidence, e.schema_version, e.created_at,
                   e.from_event_id, e.to_event_id,
                   related.*
                FROM event_edges AS e
                LEFT JOIN events AS related
                  ON related.uid = e.uid AND related.char_id = e.char_id
                 AND related.realm = ?
                 AND related.event_id = CASE WHEN e.from_event_id = ? THEN e.to_event_id ELSE e.from_event_id END
                WHERE e.uid = ? AND e.char_id = ? AND (e.from_event_id = ? OR e.to_event_id = ?) AND e.edge_id > ?"""
                + source_clause + relation_sql + " ORDER BY e.edge_id ASC LIMIT ?",
                (scope.domain, event_id, scope.uid, scope.character_id, event_id, event_id, edge_after, *source_values, *relation_params, 1001),
            ).fetchall()
            # One event can have several deterministic relations to the same
            # neighbour (for example same_turn + reply_to).  Paginate unique
            # neighbours so a short page does not repeat that neighbour before
            # exposing the next event.  Edges for one append are contiguous,
            # so advancing through the repeated edge ids is deterministic.
            selected: list[list[sqlite3.Row]] = []
            selected_by_id: dict[str, list[sqlite3.Row]] = {}
            cursor_edge_id = edge_after
            has_more = False
            for row in rows:
                other_id = row["to_event_id"] if row["from_event_id"] == event_id else row["from_event_id"]
                if other_id in selected_by_id:
                    selected_by_id[other_id].append(row)
                    cursor_edge_id = row["edge_id"]
                    continue
                if len(selected) >= limit:
                    has_more = True
                    break
                group = [row]
                selected.append(group)
                selected_by_id[other_id] = group
                cursor_edge_id = row["edge_id"]
            if len(rows) == 1001 and not has_more:
                has_more = True
            if not has_more and edge_after == 0 and len(selected) < limit:
                prop_rel_sql = ""
                if relation_types:
                    placeholders = ", ".join("?" for _ in relation_types)
                    prop_rel_sql = f" AND p.relation_type IN ({placeholders})"
                prop_rows = connection.execute(
                    """SELECT (-p.proposal_id) AS edge_id, p.relation_type AS edge_type,
                       p.relation_type, 'proposal' AS origin, p.confidence,
                       1 AS schema_version, p.created_at,
                       p.from_event_id, p.to_event_id,
                       related.*
                    FROM event_edge_proposals AS p
                    JOIN events AS related
                      ON related.uid = p.uid AND related.char_id = p.char_id
                     AND related.realm = p.realm
                     AND related.event_id = CASE WHEN p.from_event_id = ? THEN p.to_event_id ELSE p.from_event_id END
                    WHERE p.uid = ? AND p.char_id = ? AND p.realm = ?
                      AND (p.from_event_id = ? OR p.to_event_id = ?)
                      AND (p.status = 'accepted' OR (p.status = 'proposed' AND p.confidence >= ?))"""
                    + source_clause + prop_rel_sql + " ORDER BY p.confidence DESC, p.proposal_id DESC LIMIT ?",
                    (event_id, scope.uid, scope.character_id, scope.domain, event_id, event_id,
                     getattr(event_store, "PROPOSAL_CONFIDENCE_THRESHOLD", 0.70),
                     *source_values, *relation_params, limit + 1),
                ).fetchall()
                for row in prop_rows:
                    other_id = row["to_event_id"] if row["from_event_id"] == event_id else row["from_event_id"]
                    if other_id in selected_by_id:
                        selected_by_id[other_id].append(row)
                        continue
                    if len(selected) >= limit:
                        break
                    group = [row]
                    selected.append(group)
                    selected_by_id[other_id] = group
            items = []
            for group in selected:
                row = group[0]
                other_id = row["to_event_id"] if row["from_event_id"] == event_id else row["from_event_id"]
                relations = [{
                    "edge_id": edge["edge_id"],
                    "edge_type": edge["relation_type"] or edge["edge_type"],
                    "relation_type": edge["relation_type"] or edge["edge_type"],
                    "origin": edge["origin"],
                    "confidence": edge["confidence"],
                    "schema_version": edge["schema_version"],
                    "edge_created_at": edge["created_at"],
                    "direction": "outgoing" if edge["from_event_id"] == event_id else "incoming",
                } for edge in group]
                items.append({
                    "edge_id": row["edge_id"],
                    "edge_type": row["relation_type"] or row["edge_type"],
                    "relation_type": row["relation_type"] or row["edge_type"],
                    "origin": row["origin"],
                    "confidence": row["confidence"],
                    "schema_version": row["schema_version"],
                    "edge_created_at": row["created_at"],
                    "direction": "outgoing" if row["from_event_id"] == event_id else "incoming",
                    "related_event_id": other_id,
                    "dangling": row["event_id"] is None,
                    "relations": relations,
                    "event": _event_projection_with_topics(connection, scope, row, withdrawn) if row["event_id"] is not None else None,
                })
            return {
                "items": items,
                "next_cursor": _encode_cursor({"v": 1, "kind": "related", "event_id": event_id, "edge_id": cursor_edge_id}) if has_more and selected else "",
                "truncation_reason": "limit" if has_more else "",
            }
        except sqlite3.Error as exc:
            raise EventQueryError("database_error") from exc
        finally:
            _close_read(connection)


def search(
    scope: MemoryScope,
    *,
    text: str,
    actor: str,
    kind: str,
    source: str,
    occurred_after: float | None,
    occurred_before: float | None,
    cursor: str,
    limit: int,
    order: str = "asc",
    busy_timeout_ms: int = 5000,
) -> dict[str, Any]:
    if order not in {"asc", "desc"} or (order == "desc" and cursor):
        raise EventQueryError("invalid_cursor")
    decoded = _decode_cursor(cursor, "search")
    if occurred_after is not None and occurred_before is not None and occurred_after > occurred_before:
        raise EventQueryError("invalid_time_range")
    where = ["uid = ?", "char_id = ?", "realm = ?"]
    params: list[Any] = [scope.uid, scope.character_id, scope.domain]
    if text:
        escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        where.append("(raw_text LIKE ? ESCAPE '\\' OR visible_text LIKE ? ESCAPE '\\' OR memory_text LIKE ? ESCAPE '\\')")
        params.extend([f"%{escaped}%"] * 3)
    for column, value in (("actor", actor), ("kind", kind)):
        if value:
            where.append(f"{column} = ?")
            params.append(value)
    if source:
        where.append("source = ?")
        params.append(source)
    else:
        source_where, source_params = source_policy.sql_predicate(include_isolated=False)
        if source_where:
            where.append(source_where.removeprefix(" AND "))
            params.extend(source_params)
    if occurred_after is not None:
        where.append("occurred_at >= ?")
        params.append(occurred_after)
    if occurred_before is not None:
        where.append("occurred_at <= ?")
        params.append(occurred_before)
    if decoded:
        try:
            occurred_at = float(decoded["occurred_at"])
            seq = int(decoded["seq"])
            event_id = str(decoded["event_id"])
        except (KeyError, TypeError, ValueError):
            raise EventQueryError("invalid_cursor") from None
        where.append("(occurred_at > ? OR (occurred_at = ? AND (seq > ? OR (seq = ? AND event_id > ?))))")
        params.extend([occurred_at, occurred_at, seq, seq, event_id])
    opened = _connect(scope, busy_timeout_ms=busy_timeout_ms)
    if opened is None:
        return {"items": [], "next_cursor": "", "truncation_reason": ""}
    path, connection = opened
    with _query_guard(scope, path, connection) as withdrawn:
        try:
            if not source:
                _observe_default_source_filter()
            where.append(_visible_sql())
            direction = "DESC" if order == "desc" else "ASC"
            rows = connection.execute(
                f"SELECT * FROM events WHERE {' AND '.join(where)} ORDER BY occurred_at {direction}, seq {direction}, event_id {direction} LIMIT ?",
                (*params, limit + 1),
            ).fetchall()
            has_more = len(rows) > limit
            rows = rows[:limit]
            return {
                "items": [_event_projection_with_topics(connection, scope, row, withdrawn) for row in rows],
                "next_cursor": _encode_cursor({"v": 1, "kind": "search", "occurred_at": rows[-1]["occurred_at"], "seq": rows[-1]["seq"], "event_id": rows[-1]["event_id"]}) if has_more and rows else "",
                "truncation_reason": "limit" if has_more else "",
            }
        except sqlite3.Error as exc:
            raise EventQueryError("database_error") from exc
        finally:
            _close_read(connection)


def _recall_ranked_ids(connection, scope, terms, cancelled=None, *, limit, after=None, before=None, ingested_before=None, exclusive_until=False):
    """Eligible IDs ranked by distinct token hits then canonical time."""
    from core.memory.source_policy import sql_predicate
    exists = connection.execute("SELECT 1 FROM sqlite_master WHERE name='event_recall_fts'").fetchone()
    if not exists or connection.execute('SELECT 1 FROM event_recall_dirty LIMIT 1').fetchone():
        raise EventQueryError('recall_index_not_ready')
    count = connection.execute("SELECT value FROM event_recall_meta WHERE key='documents'").fetchone()[0]
    if not terms:
        return True, count, []
    encoded = [token.encode('utf-8').hex() for token in terms]
    source_sql, source_params = sql_predicate()
    # Drive by postings/doc rowid; a scope-prefix plan scans ranked postings
    # once per canonical row on large ledgers. All scope predicates still apply.
    where = '+e.uid=? AND +e.char_id=? AND +e.realm=? AND ' + _visible_sql('e') + source_sql.replace('source', 'e.source')
    values = [scope.uid, scope.character_id, scope.domain, *source_params]
    for operator, value in (('>=', after), ('<' if exclusive_until else '<=', before)):
        if value is not None:
            where += ' AND e.occurred_at ' + operator + ' ?'
            values.append(value)
    if ingested_before is not None:
        where += ' AND e.ingested_at<=?'
        values.append(ingested_before)
    if cancelled is not None and cancelled.is_set():
        return None, count, []
    rows = connection.execute(
        'SELECT e.event_id,ranked.hits FROM (SELECT doc,count(*) AS hits FROM event_recall_terms '
        'WHERE term IN ('+','.join('?' for _ in encoded)+') GROUP BY doc) AS ranked '
        'JOIN events e ON e.rowid=ranked.doc WHERE '+where+
        ' ORDER BY ranked.hits DESC,e.occurred_at DESC,e.seq DESC,e.event_id DESC LIMIT ?',
        (*encoded,*values,limit),
    ).fetchall()
    return True, count, [(row[0], row[1]) for row in rows]


def recall_seeds(scope: MemoryScope, *, text: str, limit: int,
                 occurred_after: float | None = None, occurred_before: float | None = None,
                 busy_timeout_ms: int = 40, cancelled=None, exclusive_until=False) -> dict[str, Any]:
    """Reality recall relevance; explicit forensic search remains literal."""
    from core.text_match import ngram_tokens
    terms=sorted(ngram_tokens(str(text or '')[:256]),key=lambda word:(-len(word),word))[:64]
    if not terms:
        return {'items':[],'truncation_reason':'no_query_terms'}
    opened=_connect(scope,busy_timeout_ms=busy_timeout_ms)
    if opened is None:
        return {'items':[],'truncation_reason':''}
    path,connection=opened
    with _query_guard(scope,path,connection) as withdrawn:
        source_sql,source_params=source_policy.sql_predicate()
        active=_ACTIVE_READ.get();cutoff=active[4] if active is not None and len(active)>4 else None
        score_event,indexed,ranked=_recall_ranked_ids(connection,scope,terms,cancelled,
            limit=limit+1,after=occurred_after,before=occurred_before,ingested_before=cutoff,exclusive_until=exclusive_until)
        scores=dict(ranked)
        candidates=list(scores)
        if score_event is None:
            return {'items':[],'truncation_reason':'index_build_cancelled','indexed_event_count':indexed,'lexical_index_ready':False}
        where='+uid=? AND +char_id=? AND +realm=? AND '+_visible_sql()+source_sql
        params=[scope.uid,scope.character_id,scope.domain,*source_params]
        for operator,value in (('>=',occurred_after),('<' if exclusive_until else '<=',occurred_before)):
            if value is not None:
                where+=' AND occurred_at '+operator+' ?';params.append(value)
        rows=[]
        for offset in range(0,len(candidates),128):
            if cancelled is not None and cancelled.is_set():
                return {'items':[], 'truncation_reason':'query_cancelled',
                        'indexed_event_count':indexed, 'lexical_index_ready':True}
            ids=candidates[offset:offset+128]
            selected=connection.execute('SELECT * FROM events WHERE '+where+' AND event_id IN ('+','.join('?' for _ in ids)+')',
                (*params,*ids)).fetchall()
            by_id={row['event_id']:row for row in selected}
            rows.extend(by_id[event_id] for event_id in ids if event_id in by_id)
            if len(rows)>limit:break
        return {'items':[{**_event_projection_with_topics(connection,scope,row,withdrawn),
                          '_recall_score':scores[row['event_id']], '_recall_match':'keyword'} for row in rows[:limit]],
                'truncation_reason':'limit' if len(rows)>limit else '',
                'indexed_event_count':indexed,'lexical_index_ready':True}


def withdrawn_event_ids(scope: MemoryScope) -> set[str]:
    """Scoped evidence IDs withdrawn by either ledger or conversation authority."""
    opened = _connect(scope, busy_timeout_ms=250)
    if opened is None:
        return set()
    path, connection = opened
    with _query_guard(scope, path, connection):
        return {row[0] for row in connection.execute(
            "SELECT event_id FROM events WHERE uid=? AND char_id=? AND realm=? AND NOT (" + _visible_sql() + ")",
            (scope.uid, scope.character_id, scope.domain),
        )}


def recall_inventory(scope: MemoryScope, *, event_ids=None) -> list[dict]:
    """Canonical eligibility metadata only, under the caller's read session."""
    opened = _connect(scope, busy_timeout_ms=40)
    if opened is None:
        return []
    path, connection = opened
    with _query_guard(scope, path, connection):
        source_sql, params = source_policy.sql_predicate()
        selection=''
        values=[]
        if event_ids is not None:
            selection=' AND event_id IN (SELECT value FROM json_each(?))'
            values=[json.dumps(list(event_ids))]
        return [dict(row) for row in connection.execute(
            'SELECT event_id,turn_id,occurred_at,ingested_at FROM events '+
            ('WHERE +uid=? AND +char_id=? AND +realm=? AND ' if selection else
             'WHERE uid=? AND char_id=? AND realm=? AND ')+_visible_sql()+source_sql+selection,
            (scope.uid, scope.character_id, scope.domain, *params,*values),
        )]


def image_turns(scope, *, turn_ids=None, prefix="", start=None, end=None, limit=40, offset=0):
    """Visible user uploads, newest turn first. Never load bodies or assistant copies."""
    if turn_ids is not None and not turn_ids:
        return []
    opened = _connect(scope, busy_timeout_ms=40)
    if not opened:
        return []
    path, connection = opened
    with _query_guard(scope, path, connection):
        source_sql, params = source_policy.sql_predicate()
        where = ["uid=? AND char_id=? AND realm=?", _visible_sql() + source_sql,
                 "actor='user' AND kind='user_message' AND media_refs_json LIKE '%image%'"]
        args = [scope.uid, scope.character_id, scope.domain, *params]
        if turn_ids is not None:
            where.append("event_id IN (SELECT value FROM json_each(?))")
            args.append(json.dumps([f"{tid}:user" for tid in turn_ids]))
        if prefix:
            where.append("media_refs_json LIKE ?")
            args.append("%" + prefix + "%")
        if start is not None:
            where.append("occurred_at >= ? AND occurred_at < ?")
            args.extend([start, end])
        sql = ("SELECT turn_id,occurred_at,media_refs_json FROM events WHERE " + " AND ".join(where)
               + " ORDER BY occurred_at DESC,ingested_at DESC,event_id DESC LIMIT ? OFFSET ?")
        return [(tid, ts, _safe_media_refs(raw)) for tid, ts, raw in
                connection.execute(sql, (*args, limit, offset))]


def visible_evidence_ids(scope: MemoryScope, ids) -> set[str]:
    """Existence/visibility proof without loading bodies or materializing a corpus."""
    if not ids:
        return set()
    opened=_connect(scope,busy_timeout_ms=40)
    if opened is None:
        return set()
    path,connection=opened
    with _query_guard(scope,path,connection):
        source_sql,params=source_policy.sql_predicate()
        from core.memory.media_resource_refs import evidence_accessible
        return {str(row[0]) for row in connection.execute(
            'SELECT event_id,media_refs_json FROM events WHERE event_id IN (SELECT value FROM json_each(?)) '
            'AND +uid=? AND +char_id=? AND +realm=? AND '+_visible_sql()+source_sql,
            (json.dumps(list(ids)),scope.uid,scope.character_id,scope.domain,*params),
        ) if evidence_accessible(_safe_media_refs(row[1]), uid=scope.uid, char_id=scope.character_id)}


def has_recallable_evidence(scope: MemoryScope) -> bool:
    """An inactive or wholly isolated scope needs no embedding request."""
    opened=_connect(scope,busy_timeout_ms=40)
    if opened is None:
        return False
    path,connection=opened
    with _query_guard(scope,path,connection):
        source_sql,params=source_policy.sql_predicate()
        return connection.execute('SELECT 1 FROM events WHERE uid=? AND char_id=? AND realm=? AND '+
            _visible_sql()+source_sql+' LIMIT 1',(scope.uid,scope.character_id,scope.domain,*params)).fetchone() is not None


def recall_events_by_id(scope: MemoryScope, ids: list[str]) -> list[dict]:
    """Hydrate index hits through the same canonical visibility/source fence."""
    if not ids:
        return []
    opened = _connect(scope, busy_timeout_ms=40)
    if opened is None:
        return []
    path, connection = opened
    with _query_guard(scope, path, connection) as withdrawn:
        source_sql, params = source_policy.sql_predicate()
        result = {}
        for offset in range(0, len(ids), 128):
            chunk = ids[offset:offset+128]
            for row in connection.execute(
                'SELECT * FROM events WHERE uid=? AND char_id=? AND realm=? AND '+
                _visible_sql()+source_sql+' AND event_id IN ('+','.join('?' for _ in chunk)+')',
                (scope.uid, scope.character_id, scope.domain, *params, *chunk),
            ):
                result[row['event_id']] = _event_projection_with_topics(connection, scope, row, withdrawn)
        return [result[event_id] for event_id in ids if event_id in result]


def recall_turn_events(scope: MemoryScope, turn_id: str) -> list[dict]:
    """Canonical bodies for the existing turn-keyed semantic projection writer."""
    opened = _connect(scope,busy_timeout_ms=40)
    if opened is None:
        return []
    path,connection=opened
    with _query_guard(scope,path,connection) as withdrawn:
        source_sql,params=source_policy.sql_predicate()
        rows=connection.execute('SELECT * FROM events WHERE uid=? AND char_id=? AND realm=? '
            'AND turn_id=? AND '+_visible_sql()+source_sql+' ORDER BY occurred_at,seq,event_id',
            (scope.uid,scope.character_id,scope.domain,turn_id,*params)).fetchall()
        return [_event_projection_with_topics(connection,scope,row,withdrawn) for row in rows]


def semantic_index_rows(scope: MemoryScope, metadata: dict, *, after=None, before=None, exclusive_until=False) -> set[int]:
    """Admit index rowids by actual event/turn identity before vector KNN."""
    opened=_connect(scope,busy_timeout_ms=40)
    if opened is None:
        return set()
    path,connection=opened
    with _query_guard(scope,path,connection):
        source_sql,source_params=source_policy.sql_predicate()
        where='uid=? AND char_id=? AND realm=? AND '+_visible_sql()+source_sql
        values=[scope.uid,scope.character_id,scope.domain,*source_params]
        for op,value in (('>=',after),('<' if exclusive_until else '<=',before)):
            if value is not None:
                where+=' AND occurred_at '+op+' ?';values.append(value)
        need_events=any(source=='event' for source,key in metadata.values())
        if need_events:
            rows=connection.execute('SELECT event_id,turn_id FROM events WHERE '+where,values).fetchall()
            event_ids={row[0] for row in rows};turn_ids={row[1] for row in rows}
        else:
            event_ids=set()
            turn_ids={row[0] for row in connection.execute('SELECT DISTINCT turn_id FROM events WHERE '+where,values)}
        return {rowid for rowid,(source,key) in metadata.items()
                if (source=='event' and key in event_ids) or (source=='event_log' and key in turn_ids)}


def recall_turn_anchor(scope: MemoryScope, turn_id: str, *, after=None, before=None, exclusive_until=False) -> str | None:
    """One actual event per semantic turn; the ordinary window brings its peers."""
    opened=_connect(scope,busy_timeout_ms=40)
    if opened is None:
        return None
    path,connection=opened
    with _query_guard(scope,path,connection):
        source_sql,params=source_policy.sql_predicate()
        where='uid=? AND char_id=? AND realm=? AND turn_id=? AND '+_visible_sql().replace('occurred_at','+occurred_at').replace('ingested_at','+ingested_at')+source_sql
        values=[scope.uid,scope.character_id,scope.domain,turn_id,*params]
        for op,value in (('>=',after),('<' if exclusive_until else '<=',before)):
            if value is not None:
                where+=' AND +occurred_at '+op+' ?';values.append(value)
        row=connection.execute('SELECT event_id FROM events WHERE '+where+' ORDER BY seq DESC,event_id DESC LIMIT 1',values).fetchone()
        return str(row[0]) if row else None


def ingested_events(scope: MemoryScope, *, after_sequence: int, limit: int,
                    terms: list[str] | None = None, descending: bool = False) -> list[dict[str, Any]]:
    """Bounded visible ledger input for dossier checkpoint/late-evidence readers."""
    opened = _connect(scope, busy_timeout_ms=250)
    if opened is None:
        return []
    path, connection = opened
    with _query_guard(scope, path, connection) as withdrawn:
        source_sql, source_params = source_policy.sql_predicate()
        words = list(terms or [])
        query_sql = " AND (" + " OR ".join("LOWER(COALESCE(NULLIF(memory_text,''),visible_text)) LIKE ?" for _ in words) + ")" if words else ""
        direction = "DESC" if descending else "ASC"
        rows = connection.execute(
            "SELECT events.*,rowid AS ingest_sequence FROM events WHERE uid=? AND char_id=? AND realm=? AND rowid>? AND "
            + _visible_sql() + source_sql + query_sql + f" ORDER BY rowid {direction} LIMIT ?",
            (scope.uid, scope.character_id, scope.domain, int(after_sequence), *source_params,
             *(f"%{word}%" for word in words), min(100, max(1, int(limit)))),
        ).fetchall()
        return [{**_event_projection(row, withdrawn), "ingest_sequence": int(row['ingest_sequence'])} for row in rows]


def record_query_trace(
    scope: MemoryScope,
    *,
    query_type: str,
    result_count: int,
    truncation_reason: str = "",
    outcome: str = "ok",
) -> None:
    """Persist metadata only. Query text, event IDs, and evidence never enter trace."""
    try:
        from core.memory.path_resolver import resolve_path

        path = resolve_path(scope, "event_query_trace")
        path.parent.mkdir(parents=True, exist_ok=True)
        safe_append_jsonl(path, {
            "ts": time.time(),
            "query_type": query_type,
            "result_count": max(0, int(result_count)),
            "truncation_reason": str(truncation_reason or "")[:64],
            "outcome": str(outcome or "ok")[:64],
            "scope": {"uid": scope.uid, "char_id": scope.character_id, "realm": scope.domain},
        })
    except Exception:
        # Observability must never make a read-only lookup unavailable.
        return


def query_traces(scope: MemoryScope, *, limit: int) -> list[dict[str, Any]]:
    from core.memory.path_resolver import resolve_path

    try:
        path = resolve_path(scope, "event_query_trace")
        if not path.exists():
            return []
        rows = []
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(item, dict):
                continue
            rows.append({
                "ts": item.get("ts"),
                "query_type": item.get("query_type", ""),
                "result_count": item.get("result_count", 0),
                "truncation_reason": item.get("truncation_reason", ""),
                "outcome": item.get("outcome", ""),
                "scope": item.get("scope", {}),
            })
        return list(reversed(rows[-min(limit, TRACE_LIMIT):]))
    except Exception as exc:
        raise EventQueryError("trace_unavailable") from exc
