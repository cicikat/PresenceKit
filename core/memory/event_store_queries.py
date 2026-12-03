"""Focused event-store implementation functions; rebound by the facade."""
from __future__ import annotations

def migration_marker(scope: MemoryScope, event_id: str) -> str | None:
    """Read the legacy block fingerprint for duplicate/conflict accounting.

    This intentionally exposes only an internal checksum to the offline
    importer, never the raw payload JSON to an admin projection or prompt.
    """
    try:
        path = _path(scope)
    except (AttributeError, TypeError, ValueError):
        return None
    if not path.exists():
        return None
    with _lock_for(path):
        try:
            with _connect(path) as connection:
                row = connection.execute(
                    "SELECT raw_payload_json FROM events WHERE uid = ? AND char_id = ? AND realm = ? AND event_id = ?",
                    (scope.uid, scope.character_id, scope.domain, str(event_id)),
                ).fetchone()
            if row is None:
                return None
            payload = json.loads(row["raw_payload_json"] or "{}")
            marker = payload.get("legacy_block_sha256") if isinstance(payload, dict) else None
            return str(marker) if isinstance(marker, str) else None
        except (sqlite3.Error, json.JSONDecodeError, TypeError, ValueError):
            return None

def safe_text_fingerprint(event: Mapping[str, Any]) -> str:
    """Content-safe identity digest shared by live/legacy duplicate checks."""
    def value(key: str) -> Any:
        try:
            return event[key]
        except (KeyError, TypeError):
            return None
    text = str(value("memory_text") or value("visible_text") or value("raw_text") or "")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

def migration_evidence(scope: MemoryScope, event_id: str) -> dict[str, str] | None:
    """Return only identity fields and a text digest for the offline importer."""
    try:
        path = _path(scope)
    except (AttributeError, TypeError, ValueError):
        return None
    if not path.exists():
        return None
    with _lock_for(path):
        try:
            with sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=0.25) as connection:
                connection.row_factory = sqlite3.Row
                row = connection.execute(
                    """SELECT turn_id, actor, source, raw_text, visible_text, memory_text
                       FROM events WHERE uid=? AND char_id=? AND realm=? AND event_id=?""",
                    (scope.uid, scope.character_id, scope.domain, str(event_id)),
                ).fetchone()
            if row is None:
                return None
            return {
                "turn_id": str(row["turn_id"] or ""),
                "actor": str(row["actor"] or ""),
                "source": str(row["source"] or ""),
                "text_fingerprint": safe_text_fingerprint(row),
            }
        except sqlite3.Error:
            return None

def migration_evidence_status(scope: MemoryScope, event_id: str) -> tuple[str, dict[str, str] | None]:
    """Read-only, short-budget evidence classification for migration dry-run."""
    try:
        path = _path(scope)
    except (AttributeError, TypeError, ValueError):
        return "invalid_scope", None
    if not path.is_file():
        return "missing_ledger", None
    try:
        with sqlite3.connect(
            f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=0.05,
        ) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA query_only=ON")
            connection.execute("PRAGMA busy_timeout=50")
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version != SCHEMA_VERSION:
                return "schema_mismatch", None
            columns = {str(row[1]) for row in connection.execute("PRAGMA table_info(events)")}
            required = {"event_id", "turn_id", "actor", "source", "raw_text", "visible_text", "memory_text", "redaction_state"}
            if not required.issubset(columns):
                return "schema_mismatch", None
            row = connection.execute(
                """SELECT event_id, turn_id, actor, source, raw_text, visible_text, memory_text, redaction_state
                   FROM events WHERE uid=? AND char_id=? AND realm=? AND event_id=?""",
                (scope.uid, scope.character_id, scope.domain, str(event_id)),
            ).fetchone()
        if row is None:
            return "not_found", None
        return "ok", {
            "event_id": str(row["event_id"]),
            "turn_id": str(row["turn_id"] or ""),
            "actor": str(row["actor"] or ""),
            "source": str(row["source"] or ""),
            "text_fingerprint": safe_text_fingerprint(row),
            "raw_text": str(row["raw_text"] or ""),
            "visible_text": str(row["visible_text"] or ""),
            "memory_text": str(row["memory_text"] or ""),
            "redaction_state": str(row["redaction_state"] or ""),
        }
    except sqlite3.OperationalError as exc:
        message = str(exc).lower()
        if "locked" in message:
            return "locked", None
        if "busy" in message:
            return "busy", None
        return "database_error", None
    except (sqlite3.Error, OSError, ValueError):
        return "database_error", None

def event_ids_for_turn(scope: MemoryScope, turn_id: str) -> list[str]:
    """Map a legacy turn identity into its actual visible ledger events."""
    if not turn_id:
        return []
    try:
        path = _path(scope)
    except (AttributeError, TypeError, ValueError):
        return []
    if not path.exists():
        return []
    from core.memory.source_policy import sql_predicate
    predicate, params = sql_predicate()
    with _lock_for(path):
        try:
            with sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=0.25) as connection:
                rows = connection.execute(
                    "SELECT event_id FROM events WHERE uid=? AND char_id=? AND realm=? AND turn_id=?" + predicate,
                    (scope.uid, scope.character_id, scope.domain, str(turn_id), *params),
                ).fetchall()
            return [str(row[0]) for row in rows]
        except sqlite3.Error:
            return []

def recent_events_for_proposal(scope: MemoryScope, *, limit: int = 8) -> list[dict[str, Any]]:
    """Read a bounded, scope-frozen event window for the proposer only."""
    if not isinstance(limit, int) or limit < 1 or limit > 50:
        raise ValueError("invalid_event_window")
    path = _path(scope)
    if not path.exists():
        return []
    with _lock_for(path):
        try:
            with sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=5.0) as connection:
                connection.row_factory = sqlite3.Row
                candidates = connection.execute(
                    """SELECT event_id, source
                       FROM events WHERE uid=? AND char_id=? AND realm=?
                       ORDER BY occurred_at DESC, seq DESC, event_id DESC LIMIT ?""",
                    (scope.uid, scope.character_id, scope.domain, min(200, limit * 4)),
                ).fetchall()
                from core.memory.source_policy import is_isolated
                filtered_count = len(candidates) - sum(
                    not is_isolated(row["source"]) for row in candidates
                )
                with _OBSERVABILITY_LOCK:
                    _PROPOSER_SOURCE_OBSERVABILITY["input_count"] += len(candidates)
                    _PROPOSER_SOURCE_OBSERVABILITY["filtered_count"] += filtered_count
                from core.memory.source_policy import sql_predicate
                source_clause, source_params = sql_predicate()
                allowed_rows = connection.execute(
                    """SELECT event_id FROM events
                       WHERE uid=? AND char_id=? AND realm=?""" + source_clause + """
                       ORDER BY occurred_at DESC, seq DESC, event_id DESC LIMIT ?""",
                    (scope.uid, scope.character_id, scope.domain, *source_params, limit),
                ).fetchall()
                allowed_ids = [str(row["event_id"]) for row in allowed_rows]
                if not allowed_ids:
                    return []
                placeholders = ", ".join("?" for _ in allowed_ids)
                rows = connection.execute(
                    f"""SELECT event_id, occurred_at, actor, kind, channel,
                                COALESCE(NULLIF(memory_text, ''), visible_text) AS text
                         FROM events WHERE uid=? AND char_id=? AND realm=?
                           AND event_id IN ({placeholders})
                         ORDER BY occurred_at DESC, seq DESC, event_id DESC""",
                    (scope.uid, scope.character_id, scope.domain, *allowed_ids),
                ).fetchall()
            return [
                {
                    "event_id": str(row["event_id"]),
                    "occurred_at": float(row["occurred_at"] or 0),
                    "actor": str(row["actor"] or ""),
                    "kind": str(row["kind"] or ""),
                    "channel": str(row["channel"] or ""),
                    "text": str(row["text"] or "")[:512],
                }
                for row in reversed(rows)
            ]
        except Exception as exc:
            logger.warning("[event_store] proposal event window failed: %s", exc)
            return []

def existing_ledger_is_healthy(scope: MemoryScope) -> bool:
    """Check a pre-existing ledger without creating or migrating one."""
    return existing_ledger_health_code(scope) == "ok"

def existing_ledger_health_code(scope: MemoryScope) -> str:
    """Strict read-only proposer health classification."""
    path = _path(scope)
    if not path.is_file():
        return "missing"
    with _lock_for(path):
        try:
            with sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=0.25) as connection:
                connection.execute("PRAGMA query_only=ON")
                version = int(connection.execute("PRAGMA user_version").fetchone()[0])
                names = {
                    str(row[0]) for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    )
                }
                required = {
                    "events": {"event_id", "uid", "char_id", "realm", "occurred_at", "seq", "actor", "kind", "channel", "memory_text", "visible_text"},
                    "event_edges": {"uid", "char_id", "from_event_id", "to_event_id", "relation_type"},
                    "event_topics": {"uid", "char_id", "event_id", "topic"},
                    "event_edge_proposals": {"uid", "char_id", "realm", "from_event_id", "to_event_id", "relation_type"},
                    "event_edge_proposer_runs": {"uid", "char_id", "realm", "created_at", "day_key", "token_budget", "status"},
                }
                if version != SCHEMA_VERSION:
                    return "version_mismatch"
                if not set(required).issubset(names):
                    return "table_missing"
                for table, columns in required.items():
                    actual = {str(row[1]) for row in connection.execute(f"PRAGMA table_info({table})")}
                    if not columns.issubset(actual):
                        return "column_missing"
                scoped = connection.execute(
                    "SELECT 1 FROM events WHERE (uid<>? OR char_id<>? OR realm<>?) LIMIT 1",
                    (scope.uid, scope.character_id, scope.domain),
                ).fetchone()
            return "ok" if scoped is None else "scope_mismatch"
        except sqlite3.OperationalError as exc:
            return "timeout" if "locked" in str(exc).lower() or "busy" in str(exc).lower() else "database_error"
        except (sqlite3.Error, OSError, ValueError):
            return "database_error"

def proposal_budget_snapshot(scope: MemoryScope, day_key: str) -> dict[str, int]:
    """Return persisted per-day call/token usage without creating a ledger."""
    path = _path(scope)
    if not path.exists():
        return {"calls": 0, "tokens": 0}
    with _lock_for(path):
        try:
            with sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=5.0) as connection:
                row = connection.execute(
                    """SELECT COUNT(*), COALESCE(SUM(token_budget), 0)
                       FROM event_edge_proposer_runs
                       WHERE uid=? AND char_id=? AND realm=? AND day_key=?""",
                    (scope.uid, scope.character_id, scope.domain, day_key),
                ).fetchone()
            return {"calls": int(row[0] or 0), "tokens": int(row[1] or 0)}
        except Exception:
            return {"calls": 0, "tokens": 0}

def latest_proposer_run_at(scope: MemoryScope) -> float:
    path = _path(scope)
    if not path.exists():
        return 0.0
    with _lock_for(path):
        try:
            with sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=5.0) as connection:
                row = connection.execute(
                    """SELECT COALESCE(MAX(created_at), 0) FROM event_edge_proposer_runs
                       WHERE uid=? AND char_id=? AND realm=?""",
                    (scope.uid, scope.character_id, scope.domain),
                ).fetchone()
            return float(row[0] or 0.0)
        except Exception:
            return 0.0

def append_edge_proposal(scope: MemoryScope, proposal: Mapping[str, Any]) -> bool:
    """Insert one validated model proposal; never touches deterministic edges."""
    if not isinstance(proposal, Mapping):
        raise ValueError("invalid_proposal")
    relation = str(proposal.get("relation_type") or "")
    from_id = str(proposal.get("from_event_id") or "").strip()
    to_id = str(proposal.get("to_event_id") or "").strip()
    reason = str(proposal.get("reason") or "").strip()[:240]
    try:
        confidence = float(proposal.get("confidence"))
    except (TypeError, ValueError):
        raise ValueError("invalid_proposal") from None
    if relation not in PROPOSAL_RELATION_TYPES or not from_id or not to_id or from_id == to_id:
        raise ValueError("invalid_proposal")
    if not reason or not 0.0 <= confidence <= 1.0:
        raise ValueError("invalid_proposal")
    path = _path(scope)
    if not existing_ledger_is_healthy(scope):
        raise RuntimeError("schema_mismatch")
    model = str(proposal.get("model") or "")[:160]
    preset = str(proposal.get("preset") or "")[:160]
    model_version = str(proposal.get("model_version") or "")[:80]
    prompt_hash = str(proposal.get("prompt_hash") or "")[:128]
    created_at = float(proposal.get("created_at") or time.time())
    with _lock_for(path):
        with _connect(path) as connection:
            endpoints = connection.execute(
                """SELECT event_id, source FROM events
                   WHERE uid=? AND char_id=? AND realm=? AND event_id IN (?, ?)""",
                (scope.uid, scope.character_id, scope.domain, from_id, to_id),
            ).fetchall()
            if len(endpoints) != 2:
                raise ValueError("invalid_proposal_scope")
            from core.memory.source_policy import is_isolated
            if any(is_isolated(row[1]) for row in endpoints):
                with _OBSERVABILITY_LOCK:
                    _PROPOSER_SOURCE_OBSERVABILITY["filtered_count"] += 1
                raise ValueError("invalid_proposal_source")
            cursor = connection.execute(
                """INSERT OR IGNORE INTO event_edge_proposals
                   (uid, char_id, realm, from_event_id, to_event_id, relation_type,
                    reason, confidence, model, preset, model_version, prompt_hash,
                    created_at, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'proposed')""",
                (scope.uid, scope.character_id, scope.domain, from_id, to_id, relation,
                 reason, confidence, model, preset, model_version, prompt_hash, created_at),
            )
            connection.commit()
            return cursor.rowcount == 1

def record_proposer_run(scope: MemoryScope, *, day_key: str, input_count: int,
                        candidate_count: int, token_budget: int, model: str,
                        preset: str, model_version: str, prompt_hash: str,
                        status: str, error_code: str = "") -> None:
    path = _path(scope)
    if not existing_ledger_is_healthy(scope):
        raise RuntimeError("schema_mismatch")
    with _lock_for(path):
        with _connect(path) as connection:
            connection.execute(
                """INSERT INTO event_edge_proposer_runs
                   (uid, char_id, realm, created_at, day_key, input_count,
                    candidate_count, token_budget, model, preset, model_version,
                    prompt_hash, status, error_code)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (scope.uid, scope.character_id, scope.domain, time.time(), day_key,
                 int(input_count), int(candidate_count), int(token_budget),
                 str(model)[:160], str(preset)[:160], str(model_version)[:80],
                 str(prompt_hash)[:128], str(status)[:32], str(error_code)[:64]),
            )
            connection.commit()

def edge_proposal_observability_snapshot(
    scope: MemoryScope, *, day_key: str = "", daily_call_limit: int = 0,
    daily_token_limit: int = 0,
) -> dict[str, Any]:
    """Content-free proposal/run counters for the admin observability surface."""
    result: dict[str, Any] = {
        "scope": {"uid": scope.uid, "char_id": scope.character_id, "realm": scope.domain},
        "runs": 0, "candidate_count": 0, "failed_count": 0, "duplicate_count": 0,
        "inserted_count": 0, "latest_run_at": 0.0, "by_status": {}, "by_error": {},
        "by_relation": {}, "daily": {"day_key": day_key, "calls": 0, "tokens": 0,
                                       "call_limit": daily_call_limit, "token_limit": daily_token_limit},
    }
    with _OBSERVABILITY_LOCK:
        result["source_policy"] = dict(_PROPOSER_SOURCE_OBSERVABILITY)
    path = _path(scope)
    if not path.exists():
        return result
    with _lock_for(path):
        try:
            with sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=5.0) as connection:
                run_row = connection.execute(
                    """SELECT COUNT(*), COALESCE(SUM(candidate_count), 0),
                              COALESCE(SUM(CASE WHEN status != 'ok' THEN 1 ELSE 0 END), 0),
                              COALESCE(MAX(created_at), 0)
                       FROM event_edge_proposer_runs WHERE uid=? AND char_id=? AND realm=?""",
                    (scope.uid, scope.character_id, scope.domain),
                ).fetchone()
                result["runs"] = int(run_row[0])
                result["candidate_count"] = int(run_row[1])
                result["failed_count"] = int(run_row[2])
                result["latest_run_at"] = float(run_row[3])
                for status, count in connection.execute(
                    """SELECT status, COUNT(*) FROM event_edge_proposer_runs
                       WHERE uid=? AND char_id=? AND realm=? GROUP BY status""",
                    (scope.uid, scope.character_id, scope.domain),
                ):
                    result["by_status"][str(status or "unknown")] = int(count)
                for error_code, count in connection.execute(
                    """SELECT error_code, COUNT(*) FROM event_edge_proposer_runs
                       WHERE uid=? AND char_id=? AND realm=? AND error_code != '' GROUP BY error_code""",
                    (scope.uid, scope.character_id, scope.domain),
                ):
                    result["by_error"][str(error_code)] = int(count)
                for row in connection.execute(
                    """SELECT relation_type, COUNT(*) FROM event_edge_proposals
                       WHERE uid=? AND char_id=? AND realm=? GROUP BY relation_type""",
                    (scope.uid, scope.character_id, scope.domain),
                ):
                    result["by_relation"][str(row[0])] = int(row[1])
                result["inserted_count"] = sum(result["by_relation"].values())
                result["duplicate_count"] = max(
                    0, result["candidate_count"] - result["inserted_count"],
                )
                if day_key:
                    day = connection.execute(
                        """SELECT COUNT(*), COALESCE(SUM(token_budget), 0)
                           FROM event_edge_proposer_runs
                           WHERE uid=? AND char_id=? AND realm=? AND day_key=?""",
                        (scope.uid, scope.character_id, scope.domain, day_key),
                    ).fetchone()
                    result["daily"]["calls"], result["daily"]["tokens"] = map(int, day)
        except Exception:
            result["error_code"] = "database_error"
    return result

def has_migration_preservation(scope: MemoryScope, *, artifact: str, digest: str,
                               reference: str, reason: str) -> bool:
    path=_path(scope)
    if not path.is_file():
        return False
    with sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True) as connection:
        if not connection.execute("SELECT 1 FROM sqlite_master WHERE name='memory_migration_holds'").fetchone():
            return False
        return connection.execute('SELECT 1 FROM memory_migration_holds WHERE artifact=? AND digest=? AND reference=? AND reason=?',
                                  (artifact,digest,reference,reason)).fetchone() is not None

def migration_preservation_status(scope: MemoryScope) -> dict[str, Any]:
    """Metadata-only view of isolated holdings, including scopes without events."""
    path = _path(scope)
    if not path.is_file():
        return {'sources': 0, 'held_records': 0, 'reasons': {}}
    with sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True) as connection:
        if not connection.execute("SELECT 1 FROM sqlite_master WHERE name='memory_migration_holds'").fetchone():
            return {'sources': 0, 'held_records': 0, 'reasons': {}}
        reasons = dict(connection.execute('SELECT reason,count(*) FROM memory_migration_holds GROUP BY reason'))
        return {'sources': connection.execute('SELECT count(*) FROM memory_migration_sources').fetchone()[0],
                'held_records': sum(reasons.values()), 'reasons': reasons}
