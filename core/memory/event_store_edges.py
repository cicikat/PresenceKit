"""Focused event-store implementation functions; rebound by the facade."""
from __future__ import annotations

def _edge_observe(key: str) -> None:
    with _OBSERVABILITY_LOCK:
        _EDGE_OBSERVABILITY[key] = int(_EDGE_OBSERVABILITY.get(key, 0)) + 1

def _insert_edge(
    connection: sqlite3.Connection,
    scope: MemoryScope,
    from_event_id: str,
    to_event_id: str,
    relation_type: str,
    *,
    created_at: float,
) -> None:
    if relation_type not in EDGE_RELATION_TYPES or not from_event_id or not to_event_id or from_event_id == to_event_id:
        return
    # Endpoint checks are scoped and realm-bound.  This is what prevents a
    # failed/partial event write from leaving a new dangling edge.
    endpoint_count = connection.execute(
        "SELECT COUNT(*) FROM events WHERE uid = ? AND char_id = ? AND realm = ? AND event_id IN (?, ?)",
        (scope.uid, scope.character_id, scope.domain, from_event_id, to_event_id),
    ).fetchone()[0]
    if endpoint_count != 2:
        return
    _edge_observe("attempted")
    try:
        connection.execute(
            """INSERT INTO event_edges
               (uid, char_id, from_event_id, to_event_id, edge_type,
                relation_type, origin, confidence, created_at, schema_version)
               VALUES (?, ?, ?, ?, ?, ?, 'system', 1.0, ?, ?)""",
            (scope.uid, scope.character_id, from_event_id, to_event_id,
             relation_type, relation_type, created_at, SCHEMA_VERSION),
        )
        _edge_observe("written")
    except sqlite3.IntegrityError:
        _edge_observe("duplicates")
    except Exception:
        _edge_observe("failed")
        raise

def _relation_hints(row: Any) -> dict[str, str]:
    try:
        raw = row["relation_hints_json"] if isinstance(row, sqlite3.Row) else row.relation_hints_json
        value = json.loads(str(raw or "{}"))
    except (TypeError, ValueError, json.JSONDecodeError, IndexError):
        return {}
    return value if isinstance(value, dict) else {}

def _stream_partition(record: EventRecord | sqlite3.Row) -> tuple[str, str]:
    """Return the explicit adjacency partition for an event.

    ``source`` is part of the stream identity.  This keeps source-isolated
    evidence from becoming a temporal shortcut into an ordinary Reality turn.
    """
    stream = str(record["stream"] if isinstance(record, sqlite3.Row) else record.stream)
    channel = str(record["channel"] if isinstance(record, sqlite3.Row) else record.channel)
    source = record["source"] if isinstance(record, sqlite3.Row) else record.source
    from core.memory.source_policy import partition_key
    return stream or channel, partition_key(source)

def _delete_edge_pair(
    connection: sqlite3.Connection,
    scope: MemoryScope,
    left_event_id: str,
    right_event_id: str,
) -> int:
    """Remove exactly the bidirectional adjacency pair split by a late event."""
    cursor = connection.execute(
        """DELETE FROM event_edges
           WHERE uid = ? AND char_id = ?
             AND ((from_event_id = ? AND to_event_id = ? AND relation_type = 'next')
               OR (from_event_id = ? AND to_event_id = ? AND relation_type = 'previous'))""",
        (
            scope.uid, scope.character_id,
            left_event_id, right_event_id,
            right_event_id, left_event_id,
        ),
    )
    return max(0, int(cursor.rowcount))

def _ensure_deterministic_edges(
    connection: sqlite3.Connection,
    scope: MemoryScope,
    record: EventRecord | sqlite3.Row,
) -> None:
    """Update only the new event's finite deterministic neighbourhood.

    Earlier revisions rebuilt every edge in a scope for every append.  This
    routine intentionally reads at most two stream neighbours and the current
    turn; late insertion deletes the one now-invalid adjacency pair before
    inserting its replacement.  It never scans the ledger or historical turns.
    """
    edge_started = time.perf_counter()
    now = time.time()
    event_id = str(record["event_id"] if isinstance(record, sqlite3.Row) else record.event_id)
    occurred_at = float(record["occurred_at"] if isinstance(record, sqlite3.Row) else record.occurred_at)
    seq = int(record["seq"] if isinstance(record, sqlite3.Row) else record.seq)
    stream, source = _stream_partition(record)
    ordering = (occurred_at, occurred_at, seq, seq, event_id)
    scope_params = (scope.uid, scope.character_id, scope.domain, stream, source)

    with _OBSERVABILITY_LOCK:
        _HOT_PATH_OBSERVABILITY["stream_queries"] += 2
    predecessor = connection.execute(
        """SELECT * FROM events
           WHERE uid=? AND char_id=? AND realm=? AND stream=? AND source=?
             AND (occurred_at < ? OR (occurred_at = ? AND (seq < ? OR (seq = ? AND event_id < ?))))
           ORDER BY occurred_at DESC, seq DESC, event_id DESC LIMIT 1""",
        (*scope_params, *ordering),
    ).fetchone()
    successor = connection.execute(
        """SELECT * FROM events
           WHERE uid=? AND char_id=? AND realm=? AND stream=? AND source=?
             AND (occurred_at > ? OR (occurred_at = ? AND (seq > ? OR (seq = ? AND event_id > ?))))
           ORDER BY occurred_at ASC, seq ASC, event_id ASC LIMIT 1""",
        (*scope_params, *ordering),
    ).fetchone()
    if predecessor is not None and successor is not None:
        removed = _delete_edge_pair(connection, scope, predecessor["event_id"], successor["event_id"])
        with _OBSERVABILITY_LOCK:
            _HOT_PATH_OBSERVABILITY["edges_removed"] += removed
    if predecessor is not None:
        _insert_edge(connection, scope, predecessor["event_id"], event_id, "next", created_at=now)
        _insert_edge(connection, scope, event_id, predecessor["event_id"], "previous", created_at=now)
    if successor is not None:
        _insert_edge(connection, scope, event_id, successor["event_id"], "next", created_at=now)
        _insert_edge(connection, scope, successor["event_id"], event_id, "previous", created_at=now)

    turn_id = str(record["turn_id"] if isinstance(record, sqlite3.Row) else record.turn_id)
    if turn_id:
        with _OBSERVABILITY_LOCK:
            _HOT_PATH_OBSERVABILITY["turn_queries"] += 1
        turn_rows = connection.execute(
            """SELECT * FROM events WHERE uid=? AND char_id=? AND realm=?
               AND turn_id=? AND source=? AND actor IN ('user', 'assistant')
               ORDER BY seq ASC, event_id ASC LIMIT 2""",
            (scope.uid, scope.character_id, scope.domain, turn_id, source),
        ).fetchall()
        user = next((row for row in turn_rows if str(row["actor"] or "") == "user"), None)
        assistant = next((row for row in turn_rows if str(row["actor"] or "") == "assistant"), None)
        if user is not None and assistant is not None:
            _insert_edge(connection, scope, user["event_id"], assistant["event_id"], "same_turn", created_at=now)
            _insert_edge(connection, scope, assistant["event_id"], user["event_id"], "reply_to", created_at=now)

    hints = _relation_hints(record)
    if hints:
        for relation in ("triggered_by", "derived_from", "correction_of", "media_of", "reply_to"):
            target = str(hints.get(relation) or "")
            if target:
                _insert_edge(connection, scope, event_id, target, relation, created_at=now)
    with _OBSERVABILITY_LOCK:
        _HOT_PATH_OBSERVABILITY["edge_ms_total"] += round(
            (time.perf_counter() - edge_started) * 1000
        )

def edge_observability_snapshot(scope: MemoryScope) -> dict[str, Any]:
    """Return content-free edge counts, including dangling endpoints."""
    result: dict[str, Any] = {
        "scope": {"uid": scope.uid, "char_id": scope.character_id, "realm": scope.domain},
        "edge_count": 0, "by_relation": {}, "dangling_count": 0,
        "duplicate_writes": 0, "failed_writes": 0,
    }
    path = _path(scope)
    if not path.exists():
        return result
    with _lock_for(path):
        try:
            with sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=5.0) as connection:
                version = int(connection.execute("PRAGMA user_version").fetchone()[0])
                columns = {row[1] for row in connection.execute("PRAGMA table_info(event_edges)")}
                if version != SCHEMA_VERSION or not {"relation_type", "origin", "confidence", "schema_version"} <= columns:
                    result["error_code"] = "schema_mismatch"
                    return result
                rows = connection.execute(
                    """SELECT e.relation_type, e.edge_type,
                       CASE WHEN f.event_id IS NULL OR t.event_id IS NULL THEN 1 ELSE 0 END
                       FROM event_edges e
                       LEFT JOIN events f ON f.uid=e.uid AND f.char_id=e.char_id AND f.realm=? AND f.event_id=e.from_event_id
                       LEFT JOIN events t ON t.uid=e.uid AND t.char_id=e.char_id AND t.realm=? AND t.event_id=e.to_event_id
                       WHERE e.uid=? AND e.char_id=?""",
                    (scope.domain, scope.domain, scope.uid, scope.character_id),
                ).fetchall()
            for relation, legacy_relation, dangling in rows:
                relation = str(relation or legacy_relation or "unknown")
                result["edge_count"] += 1
                result["by_relation"][relation] = result["by_relation"].get(relation, 0) + 1
                result["dangling_count"] += int(dangling)
        except Exception:
            result["error_code"] = "database_error"
    with _OBSERVABILITY_LOCK:
        result["duplicate_writes"] = int(_EDGE_OBSERVABILITY["duplicates"])
        result["failed_writes"] = int(_EDGE_OBSERVABILITY["failed"])
    return result
