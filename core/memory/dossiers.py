"""Scoped, revisioned character topic memory (Brief 258 B).

This store is derived state. It references the Reality evidence ledger but does
not copy evidence prose and never writes to an evidence or legacy-memory store.
All mutations enter through :func:`apply_operations`.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import threading
import time
import uuid
from functools import wraps
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

from core.memory.path_resolver import resolve_path
from core.memory.scope import MemoryScope

SCHEMA_VERSION = 5
SOURCE_POLICY_REVISION = "memory-dossier-source-policy.v1"
RULES_REVISION = "memory-dossier-rules.v1"
MAX_BATCH_OPERATIONS = 100
MAX_CLAIM_BATCH = 100
DEFAULT_LEASE_SECONDS = 900
DEFAULT_COLD_THEME_SHARE = 0.25
MAX_TEXT_CHARS = 4000
_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_VALID_CHAINS = frozenset({"owner_chat", "maintenance", "admin_recovery"})
_locks: dict[str, threading.RLock] = {}
_locks_guard = threading.Lock()


class DossierError(RuntimeError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class SchemaStatus:
    exists: bool
    healthy: bool
    schema_version: int
    error_code: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "exists": self.exists, "healthy": self.healthy,
            "schema_version": self.schema_version, "error_code": self.error_code,
        }


def _scope(scope: MemoryScope) -> MemoryScope:
    if not isinstance(scope, MemoryScope) or scope.domain != "reality" or not scope.character_id:
        raise DossierError("invalid_scope")
    return scope


def _path(scope: MemoryScope) -> Path:
    return resolve_path(_scope(scope), "memory_dossiers")


def _lock(path: Path) -> threading.RLock:
    key = str(path.resolve())
    with _locks_guard:
        return _locks.setdefault(key, threading.RLock())


def _visibility_guard(fn):
    """Serialize evidence validation/reads/commit with exact-turn withdrawal."""
    @wraps(fn)
    def guarded(scope, *args, **kwargs):
        from core.conversation_recovery import lock
        from core.memory.event_query import EventQueryError
        with lock(_scope(scope)):
            try:
                return fn(scope, *args, **kwargs)
            except EventQueryError as exc:
                raise DossierError('evidence_read_failed') from exc
    return guarded


def _visible_dossier_sql(connection, withdrawn):
    connection.create_function('dossier_source_visible',1,lambda source_id:source_id not in withdrawn)
    return """NOT EXISTS (SELECT 1 FROM memberships vm JOIN occurrence_evidence ve
        ON ve.occurrence_id=vm.occurrence_id WHERE vm.dossier_id=d.dossier_id
        AND vm.status='active' AND ve.reference_kind='event' AND ve.valid=1
        AND NOT dossier_source_visible(ve.source_id))"""


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest(value: object) -> str:
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


def _text(value: object, *, required: bool = False, limit: int = MAX_TEXT_CHARS) -> str:
    if not isinstance(value, str):
        raise DossierError("invalid_text")
    value = value.strip()
    if (required and not value) or len(value) > limit:
        raise DossierError("invalid_text")
    return value


def _id(value: object, field: str = "id") -> str:
    value = str(value or "")
    if not _ID_RE.fullmatch(value):
        raise DossierError(f"invalid_{field}")
    return value


def _new_id() -> str:
    return uuid.uuid4().hex


def _connect(path: Path, *, readonly: bool = False) -> sqlite3.Connection:
    if readonly:
        connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=0.25)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(path, timeout=0.25)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA busy_timeout=250")
    return connection



def _row(connection: sqlite3.Connection, table: str, key: str, value: str) -> sqlite3.Row:
    row = connection.execute(f"SELECT * FROM {table} WHERE {key}=?", (value,)).fetchone()
    if row is None:
        raise DossierError(f"{table[:-1]}_not_found")
    return row


def _expect_revision(row: sqlite3.Row, operation: Mapping[str, Any]) -> None:
    expected = operation.get("expected_revision")
    if not isinstance(expected, int) or isinstance(expected, bool):
        raise DossierError("expected_revision_required")
    if int(row["revision"]) != expected:
        raise DossierError("revision_conflict")


def _event_refs(operations: Iterable[Mapping[str, Any]]) -> list[str]:
    result: list[str] = []
    for operation in operations:
        if operation.get("action") == "create_occurrence":
            for ref in operation.get("evidence", []):
                if isinstance(ref, Mapping) and ref.get("reference_kind") == "event":
                    result.append(str(ref.get("source_id") or ""))
    return result


def _validate_events(scope: MemoryScope, ids: Iterable[str]) -> None:
    from core.memory.event_query import get_event
    for event_id in set(ids):
        event = get_event(scope, event_id) if event_id else None
        if event is None:
            raise DossierError("evidence_not_found")
        if event.get("tombstoned"):
            raise DossierError("evidence_tombstoned")


def _existing_event_refs(scope, operations):
    """Resolve cited existing occurrences before validating a late semantic batch."""
    occurrence_ids=set();dossier_ids=set()
    for operation in operations:
        if isinstance(operation.get('occurrence_id'),str):occurrence_ids.add(operation['occurrence_id'])
        for key in ('supporting_occurrence_ids','counterexample_occurrence_ids','occurrence_ids'):
            values=operation.get(key,[])
            if isinstance(values,list):occurrence_ids.update(value for value in values if isinstance(value,str))
        if operation.get('action')=='merge_dossiers':
            if isinstance(operation.get('target_dossier_id'),str):dossier_ids.add(operation['target_dossier_id'])
            sources=operation.get('source_dossier_ids',[])
            if isinstance(sources,list):dossier_ids.update(value for value in sources if isinstance(value,str))
    path=_path(scope)
    if not path.exists() or not (occurrence_ids or dossier_ids):return []
    with _lock(path),_connect(path,readonly=True) as connection:
        refs=[]
        for occurrence_id in occurrence_ids:
            refs.extend(row[0] for row in connection.execute("SELECT source_id FROM occurrence_evidence WHERE occurrence_id=? AND reference_kind='event'",(occurrence_id,)))
        for dossier_id in dossier_ids:
            refs.extend(row[0] for row in connection.execute("""SELECT e.source_id FROM occurrence_evidence e JOIN memberships m ON m.occurrence_id=e.occurrence_id
                WHERE m.dossier_id=? AND m.status='active' AND e.reference_kind='event'""",(dossier_id,)))
    return refs


_SOURCE_ITEM_STATES = ("pending", "running", "committed", "retryable_failed", "deferred", "excluded")
PRIORITY_CLASSES = ("correction", "active_theme", "recent", "remaining")
_PRIORITY_RANK = {name: index for index, name in enumerate(PRIORITY_CLASSES)}


# Implementation modules are rebound to this module namespace so legacy
# monkeypatches of core.memory.dossiers globals remain effective.
from core.memory import dossier_store as _dossier_store
from core.memory import dossier_recall as _dossier_recall
from core.memory import dossier_source_items as _dossier_source_items
from core.memory import dossier_maintenance as _dossier_maintenance
from core.facade_compat import bind_module_functions as _bind_module_functions
_bind_module_functions(globals(), _dossier_store, _dossier_recall, _dossier_source_items, _dossier_maintenance)

# Apply visibility wrappers after rebinding so their closures call facade-bound
# functions and continue to observe monkeypatched recovery/query dependencies.
apply_operations = _visibility_guard(apply_operations)
search = _visibility_guard(search)
read = _visibility_guard(read)
build_recall_context = _visibility_guard(build_recall_context)
maintenance_candidates = _visibility_guard(maintenance_candidates)

# Handler table points at facade-bound functions, not stale child function globals.
_HANDLERS = {"create_dossier": _create_dossier, "rename_dossier": _rename,
             "create_occurrence": _create_occurrence, "attach_occurrence": _attach,
             "revise_understanding": _revise, "relate_dossiers": _relate,
             "set_dossier_status": _status, "merge_dossiers": _merge,
             "split_dossier": _split}

del _bind_module_functions, _dossier_store, _dossier_recall, _dossier_source_items, _dossier_maintenance
