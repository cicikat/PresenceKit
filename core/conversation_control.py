"""Durable, scoped Reality execution metadata. Never an LLM or memory store.

SQLite transactions arbitrate stop versus commit; no conversation lock is held
by the control API. A boot identity makes orphaned work explicitly interrupted.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
import asyncio
import hashlib
import json
import sqlite3
import time
from uuid import uuid4

from core.memory.scope import MemoryScope
from core.sandbox import get_paths

_BOOT = uuid4().hex
ACTIVE = frozenset({'queued', 'running', 'stop_requested', 'committing'})
TERMINAL = frozenset({'completed', 'stopped', 'failed', 'interrupted'})
# History-affecting mutations (chat-ordering work order, Phase A): only these
# may advance ``history_revision``. Plain execution-state flow
# (queued/running/committing) must never signal a history rebuild.
HISTORY_KINDS = frozenset({'turn_deleted', 'turn_restored', 'turn_committed', 'turn_stopped', 'turn_pending'})
_HISTORY_EXECUTION_STATES = frozenset({'completed', 'stopped'})


def is_history_mutation(kind: str, payload: dict | None = None) -> bool:
    """True when a mutation changes the visible history list."""
    if kind in HISTORY_KINDS:
        return True
    if kind == 'execution_state':
        return (payload or {}).get('state') in _HISTORY_EXECUTION_STATES
    return False


def _history_revision(db) -> int:
    """Count of history-affecting mutations; the ``history_revision`` cursor.

    Reads the persisted ``is_history`` flag (computed once at insert time,
    backfilled by the connection migration for pre-column rows) instead of
    scanning and json-decoding every mutation payload on each 2s poll.
    """
    return db.execute('SELECT COUNT(*) FROM mutations WHERE is_history=1').fetchone()[0]


def _last_mutation_kind(db, after: int) -> str:
    row = db.execute('SELECT kind FROM mutations WHERE revision>? ORDER BY revision DESC LIMIT 1', (after,)).fetchone()
    return row['kind'] if row else ''
CURRENT: ContextVar[tuple[MemoryScope, str] | None] = ContextVar('conversation_execution', default=None)


class ControlError(ValueError):
    def __init__(self, code: str, status: int = 409):
        super().__init__(code)
        self.code, self.status = code, status


def _path(scope: MemoryScope):
    if scope.domain != 'reality' or not scope.uid or not scope.character_id:
        raise ControlError('invalid_conversation_scope', 422)
    return get_paths().conversation_control(scope.uid, char_id=scope.character_id)


@contextmanager
def connection(scope: MemoryScope):
    path = _path(scope)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=2)
    db.row_factory = sqlite3.Row
    try:
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('''CREATE TABLE IF NOT EXISTS executions (
            execution_id TEXT PRIMARY KEY, credential TEXT NOT NULL,
            request_id TEXT NOT NULL, digest TEXT NOT NULL, state TEXT NOT NULL,
            boot TEXT NOT NULL, turn_id TEXT NOT NULL DEFAULT '',
            created_at REAL NOT NULL, updated_at REAL NOT NULL,
            UNIQUE(credential, request_id))''')
        db.execute('''CREATE TABLE IF NOT EXISTS mutations (
            revision INTEGER PRIMARY KEY AUTOINCREMENT,
            mutation_id TEXT NOT NULL UNIQUE, kind TEXT NOT NULL,
            payload TEXT NOT NULL, created_at REAL NOT NULL)''')
        # is_history migration: stores is_history_mutation() at write time
        # so _history_revision is an indexed count, not a per-poll full
        # scan + json.loads of every payload. One-time backfill for rows
        # written before the column existed; runs only when it is missing.
        if 'is_history' not in {row[1] for row in db.execute('PRAGMA table_info(mutations)')}:
            db.execute('ALTER TABLE mutations ADD COLUMN is_history INTEGER NOT NULL DEFAULT 0')
            for row in db.execute('SELECT revision,kind,payload FROM mutations').fetchall():
                db.execute('UPDATE mutations SET is_history=? WHERE revision=?',
                           (1 if is_history_mutation(row['kind'], json.loads(row['payload'])) else 0,
                            row['revision']))
        # Durable tool-display index (Phase B): unlike the bounded 30-entry
        # Prompt action trace, display rows are never ring-evicted, so a
        # day's tool chains cannot vanish from /chat-log after 30 more calls.
        db.execute('''CREATE TABLE IF NOT EXISTS tool_display (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id TEXT NOT NULL UNIQUE, chain_id TEXT NOT NULL DEFAULT '',
            turn_id TEXT NOT NULL DEFAULT '', request_id TEXT NOT NULL DEFAULT '',
            char_id TEXT NOT NULL DEFAULT '', origin TEXT NOT NULL DEFAULT '',
            tool_name TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT '',
            summary TEXT NOT NULL DEFAULT '',
            ts REAL NOT NULL DEFAULT 0)''')
        # summary migration: optional one-line, model-supplied description
        # of what a tool call was for; rows written before it existed keep ''.
        if 'summary' not in {row[1] for row in db.execute('PRAGMA table_info(tool_display)')}:
            db.execute("ALTER TABLE tool_display ADD COLUMN summary TEXT NOT NULL DEFAULT ''")
        db.execute('PRAGMA user_version=1')
        initial_revision=db.execute('SELECT COALESCE(MAX(revision),0) FROM mutations').fetchone()[0]
        # A runtime owns one private-state directory. Foreign boots are never
        # resumed or re-executed from retained metadata.
        orphaned = db.execute("SELECT execution_id FROM executions WHERE boot!=? AND state IN ('queued','running','stop_requested','committing')", (_BOOT,)).fetchall()
        for row in orphaned:
            db.execute("UPDATE executions SET state='interrupted',updated_at=? WHERE execution_id=?", (time.time(), row['execution_id']))
            _mutation(db, 'execution_state', {'execution_id': row['execution_id'], 'state': 'interrupted'})
        db.commit()
        yield db
        db.commit()
        revision=db.execute('SELECT COALESCE(MAX(revision),0) FROM mutations').fetchone()[0]
        if revision>initial_revision:
            history_revision=_history_revision(db)
            kind=_last_mutation_kind(db, initial_revision)
            try:
                asyncio.get_running_loop().create_task(_notify(scope,revision,history_revision=history_revision,kind=kind))
            except RuntimeError:
                pass  # Sync readers recover through the durable state snapshot.

    except sqlite3.Error as exc:
        db.rollback()
        raise ControlError('conversation_store_unavailable', 503) from exc
    finally:
        db.close()


def credential_id(label: str) -> str:
    return hashlib.sha256(label.encode()).hexdigest()


def _mutation(db, kind: str, payload: dict) -> int:
    cur = db.execute('INSERT INTO mutations(mutation_id,kind,payload,created_at,is_history) VALUES(?,?,?,?,?)',
                     (uuid4().hex, kind, json.dumps(payload, ensure_ascii=False), time.time(),
                      1 if is_history_mutation(kind, payload) else 0))
    return cur.lastrowid


def projection(row) -> dict:
    result = {k: row[k] for k in ('execution_id', 'request_id', 'state', 'turn_id', 'created_at', 'updated_at')}
    if row['turn_id'] == 'query_' + row['execution_id']:
        result['background'] = True
    return result


def admit(scope: MemoryScope, *, label: str, request_id: str, digest: str) -> dict:
    """Persist before any model/tool work; repeat IDs cannot execute twice."""
    credential = credential_id(label)
    with connection(scope) as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT * FROM executions WHERE credential=? AND request_id=?', (credential, request_id)).fetchone()
        if row:
            if row['digest'] and row['digest'] != digest:
                raise ControlError('request_payload_conflict')
            if not row['digest']:
                db.execute('UPDATE executions SET digest=? WHERE execution_id=?', (digest, row['execution_id']))
            return projection(row)
        count = db.execute("SELECT COUNT(*) FROM executions WHERE state IN ('queued','running','stop_requested','committing')").fetchone()[0]
        if count >= 128:
            raise ControlError('conversation_execution_capacity', 429)
        now = time.time()
        execution_id = uuid4().hex
        db.execute('INSERT INTO executions(execution_id,credential,request_id,digest,state,boot,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)',
                   (execution_id, credential, request_id, digest, 'queued', _BOOT, now, now))
        _mutation(db, 'execution_state', {'execution_id': execution_id, 'request_id': request_id, 'state': 'queued'})
        return projection(db.execute('SELECT * FROM executions WHERE execution_id=?', (execution_id,)).fetchone())


def transition(scope: MemoryScope, execution_id: str, state: str, *, turn_id: str = '',
               retain_input: bool = False) -> dict:
    allowed = {'running': {'queued'}, 'committing': {'running'},
               'completed': {'committing'}, 'stop_requested': {'queued', 'running'},
               'stopped': {'queued', 'running', 'stop_requested'}, 'failed': {'queued', 'running', 'committing'}}
    if state not in allowed:
        raise ControlError('invalid_execution_transition')
    with connection(scope) as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT * FROM executions WHERE execution_id=?', (execution_id,)).fetchone()
        if not row:
            raise ControlError('execution_not_found', 404)
        if row['state'] != state:
            if row['state'] not in allowed[state]:
                raise ControlError('execution_state_conflict')
            db.execute('UPDATE executions SET state=?,turn_id=?,updated_at=? WHERE execution_id=?',
                       (state, turn_id or row['turn_id'], time.time(), execution_id))
            if state == 'completed' and not retain_input and row['turn_id'] == 'query_' + execution_id:
                db.execute('DELETE FROM stopped_turns WHERE execution_id=?', (execution_id,))
            _mutation(db, 'execution_state', {'execution_id': execution_id, 'request_id': row['request_id'], 'turn_id': turn_id or row['turn_id'], 'state': state})
        return projection(db.execute('SELECT * FROM executions WHERE execution_id=?', (execution_id,)).fetchone())


def lookup(scope: MemoryScope, *, label: str, request_id: str) -> dict:
    with connection(scope) as db:
        row = db.execute('SELECT * FROM executions WHERE credential=? AND request_id=?', (credential_id(label), request_id)).fetchone()
        return projection(row) if row else {'request_id': request_id, 'state': 'unknown'}


def active(scope: MemoryScope) -> list[dict]:
    with connection(scope) as db:
        rows = db.execute("SELECT * FROM executions WHERE state IN ('queued','running','stop_requested','committing') ORDER BY created_at LIMIT 128").fetchall()
        return [projection(row) for row in rows]


def mutations(scope: MemoryScope, *, after: int = 0, limit: int = 100) -> dict:
    with connection(scope) as db:
        rows = db.execute('SELECT * FROM mutations WHERE revision>? ORDER BY revision LIMIT ?', (after, min(max(limit, 1), 200))).fetchall()
        return {'mutations': [{'revision': row['revision'], 'mutation_id': row['mutation_id'], 'kind': row['kind'],
                               'history': bool(row['is_history']),
                               **json.loads(row['payload'])} for row in rows],
                'cursor': rows[-1]['revision'] if rows else after,
                'history_revision': _history_revision(db),
                'has_more': bool(rows and db.execute('SELECT 1 FROM mutations WHERE revision>? LIMIT 1', (rows[-1]['revision'],)).fetchone())}


async def _notify(scope,revision,history_revision=None,kind=''):
    """Body-free hint only; clients always re-read authoritative scoped state."""
    try:
        from core.mobile_realtime import publish
        from channels.desktop_ws import _send_json
        if history_revision is None:
            with connection(scope) as db:
                history_revision = _history_revision(db)
        publish({'user_id':scope.uid,'char_id':scope.character_id,'domain':'reality',
                 '_conversation_control':True,'revision':revision,
                 'history_revision':history_revision,'kind':kind})
        await _send_json({'type':'conversation_changed','char_id':scope.character_id,
                          'domain':'reality','revision':revision,
                          'history_revision':history_revision,'kind':kind})
    except Exception:
        pass  # The independent durable cursor and state recover dropped hints.


def turn_request_map(scope) -> dict:
    """Authoritative turn_id -> request_id projection for /chat-log.

    Desktop requests never pass through ``session_scope``, so their link only
    exists here: in ``executions`` once a turn completes/stops, plus the
    durable ``turn_request_links`` written by conversation recovery.
    """
    with connection(scope) as db:
        tables={row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        mapping={row['turn_id']: row['request_id'] for row in
                 db.execute("SELECT turn_id,request_id FROM executions WHERE turn_id!='' ORDER BY updated_at")}
        if 'turn_request_links' in tables:
            for row in db.execute('SELECT turn_id,request_id FROM turn_request_links'):
                mapping.setdefault(row['turn_id'], row['request_id'])
        return mapping


def record_tool_display(scope, event: dict) -> None:
    """Upsert one durable tool-display row (never ring-evicted)."""
    if not event.get('event_id'):
        return
    with connection(scope) as db:
        db.execute('''INSERT INTO tool_display(event_id,chain_id,turn_id,request_id,char_id,origin,tool_name,status,summary,ts)
            VALUES(?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(event_id) DO UPDATE SET
              chain_id=excluded.chain_id,
              turn_id=CASE WHEN excluded.turn_id!='' THEN excluded.turn_id ELSE tool_display.turn_id END,
              request_id=CASE WHEN excluded.request_id!='' THEN excluded.request_id ELSE tool_display.request_id END,
              summary=CASE WHEN excluded.summary!='' THEN excluded.summary ELSE tool_display.summary END,
              status=excluded.status, ts=excluded.ts''',
            (str(event['event_id']), str(event.get('chain_id') or ''), str(event.get('turn_id') or ''),
             str(event.get('request_id') or ''), str(event.get('char_id') or ''),
             str(event.get('origin') or ''), str(event.get('tool_name') or ''),
             str(event.get('status') or ''), str(event.get('summary') or ''),
             float(event.get('ts') or 0)))


def link_tool_displays(scope, event_ids, turn_id: str, request_id: str = '') -> None:
    ids = [str(item) for item in (event_ids or []) if item]
    if not ids or not turn_id:
        return
    with connection(scope) as db:
        marks = ','.join('?' * len(ids))
        db.execute(f"UPDATE tool_display SET turn_id=?, request_id=CASE WHEN ?!='' THEN ? ELSE request_id END WHERE event_id IN ({marks})",
                   (turn_id, request_id, request_id, *ids))


def tool_displays(scope) -> list[dict]:
    """All durable tool-display rows for the scope, in execution order."""
    with connection(scope) as db:
        rows = db.execute('SELECT * FROM tool_display ORDER BY seq').fetchall()
        return [{'type': 'tool_activity', 'event_id': row['event_id'], 'chain_id': row['chain_id'],
                 'turn_id': row['turn_id'], 'request_id': row['request_id'], 'char_id': row['char_id'],
                 'origin': row['origin'], 'tool_name': row['tool_name'], 'status': row['status'],
                 'summary': row['summary'], 'ts': row['ts'], 'seq': row['seq'],
                 'source': 'reality'} for row in rows]


def snapshot(scope):
    with connection(scope) as db:
        db.execute('BEGIN')
        revision=db.execute('SELECT COALESCE(MAX(revision),0) FROM mutations').fetchone()[0]
        history_revision=_history_revision(db)
        active_rows=db.execute("SELECT * FROM executions WHERE state IN ('queued','running','stop_requested','committing') ORDER BY created_at LIMIT 128").fetchall()
        tables={row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        visibility=[dict(row) for row in db.execute('SELECT turn_id,hidden,revision FROM visibility')] if 'visibility' in tables else []
        withdrawn=[row[0] for row in db.execute('SELECT e.request_id FROM executions e JOIN visibility v ON v.turn_id=e.turn_id WHERE v.hidden=1')] if 'visibility' in tables else []
        if 'turn_request_links' in tables:
            withdrawn=sorted(set(withdrawn)|{row[0] for row in db.execute('SELECT r.request_id FROM turn_request_links r JOIN visibility v ON v.turn_id=r.turn_id WHERE v.hidden=1')})
        terminal=db.execute("SELECT * FROM executions WHERE state IN ('stopped','interrupted') ORDER BY updated_at DESC LIMIT 128").fetchall()
        # An unwritten reply is not a successful delivery receipt.
        durable = (" AND NOT EXISTS (SELECT 1 FROM stopped_turns s WHERE s.execution_id=executions.execution_id)"
                   if 'stopped_turns' in tables else '')
        results=db.execute("SELECT * FROM executions WHERE state='failed' OR (state='completed'" + durable +
                           ") ORDER BY updated_at DESC LIMIT 128").fetchall()
        return {'revision':revision,'history_revision':history_revision,'executions':[projection(row) for row in active_rows],
                'recent_results':[projection(row) for row in results], 'visibility':visibility,
                'recent_terminal':[projection(row) for row in terminal],'withdrawn_requests':withdrawn}
