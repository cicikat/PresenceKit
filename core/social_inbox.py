"""Local external text receipts. No conversation queue, model or transport access."""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, field
from typing import Literal

from core.sandbox import get_paths


@dataclass(frozen=True)
class Room:
    character: str
    platform: str
    account: str
    place: str

    def __post_init__(self):
        if not all(isinstance(v, str) and v.strip() and len(v) <= 160 for v in vars(self).values()):
            raise ValueError("incomplete receipt scope")

    @property
    def key(self):
        return json.dumps([self.character, self.platform, self.account, self.place])


@dataclass(frozen=True)
class TextEvent:
    room: Room
    native_id: str
    sender: str | None
    text: str = field(repr=False)
    revision: int = 1
    name: str | None = None
    timestamp: float | None = None
    topic: str | None = None
    mentions: tuple[str, ...] = ()
    reply_to: str | None = None
    forwarded_author: str | None = None
    withdrawn: bool = False


@dataclass(frozen=True)
class Snapshot:
    room: Room
    upper: int
    unread: int


_SCHEMA = """
CREATE TABLE IF NOT EXISTS social_controls(room TEXT PRIMARY KEY, revision INTEGER,
        receiving INTEGER, simulation INTEGER, summaries INTEGER, hours INTEGER);
CREATE TABLE IF NOT EXISTS receipts(
 seq INTEGER PRIMARY KEY AUTOINCREMENT, room TEXT NOT NULL, mid TEXT NOT NULL,
 rev INTEGER NOT NULL, arrived REAL NOT NULL, meta TEXT, body TEXT,
 size INTEGER NOT NULL, cleared INTEGER NOT NULL DEFAULT 0, opened REAL,
 UNIQUE(room,mid,rev));
CREATE INDEX IF NOT EXISTS room_seq ON receipts(room,seq);
CREATE TABLE IF NOT EXISTS retired(room TEXT, mid TEXT, PRIMARY KEY(room,mid));
CREATE TABLE IF NOT EXISTS social_scenes(
 room TEXT, seq INTEGER PRIMARY KEY, version INTEGER, audience TEXT, kind TEXT, gist TEXT,
 thread TEXT, actors TEXT, refs TEXT, participated INTEGER, explicit INTEGER,
 expires REAL, previous INTEGER, archived INTEGER, removed INTEGER);
CREATE TABLE IF NOT EXISTS social_scene_sources(
 scene INTEGER REFERENCES social_scenes(seq) ON DELETE CASCADE, room TEXT, mid TEXT,
 source INTEGER, PRIMARY KEY(scene,source));
CREATE INDEX IF NOT EXISTS scene_source ON social_scene_sources(room,mid);
CREATE TABLE IF NOT EXISTS social_retention(room TEXT PRIMARY KEY, mode TEXT, diary INTEGER, share INTEGER);
CREATE TABLE IF NOT EXISTS social_moments(
 seq INTEGER PRIMARY KEY, room TEXT, version INTEGER, actor TEXT, at REAL, mode TEXT,
 gist TEXT, form TEXT, changes TEXT, mood TEXT, interest TEXT, diary INTEGER,
 shared INTEGER, permanent INTEGER);
CREATE INDEX IF NOT EXISTS moments_room ON social_moments(room,version,actor);
CREATE TABLE IF NOT EXISTS moment_sources(
 moment INTEGER REFERENCES social_moments(seq) ON DELETE CASCADE, room TEXT, mid TEXT,
 source INTEGER, PRIMARY KEY(moment,source));
CREATE INDEX IF NOT EXISTS moments_mid ON moment_sources(room,mid);
CREATE TABLE IF NOT EXISTS moment_actors(
 moment INTEGER REFERENCES social_moments(seq) ON DELETE CASCADE, actor TEXT,
 PRIMARY KEY(moment,actor));
CREATE TABLE IF NOT EXISTS social_responses(
 seq INTEGER PRIMARY KEY REFERENCES receipts(seq) ON DELETE CASCADE, body TEXT, at REAL);
CREATE TABLE IF NOT EXISTS watermark(room TEXT PRIMARY KEY, upper INTEGER NOT NULL);
"""


class Inbox:
    def __init__(self, character, *, clock=time.time, ttl=float("inf"), limit=float("inf"), capacity=float("inf")):
        self.character = character
        self.path = get_paths().social_store(char_id=character)
        self.clock, self.ttl, self.limit, self.capacity = clock, ttl, limit, capacity
        if min(ttl, limit, capacity) <= 0:
            raise ValueError("invalid inbox bounds")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript(_SCHEMA)

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA secure_delete=ON")
            db.execute("BEGIN IMMEDIATE")
            yield db

    def _scope(self, room):
        if room.character != self.character:
            raise ValueError("wrong character")
        return room.key

    @staticmethod
    def _invalidate_scenes(db, key, mid, *, expired=False):
        db.execute("""DELETE FROM social_moments WHERE (permanent=0 OR ?=0)
            AND seq IN (SELECT moment FROM moment_sources WHERE room=? AND mid=?)""",
            (int(expired), key, mid))
        db.execute("""DELETE FROM social_scenes WHERE (archived=0 OR ?=0)
            AND seq IN (SELECT scene FROM social_scene_sources WHERE room=? AND mid=?)""",
            (int(expired), key, mid))

    @staticmethod
    def _retire(db, key, mid, *, expired=False):
        Inbox._invalidate_scenes(db, key, mid, expired=expired)
        db.execute("INSERT OR IGNORE INTO retired VALUES(?,?)", (key, mid))
        db.execute("DELETE FROM receipts WHERE room=? AND mid=?", (key, mid))

    def retention(self, db, key):
        row = db.execute("SELECT hours FROM social_controls WHERE room=?", (key,)).fetchone()
        return min(self.ttl, row[0]*3600) if row and row[0] else self.ttl

    def _trim(self, db, key):
        ttl = self.retention(db, key)
        db.execute("DELETE FROM receipts WHERE room=? AND body IS NULL AND arrived<=?",
                   (key, self.clock()-ttl))
        for row in db.execute("SELECT DISTINCT mid FROM receipts WHERE room=? AND arrived<=?",
                              (key, self.clock()-ttl)).fetchall():
            self._retire(db, key, row[0], expired=True)
        if self.limit == self.capacity == float("inf"):
            return
        count, size = db.execute("SELECT count(*),coalesce(sum(size),0) FROM receipts WHERE room=?",
                                 (key,)).fetchone()
        while count > self.limit or size > self.capacity:
            first = db.execute("SELECT seq,mid,body IS NULL FROM receipts WHERE room=? ORDER BY seq LIMIT 1",
                               (key,)).fetchone()
            if first[2]:
                db.execute("DELETE FROM receipts WHERE seq=?", (first[0],))
                count -= 1
                continue
            mid = first[1]
            n, cost = db.execute("SELECT count(*),sum(size) FROM receipts WHERE room=? AND mid=?",
                                 (key, mid)).fetchone()
            self._retire(db, key, mid, expired=True)
            count -= n
            size -= cost

    def receive(self, event: TextEvent):
        with self.transaction() as db:
            return self._receive(db, event)

    def _receive(self, db, event: TextEvent):
        key, mid = self._scope(event.room), event.native_id
        if not isinstance(mid, str) or not mid.strip() or len(mid) > 256 or event.revision < 1:
            raise ValueError("invalid message key")
        self._trim(db, key)
        if event.withdrawn:
            self._retire(db, key, mid)
            return None
        if db.execute("SELECT 1 FROM retired WHERE room=? AND mid=?", (key, mid)).fetchone():
            return None
        old = db.execute("SELECT max(rev) FROM receipts WHERE room=? AND mid=?", (key, mid)).fetchone()[0]
        if old and old >= event.revision:
            return None
        if event.timestamp is not None and event.timestamp <= self.clock()-self.retention(db, key):
            self._retire(db, key, mid)
            return None
        data = asdict(event)
        del data["text"], data["room"]
        meta = json.dumps(data, ensure_ascii=False)
        cost = len(meta.encode()) + len(event.text.encode())
        if cost > self.capacity:
            self._retire(db, key, mid)
            return None
        if old:
            self._invalidate_scenes(db, key, mid)
            # Preserve revision and contact evidence, never expose stale text.
            db.execute("UPDATE receipts SET body=NULL,meta=NULL,size=0,cleared=1 WHERE room=? AND mid=?",
                       (key, mid))
        seq = db.execute("""INSERT INTO receipts(room,mid,rev,arrived,meta,body,size)
                            VALUES(?,?,?,?,?,?,?)""",
                         (key, mid, event.revision, self.clock(), meta, event.text, cost)).lastrowid
        self._trim(db, key)
        return seq if db.execute("SELECT 1 FROM receipts WHERE seq=?", (seq,)).fetchone() else None
    def snapshot(self, room):
        key = self._scope(room)
        with self.transaction() as db:
            self._trim(db, key)
            upper, unread = db.execute("""SELECT coalesce(max(seq),0),coalesce(sum(1-cleared),0)
                                         FROM receipts WHERE room=?""", (key,)).fetchone()
            return Snapshot(room, upper, unread)

    def notices(self, snap, *, unread_only=True):
        key = self._scope(snap.room)
        with self.transaction() as db:
            self._trim(db, key)
            rows = db.execute("""SELECT seq,arrived,meta,cleared FROM receipts
                WHERE room=? AND seq<=? AND meta IS NOT NULL AND cleared<=? ORDER BY seq""",
                              (key, snap.upper, int(not unread_only)))
            return [dict(json.loads(r["meta"]), seq=r["seq"], arrived=r["arrived"],
                         unread=not r["cleared"]) for r in rows]

    def clear(self, *snapshots, selected=None):
        if selected is not None and len(snapshots) != 1:
            raise ValueError("individual selections require one room")
        with self.transaction() as db:
            for snap in snapshots:
                key = self._scope(snap.room)
                self._trim(db, key)
                if selected is None:
                    db.execute("UPDATE receipts SET cleared=1 WHERE room=? AND seq<=?", (key, snap.upper))
                    db.execute("""INSERT INTO watermark VALUES(?,?) ON CONFLICT(room)
                                  DO UPDATE SET upper=max(upper,excluded.upper)""", (key, snap.upper))
                else:
                    db.executemany("UPDATE receipts SET cleared=1 WHERE room=? AND seq<=? AND seq=?",
                                   ((key, snap.upper, seq) for seq in selected))

    def read(self, snap, seq):
        """Local original display. Clearing or obtaining metadata never calls this."""
        key = self._scope(snap.room)
        with self.transaction() as db:
            self._trim(db, key)
            row = db.execute("SELECT body FROM receipts WHERE room=? AND seq=? AND seq<=?",
                             (key, seq, snap.upper)).fetchone()
            if not row or row[0] is None:
                return None
            db.execute("UPDATE receipts SET cleared=1,opened=coalesce(opened,?) WHERE seq=?", (self.clock(), seq))
            return row[0]

    def evidence(self, room):
        key = self._scope(room)
        with self.transaction() as db:
            self._trim(db, key)
            return [tuple(row) for row in db.execute(
                "SELECT mid,rev FROM receipts WHERE room=? AND opened IS NOT NULL ORDER BY seq", (key,))]

    def purge(self, room):
        key = self._scope(room)
        with self.transaction() as db:
            db.execute("INSERT OR IGNORE INTO retired SELECT room,mid FROM receipts WHERE room=?", (key,))
            db.execute("DELETE FROM receipts WHERE room=?", (key,))
            db.execute("DELETE FROM social_scenes WHERE room=?", (key,))
            db.execute("DELETE FROM social_moments WHERE room=?", (key,))
            db.execute("DELETE FROM watermark WHERE room=?", (key,))


class GroupIngress:
    """Server-selected room grants. No wildcard or automatic fallback to legacy generation."""
    def __init__(self, inbox, grants):
        self.inbox = inbox
        self.grants: dict[Room, Literal["off", "mentions", "text"]] = grants

    def accept(self, event):
        mode = self.grants.get(event.room, "off")
        if mode not in ("mentions", "text"):
            return None
        if not event.withdrawn and mode == "mentions" and event.room.account not in event.mentions:
            return None
        return self.inbox.receive(event)
