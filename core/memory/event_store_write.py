"""Focused event-store implementation functions; rebound by the facade."""
from __future__ import annotations

def append_event(scope: MemoryScope, event: EventRecord | Mapping[str, Any]) -> AppendResult:
    from core.conversation_recovery import hidden, lock
    if not isinstance(scope, MemoryScope) or scope.domain != "reality":
        return _append_event_unfenced(scope, event)
    turn_id = event.turn_id if isinstance(event, EventRecord) else str(event.get("turn_id", "")) if isinstance(event, Mapping) else ""
    with lock(scope):
        if hidden(scope, turn_id):
            event_id = event.event_id if isinstance(event, EventRecord) else str(event.get("event_id", ""))
            return _observe_append(AppendResult(False, False, event_id, "turn_deleted"), scope)
        return _append_event_unfenced(scope, event)

def _append_event_unfenced(scope: MemoryScope, event: EventRecord | Mapping[str, Any]) -> AppendResult:
    """Append one immutable event, idempotently, with structured failure output."""
    if isinstance(event, EventRecord):
        event_id = event.event_id
    elif isinstance(event, Mapping):
        event_id = str(event.get("event_id", ""))
    else:
        event_id = ""
    try:
        path = _prepare_write_path(scope)
    except (AttributeError, TypeError, ValueError) as exc:
        logger.warning("[event_store] invalid scope: %s", exc)
        return _observe_append(AppendResult(False, False, event_id, "invalid_scope"), scope)
    except Exception as exc:
        logger.warning("[event_store] path preparation failed: %s", exc)
        return _observe_append(AppendResult(False, False, event_id, "database_error"), scope)
    relation_hints: dict[str, str] = {}
    try:
        if isinstance(event, Mapping):
            for relation in EDGE_RELATION_TYPES - {"previous", "next", "same_turn"}:
                value = event.get(f"{relation}_event_id")
                if value in (None, "") and isinstance(event.get(relation), str):
                    value = event.get(relation)
                if value not in (None, ""):
                    relation_hints[relation] = str(value).strip()
            # The mapping is deliberately kept out of the public projection.
            event = dict(event)
            event.setdefault("relation_hints_json", json.dumps(relation_hints, separators=(",", ":")))
        record = event if isinstance(event, EventRecord) else EventRecord.from_mapping(event)
        record = record.normalized(scope)
    except (TypeError, ValueError, KeyError):
        return _observe_append(AppendResult(False, False, event_id, "invalid_event"), scope)

    columns = tuple(EventRecord.__dataclass_fields__)
    values = tuple(getattr(record, field) for field in columns)
    placeholders = ", ".join("?" for _ in columns)
    append_started = time.perf_counter()
    with _lock_for(path):
        try:
            if not path.exists():
                status = initialize(scope)
                if not status.healthy:
                    code = status.error_code or "schema_mismatch"
                    return _observe_append(AppendResult(False, False, record.event_id, code), scope)
            elif str(path) not in _VERIFIED_SCHEMA_PATHS:
                status = schema_status(scope)
                if not status.healthy:
                    with _OBSERVABILITY_LOCK:
                        _HOT_PATH_OBSERVABILITY["schema_mismatch"] += int(status.error_code == "schema_mismatch")
                    return _observe_append(AppendResult(False, False, record.event_id, status.error_code or "schema_mismatch"), scope)
                _VERIFIED_SCHEMA_PATHS.add(str(path))
            with _connect(path) as connection:
                inserted = connection.execute(
                    f"INSERT INTO events ({', '.join(columns)}) VALUES ({placeholders})",
                    values,
                )
                _ensure_deterministic_edges(connection, scope, record)
                from core.memory.event_recall_index import append_projection
                append_projection(connection, inserted.lastrowid, record)
                connection.commit()
            if record.media_refs_json and record.media_refs_json not in {"", "[]"}:
                try:
                    from core.chat_media import invalidate_live_media_cache
                    invalidate_live_media_cache()
                except Exception:
                    pass
            return _observe_append(AppendResult(True, True, record.event_id), scope)
        except sqlite3.IntegrityError:
            # Idempotent retries are still allowed to repair deterministic
            # edges when the original transaction pre-dated edge generation.
            try:
                with _connect(path) as repair:
                    existing = repair.execute(
                        "SELECT * FROM events WHERE uid = ? AND char_id = ? AND realm = ? AND event_id = ?",
                        (scope.uid, scope.character_id, scope.domain, record.event_id),
                    ).fetchone()
                    if existing is not None:
                        _ensure_deterministic_edges(repair, scope, existing)
                        repair.commit()
            except Exception:
                pass
            return _observe_append(AppendResult(True, False, record.event_id, "duplicate"), scope)
        except sqlite3.OperationalError as exc:
            message = str(exc).lower()
            code = "locked" if "locked" in message else "busy" if "busy" in message else "database_error"
            if code in {"locked", "busy"}:
                with _OBSERVABILITY_LOCK:
                    _HOT_PATH_OBSERVABILITY[code] += 1
            _edge_observe("failed")
            logger.warning("[event_store] append failed: %s", code)
            return _observe_append(AppendResult(False, False, record.event_id, code), scope)
        except Exception as exc:
            _edge_observe("failed")
            logger.warning("[event_store] append failed: %s", exc)
            return _observe_append(AppendResult(False, False, record.event_id, "database_error"), scope)
        finally:
            with _OBSERVABILITY_LOCK:
                _HOT_PATH_OBSERVABILITY["append_count"] += 1
                _HOT_PATH_OBSERVABILITY["append_ms_total"] += round(
                    (time.perf_counter() - append_started) * 1000
                )

def append_topics(scope: MemoryScope, event_id: str, topics: Iterable[str]) -> bool:
    """Attach controlled rule tags to an existing event, independently of append."""
    normalized = sorted({str(topic).strip()[:128] for topic in topics if str(topic).strip()})[:20]
    if not normalized:
        return True
    try:
        path = _path(scope)
        if not path.exists():
            return False
        with _lock_for(path):
            with _connect(path) as connection:
                exists = connection.execute(
                    "SELECT 1 FROM events WHERE uid=? AND char_id=? AND realm=? AND event_id=?",
                    (scope.uid, scope.character_id, scope.domain, event_id),
                ).fetchone()
                if exists is None:
                    return False
                connection.executemany(
                    """INSERT OR IGNORE INTO event_topics
                       (uid, char_id, event_id, topic, score, created_at) VALUES (?, ?, ?, ?, 1.0, ?)""",
                    [(scope.uid, scope.character_id, event_id, topic, time.time()) for topic in normalized],
                )
                connection.commit()
        return True
    except Exception:
        logger.warning("[event_store] topic append failed", exc_info=True)
        return False

def tombstone_event(scope: MemoryScope, event_id: str) -> TombstoneResult:
    """Forget event payload without physically deleting evidence or edges.

    The operation is scoped, local and idempotent.  It never initializes a
    missing ledger, so an admin typo cannot materialize a new database.
    """
    clean_id = str(event_id or "").strip()
    if not clean_id:
        return TombstoneResult(False, False, clean_id, "invalid_event")
    try:
        path = _path(scope)
    except (AttributeError, TypeError, ValueError):
        return TombstoneResult(False, False, clean_id, "invalid_scope")
    if not path.exists():
        return TombstoneResult(False, False, clean_id, "not_found")
    with _lock_for(path):
        try:
            with _connect(path) as connection:
                _initialize(connection)
                row = connection.execute(
                    "SELECT redaction_state FROM events WHERE uid = ? AND char_id = ? AND realm = ? AND event_id = ?",
                    (scope.uid, scope.character_id, scope.domain, clean_id),
                ).fetchone()
                if row is None:
                    return TombstoneResult(False, False, clean_id, "not_found")
                if row["redaction_state"] == "tombstoned":
                    return TombstoneResult(True, False, clean_id, "already_tombstoned")
                connection.execute(
                    """UPDATE events
                    SET raw_payload_json = '', raw_text = '', visible_text = '', memory_text = '',
                        media_refs_json = '[]', redaction_state = 'tombstoned'
                    WHERE uid = ? AND char_id = ? AND realm = ? AND event_id = ?""",
                    (scope.uid, scope.character_id, scope.domain, clean_id),
                )
                from core.memory.event_recall_index import sync
                sync(connection)
                connection.commit()
            try:
                from core.chat_media import invalidate_live_media_cache
                invalidate_live_media_cache()
            except Exception:
                pass
            derived = None
            try:
                # Derived state must stop presenting withdrawn evidence as fact
                # (reversible marking). Cascade failure cannot fail the tombstone.
                from core.memory.invalidation import invalidate_by_events
                derived = invalidate_by_events(
                    scope, [clean_id], reason="event_tombstoned", actor="tombstone_event"
                )
            except Exception:
                logger.warning("[event_store] invalidation cascade failed", exc_info=True)
            return TombstoneResult(True, True, clean_id, derived=derived)
        except Exception as exc:
            logger.warning("[event_store] tombstone failed: %s", exc)
            return TombstoneResult(False, False, clean_id, "database_error")

def preserve_migration_source(scope: MemoryScope, *, artifact: str, source_name: str,
                              content: bytes, reference: str, reason: str) -> bool:
    """Preserve original bytes outside the event namespace; never a prompt source."""
    path = _path(scope)
    status = initialize(scope)
    if not status.healthy:
        raise RuntimeError('preservation_ledger_unavailable')
    digest = hashlib.sha256(content).hexdigest()
    with _lock_for(path), _connect(path) as connection:
        connection.execute('INSERT OR IGNORE INTO memory_migration_sources VALUES(?,?,?,?)',
                           (artifact, digest, Path(source_name).name, content))
        changed = connection.execute('INSERT OR IGNORE INTO memory_migration_holds VALUES(?,?,?,?,?)',
                                    (artifact, digest, reference, reason, time.time())).rowcount
        connection.commit()
    return bool(changed)
