"""
core/memory/vector_store.py
===========================
Per-user sqlite-vec semantic projection. Event Store owns Reality evidence;
derived narratives need its complete visible lineage. This index is rebuildable.
Auxiliary upserts log failures; evidence reads and explicit rebuilds expose
dependency failures to their owner.
"""
from __future__ import annotations

import asyncio
import functools
import logging
import struct
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# 向量库本就低频，单 worker 把所有 sqlite IO 串行化即可：既避免默认线程池多路并发
# 写同一 db 文件撞 "database is locked"，又不必额外上 WAL / busy_timeout。
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="vector_store")

# E1-03: last recall outcome, so callers/Agent-visible status can tell a
# normal no_match from a recall_failed instead of both looking like [].
# Metadata only (status + code) — never query text or memory content.
_last_recall_status: dict = {"status": "unknown", "code": ""}


def last_recall_status() -> dict:
    return dict(_last_recall_status)


def _set_recall_status(status: str, code: str = "") -> None:
    _last_recall_status.update({"status": status, "code": code})
_EVIDENCE_METADATA = OrderedDict()
_METADATA_LOCK = threading.RLock()


def _evidence_metadata(path, db):
    """Bounded key metadata only; embeddings and canonical admission are never cached."""
    resolved=path.resolve()
    def signature():
        files=[resolved,resolved.with_name(resolved.name+'-wal')]
        return tuple((row.st_ino,row.st_size,row.st_mtime_ns,row.st_ctime_ns) if
            (row:=file.stat()) else None for file in files if file.exists())
    stamp=signature();key=str(resolved)
    with _METADATA_LOCK:
        found=_EVIDENCE_METADATA.get(key)
        if found is not None and found[0]==stamp:
            _EVIDENCE_METADATA.move_to_end(key)
            return found[1]
        metadata={rowid:(source,source_id) for rowid,source,source_id in
                  db.execute('SELECT rowid,source,source_id FROM vec_meta')}
        if stamp!=signature():
            raise ValueError('semantic_projection_changed')
        _EVIDENCE_METADATA[key]=(stamp,metadata)
        _EVIDENCE_METADATA.move_to_end(key)
        while len(_EVIDENCE_METADATA)>32:
            _EVIDENCE_METADATA.popitem(last=False)
        return metadata


def prepare_evidence_metadata() -> dict[str,int]:
    """Startup-owned existing-index key preparation; no corpus/vector read or write."""
    import sqlite3
    from core.sandbox import get_paths
    from core.memory.scope import MemoryScope
    result={'prepared':0,'unavailable':0}
    root=get_paths().memory_char_root().parent
    for path in sorted(root.glob('*/*/vector_store.db'))[:32]:
        try:
            scope=MemoryScope.reality_scope(path.parent.name,path.parent.parent.name)
            if path.is_symlink() or _db_path(scope.uid,scope.character_id).resolve()!=path.resolve():
                continue
            with sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True) as db:
                _evidence_metadata(path,db)
            result['prepared']+=1
        except (ValueError,sqlite3.Error,OSError):
            result['unavailable']+=1
    return result


# ── internals ────────────────────────────────────────────────────────────────

def _configured_dim() -> int:
    try:
        from core.config_loader import get_config
        return int(get_config().get("embedding", {}).get("dim", 1024))
    except Exception:
        return 1024


def _db_path(uid: str, char_id: str) -> Path:
    from core.sandbox import get_paths, safe_user_id
    return get_paths().user_memory_root(safe_user_id(uid), char_id=char_id) / "vector_store.db"


def _pack(vec: list[float]) -> bytes:
    return struct.pack(f"{len(vec)}f", *vec)


def _open_db(uid: str, char_id: str):
    """Open sqlite connection with vec0 extension. Returns None (never raises) on failure."""
    import sqlite3
    try:
        import sqlite_vec
    except ImportError:
        logger.debug("[vector_store] sqlite_vec not installed; semantic recall disabled")
        return None

    path = _db_path(uid, char_id)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(str(path))
        db.enable_load_extension(True)
        sqlite_vec.load(db)
        db.enable_load_extension(False)
        return db
    except Exception as e:
        logger.warning("[vector_store] cannot open db uid=%s: %s", uid, e)
        return None


def _ensure_tables(db, dim: int, *, upgrade: bool = False) -> None:
    db.execute(
        """CREATE TABLE IF NOT EXISTS vec_meta (
            rowid    INTEGER PRIMARY KEY,
            source   TEXT,
            source_id TEXT,
            ts       REAL,
            text_preview TEXT
        )"""
    )
    existing=db.execute("SELECT sql FROM sqlite_master WHERE name='vec_items'").fetchone()
    if existing and 'PARTITION KEY' not in existing[0].upper():
        if not upgrade:
            raise ValueError('semantic_projection_upgrade_required')
        # One atomic derived-schema upgrade retains existing vector bytes and keys.
        # It runs only on an explicit writer/maintenance path, never on reads.
        with db:
            if not db.in_transaction:
                db.execute('BEGIN IMMEDIATE')
            db.execute('CREATE TEMP TABLE vector_upgrade(rowid INTEGER PRIMARY KEY,embedding BLOB,source TEXT)')
            sources=dict(db.execute("SELECT rowid,COALESCE(source,'') FROM vec_meta"))
            seen=set()
            def retained():
                for rowid,blob in db.execute('SELECT rowid,embedding FROM vec_items'):
                    if rowid in sources:
                        seen.add(rowid)
                        yield rowid,blob,sources[rowid]
            db.executemany('INSERT INTO vector_upgrade VALUES(?,?,?)',retained())
            if seen!=set(sources):
                raise ValueError('semantic_projection_incomplete')
            db.execute('DROP TABLE vec_items')
            db.execute(f'CREATE VIRTUAL TABLE vec_items USING vec0(embedding float[{dim}],source TEXT PARTITION KEY)')
            db.execute('INSERT INTO vec_items(rowid,embedding,source) SELECT rowid,embedding,source FROM vector_upgrade')
            db.execute('DROP TABLE vector_upgrade')
    else:
        db.execute(f'CREATE VIRTUAL TABLE IF NOT EXISTS vec_items USING vec0(embedding float[{dim}],source TEXT PARTITION KEY)')
    db.commit()


# ── public API ────────────────────────────────────────────────────────────────

async def _embed_projection(texts: list[str]) -> list[list[float]]:
    """Encode all long evidence using bounded UTF-8 chunks and the existing provider.

    Weighted dense pooling keeps one vector per actual source key. Chunk IDs
    never enter the ledger. Short inputs retain their original embedding.
    """
    import math
    from core.memory.embedding import embed
    chunks=[];groups=[]
    for text in texts:
        group=[];part=[];size=0
        for char in text:
            width=len(char.encode('utf-8'))
            if size+width>4096 and part:
                value=''.join(part);group.append((len(chunks),len(value)));chunks.append(value)
                part=[];size=0
            part.append(char);size+=width
        value=''.join(part);group.append((len(chunks),len(value)));chunks.append(value)
        groups.append(group)
    encoded=await embed(chunks)
    if len(encoded)!=len(chunks):
        raise RuntimeError('semantic_projection_count_mismatch')
    output=[]
    for group in groups:
        if len(group)==1:
            output.append(encoded[group[0][0]]);continue
        dimensions={len(encoded[index]) for index,_ in group}
        if len(dimensions)!=1:
            raise RuntimeError('semantic_projection_dimension_mismatch')
        vector=[sum(encoded[index][dimension]*weight for index,weight in group)
                for dimension in range(dimensions.pop())]
        norm=math.sqrt(sum(value*value for value in vector))
        if not norm:
            raise RuntimeError('semantic_projection_zero_norm')
        output.append([value/norm for value in vector])
    return output


async def upsert(
    uid: str,
    char_id: str,
    source: str,
    source_id: str,
    ts: float,
    text: str,
) -> None:
    """Embed text and store in the vector DB. Fail-open: log and return on any error."""
    from core.memory.embedding import EmbeddingUnavailable
    from core.conversation_recovery import blocked
    from core.memory.scope import MemoryScope
    if blocked(MemoryScope.reality_scope(str(uid), char_id), source_id):
        return

    dim = _configured_dim()
    try:
        vecs = await _embed_projection([text])
        vec = vecs[0]
    except EmbeddingUnavailable as e:
        logger.debug(
            "[vector_store] embedding unavailable, skip upsert source_id=%s: %s", source_id, e
        )
        return
    except Exception as e:
        logger.warning("[vector_store] embed error source_id=%s: %s", source_id, e)
        return

    if len(vec) != dim:
        logger.warning(
            "[vector_store] dim mismatch: got %d expected %d; skip upsert (check embedding.dim in config)",
            len(vec), dim,
        )
        return

    loop = asyncio.get_running_loop()
    await loop.run_in_executor(
        _executor,
        functools.partial(_upsert_sync, uid, char_id, source, source_id, ts, text, vec),
    )


from core.conversation_recovery import vector_write_guard


@vector_write_guard
def _upsert_sync(
    uid: str, char_id: str, source: str, source_id: str, ts: float, text: str, vec: list[float]
) -> None:
    """Blocking sqlite write. Runs inside the single-worker executor — never call directly
    from the event loop thread."""
    db = _open_db(uid, char_id)
    if db is None:
        return
    try:
        _ensure_tables(db, len(vec))
        row = db.execute(
            "SELECT rowid FROM vec_meta WHERE source=? AND source_id=?",
            (source, source_id),
        ).fetchone()
        blob = _pack(vec)
        if row:
            rowid = row[0]
            db.execute("DELETE FROM vec_items WHERE rowid=?", (rowid,))
            db.execute(
                "INSERT INTO vec_items(rowid, embedding,source) VALUES (?, ?,?)", (rowid, blob,source)
            )
            db.execute(
                "UPDATE vec_meta SET ts=?, text_preview=? WHERE rowid=?",
                (ts, text[:200], rowid),
            )
        else:
            cur = db.execute(
                "INSERT INTO vec_meta(source, source_id, ts, text_preview) VALUES (?, ?, ?, ?)",
                (source, source_id, ts, text[:200]),
            )
            rowid = cur.lastrowid
            db.execute(
                "INSERT INTO vec_items(rowid, embedding,source) VALUES (?, ?,?)", (rowid, blob,source)
            )
        db.commit()
        logger.debug(
            "[vector_store] upsert ok source=%s source_id=%s uid=%s", source, source_id, uid
        )
    except Exception as e:
        logger.warning(
            "[vector_store] db write error uid=%s source_id=%s: %s", uid, source_id, e
        )
    finally:
        db.close()


def query(
    uid: str,
    char_id: str,
    query_vec: list[float],
    k: int,
    *,
    sources: Optional[list[str]] = None,
    since_ts: Optional[float] = None,
) -> list[tuple[str, float, float]]:
    """
    Return top-k nearest neighbours as (source_id, distance, ts).
    Fail-open: return [] on any error.
    recency filter: pass since_ts to restrict results to ts >= since_ts.
    source filter: pass sources=['episodic'] to restrict by source kind.
    """
    dim = _configured_dim()
    if len(query_vec) != dim:
        logger.warning(
            "[vector_store] query dim mismatch: got %d expected %d", len(query_vec), dim
        )
        return []

    db = _open_db(uid, char_id)
    if db is None:
        return []
    try:
        _ensure_tables(db, dim)
        # Over-fetch to allow post-filter by source / since_ts.
        fetch_k = k * 4 if (sources or since_ts is not None) else k
        rows = db.execute(
            "SELECT vi.rowid, vi.distance"
            " FROM vec_items vi"
            " WHERE vi.embedding MATCH ? AND vi.k = ?",
            (_pack(query_vec), fetch_k),
        ).fetchall()

        if not rows:
            _set_recall_status("no_match")
            return []

        rowids = [r[0] for r in rows]
        dist_map = {r[0]: r[1] for r in rows}

        placeholders = ",".join("?" * len(rowids))
        meta_rows = db.execute(
            f"SELECT rowid, source, source_id, ts FROM vec_meta WHERE rowid IN ({placeholders})",
            rowids,
        ).fetchall()

        results: list[tuple[str, float, float]] = []
        for rowid, src, src_id, ts in meta_rows:
            from core.conversation_recovery import blocked
            from core.memory.scope import MemoryScope
            if blocked(MemoryScope.reality_scope(str(uid), char_id), src_id):
                continue
            if sources is not None and src not in sources:
                continue
            if since_ts is not None and ts < since_ts:
                continue
            results.append((src_id, dist_map[rowid], ts))

        results.sort(key=lambda x: x[1])
        return results[:k]
    except Exception as e:
        logger.warning("[vector_store] query error uid=%s: %s", uid, e)
        return []
    finally:
        db.close()


@contextmanager
def evidence_index(uid: str, char_id: str, query_vec: list[float]):
    """Rank only canonical-admitted keys, before K, using the existing index.

    Previews and aggregate log records are never evidence. No index is created
    on reads; missing/corrupt indexes are explicit dependency failures.
    """
    import json
    import sqlite3
    import sqlite_vec
    if len(query_vec) != _configured_dim():
        raise ValueError('semantic_dimension_mismatch')
    path = _db_path(uid, char_id)
    if not path.is_file():
        raise ValueError('semantic_index_missing')
    with sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA mmap_size=268435456')
        db.enable_load_extension(True)
        try:
            sqlite_vec.load(db)
        finally:
            db.enable_load_extension(False)
        metadata = _evidence_metadata(path,db)
        def rank(eligible_rowids, *, k):
            if not eligible_rowids:
                return []
            packed=_pack(query_vec);groups={};rows=[]
            for rowid in eligible_rowids:
                groups.setdefault(metadata[rowid][0],[]).append(rowid)
            # Physical source partitions avoid rereading raw chunks for the
            # narrative quota. Admission and the existing exact L2 are unchanged.
            for source,rowids in groups.items():
                rows.extend(db.execute(
                    'SELECT rowid,distance FROM vec_items WHERE embedding MATCH ? AND k=? AND source=? '
                    'AND rowid IN (SELECT value FROM json_each(?)) ORDER BY distance',
                    (packed, max(1, int(k)),source,json.dumps(rowids)),
                ).fetchall())
            rows=sorted(rows,key=lambda row:(row[1],row[0]))[:max(1,int(k))]
            return [(*metadata[rowid], float(distance)) for rowid, distance in rows]
        yield metadata, rank


def _prune_projection(uid: str, char_id: str, expected: set[tuple[str,str]]) -> None:
    """Called under the canonical snapshot lock, before external embedding work."""
    db=_open_db(uid,char_id)
    if db is None:
        raise RuntimeError('semantic_index_unavailable')
    try:
        _ensure_tables(db,_configured_dim(),upgrade=True)
        sample=db.execute('SELECT embedding FROM vec_items LIMIT 1').fetchone()
        if sample and len(sample[0])!=4*_configured_dim():
            raise ValueError('semantic_dimension_mismatch')
        for rowid,source,key in db.execute('SELECT rowid,source,source_id FROM vec_meta').fetchall():
            if source in {'event','event_log','episodic','life_event'} and (source,key) not in expected:
                db.execute('DELETE FROM vec_items WHERE rowid=?',(rowid,))
                db.execute('DELETE FROM vec_meta WHERE rowid=?',(rowid,))
        db.commit()
    finally:
        db.close()


async def rebuild(uid: str, char_id: str, *, only_missing: bool = False, progress=None) -> int:
    """Resumable canonical-backed projection through the existing batched provider.

    Only exact existing keys are reused. Unknown/withdrawn projections are
    pruned while the canonical snapshot is held; network work holds no ledger
    lock. Completed batches survive interruption and are checked before success.
    """
    from core.memory import event_query, episodic_memory
    from core.memory.scope import MemoryScope
    from core.memory.source_policy import role_source_allowed
    from core.config_loader import get_config
    scope=MemoryScope.reality_scope(str(uid),char_id)
    with event_query.read_session(scope):
        inventory=event_query.recall_inventory(scope)
        live={row['event_id'] for row in inventory}
        events=event_query.recall_events_by_id(scope,[row['event_id'] for row in inventory])
        turns={}
        for event in events:
            turns.setdefault(event['turn_id'],[]).append(event)
        memories=[memory for memory in episodic_memory._load_memories(uid,char_id=char_id)
            if isinstance(memory.get('source_event_ids'),list) and memory['source_event_ids'] and
            all(isinstance(event_id,str) and event_id in live for event_id in memory['source_event_ids']) and
            role_source_allowed(memory.get('source')) and not memory.get('invalidated') and
            not memory.get('unknown_time') and not memory.get('unknown_source') and
            memory.get('status','open') not in {'invalidated','forgotten','resolved','elapsed'} and
            memory.get('char_id',char_id)==char_id and str(memory.get('uid',uid))==str(uid)]
        records=[]
        for turn_id,rows in turns.items():
            rows.sort(key=lambda row:(row['occurred_at'],row['seq'],row['event_id']))
            text='\n'.join(str(row['memory_text'] or row['visible_text'] or '') for row in rows).strip()
            if text:
                records.append(('event_log',turn_id,max(row['occurred_at'] for row in rows),text))
        for memory in memories:
            text=(memory.get('narrative_summary') or memory.get('summary') or ' '.join(memory.get('raw_facts') or [])).strip()
            if text:
                records.append(('episodic',str(memory['id']),float(memory.get('timestamp') or 0),text))
        try:
            from core.memory import life_events as _le
            for item in _le.list_life_events(scope, limit=100):
                refs = item.get('evidence_refs') or []
                if refs and all(ref in live for ref in refs) and str(item.get('summary') or '').strip():
                    records.append(('life_event', str(item['event_id']), float(item.get('occurred_at') or 0), str(item['summary']).strip()))
        except Exception:
            pass
        expected={(source,key) for source,key,_ts,_text in records}
        existing=read_projection_keys(uid,char_id)
        retained_events={(source,key) for source,key in existing if source=='event' and key in live}
        expected.update(retained_events)
        _prune_projection(uid,char_id,expected)
    remaining=[record for record in records if not only_missing or record[:2] not in existing]
    batch_size=max(1,min(100,int((get_config().get('embedding') or {}).get('batch_size') or 32)))
    completed=len(records)-len(remaining)
    if progress:
        progress({'completed':completed,'total':len(records),'reused':completed})
    for offset in range(0,len(remaining),batch_size):
        batch=remaining[offset:offset+batch_size]
        vectors=await _embed_projection([record[3] for record in batch])
        if len(vectors)!=len(batch) or any(len(vector)!=_configured_dim() for vector in vectors):
            raise RuntimeError('semantic_projection_dimension_or_count_mismatch')
        loop=asyncio.get_running_loop()
        await asyncio.gather(*(loop.run_in_executor(_executor,functools.partial(_upsert_sync,
            uid,char_id,*record,vector)) for record,vector in zip(batch,vectors)))
        actual=read_projection_keys(uid,char_id)
        if not {record[:2] for record in batch}.issubset(actual):
            raise RuntimeError('semantic_projection_incomplete')
        completed+=len(batch)
        if progress:
            progress({'completed':completed,'total':len(records),'reused':len(records)-len(remaining)})
    if not expected.issubset(read_projection_keys(uid,char_id)):
        raise RuntimeError('semantic_projection_incomplete')
    return len(records)


async def index_turn(uid: str, char_id: str, turn_id: str) -> None:
    """Incremental semantic projection reads the committed ledger, never caller prose."""
    from core.memory import event_query
    from core.memory.scope import MemoryScope
    scope=MemoryScope.reality_scope(str(uid),char_id)
    rows=await asyncio.to_thread(event_query.recall_turn_events,scope,turn_id)
    if not rows:
        return
    text='\n'.join(str(row['memory_text'] or row['visible_text'] or '') for row in rows).strip()
    if text:
        await upsert(uid,char_id,'event_log',turn_id,max(row['occurred_at'] for row in rows),text)


def query_with_preview(
    uid: str,
    char_id: str,
    query_vec: list[float],
    k: int,
    *,
    sources: Optional[list[str]] = None,
) -> list[tuple[str, str, float]]:
    """
    Return top-k nearest neighbours as (source_id, text_preview, distance).
    Useful for web recall where display text is needed alongside the URL.
    Fail-open: return [] on any error.
    source filter: pass sources=['web'] to restrict by source kind.
    """
    dim = _configured_dim()
    if len(query_vec) != dim:
        logger.warning(
            "[vector_store] query_with_preview dim mismatch: got %d expected %d", len(query_vec), dim
        )
        _set_recall_status("recall_failed", "memory.query_invalid")
        return []

    db = _open_db(uid, char_id)
    if db is None:
        _set_recall_status("recall_failed", "memory.recall_failed")
        return []
    try:
        _ensure_tables(db, dim)
        fetch_k = k * 4 if sources else k
        rows = db.execute(
            "SELECT vi.rowid, vi.distance"
            " FROM vec_items vi"
            " WHERE vi.embedding MATCH ? AND vi.k = ?",
            (_pack(query_vec), fetch_k),
        ).fetchall()

        if not rows:
            _set_recall_status("no_match")
            return []

        rowids = [r[0] for r in rows]
        dist_map = {r[0]: r[1] for r in rows}

        placeholders = ",".join("?" * len(rowids))
        meta_rows = db.execute(
            f"SELECT rowid, source, source_id, text_preview"
            f" FROM vec_meta WHERE rowid IN ({placeholders})",
            rowids,
        ).fetchall()

        results: list[tuple[str, str, float]] = []
        for rowid, src, src_id, preview in meta_rows:
            from core.conversation_recovery import blocked
            from core.memory.scope import MemoryScope
            if blocked(MemoryScope.reality_scope(str(uid), char_id), src_id):
                continue
            if sources is not None and src not in sources:
                continue
            results.append((src_id, preview or "", dist_map[rowid]))

        results.sort(key=lambda x: x[2])
        _set_recall_status("ok")
        return results[:k]
    except Exception as e:
        from core.errors.faults import classify_recall_error
        _set_recall_status(
            "recall_failed",
            classify_recall_error(e, operation="vector.query_with_preview").code,
        )
        logger.warning("[vector_store] query_with_preview error uid=%s: %s", uid, e)
        return []
    finally:
        db.close()


def delete(uid: str, char_id: str, source: str, source_id: str) -> bool:
    """Delete a single vector entry by (source, source_id). Fail-open: returns False on error."""
    db = _open_db(uid, char_id)
    if db is None:
        return False
    try:
        _ensure_tables(db, _configured_dim())
        row = db.execute(
            "SELECT rowid FROM vec_meta WHERE source=? AND source_id=?",
            (source, source_id),
        ).fetchone()
        if row is None:
            return False
        rowid = row[0]
        db.execute("DELETE FROM vec_items WHERE rowid=?", (rowid,))
        db.execute("DELETE FROM vec_meta WHERE rowid=?", (rowid,))
        db.commit()
        logger.debug(
            "[vector_store] delete ok source=%s source_id=%s uid=%s", source, source_id, uid
        )
        return True
    except Exception as e:
        logger.warning(
            "[vector_store] delete error uid=%s source_id=%s: %s", uid, source_id, e
        )
        return False
    finally:
        db.close()


def stats(uid: str, char_id: str) -> dict:
    """向量库概览：总条数 + 按 source 分组计数。fail-open → 全 0。"""
    db = _open_db(uid, char_id)
    if db is None:
        return {"total": 0, "by_source": {}, "dim": _configured_dim()}
    try:
        _ensure_tables(db, _configured_dim())
        rows = db.execute(
            "SELECT source, COUNT(*) FROM vec_meta GROUP BY source"
        ).fetchall()
        by_source = {(r[0] or "unknown"): r[1] for r in rows}
        return {"total": sum(by_source.values()), "by_source": by_source, "dim": _configured_dim()}
    except Exception as e:
        logger.warning("[vector_store] stats error uid=%s: %s", uid, e)
        return {"total": 0, "by_source": {}, "dim": _configured_dim()}
    finally:
        db.close()


def list_entries(uid: str, char_id: str, *, source: str | None = None,
                 limit: int = 100, offset: int = 0) -> list[dict]:
    """浏览 vec_meta，按 ts 倒序（新→旧）。fail-open → []。"""
    db = _open_db(uid, char_id)
    if db is None:
        return []
    try:
        _ensure_tables(db, _configured_dim())
        if source:
            rows = db.execute(
                "SELECT rowid, source, source_id, ts, text_preview FROM vec_meta"
                " WHERE source = ? ORDER BY ts DESC LIMIT ? OFFSET ?",
                (source, limit, offset),
            ).fetchall()
        else:
            rows = db.execute(
                "SELECT rowid, source, source_id, ts, text_preview FROM vec_meta"
                " ORDER BY ts DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
        return [{"rowid": r[0], "source": r[1], "source_id": r[2],
                 "ts": r[3], "text_preview": r[4] or ""} for r in rows]
    except Exception as e:
        logger.warning("[vector_store] list_entries error uid=%s: %s", uid, e)
        return []
    finally:
        db.close()


def read_projection_keys(uid: str, char_id: str) -> set[tuple[str, str]]:
    """Read vector metadata without creating a database or loading sqlite-vec."""
    import sqlite3
    from contextlib import closing

    path = _db_path(uid, char_id)
    if not path.exists():
        return set()
    if path.with_name(path.name + "-wal").exists() and not path.with_name(path.name + "-shm").exists():
        # Don't manufacture a sidecar or ignore uncheckpointed rows in a dry run.
        raise RuntimeError("cannot inspect WAL without its existing shared-memory file")
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        return {(source, str(source_id)) for source, source_id in db.execute("SELECT source, source_id FROM vec_meta")}


# Async wrappers keep blocking sqlite access in the existing executor.
async def query_async(
    uid: str,
    char_id: str,
    query_vec: list[float],
    k: int,
    *,
    sources: Optional[list[str]] = None,
    since_ts: Optional[float] = None,
) -> list[tuple[str, float, float]]:
    """Async wrapper for query(): same fail-open contract, runs off the event loop thread."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(
        _executor,
        functools.partial(query, uid, char_id, query_vec, k, sources=sources, since_ts=since_ts),
    )


async def query_with_preview_async(
    uid: str,
    char_id: str,
    query_vec: list[float],
    k: int,
    *,
    sources: Optional[list[str]] = None,
) -> list[tuple[str, str, float]]:
    """Async wrapper for query_with_preview()."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(
        _executor,
        functools.partial(query_with_preview, uid, char_id, query_vec, k, sources=sources),
    )


async def delete_async(uid: str, char_id: str, source: str, source_id: str) -> bool:
    """Async wrapper for delete()."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_executor, delete, uid, char_id, source, source_id)


async def stats_async(uid: str, char_id: str) -> dict:
    """Async wrapper for stats()."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_executor, stats, uid, char_id)


async def list_entries_async(uid: str, char_id: str, *, source: str | None = None,
                              limit: int = 100, offset: int = 0) -> list[dict]:
    """Async wrapper for list_entries()."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(
        _executor,
        functools.partial(list_entries, uid, char_id, source=source, limit=limit, offset=offset),
    )


def dist_to_sim(dist: float) -> float:
    """Convert L2 distance to similarity ∈ (0, 1]. Smaller distance → larger similarity."""
    return 1.0 / (1.0 + dist)


def _recall_weights() -> tuple[float, float, float]:
    try:
        from core.config_loader import get_config
        w = get_config().get("recall", {}).get("weights", {})
        return (
            float(w.get("sem", 0.4)),
            float(w.get("kw", 0.3)),
            float(w.get("strength", 0.3)),
        )
    except Exception:
        return 0.4, 0.3, 0.3


def score_recall(
    semantic_sim: float,
    keyword_relevance: float,
    strength: float = 0.5,
    decay: float = 1.0,
) -> float:
    """
    Fused recall score: w_sem*semantic_sim + w_kw*keyword_relevance + w_str*(strength*decay).
    Weights from config recall.weights.{sem,kw,strength} (defaults 0.4/0.3/0.3).
    When embedding is unavailable, pass semantic_sim=0.0 — the w_sem term drops out
    and the formula degrades gracefully to keyword + strength (fail-open).
    """
    w_sem, w_kw, w_str = _recall_weights()
    return w_sem * semantic_sim + w_kw * keyword_relevance + w_str * (strength * decay)
