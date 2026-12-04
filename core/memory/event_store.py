"""Scoped SQLite evidence ledger for Memory Event.

This module is deliberately independent from ``event_log`` and the prompt
pipeline.  It stores immutable evidence rows only; callers cannot issue SQL
through the public API.
"""

from __future__ import annotations

import json
import hashlib
import logging
import sqlite3
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

from core.memory.path_resolver import resolve_path
from core.memory.scope import MemoryScope, require_character_id

logger = logging.getLogger(__name__)

SCHEMA_NAME = "memory_event_ledger"
SCHEMA_VERSION = 4
EDGE_RELATION_TYPES = frozenset({
    "previous", "next", "same_turn", "reply_to", "triggered_by",
    "derived_from", "correction_of", "media_of",
})
PROPOSAL_RELATION_TYPES = frozenset({
    "same_topic", "follows_up", "possible_cause", "contradicts", "supports",
})

_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()
_PATH_GUARD = threading.RLock()
_VERIFIED_SCHEMA_PATHS: set[str] = set()
_OBSERVABILITY_LOCK = threading.Lock()
_OBSERVABILITY: dict[str, Any] = {
    "attempted": 0,
    "written": 0,
    "duplicates": 0,
    "failed": 0,
    "by_character": {},
    "by_realm": {},
}
_EDGE_OBSERVABILITY: dict[str, Any] = {
    "attempted": 0, "written": 0, "duplicates": 0, "failed": 0,
}
_PROPOSER_SOURCE_OBSERVABILITY: dict[str, int] = {
    "input_count": 0, "filtered_count": 0,
}
_HOT_PATH_OBSERVABILITY: dict[str, int] = {
    "append_count": 0,
    "append_ms_total": 0,
    "edge_ms_total": 0,
    "stream_queries": 0,
    "turn_queries": 0,
    "edges_removed": 0,
    "busy": 0,
    "locked": 0,
    "schema_mismatch": 0,
}
_STARTUP_INITIALIZATION: dict[str, Any] = {
    "status": "not_run",
    "discovered": 0,
    "healthy": 0,
    "upgraded": 0,
    "failed": 0,
    "error_codes": {},
}

# Ledger writes run before visible fanout.  The in-process per-ledger lock
# handles ordinary contention; this short SQLite budget keeps an external
# lock holder from delaying a chat turn for the former five seconds.
REALTIME_BUSY_TIMEOUT_MS = 250


@dataclass(frozen=True)
class EventRecord:
    event_id: str
    turn_id: str = ""
    seq: int = 0
    occurred_at: float = 0.0
    ingested_at: float = 0.0
    uid: str = ""
    char_id: str = ""
    realm: str = "reality"
    kind: str = ""
    actor: str = ""
    channel: str = ""
    stream: str = ""
    source: str = ""
    # Nullable provenance links for Brief 217. Evidence IDs stay in event_id;
    # these identify the ingress that caused the actual turn.
    ingress_event_id: str = ""
    causation_id: str = ""
    raw_payload_json: str = ""
    raw_text: str = ""
    visible_text: str = ""
    memory_text: str = ""
    media_refs_json: str = ""
    redaction_state: str = "unredacted"
    relation_hints_json: str = ""

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "EventRecord":
        if not isinstance(value, Mapping):
            raise TypeError("event must be a mapping or EventRecord")
        data = dict(value)
        for field in ("raw_payload_json", "media_refs_json", "relation_hints_json"):
            if field in data and not isinstance(data[field], str):
                data[field] = json.dumps(data[field], ensure_ascii=False, separators=(",", ":"))
        return cls(**{field: data[field] for field in cls.__dataclass_fields__ if field in data})

    def normalized(self, scope: MemoryScope) -> "EventRecord":
        require_character_id(scope.character_id)
        event_id = str(self.event_id).strip()
        if not event_id:
            raise ValueError("event_id must be non-empty")
        if self.uid and self.uid != scope.uid:
            raise ValueError("event uid does not match scope uid")
        if self.char_id and self.char_id != scope.character_id:
            raise ValueError("event char_id does not match scope character_id")
        now = time.time()
        occurred_at = float(self.occurred_at if self.occurred_at is not None else now)
        if occurred_at == 0.0 and self.kind != "legacy_unknown":
            occurred_at = now
        ingested_at = float(self.ingested_at or now)
        realm = str(self.realm or "reality")
        if realm != scope.domain:
            raise ValueError("event realm does not match scope domain")
        return EventRecord(
            event_id=event_id,
            turn_id=str(self.turn_id or ""),
            seq=int(self.seq),
            occurred_at=occurred_at,
            ingested_at=ingested_at,
            uid=scope.uid,
            char_id=scope.character_id or "",
            realm=realm,
            kind=str(self.kind or ""),
            actor=str(self.actor or ""),
            channel=str(self.channel or ""),
            stream=str(self.stream or self.channel or ""),
            source=str(self.source or ""),
            ingress_event_id=str(self.ingress_event_id or ""),
            causation_id=str(self.causation_id or ""),
            raw_payload_json=str(self.raw_payload_json or ""),
            raw_text=str(self.raw_text or ""),
            visible_text=str(self.visible_text or ""),
            memory_text=str(self.memory_text or ""),
            media_refs_json=str(self.media_refs_json or ""),
            redaction_state=str(self.redaction_state or "unredacted"),
            relation_hints_json=str(self.relation_hints_json or ""),
        )


@dataclass(frozen=True)
class AppendResult:
    ok: bool
    inserted: bool
    event_id: str
    error_code: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class TombstoneResult:
    """Outcome of a reversible evidence forget request.

    A tombstone intentionally keeps the event row and all relation edges.  It
    removes recallable payload fields while preserving stable identifiers and
    provenance metadata needed to explain derived-memory references.
    """

    ok: bool
    changed: bool
    event_id: str
    error_code: str = ""
    derived: dict[str, Any] | None = None  # S4b: invalidation cascade summary

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class SchemaStatus:
    schema_name: str
    expected_version: int
    schema_version: int | None
    exists: bool
    healthy: bool
    tables: tuple[str, ...] = ()
    error_code: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_name": self.schema_name,
            "expected_version": self.expected_version,
            "schema_version": self.schema_version,
            "exists": self.exists,
            "healthy": self.healthy,
            "tables": list(self.tables),
            "error_code": self.error_code,
        }


_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS events (
    event_id TEXT PRIMARY KEY,
    turn_id TEXT NOT NULL DEFAULT '',
    seq INTEGER NOT NULL DEFAULT 0,
    occurred_at REAL NOT NULL,
    ingested_at REAL NOT NULL,
    uid TEXT NOT NULL,
    char_id TEXT NOT NULL,
    realm TEXT NOT NULL,
    kind TEXT NOT NULL,
    actor TEXT NOT NULL,
    channel TEXT NOT NULL DEFAULT '',
    stream TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    ingress_event_id TEXT NOT NULL DEFAULT '',
    causation_id TEXT NOT NULL DEFAULT '',
    raw_payload_json TEXT NOT NULL DEFAULT '',
    raw_text TEXT NOT NULL DEFAULT '',
    visible_text TEXT NOT NULL DEFAULT '',
    memory_text TEXT NOT NULL DEFAULT '',
    media_refs_json TEXT NOT NULL DEFAULT '',
    redaction_state TEXT NOT NULL DEFAULT 'unredacted',
    relation_hints_json TEXT NOT NULL DEFAULT '',
    UNIQUE(uid, char_id, event_id)
);
CREATE TABLE IF NOT EXISTS event_edges (
    edge_id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid TEXT NOT NULL,
    char_id TEXT NOT NULL,
    from_event_id TEXT NOT NULL,
    to_event_id TEXT NOT NULL,
    edge_type TEXT NOT NULL,
    relation_type TEXT NOT NULL DEFAULT '',
    origin TEXT NOT NULL DEFAULT 'system',
    confidence REAL NOT NULL DEFAULT 1.0,
    schema_version INTEGER NOT NULL DEFAULT 2,
    created_at REAL NOT NULL,
    UNIQUE(uid, char_id, from_event_id, to_event_id, edge_type)
);
CREATE TABLE IF NOT EXISTS event_topics (
    uid TEXT NOT NULL,
    char_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    topic TEXT NOT NULL,
    score REAL,
    created_at REAL NOT NULL,
    PRIMARY KEY(uid, char_id, event_id, topic)
);
CREATE TABLE IF NOT EXISTS event_edge_proposals (
    proposal_id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid TEXT NOT NULL,
    char_id TEXT NOT NULL,
    realm TEXT NOT NULL,
    from_event_id TEXT NOT NULL,
    to_event_id TEXT NOT NULL,
    relation_type TEXT NOT NULL,
    reason TEXT NOT NULL,
    confidence REAL NOT NULL,
    model TEXT NOT NULL,
    preset TEXT NOT NULL,
    model_version TEXT NOT NULL DEFAULT '',
    prompt_hash TEXT NOT NULL,
    created_at REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'proposed',
    UNIQUE(uid, char_id, realm, from_event_id, to_event_id, relation_type)
);
CREATE TABLE IF NOT EXISTS event_edge_proposer_runs (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid TEXT NOT NULL,
    char_id TEXT NOT NULL,
    realm TEXT NOT NULL,
    created_at REAL NOT NULL,
    day_key TEXT NOT NULL,
    input_count INTEGER NOT NULL,
    candidate_count INTEGER NOT NULL DEFAULT 0,
    token_budget INTEGER NOT NULL,
    model TEXT NOT NULL,
    preset TEXT NOT NULL,
    model_version TEXT NOT NULL DEFAULT '',
    prompt_hash TEXT NOT NULL,
    status TEXT NOT NULL,
    error_code TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_events_occurred_at ON events(occurred_at);
CREATE INDEX IF NOT EXISTS idx_events_turn_id ON events(turn_id);
CREATE INDEX IF NOT EXISTS idx_events_actor ON events(actor);
CREATE INDEX IF NOT EXISTS idx_events_source ON events(source);
CREATE INDEX IF NOT EXISTS idx_events_realm ON events(realm);
CREATE INDEX IF NOT EXISTS idx_events_stream_adjacency
    ON events(uid, char_id, realm, stream, source, occurred_at, seq, event_id);
CREATE INDEX IF NOT EXISTS idx_events_turn_partition
    ON events(uid, char_id, realm, turn_id, source, actor);
CREATE INDEX IF NOT EXISTS idx_events_recall_order
    ON events(uid, char_id, realm, occurred_at, seq, event_id);
CREATE INDEX IF NOT EXISTS idx_events_recall_identity
    ON events(uid,char_id,realm,occurred_at,ingested_at,redaction_state,source,turn_id,event_id);
CREATE INDEX IF NOT EXISTS idx_events_recall_turn_identity
    ON events(uid,char_id,realm,turn_id,occurred_at,ingested_at,redaction_state,source,event_id);
CREATE TABLE IF NOT EXISTS memory_migration_sources (
    artifact TEXT NOT NULL, digest TEXT NOT NULL, source_name TEXT NOT NULL,
    content BLOB NOT NULL, PRIMARY KEY(artifact,digest)
);
CREATE TABLE IF NOT EXISTS memory_migration_holds (
    artifact TEXT NOT NULL, digest TEXT NOT NULL, reference TEXT NOT NULL,
    reason TEXT NOT NULL, created_at REAL NOT NULL,
    PRIMARY KEY(artifact,digest,reference,reason),
    FOREIGN KEY(artifact,digest) REFERENCES memory_migration_sources(artifact,digest)
);
CREATE INDEX IF NOT EXISTS idx_event_edges_outgoing
    ON event_edges(uid, char_id, from_event_id, edge_id);
CREATE INDEX IF NOT EXISTS idx_event_edges_incoming
    ON event_edges(uid, char_id, to_event_id, edge_id);
CREATE INDEX IF NOT EXISTS idx_event_edge_proposals_scope ON event_edge_proposals(uid, char_id, realm, created_at);
CREATE INDEX IF NOT EXISTS idx_event_edge_proposer_runs_scope ON event_edge_proposer_runs(uid, char_id, realm, created_at);
CREATE INDEX IF NOT EXISTS idx_event_edge_proposer_runs_day ON event_edge_proposer_runs(uid, char_id, realm, day_key);
"""


def _path(scope: MemoryScope) -> Path:
    if scope.domain != "reality":
        raise ValueError("event store requires a reality scope")
    return resolve_path(scope, "event_store")








def _observe_append(result: AppendResult, scope: object) -> AppendResult:
    """Update redacted, process-local write health counters."""
    char_id = str(getattr(scope, "character_id", "") or "unknown")
    realm = str(getattr(scope, "domain", "") or "unknown")

    def update(bucket: dict[str, Any]) -> None:
        bucket["attempted"] = int(bucket.get("attempted", 0)) + 1
        if result.inserted:
            bucket["written"] = int(bucket.get("written", 0)) + 1
        elif result.ok:
            bucket["duplicates"] = int(bucket.get("duplicates", 0)) + 1
        else:
            bucket["failed"] = int(bucket.get("failed", 0)) + 1

    with _OBSERVABILITY_LOCK:
        update(_OBSERVABILITY)
        for group, key in (("by_character", char_id), ("by_realm", realm)):
            buckets = _OBSERVABILITY[group]
            update(buckets.setdefault(key, {}))
    return result


def observability_snapshot() -> dict[str, Any]:
    """Return a read-only, content-free projection of ledger write health."""
    from core.memory.source_policy import observability_snapshot as source_policy_snapshot

    with _OBSERVABILITY_LOCK:
        attempted = int(_OBSERVABILITY["attempted"])
        successful = int(_OBSERVABILITY["written"]) + int(_OBSERVABILITY["duplicates"])
        return {
            "scope": "process",
            "attempted": attempted,
            "written": int(_OBSERVABILITY["written"]),
            "duplicates": int(_OBSERVABILITY["duplicates"]),
            "failed": int(_OBSERVABILITY["failed"]),
            "success_rate": successful / attempted if attempted else None,
            "by_character": {key: dict(value) for key, value in _OBSERVABILITY["by_character"].items()},
            "by_realm": {key: dict(value) for key, value in _OBSERVABILITY["by_realm"].items()},
            "hot_path": {
                **dict(_HOT_PATH_OBSERVABILITY),
                "busy_timeout_ms": REALTIME_BUSY_TIMEOUT_MS,
                "append_ms_average": round(
                    _HOT_PATH_OBSERVABILITY["append_ms_total"] / attempted, 3
                ) if attempted else None,
                "edge_ms_average": round(
                    _HOT_PATH_OBSERVABILITY["edge_ms_total"] / attempted, 3
                ) if attempted else None,
            },
            "source_policy": source_policy_snapshot(),
            "startup_initialization": dict(_STARTUP_INITIALIZATION),
        }


def _reset_observability_for_tests() -> None:
    with _OBSERVABILITY_LOCK:
        for key in ("attempted", "written", "duplicates", "failed"):
            _OBSERVABILITY[key] = 0
        _OBSERVABILITY["by_character"] = {}
        _OBSERVABILITY["by_realm"] = {}
    with _OBSERVABILITY_LOCK:
        for key in _EDGE_OBSERVABILITY:
            _EDGE_OBSERVABILITY[key] = 0
        for key in _PROPOSER_SOURCE_OBSERVABILITY:
            _PROPOSER_SOURCE_OBSERVABILITY[key] = 0
        for key in _HOT_PATH_OBSERVABILITY:
            _HOT_PATH_OBSERVABILITY[key] = 0
        _STARTUP_INITIALIZATION.update({
            "status": "not_run", "discovered": 0, "healthy": 0,
            "upgraded": 0, "failed": 0, "error_codes": {},
        })
































































# Focused implementations are rebound to this namespace so facade monkeypatches
# remain effective; classes and mutable state above remain the canonical objects.
from core.facade_compat import bind_module_functions as _bind_module_functions
from core.memory import event_store_schema as _event_store_schema
from core.memory import event_store_write as _event_store_write
from core.memory import event_store_edges as _event_store_edges
from core.memory import event_store_queries as _event_store_queries
_bind_module_functions(globals(), _event_store_schema, _event_store_write, _event_store_edges, _event_store_queries)
del _bind_module_functions, _event_store_schema, _event_store_write, _event_store_edges, _event_store_queries

# Short aliases keep the adapter small while retaining one public write path.
append = append_event
get_schema_status = schema_status
