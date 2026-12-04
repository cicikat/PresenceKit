"""Dossier persistence responsibilities, implemented behind dossiers facade."""
from __future__ import annotations
from core.memory.dossiers import _visibility_guard

def related_dossiers_for_sources(scope: MemoryScope, refs: list[Mapping[str, Any]], *,
                                 limit: int = 20) -> list[dict[str, Any]]:
    """Return dossiers that already cite these source identities.

    Titles, aliases and membership lists are presentation only and are not
    idempotency keys. Callers must use dossier_id plus revision. Evidence
    prose is never copied.
    """
    scope = _scope(scope)
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 50:
        raise DossierError("invalid_limit")
    if not isinstance(refs, list) or not refs:
        return []
    pairs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for ref in refs[:MAX_CLAIM_BATCH]:
        if not isinstance(ref, Mapping):
            continue
        kind = str(ref.get("store_kind") or ref.get("reference_kind") or "").strip()
        source_id = str(ref.get("source_id") or "").strip()
        if not kind or not source_id:
            continue
        pair = (_text(kind, required=True, limit=64), _text(source_id, required=True, limit=512))
        if pair in seen:
            continue
        seen.add(pair)
        pairs.append(pair)
    if not pairs:
        return []
    path = _path(scope)
    if not path.exists():
        return []
    clauses = " OR ".join("(e.reference_kind=? AND e.source_id=?)" for _ in pairs)
    params: list[Any] = [item for pair in pairs for item in pair]
    with _lock(path), _connect(path, readonly=True) as connection:
        rows = connection.execute(
            f"""SELECT d.dossier_id,d.title,d.status,d.revision,d.needs_recompute,
                       COALESCE(u.summary,'') AS summary,e.reference_kind,e.source_id,e.occurrence_id
                FROM occurrence_evidence e
                JOIN memberships m ON m.occurrence_id=e.occurrence_id AND m.status='active'
                JOIN dossiers d ON d.dossier_id=m.dossier_id
                LEFT JOIN understandings u ON u.understanding_id=d.active_understanding_id
                WHERE d.status IN ('active','dormant') AND e.valid=1 AND ({clauses})
                ORDER BY d.updated_at DESC,d.dossier_id""",
            params,
        ).fetchall()
    grouped: dict[str, dict[str, Any]] = {}
    for row in rows:
        item = grouped.get(row["dossier_id"])
        if item is None:
            if len(grouped) >= limit:
                continue
            item = {"dossier_id": row["dossier_id"], "title": row["title"], "status": row["status"],
                    "revision": int(row["revision"]), "needs_recompute": int(row["needs_recompute"] or 0),
                    "summary": str(row["summary"] or "")[:320], "matching_source_ids": [],
                    "occurrence_ids": []}
            grouped[row["dossier_id"]] = item
        if row["source_id"] not in item["matching_source_ids"]:
            item["matching_source_ids"].append(str(row["source_id"]))
        if row["occurrence_id"] not in item["occurrence_ids"]:
            item["occurrence_ids"].append(str(row["occurrence_id"]))
    return list(grouped.values())


def begin_maintenance_run(scope: MemoryScope, *, run_id: str, task_id: str,
                          work_session_id: str, input_count: int, input_chars: int,
                          token_budget: int, model: str, preset: str,
                          identity_revision: str, prompt_revision: str,
                          now: float | None = None) -> None:
    scope = _scope(scope); run_id = _id(run_id, "run_id"); path = _path(scope)
    timestamp = time.time() if now is None else float(now)
    with _lock(path), _connect(path) as connection:
        _initialize(connection)
        connection.execute("INSERT OR IGNORE INTO maintenance_runs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0)",
          (run_id, _id(task_id, "task_id"), _id(work_session_id, "work_session_id"), "running",
           int(input_count), int(input_chars), int(token_budget), str(model)[:160], str(preset)[:160],
           str(identity_revision)[:128], str(prompt_revision)[:128], RULES_REVISION, "", timestamp, None))
        connection.commit()


def finish_maintenance_run(scope: MemoryScope, run_id: str, *, status: str,
                           error_code: str = "", wall_seconds: float = 0,
                           now: float | None = None) -> None:
    scope = _scope(scope); run_id = _id(run_id, "run_id"); path = _path(scope)
    timestamp = time.time() if now is None else float(now)
    with _lock(path), _connect(path) as connection:
        connection.execute("UPDATE maintenance_runs SET status=?,error_code=?,finished_at=?,wall_seconds=? WHERE run_id=?",
                           (str(status)[:32], str(error_code)[:64], timestamp, max(0.0, float(wall_seconds)), run_id))
        connection.commit()


def maintenance_budget(scope: MemoryScope, *, since: float) -> dict[str, float | int]:
    scope = _scope(scope); path = _path(scope)
    if not path.exists(): return {"calls": 0, "tokens": 0, "wall_seconds": 0.0}
    with _lock(path), _connect(path, readonly=True) as connection:
        row = connection.execute("SELECT COUNT(*),COALESCE(SUM(token_budget),0),COALESCE(SUM(wall_seconds),0) FROM maintenance_runs WHERE started_at>=?", (float(since),)).fetchone()
    return {"calls": int(row[0] or 0), "tokens": int(row[1] or 0), "wall_seconds": float(row[2] or 0)}


def committed_maintenance_run(scope: MemoryScope, task_id: str) -> dict[str, Any] | None:
    scope = _scope(scope); task_id = _id(task_id, "task_id"); path = _path(scope)
    if not path.exists(): return None
    with _lock(path), _connect(path, readonly=True) as connection:
        row = connection.execute("SELECT * FROM maintenance_runs WHERE task_id=? AND status='committed' ORDER BY finished_at DESC LIMIT 1", (task_id,)).fetchone()
    return dict(row) if row else None


def latest_maintenance_run(scope: MemoryScope, task_id: str) -> dict[str, Any] | None:
    """Return the latest durable run receipt for outcome reconciliation."""
    scope = _scope(scope); task_id = _id(task_id, "task_id"); path = _path(scope)
    if not path.exists():
        return None
    with _lock(path), _connect(path, readonly=True) as connection:
        row = connection.execute(
            "SELECT * FROM maintenance_runs WHERE task_id=? ORDER BY started_at DESC LIMIT 1",
            (task_id,),
        ).fetchone()
    return dict(row) if row else None


def maintenance_status(scope: MemoryScope) -> dict[str, Any]:
    """Return content-free consolidation progress for the authenticated control plane."""
    from core.memory import event_store, source_policy

    scope = _scope(scope)
    checkpoint = maintenance_checkpoint(scope)
    path = _path(scope)
    source_counts: dict[str, int] = {}
    run_counts: dict[str, int] = {}
    rows: list[sqlite3.Row] = []
    if path.exists():
        with _lock(path), _connect(path, readonly=True) as connection:
            source_counts = {str(row[0]): int(row[1]) for row in connection.execute(
                "SELECT status,COUNT(*) FROM source_items GROUP BY status"
            )}
            run_counts = {str(row[0]): int(row[1]) for row in connection.execute(
                "SELECT status,COUNT(*) FROM maintenance_runs GROUP BY status"
            )}
            rows = connection.execute(
                """SELECT run_id,task_id,work_session_id,status,input_count,input_chars,
                          token_budget,model,preset,identity_revision,prompt_revision,
                          rules_revision,error_code,started_at,finished_at,wall_seconds
                   FROM maintenance_runs ORDER BY started_at DESC LIMIT 20"""
            ).fetchall()
    backlog = 0
    event_path = resolve_path(scope, "event_store")
    if event_path.exists():
        source_clause, source_params = source_policy.sql_predicate()
        try:
            with event_store._lock_for(event_path), sqlite3.connect(
                f"{event_path.resolve().as_uri()}?mode=ro", uri=True, timeout=0.25,
            ) as connection:
                backlog = int(connection.execute(
                    "SELECT COUNT(*) FROM events WHERE uid=? AND char_id=? AND realm=? AND rowid>?" +
                    source_clause,
                    (scope.uid, scope.character_id, scope.domain, checkpoint, *source_params),
                ).fetchone()[0])
        except sqlite3.Error:
            backlog = -1
    runs = []
    for row in rows:
        item = dict(row)
        item["run_digest"] = hashlib.sha256(item.pop("run_id").encode()).hexdigest()[:16]
        item["task_digest"] = hashlib.sha256(item.pop("task_id").encode()).hexdigest()[:16]
        item["work_session_digest"] = hashlib.sha256(
            item.pop("work_session_id").encode()
        ).hexdigest()[:16]
        runs.append(item)
    return {
        "coverage_ingest_sequence": checkpoint,
        "backlog": backlog,
        "source_status_counts": dict(sorted(source_counts.items())),
        "run_status_counts": dict(sorted(run_counts.items())),
        "current_batch": next((item for item in runs if item["status"] == "running"), None),
        "recent_runs": runs,
        # A running batch is visible as current_batch. Only an explicitly
        # unknown durable outcome is counted as unverified by the worker.
        "unverified": 0,
    }
