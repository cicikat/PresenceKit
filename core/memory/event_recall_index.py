"""Persistent rebuildable lexical projection maintained with ledger writes.

Queries never tokenize the corpus or write. Canonical SQL fences precede LIMIT.
"""
from core.text_match import ngram_tokens


def _terms(body):
    return ' ' + ' '.join(sorted(token.encode('utf-8').hex() for token in ngram_tokens(body))) + ' '


def prepare(connection):
    """One-time maintenance before admission; restarts drain only dirty rows."""
    existed = connection.execute("SELECT 1 FROM sqlite_master WHERE name='event_recall_fts'").fetchone()
    connection.executescript("""
        CREATE VIRTUAL TABLE IF NOT EXISTS event_recall_fts USING fts5(terms);
        CREATE VIRTUAL TABLE IF NOT EXISTS event_recall_terms USING fts5vocab(event_recall_fts,'instance');
        CREATE TABLE IF NOT EXISTS event_recall_dirty(event_rowid INTEGER PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS event_recall_meta(key TEXT PRIMARY KEY,value INTEGER NOT NULL);
        CREATE TRIGGER IF NOT EXISTS event_recall_insert AFTER INSERT ON events BEGIN
            INSERT OR IGNORE INTO event_recall_dirty VALUES(new.rowid);
        END;
        CREATE TRIGGER IF NOT EXISTS event_recall_update AFTER UPDATE OF memory_text,visible_text,redaction_state ON events BEGIN
            INSERT OR IGNORE INTO event_recall_dirty VALUES(new.rowid);
        END;
        CREATE TRIGGER IF NOT EXISTS event_recall_delete AFTER DELETE ON events BEGIN
            INSERT OR IGNORE INTO event_recall_dirty VALUES(old.rowid);
        END;
    """)
    if not existed:
        connection.execute('INSERT OR IGNORE INTO event_recall_dirty SELECT rowid FROM events')
    if not connection.execute("SELECT 1 FROM event_recall_meta WHERE key='documents'").fetchone():
        count=connection.execute('SELECT count(*) FROM event_recall_fts').fetchone()[0]
        connection.execute("INSERT INTO event_recall_meta VALUES('documents',?)",(count,))
    sync(connection)


def append_projection(connection, rowid, record):
    """Fresh immutable insert: no corpus scan, schema probe or point reread."""
    if record.redaction_state!='tombstoned':
        connection.execute('INSERT INTO event_recall_fts(rowid,terms) VALUES(?,?)',
                           (rowid,_terms(record.memory_text or record.visible_text or '')))
        connection.execute("UPDATE event_recall_meta SET value=value+1 WHERE key='documents'")
    connection.execute('DELETE FROM event_recall_dirty WHERE event_rowid=?',(rowid,))


def sync(connection):
    """Run inside the evidence writer's transaction, including formal restore."""
    if not connection.execute("SELECT 1 FROM sqlite_master WHERE name='event_recall_dirty'").fetchone():
        return
    while True:
        pending = connection.execute('SELECT event_rowid FROM event_recall_dirty LIMIT 128').fetchall()
        if not pending:
            return
        for (rowid,) in pending:
            before=bool(connection.execute('SELECT rowid FROM event_recall_fts WHERE rowid=?',(rowid,)).fetchone())
            connection.execute('DELETE FROM event_recall_fts WHERE rowid=?', (rowid,))
            row = connection.execute("SELECT COALESCE(NULLIF(memory_text,''),visible_text,''),redaction_state FROM events WHERE rowid=?", (rowid,)).fetchone()
            if row and row[1] != 'tombstoned':
                connection.execute('INSERT INTO event_recall_fts(rowid,terms) VALUES(?,?)', (rowid, _terms(row[0])))
            connection.execute("UPDATE event_recall_meta SET value=value+? WHERE key='documents'",
                               (int(bool(row and row[1]!='tombstoned'))-int(before),))
            connection.execute('DELETE FROM event_recall_dirty WHERE event_rowid=?', (rowid,))
