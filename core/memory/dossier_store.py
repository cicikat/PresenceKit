"""Dossier persistence responsibilities, implemented behind dossiers facade."""
from __future__ import annotations
from core.memory.dossiers import SOURCE_POLICY_REVISION, _visibility_guard

def _initialize(connection: sqlite3.Connection) -> None:
    version = int(connection.execute("PRAGMA user_version").fetchone()[0])
    if version not in {0, 1, 2, 3, 4, SCHEMA_VERSION}:
        raise DossierError("schema_mismatch")
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS dossiers (
          dossier_id TEXT PRIMARY KEY, title TEXT NOT NULL, aliases_json TEXT NOT NULL,
          description TEXT NOT NULL, status TEXT NOT NULL,
          redirect_dossier_id TEXT, revision INTEGER NOT NULL,
          active_understanding_id TEXT, needs_recompute INTEGER NOT NULL DEFAULT 0,
          created_at REAL NOT NULL, updated_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS occurrences (
          occurrence_id TEXT PRIMARY KEY, occurrence_key TEXT,
          participants_json TEXT NOT NULL, occurred_from REAL, occurred_to REAL,
          time_certainty TEXT NOT NULL, assertion_kind TEXT NOT NULL,
          experience_state TEXT NOT NULL, status TEXT NOT NULL, revision INTEGER NOT NULL,
          created_at REAL NOT NULL, updated_at REAL NOT NULL
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_occurrence_key
          ON occurrences(occurrence_key) WHERE occurrence_key IS NOT NULL;
        CREATE TABLE IF NOT EXISTS occurrence_evidence (
          occurrence_id TEXT NOT NULL REFERENCES occurrences(occurrence_id),
          reference_kind TEXT NOT NULL, source_id TEXT NOT NULL,
          source_revision TEXT NOT NULL, valid INTEGER NOT NULL DEFAULT 1,
          PRIMARY KEY(occurrence_id, reference_kind, source_id, source_revision)
        );
        CREATE INDEX IF NOT EXISTS idx_evidence_reverse
          ON occurrence_evidence(reference_kind, source_id, valid);
        CREATE TABLE IF NOT EXISTS memberships (
          dossier_id TEXT NOT NULL REFERENCES dossiers(dossier_id),
          occurrence_id TEXT NOT NULL REFERENCES occurrences(occurrence_id),
          status TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL,
          PRIMARY KEY(dossier_id, occurrence_id)
        );
        CREATE TABLE IF NOT EXISTS relations (
          relation_id TEXT PRIMARY KEY, from_dossier_id TEXT NOT NULL REFERENCES dossiers(dossier_id),
          to_dossier_id TEXT NOT NULL REFERENCES dossiers(dossier_id), relation_type TEXT NOT NULL,
          tentative INTEGER NOT NULL, status TEXT NOT NULL, revision INTEGER NOT NULL,
          created_at REAL NOT NULL, updated_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS understandings (
          understanding_id TEXT PRIMARY KEY, dossier_id TEXT NOT NULL REFERENCES dossiers(dossier_id),
          revision INTEGER NOT NULL, summary TEXT NOT NULL, conditions_json TEXT NOT NULL,
          occurred_from REAL, occurred_to REAL, supporting_json TEXT NOT NULL,
          counterexamples_json TEXT NOT NULL, confidence_reason TEXT NOT NULL,
          character_feeling INTEGER NOT NULL, coverage_ingest_seq INTEGER NOT NULL,
          source_policy_revision TEXT NOT NULL, supersedes_id TEXT,
          status TEXT NOT NULL, created_at REAL NOT NULL,
          UNIQUE(dossier_id, revision)
        );
        CREATE TABLE IF NOT EXISTS operations (
          operation_id TEXT PRIMARY KEY, request_digest TEXT NOT NULL,
          actor TEXT NOT NULL, chain TEXT NOT NULL, status TEXT NOT NULL,
          expected_revisions_json TEXT NOT NULL, committed_revisions_json TEXT NOT NULL,
          source_policy_revision TEXT NOT NULL, rules_revision TEXT NOT NULL,
          reversal_of TEXT, result_json TEXT NOT NULL, created_at REAL NOT NULL,
          committed_at REAL
        );
        CREATE TABLE IF NOT EXISTS invalidations (
          invalidation_id TEXT PRIMARY KEY, reference_kind TEXT NOT NULL,
          source_id TEXT NOT NULL, reason TEXT NOT NULL, created_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS source_items (
          store_kind TEXT NOT NULL, source_id TEXT NOT NULL, source_revision TEXT NOT NULL,
          ingest_sequence INTEGER NOT NULL, status TEXT NOT NULL, semantic_outcomes_json TEXT NOT NULL,
          attempt INTEGER NOT NULL DEFAULT 0, operation_id TEXT, input_digest TEXT NOT NULL,
          last_error TEXT NOT NULL, revisit_condition TEXT NOT NULL, updated_at REAL NOT NULL,
          rule_version TEXT NOT NULL DEFAULT '', target_revision TEXT NOT NULL DEFAULT '',
          lease_until REAL NOT NULL DEFAULT 0, task_id TEXT NOT NULL DEFAULT '',
          priority_class TEXT NOT NULL DEFAULT 'remaining',
          PRIMARY KEY(store_kind, source_id, source_revision)
        );
        CREATE TABLE IF NOT EXISTS processing_commits (
          commit_id TEXT PRIMARY KEY, operation_id TEXT NOT NULL,
          store_kind TEXT NOT NULL, source_id TEXT NOT NULL, source_revision TEXT NOT NULL,
          ingest_sequence INTEGER NOT NULL, created_at REAL NOT NULL,
          UNIQUE(store_kind, source_id, source_revision, operation_id)
        );
        CREATE TABLE IF NOT EXISTS maintenance_runs (
          run_id TEXT PRIMARY KEY, task_id TEXT NOT NULL, work_session_id TEXT NOT NULL,
          status TEXT NOT NULL, input_count INTEGER NOT NULL, input_chars INTEGER NOT NULL,
          token_budget INTEGER NOT NULL, model TEXT NOT NULL, preset TEXT NOT NULL,
          identity_revision TEXT NOT NULL, prompt_revision TEXT NOT NULL,
          rules_revision TEXT NOT NULL, error_code TEXT NOT NULL,
          started_at REAL NOT NULL, finished_at REAL, wall_seconds REAL NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS maintenance_state (
          state_key TEXT PRIMARY KEY, value_json TEXT NOT NULL, updated_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_dossier_status_title ON dossiers(status, title);
        CREATE INDEX IF NOT EXISTS idx_membership_occurrence ON memberships(occurrence_id, status);
        CREATE INDEX IF NOT EXISTS idx_source_items_status ON source_items(status, store_kind, ingest_sequence);
        """
    )
    columns = {str(row[1]) for row in connection.execute("PRAGMA table_info(source_items)")}
    if "rule_version" not in columns:
        connection.execute("ALTER TABLE source_items ADD COLUMN rule_version TEXT NOT NULL DEFAULT ''")
    if "target_revision" not in columns:
        connection.execute("ALTER TABLE source_items ADD COLUMN target_revision TEXT NOT NULL DEFAULT ''")
    if "lease_until" not in columns:
        connection.execute("ALTER TABLE source_items ADD COLUMN lease_until REAL NOT NULL DEFAULT 0")
    if "task_id" not in columns:
        connection.execute("ALTER TABLE source_items ADD COLUMN task_id TEXT NOT NULL DEFAULT ''")
    if "priority_class" not in columns:
        connection.execute(
            "ALTER TABLE source_items ADD COLUMN priority_class TEXT NOT NULL DEFAULT 'remaining'"
        )
    # Existing v2 stores lack priority_class; add the column before this index.
    connection.execute(
        """CREATE INDEX IF NOT EXISTS idx_source_items_priority
           ON source_items(status, priority_class, store_kind, ingest_sequence)"""
    )
    connection.execute(f"PRAGMA user_version={SCHEMA_VERSION}")


def initialize(scope: MemoryScope) -> SchemaStatus:
    path = _path(scope)
    with _lock(path):
        try:
            with _connect(path) as connection:
                _initialize(connection)
                connection.commit()
            return SchemaStatus(True, True, SCHEMA_VERSION)
        except DossierError as exc:
            return SchemaStatus(True, False, 0, exc.code)
        except (OSError, sqlite3.Error):
            return SchemaStatus(True, False, 0, "database_error")


def schema_status(scope: MemoryScope) -> SchemaStatus:
    path = _path(scope)
    if not path.exists():
        return SchemaStatus(False, False, 0, "not_initialized")
    with _lock(path):
        try:
            with _connect(path, readonly=True) as connection:
                version = int(connection.execute("PRAGMA user_version").fetchone()[0])
                tables = {str(row[0]) for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            required = {"dossiers", "occurrences", "occurrence_evidence", "memberships", "relations", "understandings", "operations", "invalidations", "source_items", "processing_commits", "maintenance_runs", "maintenance_state"}
            healthy = version == SCHEMA_VERSION and required <= tables
            return SchemaStatus(True, healthy, version, "" if healthy else "schema_mismatch")
        except (OSError, sqlite3.Error):
            return SchemaStatus(True, False, 0, "database_error")


def _create_dossier(connection: sqlite3.Connection, op: Mapping[str, Any], now: float) -> dict[str, Any]:
    dossier_id = _id(op.get("dossier_id") or _new_id(), "dossier_id")
    title = _text(op.get("title"), required=True, limit=200)
    aliases = op.get("aliases", [])
    if not isinstance(aliases, list) or len(aliases) > 20:
        raise DossierError("invalid_aliases")
    aliases = [_text(item, required=True, limit=200) for item in aliases]
    connection.execute("INSERT INTO dossiers VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (dossier_id, title, _json(aliases), _text(op.get("description", "")), "active", None, 1, None, 0, now, now))
    return {"dossier_id": dossier_id, "revision": 1}


def _rename(connection: sqlite3.Connection, op: Mapping[str, Any], now: float) -> dict[str, Any]:
    dossier_id = _id(op.get("dossier_id"), "dossier_id")
    row = _row(connection, "dossiers", "dossier_id", dossier_id); _expect_revision(row, op)
    revision = int(row["revision"]) + 1
    connection.execute("UPDATE dossiers SET title=?, revision=?, updated_at=? WHERE dossier_id=?",
                       (_text(op.get("title"), required=True, limit=200), revision, now, dossier_id))
    return {"dossier_id": dossier_id, "revision": revision}


def _create_occurrence(connection: sqlite3.Connection, op: Mapping[str, Any], now: float) -> dict[str, Any]:
    occurrence_id = _id(op.get("occurrence_id") or _new_id(), "occurrence_id")
    key = _text(op.get("occurrence_key", ""), limit=256) or None
    if key and connection.execute("SELECT occurrence_id FROM occurrences WHERE occurrence_key=?", (key,)).fetchone():
        raise DossierError("duplicate_occurrence_candidate")
    participants = op.get("participants", [])
    if not isinstance(participants, list) or len(participants) > 20:
        raise DossierError("invalid_participants")
    certainty = str(op.get("time_certainty") or "unknown")
    assertion = str(op.get("assertion_kind") or "legacy_unknown")
    experience_state = str(op.get("experience_state") or "confirmed")
    if (certainty not in {"exact", "bounded", "unknown"}
            or assertion not in {"user_stated", "observed", "inferred", "legacy_unknown"}
            or experience_state not in {"confirmed", "planned", "cancelled", "reported", "hypothetical", "assistant_suggestion"}):
        raise DossierError("invalid_occurrence")
    start, end = op.get("occurred_from"), op.get("occurred_to")
    if start is not None: start = float(start)
    if end is not None: end = float(end)
    if start is not None and end is not None and start > end:
        raise DossierError("invalid_time_range")
    evidence = op.get("evidence", [])
    if not isinstance(evidence, list) or not evidence:
        raise DossierError("evidence_required")
    connection.execute("INSERT INTO occurrences VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                       (occurrence_id, key, _json(participants), start, end, certainty, assertion,
                        experience_state, "active", 1, now, now))
    for ref in evidence:
        if not isinstance(ref, Mapping): raise DossierError("invalid_evidence")
        kind = str(ref.get("reference_kind") or "")
        if kind not in {"event", "legacy_unknown", "ephemeral"}: raise DossierError("invalid_evidence")
        source_id = _text(ref.get("source_id"), required=True, limit=512)
        if kind == "ephemeral": raise DossierError("ephemeral_evidence_not_durable")
        connection.execute("INSERT INTO occurrence_evidence VALUES(?,?,?,?,1)",
                           (occurrence_id, kind, source_id, _text(str(ref.get("source_revision") or "unknown"), required=True, limit=256)))
    return {"occurrence_id": occurrence_id, "revision": 1}


def _attach(connection: sqlite3.Connection, op: Mapping[str, Any], now: float) -> dict[str, Any]:
    dossier_id = _id(op.get("dossier_id"), "dossier_id"); occurrence_id = _id(op.get("occurrence_id"), "occurrence_id")
    dossier = _row(connection, "dossiers", "dossier_id", dossier_id); _expect_revision(dossier, op)
    _row(connection, "occurrences", "occurrence_id", occurrence_id)
    connection.execute("INSERT INTO memberships VALUES(?,?, 'active',?,?) ON CONFLICT(dossier_id,occurrence_id) DO UPDATE SET status='active',updated_at=excluded.updated_at",
                       (dossier_id, occurrence_id, now, now))
    revision = int(dossier["revision"]) + 1
    connection.execute("UPDATE dossiers SET revision=?,updated_at=? WHERE dossier_id=?", (revision, now, dossier_id))
    return {"dossier_id": dossier_id, "occurrence_id": occurrence_id, "revision": revision}


def _revise(connection: sqlite3.Connection, op: Mapping[str, Any], now: float) -> dict[str, Any]:
    dossier_id = _id(op.get("dossier_id"), "dossier_id")
    dossier = _row(connection, "dossiers", "dossier_id", dossier_id); _expect_revision(dossier, op)
    support = [_id(item, "occurrence_id") for item in op.get("supporting_occurrence_ids", [])]
    counters = [_id(item, "occurrence_id") for item in op.get("counterexample_occurrence_ids", [])]
    for occurrence_id in set(support + counters): _row(connection, "occurrences", "occurrence_id", occurrence_id)
    revision = int(dossier["revision"]) + 1; understanding_id = _new_id()
    prior = dossier["active_understanding_id"]
    if prior:
        connection.execute("UPDATE understandings SET status='superseded' WHERE understanding_id=?", (prior,))
    connection.execute("INSERT INTO understandings VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
        understanding_id, dossier_id, revision, _text(op.get("summary"), required=True),
        _json(op.get("conditions", [])), op.get("occurred_from"), op.get("occurred_to"),
        _json(support), _json(counters), _text(op.get("confidence_reason", "")),
        int(bool(op.get("character_feeling"))), max(0, int(op.get("coverage_ingest_seq") or 0)),
        SOURCE_POLICY_REVISION, prior, "active", now))
    connection.execute("UPDATE dossiers SET active_understanding_id=?,revision=?,needs_recompute=0,updated_at=? WHERE dossier_id=?",
                       (understanding_id, revision, now, dossier_id))
    return {"dossier_id": dossier_id, "understanding_id": understanding_id, "revision": revision}


def _relate(connection: sqlite3.Connection, op: Mapping[str, Any], now: float) -> dict[str, Any]:
    source = _id(op.get("from_dossier_id"), "dossier_id"); target = _id(op.get("to_dossier_id"), "dossier_id")
    if source == target: raise DossierError("invalid_relation")
    source_row = _row(connection, "dossiers", "dossier_id", source); _expect_revision(source_row, op)
    _row(connection, "dossiers", "dossier_id", target)
    kind = str(op.get("relation_type") or "related")
    if kind not in {"related", "follows", "tentative_cause"}: raise DossierError("invalid_relation")
    tentative = 1 if kind == "tentative_cause" or bool(op.get("tentative")) else 0
    relation_id = _id(op.get("relation_id") or _new_id(), "relation_id")
    connection.execute("INSERT INTO relations VALUES(?,?,?,?,?,'active',1,?,?)",
                       (relation_id, source, target, kind, tentative, now, now))
    revision = int(source_row["revision"]) + 1
    connection.execute("UPDATE dossiers SET revision=?,updated_at=? WHERE dossier_id=?", (revision, now, source))
    return {"relation_id": relation_id, "dossier_id": source, "revision": revision}


def _status(connection: sqlite3.Connection, op: Mapping[str, Any], now: float) -> dict[str, Any]:
    dossier_id = _id(op.get("dossier_id"), "dossier_id")
    row = _row(connection, "dossiers", "dossier_id", dossier_id); _expect_revision(row, op)
    status = str(op.get("status") or "")
    if status not in {"active", "dormant", "retired"}: raise DossierError("invalid_status")
    revision = int(row["revision"]) + 1
    connection.execute("UPDATE dossiers SET status=?,redirect_dossier_id=NULL,revision=?,updated_at=? WHERE dossier_id=?",
                       (status, revision, now, dossier_id))
    return {"dossier_id": dossier_id, "status": status, "revision": revision}


def _merge(connection: sqlite3.Connection, op: Mapping[str, Any], now: float) -> dict[str, Any]:
    target = _id(op.get("target_dossier_id"), "dossier_id")
    target_row = _row(connection, "dossiers", "dossier_id", target)
    expected_target = op.get("expected_target_revision")
    if not isinstance(expected_target, int) or int(target_row["revision"]) != expected_target: raise DossierError("revision_conflict")
    sources = [_id(item, "dossier_id") for item in op.get("source_dossier_ids", [])]
    if not sources or target in sources: raise DossierError("invalid_merge")
    expected = op.get("expected_source_revisions", {})
    for source in sources:
        row = _row(connection, "dossiers", "dossier_id", source)
        if not isinstance(expected, Mapping) or expected.get(source) != int(row["revision"]): raise DossierError("revision_conflict")
        connection.execute("UPDATE dossiers SET status='merged',redirect_dossier_id=?,revision=revision+1,updated_at=? WHERE dossier_id=?", (target, now, source))
        connection.execute("INSERT OR IGNORE INTO memberships SELECT ?,occurrence_id,status,?,? FROM memberships WHERE dossier_id=? AND status='active'", (target, now, now, source))
    target_revision = int(target_row["revision"]) + 1
    connection.execute("UPDATE dossiers SET revision=?,updated_at=? WHERE dossier_id=?", (target_revision, now, target))
    return {"dossier_id": target, "revision": target_revision, "merged": sources}


def _split(connection: sqlite3.Connection, op: Mapping[str, Any], now: float) -> dict[str, Any]:
    source = _id(op.get("source_dossier_id"), "dossier_id")
    row = _row(connection, "dossiers", "dossier_id", source); _expect_revision(row, op)
    created = _create_dossier(connection, op.get("new_dossier", {}), now)
    occurrence_ids = [_id(item, "occurrence_id") for item in op.get("occurrence_ids", [])]
    if not occurrence_ids: raise DossierError("invalid_split")
    for occurrence_id in occurrence_ids:
        membership = connection.execute("SELECT status FROM memberships WHERE dossier_id=? AND occurrence_id=?", (source, occurrence_id)).fetchone()
        if membership is None or membership["status"] != "active": raise DossierError("membership_not_found")
        connection.execute("UPDATE memberships SET status='retired',updated_at=? WHERE dossier_id=? AND occurrence_id=?", (now, source, occurrence_id))
        connection.execute("INSERT INTO memberships VALUES(?,?,'active',?,?)", (created["dossier_id"], occurrence_id, now, now))
    revision = int(row["revision"]) + 1
    connection.execute("UPDATE dossiers SET revision=?,updated_at=? WHERE dossier_id=?", (revision, now, source))
    return {"dossier_id": source, "revision": revision, "split_dossier_id": created["dossier_id"]}


_HANDLERS = {"create_dossier": _create_dossier, "rename_dossier": _rename,
             "create_occurrence": _create_occurrence, "attach_occurrence": _attach,
             "revise_understanding": _revise, "relate_dossiers": _relate,
             "set_dossier_status": _status, "merge_dossiers": _merge,
             "split_dossier": _split}


def apply_operations(scope: MemoryScope, operations: list[Mapping[str, Any]], *, operation_id: str,
                     actor: str, chain: str, source_policy_revision: str = SOURCE_POLICY_REVISION,
                     reversal_of: str = "", processing_items: list[Mapping[str, Any]] | None = None,
                     maintenance_run_id: str = "", maintenance_wall_seconds: float = 0,
                     now: float | None = None) -> dict[str, Any]:
    """Validate and atomically commit one bounded, idempotent operation batch."""
    scope = _scope(scope); operation_id = _id(operation_id, "operation_id")
    if chain not in _VALID_CHAINS: raise DossierError("invalid_chain")
    actor = _text(actor, required=True, limit=200)
    if maintenance_run_id:
        maintenance_run_id = _id(maintenance_run_id, "run_id")
    processing_items = processing_items or []
    if (not isinstance(operations, list) or len(operations) > MAX_BATCH_OPERATIONS
            or not isinstance(processing_items, list) or len(processing_items) > MAX_BATCH_OPERATIONS
            or (not operations and not processing_items)):
        raise DossierError("invalid_operation_batch")
    if source_policy_revision != SOURCE_POLICY_REVISION: raise DossierError("source_policy_changed")
    for operation in operations:
        if not isinstance(operation, Mapping) or operation.get("action") not in _HANDLERS:
            raise DossierError("invalid_operation")
    normalized_items: list[dict[str, Any]] = []
    for item in processing_items:
        if not isinstance(item, Mapping): raise DossierError("invalid_processing_item")
        store_kind = _text(item.get("store_kind"), required=True, limit=64)
        source_id = _text(item.get("source_id"), required=True, limit=512)
        source_revision = _text(item.get("source_revision"), required=True, limit=256)
        ingest_sequence = int(item.get("ingest_sequence") or 0)
        input_digest = _text(item.get("input_digest"), required=True, limit=128)
        outcomes = item.get("semantic_outcomes", ["evidence_only"])
        if not isinstance(outcomes, list) or not outcomes: raise DossierError("invalid_processing_item")
        normalized_items.append({"store_kind": store_kind, "source_id": source_id,
            "source_revision": source_revision, "ingest_sequence": ingest_sequence,
            "input_digest": input_digest, "semantic_outcomes": [str(value)[:64] for value in outcomes]})
    request = {"operations": operations, "processing_items": normalized_items, "actor": actor, "chain": chain,
               "source_policy_revision": source_policy_revision, "reversal_of": reversal_of,
               "maintenance_run_id": maintenance_run_id}
    request_digest = _digest(request); timestamp = time.time() if now is None else float(now)
    path = _path(scope)
    # Receipts are authoritative for outcome-unknown recovery. Check one before
    # consulting mutable evidence so a committed operation remains replayable
    # after its source is later withdrawn.
    if path.exists():
        with _lock(path), _connect(path, readonly=True) as connection:
            existing = connection.execute("SELECT * FROM operations WHERE operation_id=?", (operation_id,)).fetchone()
            if existing is not None:
                if existing["request_digest"] != request_digest: raise DossierError("idempotency_conflict")
                return json.loads(existing["result_json"])
    evidence_refs=_event_refs(operations)+_existing_event_refs(scope,operations)
    evidence_refs.extend(item['source_id'] for item in normalized_items if item['store_kind']=='event')
    _validate_events(scope, evidence_refs)
    with _lock(path):
        with _connect(path) as connection:
            _initialize(connection)
            existing = connection.execute("SELECT * FROM operations WHERE operation_id=?", (operation_id,)).fetchone()
            if existing is not None:
                if existing["request_digest"] != request_digest: raise DossierError("idempotency_conflict")
                return json.loads(existing["result_json"])
            try:
                connection.execute("BEGIN IMMEDIATE")
                results = [_HANDLERS[str(op["action"])](connection, op, timestamp) for op in operations]
                committed = {item["dossier_id"]: item["revision"] for item in results if "dossier_id" in item and "revision" in item}
                for item in normalized_items:
                    connection.execute("""INSERT INTO source_items
                      (store_kind,source_id,source_revision,ingest_sequence,status,semantic_outcomes_json,
                       attempt,operation_id,input_digest,last_error,revisit_condition,updated_at,
                       rule_version,target_revision)
                      VALUES(?,?,?,?, 'committed',?,1,?,?, '', '',?,?,?)
                      ON CONFLICT(store_kind,source_id,source_revision) DO UPDATE SET
                        ingest_sequence=excluded.ingest_sequence,status='committed',
                        semantic_outcomes_json=excluded.semantic_outcomes_json,
                        operation_id=excluded.operation_id,input_digest=excluded.input_digest,
                        last_error='',updated_at=excluded.updated_at,
                        rule_version=excluded.rule_version,lease_until=0""" ,
                      (item["store_kind"], item["source_id"], item["source_revision"], item["ingest_sequence"],
                       _json(item["semantic_outcomes"]), operation_id, item["input_digest"], timestamp,
                       RULES_REVISION, ""))
                    connection.execute("INSERT OR IGNORE INTO processing_commits VALUES(?,?,?,?,?,?,?)",
                      (_new_id(), operation_id, item["store_kind"], item["source_id"],
                       item["source_revision"], item["ingest_sequence"], timestamp))
                if normalized_items:
                    checkpoint = max(item["ingest_sequence"] for item in normalized_items)
                    connection.execute("""INSERT INTO maintenance_state VALUES('event_checkpoint',?,?)
                      ON CONFLICT(state_key) DO UPDATE SET value_json=excluded.value_json,
                      updated_at=excluded.updated_at""", (_json(checkpoint), timestamp))
                result = {"ok": True, "operation_id": operation_id, "results": results,
                          "committed_revisions": committed, "processed": len(normalized_items)}
                connection.execute("INSERT INTO operations VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                    operation_id, request_digest, actor, chain, "committed", "{}", _json(committed),
                    source_policy_revision, RULES_REVISION, reversal_of or None, _json(result), timestamp, timestamp))
                if maintenance_run_id:
                    cursor = connection.execute(
                        """UPDATE maintenance_runs SET status='committed',error_code='',finished_at=?,wall_seconds=?
                           WHERE run_id=? AND status='running'""",
                        (timestamp, max(0.0, float(maintenance_wall_seconds)), maintenance_run_id),
                    )
                    if cursor.rowcount != 1:
                        raise DossierError("maintenance_run_not_running")
                connection.commit()
            except Exception:
                connection.rollback(); raise
    try:
        from core.memory import provenance_log
        source_ids = _event_refs(operations)
        provenance_log.append(scope.uid, scope.character_id or "", artifact="memory_dossier",
                              field="batch", after_gist=f"{len(operations)} operations",
                              trigger_signal=chain, source_event_ids=source_ids,
                              origin={"operation_id": operation_id, "actor": actor, "chain": chain})
    except Exception:
        pass
    return result


def invalidate_source(scope: MemoryScope, source_id: str, *, reason: str,
                      reference_kind: str = "event", now: float | None = None) -> dict[str, int]:
    """Immediately suppress conclusions depending on a withdrawn source."""
    scope = _scope(scope); source_id = _text(source_id, required=True, limit=512)
    reason = _text(reason, required=True, limit=200); path = _path(scope)
    if not path.exists(): return {"occurrences": 0, "dossiers": 0}
    timestamp = time.time() if now is None else float(now)
    with _lock(path), _connect(path) as connection:
        _initialize(connection); connection.execute("BEGIN IMMEDIATE")
        rows = connection.execute("SELECT occurrence_id FROM occurrence_evidence WHERE reference_kind=? AND source_id=? AND valid=1", (reference_kind, source_id)).fetchall()
        occurrence_ids = [str(row[0]) for row in rows]
        if occurrence_ids:
            placeholders = ",".join("?" for _ in occurrence_ids)
            connection.execute("UPDATE occurrence_evidence SET valid=0 WHERE reference_kind=? AND source_id=?", (reference_kind, source_id))
            connection.execute(f"UPDATE occurrences SET status='needs_recompute',revision=revision+1,updated_at=? WHERE occurrence_id IN ({placeholders})", (timestamp, *occurrence_ids))
            dossiers = connection.execute(f"SELECT DISTINCT dossier_id FROM memberships WHERE status='active' AND occurrence_id IN ({placeholders})", occurrence_ids).fetchall()
        else: dossiers = []
        dossier_ids = [str(row[0]) for row in dossiers]
        for dossier_id in dossier_ids:
            connection.execute("UPDATE dossiers SET needs_recompute=1,active_understanding_id=NULL,revision=revision+1,updated_at=? WHERE dossier_id=?", (timestamp, dossier_id))
            connection.execute("UPDATE understandings SET status='invalidated' WHERE dossier_id=? AND status='active'", (dossier_id,))
        connection.execute("INSERT INTO invalidations VALUES(?,?,?,?,?)", (_new_id(), reference_kind, source_id, reason, timestamp))
        connection.commit()
    return {"occurrences": len(occurrence_ids), "dossiers": len(dossier_ids)}
