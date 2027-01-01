"""Trusted adapter contracts for isolated social replay. No transport clients."""
from __future__ import annotations

import json
import secrets
from dataclasses import dataclass, replace
from enum import Enum

from core.social_inbox import Inbox, Room, TextEvent


class Subject(str, Enum):
    PERSON = "person"
    SHARED = "shared"
    ORGANIZATION = "organization"
    SERVICE = "service"
    AUTOMATIC = "automatic"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Grant:
    version: int
    audience: str
    expires: float
    events: frozenset[str] = frozenset()
    completeness: str = "unknown"
    history: bool = False
    summarize: bool = False
    receipt: bool = False
    reply_kinds: frozenset[str] = frozenset()
    initiate: bool = False
    live_send: bool = False


@dataclass(frozen=True)
class Interaction:
    event: TextEvent
    kind: str
    audience: str
    subject: Subject = Subject.UNKNOWN
    addressed: bool = False
    replied_actor: str | None = None
    copied: tuple[str, ...] = ()
    quotes: tuple[str, ...] = ()
    # Assigned by an authenticated adapter, never parsed from message prose.
    verified_root: str | None = None
    echo: bool = False
    automatic: bool = False
    identity_scope: str = ""
    anonymous: bool = False
    delegated: bool = False


def actor_key(room, sender, scope=""):
    if not sender:
        return None
    return json.dumps([room.character, room.platform, room.account, scope, sender])


@dataclass(frozen=True)
class Controls:
    revision: int = 0
    receiving: bool = True
    simulation: bool = True
    summaries: bool = True
    hours: int | None = None
    memory: str = "cache"
    diary: bool = False
    share: bool = False


_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS social_trace(seq INTEGER REFERENCES encounters(seq) ON DELETE CASCADE,
        action TEXT, at REAL, duration REAL, calls INTEGER)""",
    "CREATE INDEX IF NOT EXISTS trace_seq ON social_trace(seq)",
    "CREATE TABLE IF NOT EXISTS social_refusals(actor TEXT PRIMARY KEY)",
    """CREATE TABLE IF NOT EXISTS disclosure(
       seq INTEGER PRIMARY KEY REFERENCES encounters(seq) ON DELETE CASCADE,
       token TEXT, uses TEXT, people TEXT, expires REAL, confidential INTEGER)""",
    """CREATE TABLE IF NOT EXISTS channel_versions(
       room TEXT PRIMARY KEY, version INTEGER, signature TEXT)""",
    """CREATE TABLE IF NOT EXISTS encounters(
       seq INTEGER PRIMARY KEY REFERENCES receipts(seq) ON DELETE CASCADE,
       actor TEXT, audience TEXT, generation INTEGER, kind TEXT, subject TEXT,
       directed INTEGER, refs TEXT, root TEXT, echo INTEGER, automatic INTEGER,
       contact TEXT DEFAULT 'none', outcome TEXT DEFAULT 'none')""",
    """CREATE TABLE IF NOT EXISTS roots(
       root TEXT PRIMARY KEY, first_seq INTEGER, models INTEGER DEFAULT 0,
       tools INTEGER DEFAULT 0, claimed INTEGER DEFAULT 0, sent INTEGER DEFAULT 0)""",
    """CREATE TABLE IF NOT EXISTS identity_changes(
       id INTEGER PRIMARY KEY, actor TEXT, person TEXT, operation TEXT, basis TEXT, changed REAL)""",
    """CREATE TABLE IF NOT EXISTS links(
       actor TEXT PRIMARY KEY, person TEXT, basis TEXT)""",
    """CREATE TABLE IF NOT EXISTS impressions(
       seq INTEGER REFERENCES encounters(seq) ON DELETE CASCADE,
       category TEXT, value TEXT, destination TEXT, audience TEXT, version INTEGER)""",
)


class Channels:
    def __init__(self, inbox: Inbox):
        self.box = inbox
        self.grants = {}
        self.summary_available = False
        self.telegram_session = None
        self.telegram_rooms = set()
        self.controls = {}
        self.targets = {}
        with inbox.transaction() as db:
            for statement in _SCHEMA:
                db.execute(statement)
            db.execute("""CREATE TRIGGER IF NOT EXISTS invalidate_edit AFTER UPDATE OF body ON receipts
                          WHEN NEW.body IS NULL BEGIN DELETE FROM encounters WHERE seq=NEW.seq; END""")

    def configure(self, room, grant: Grant):
        self.box._scope(room)
        old = self.grants.get(room)
        if not grant.audience or grant.version <= (old.version if old else 0):
            raise ValueError("new authorization version required")
        signature = json.dumps([grant.audience, grant.expires, sorted(grant.events), grant.completeness,
                                grant.history, grant.summarize, grant.receipt, sorted(grant.reply_kinds),
                                grant.initiate])
        with self.box.transaction() as db:
            row = db.execute("SELECT version,signature FROM channel_versions WHERE room=?", (room.key,)).fetchone()
            if row and (grant.version < row[0] or (grant.version == row[0] and signature != row[1])):
                raise ValueError("stale authorization")
            db.execute("INSERT OR REPLACE INTO channel_versions VALUES(?,?,?)",
                       (room.key, grant.version, signature))
            settings = db.execute("SELECT * FROM social_controls WHERE room=?", (room.key,)).fetchone()
            retention = db.execute("SELECT mode,diary,share FROM social_retention WHERE room=?", (room.key,)).fetchone()
        extra = (retention[0], bool(retention[1]), bool(retention[2])) if retention else ()
        self.controls[room] = (Controls(settings[1], bool(settings[2]), bool(settings[3]),
                                        bool(settings[4]), settings[5], *extra) if settings else Controls())
        self.grants[room] = grant
        self.targets = {k: v for k, v in self.targets.items() if v[0] != room}

    def live(self, room):
        grant = self.grants.get(room)
        control = self.controls.get(room, Controls())
        if not grant or not control.receiving or self.box.clock() >= grant.expires:
            return None
        if not control.simulation or not control.summaries:
            return replace(grant, summarize=grant.summarize and control.summaries,
                           reply_kinds=grant.reply_kinds if control.simulation or grant.live_send else frozenset())
        return grant

    def current(self, db, room):
        if room.platform == "telegram" and self.telegram_session is not None:
            if room not in self.telegram_rooms or not db.execute("SELECT 1 FROM tg_sessions WHERE bot=? AND session=?",
                              (room.account, self.telegram_session)).fetchone():
                return False
        row = db.execute("""SELECT version,coalesce(revision,0) FROM channel_versions
            LEFT JOIN social_controls USING(room) WHERE room=?""", (room.key,)).fetchone()
        return bool(row and room in self.grants and row[0] == self.grants[room].version
                    and row[1] == self.controls[room].revision)

    def current_for_send(self, room):
        with self.box.transaction() as db:
            return self.current(db, room)

    def restrict(self, room, settings):
        old = self.controls[room]
        if (not isinstance(settings, Controls) or settings.revision != old.revision + 1
                or any(type(x) is not bool for x in (settings.receiving, settings.simulation, settings.summaries))
                or settings.memory not in ("off", "cache", "durable")
                or type(settings.diary) is not bool or type(settings.share) is not bool
                or (settings.hours is not None and (type(settings.hours) is not int or settings.hours <= 0))):
            raise ValueError("stale or invalid controls")
        with self.box.transaction() as db:
            if not self.current(db, room):
                raise ValueError("changed elsewhere")
            db.execute("INSERT OR REPLACE INTO social_controls VALUES(?,?,?,?,?,?)",
                (room.key, settings.revision, settings.receiving, settings.simulation, settings.summaries, settings.hours))
            db.execute("INSERT OR REPLACE INTO social_retention VALUES(?,?,?,?)",
                       (room.key, settings.memory, settings.diary, settings.share))
            if settings.hours != old.hours:
                cutoff = self.box.clock()-min(settings.hours or float("inf"), old.hours or float("inf"))*3600
                for mid, in db.execute("SELECT mid FROM receipts WHERE room=? AND arrived<=?",
                                       (room.key, cutoff)).fetchall():
                    self.box._retire(db, room.key, mid, expired=True)
            if settings.memory == "off":
                db.execute("DELETE FROM social_moments WHERE room=?", (room.key,))
                db.execute("DELETE FROM social_scenes WHERE room=?", (room.key,))
                for table in ("social_observations", "social_experiences"):
                    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
                        db.execute(f"DELETE FROM {table} WHERE seq IN (SELECT seq FROM receipts WHERE room=?)",
                                   (room.key,))
            elif settings.memory == "cache":
                db.execute("UPDATE social_moments SET permanent=0 WHERE room=?", (room.key,))
                db.execute("""DELETE FROM social_moments WHERE room=? AND seq IN (SELECT moment
                    FROM moment_sources WHERE source NOT IN (SELECT seq FROM receipts))""", (room.key,))
            if not settings.diary:
                db.execute("UPDATE social_moments SET diary=0 WHERE room=?", (room.key,))
            if not settings.share:
                db.execute("UPDATE social_moments SET shared=0 WHERE room=?", (room.key,))
        self.controls[room] = settings
        self.targets = {k: v for k, v in self.targets.items() if v[0] != room}

    def trace(self, db, seq, action, *, elapsed=0, calls=0):
        db.execute("""INSERT INTO social_trace SELECT seq,?,?,?,? FROM encounters WHERE seq=?""",
                   (action, self.box.clock(), elapsed, calls, seq))

    def receive(self, item: Interaction):
        with self.box.transaction() as db:
            return self.receive_in(db, item)

    def receive_in(self, db, item: Interaction):
        # Adapters may commit an update receipt in the same transaction.
        event = item.event
        room = event.room
        grant = self.live(room)
        if not grant or item.audience != grant.audience or item.kind not in grant.events:
            return None
        actor = None if item.anonymous else actor_key(room, event.sender, item.identity_scope)
        if item.delegated and actor:
            actor = actor_key(room, event.sender, "delegated:" + room.place)
        root = json.dumps(["shared", item.verified_root] if item.verified_root else
                          ["native", room.key, event.native_id])
        automatic = item.automatic or item.subject in (Subject.SERVICE, Subject.AUTOMATIC)
        refs = json.dumps([item.replied_actor, item.copied, item.quotes])
        if not self.current(db, room):
            return None
        previous = db.execute("SELECT seq FROM receipts WHERE room=? AND mid=? ORDER BY rev DESC LIMIT 1",
                              (room.key, event.native_id)).fetchone()
        seq = self.box._receive(db, event)
        if seq is None:
            return None
        db.execute("INSERT OR IGNORE INTO roots(root,first_seq) VALUES(?,?)", (root, seq))
        if previous:
            db.execute("UPDATE roots SET first_seq=? WHERE root=? AND first_seq=?", (seq, root, previous[0]))
        db.execute("""INSERT INTO encounters(seq,actor,audience,generation,kind,subject,directed,
                      refs,root,echo,automatic) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                   (seq, actor, grant.audience, grant.version, item.kind, item.subject.value,
                    item.addressed, refs, root, item.echo, automatic))
        return seq

    def _get(self, db, room, seq):
        key = self.box._scope(room)
        grant = self.live(room)
        if not grant or not self.current(db, room):
            return None
        row = db.execute("""SELECT e.*,r.room,r.meta,r.arrived,b.first_seq,b.sent FROM encounters e
            JOIN receipts r USING(seq) JOIN roots b USING(root)
            WHERE seq=? AND room=? AND audience=? AND generation=? AND arrived>? AND r.body IS NOT NULL
            AND generation=(SELECT version FROM channel_versions WHERE room=r.room)""",
            (seq, key, grant.audience, grant.version, self.box.clock()-self.box.retention(db, key))).fetchone()
        return row if row and row["kind"] in grant.events else None

    def _permits(self, db, seq, purpose):
        rule = db.execute("SELECT * FROM disclosure WHERE seq=?", (seq,)).fetchone()
        # Legacy replay events have no explicit rules. Once governed, all
        # low-level operations honor the same restrictions as the model path.
        return not rule or (self.box.clock() < rule["expires"] and purpose in json.loads(rule["uses"])
                            and (not rule["confidential"] or purpose == "read"))

    def choices(self):
        result = {}
        with self.box.transaction() as db:
            for room in self.grants:
                self.box._trim(db, room.key)
                for seq, in db.execute("SELECT seq FROM receipts WHERE room=? AND cleared=0",
                                       (room.key,)).fetchall():
                    r = self._get(db, room, seq)
                    if r and not r["echo"] and not r["automatic"] and seq == r["first_seq"]:
                        result[room] = result.get(room, 0) + 1
        return result

    def contact(self, room, seq, method="original"):
        if method not in ("original", "follow", "summary"):
            raise ValueError("unknown contact")
        with self.box.transaction() as db:
            row = self._get(db, room, seq)
            if not row or not self._permits(db, seq, "read") or row["echo"] or (method == "summary" and row["automatic"]):
                return None
            if method == "summary" and (not self.live(room).summarize or not db.execute(
                    "SELECT models FROM roots WHERE root=?", (row["root"],)).fetchone()[0]):
                return None
            self.trace(db, seq, method)
            if method != "summary":
                db.execute("UPDATE receipts SET opened=coalesce(opened,?),cleared=1 WHERE seq=?",
                           (self.box.clock(), seq))
            db.execute("UPDATE encounters SET contact=? WHERE seq=?", (method, seq))
            return db.execute("SELECT body FROM receipts WHERE seq=?", (seq,)).fetchone()[0] if method != "summary" else None

    def evidence(self, room, seq):
        with self.box.transaction() as db:
            r = self._get(db, room, seq)
            if not r or not r["actor"] or r["contact"] == "none" or r["echo"]:
                return None
            level = "following" if r["contact"] == "follow" else "seen"
            if r["directed"] and not r["automatic"]:
                level = "exchange" if r["outcome"] == "confirmed" else "addressed"
            return r["actor"], level, r["subject"]

    def link(self, actors, basis):
        actors = set(actors)
        if basis not in ("manual", "verified") or None in actors or len(actors) < 2:
            raise ValueError("verified identities required")
        with self.box.transaction() as db:
            linked = {a: row[0] for a in actors if (row := db.execute(
                "SELECT person FROM links WHERE actor=?", (a,)).fetchone())}
            if len(set(linked.values())) > 1:
                raise ValueError("conflicting identities")
            person = next(iter(linked.values()), None) or secrets.token_hex(16)
            for actor in actors - linked.keys():
                fields = json.loads(actor)
                if (len(fields) != 5 or fields[0] != self.box.character or not fields[-1]
                        or fields[3].startswith("delegated:")):
                    raise ValueError("foreign identity")
                db.execute("INSERT INTO links VALUES(?,?,?)", (actor, person, basis))
                db.execute("INSERT INTO identity_changes VALUES(NULL,?,?,?,?,?)",
                           (actor, person, "link", basis, self.box.clock()))
        return person

    def split(self, actor):
        with self.box.transaction() as db:
            row = db.execute("SELECT person FROM links WHERE actor=?", (actor,)).fetchone()
            if not row:
                return
            peers = db.execute("SELECT actor FROM links WHERE person=?", (row[0],)).fetchall()
            for peer, in peers:
                if peer == actor or len(peers) == 2:
                    db.execute("DELETE FROM links WHERE actor=?", (peer,))
                    db.execute("INSERT INTO identity_changes VALUES(NULL,?,?,?,?,?)",
                               (peer, row[0], "split", "manual", self.box.clock()))

    def remember(self, room, seq, category, value, *, allow_in=None):
        dest = allow_in or room
        if dest != room and category not in ("name", "impression"):
            raise ValueError("private evidence")
        grant = self.live(dest)
        with self.box.transaction() as db:
            r = self._get(db, room, seq)
            if (not r or (r["kind"] == "letter" and room != dest)
                    or not r["actor"] or r["contact"] == "none" or not grant
                    or not self._permits(db, seq, "retain") or ((category != "name" or room != dest) and not self._permits(db, seq, "repeat"))):
                return False
            if category == "name":
                db.execute("""DELETE FROM impressions WHERE destination=? AND category='name'
                    AND seq IN (SELECT seq FROM encounters WHERE actor=?)""", (dest.key, r["actor"]))
            db.execute("INSERT INTO impressions VALUES(?,?,?,?,?,?)",
                       (seq, category, value, self.box._scope(dest), grant.audience, grant.version))
            return True

    def visible(self, room, actor):
        return [(kind, value) for _, kind, value in self.visible_sources(room, actor)]

    def visible_sources(self, room, actor):
        """Keep source IDs for revalidation of derived public replies."""
        grant = self.live(room)
        if not grant or not actor or json.loads(actor)[:3] != [room.character, room.platform, room.account]:
            return []
        with self.box.transaction() as db:
            rows = db.execute("""SELECT i.seq,category,value,r.room,e.kind FROM impressions i
                JOIN encounters e USING(seq) JOIN receipts r USING(seq)
                WHERE destination=? AND i.audience=? AND version=? AND
                (actor=? OR actor IN (SELECT actor FROM links WHERE person=(
                    SELECT person FROM links WHERE actor=?)))""",
                (room.key, grant.audience, grant.version, actor, actor)).fetchall()
            return [(r["seq"], r["category"], r["value"]) for r in rows
                    if (r["kind"] != "letter" or r["room"] == room.key)
                    and self._get(db, Room(*json.loads(r["room"])), r["seq"])
                    and ((r["category"] == "name" and r["room"] == room.key) or self._permits(db, r["seq"], "repeat")) and self._permits(db, r["seq"], "read")]

    def propagation(self, room, seq):
        """Operator audit only. Never include origins in a character notification."""
        with self.box.transaction() as db:
            r = self._get(db, room, seq)
            if not r:
                return []
            return [tuple(row) for row in db.execute("""SELECT room,echo,automatic,count(*)
                FROM encounters JOIN receipts USING(seq) WHERE root=? AND arrived>?
                GROUP BY room,echo,automatic""", (r["root"], self.box.clock()-self.box.ttl))]

    def summary_input(self, room, sequences, *, manual_retry=False):
        """Reject mixed audiences atomically before preparing the input."""
        ids = tuple(dict.fromkeys(sequences))
        if not ids:
            return []
        with self.box.transaction() as db:
            grant = self.live(room)
            if not grant or not grant.summarize or not all(self._permits(db, i, "summary") for i in ids):
                return []
            rows = [self._get(db, room, seq) for seq in ids]
            if any(not r or r["echo"] or r["automatic"] or r["first_seq"] != r["seq"] for r in rows):
                return []
            db.executemany("UPDATE roots SET models=models+1 WHERE root=?", ((r["root"],) for r in rows))
            return [db.execute("SELECT body FROM receipts WHERE seq=?", (seq,)).fetchone()[0] for seq in ids]

    def stop_contact(self, actor):
        if not actor or json.loads(actor)[0] != self.box.character:
            raise ValueError("invalid actor")
        with self.box.transaction() as db:
            db.execute("INSERT OR IGNORE INTO social_refusals VALUES(?)", (actor,))

    @staticmethod
    def _allowed(db, actor):
        return not db.execute("""SELECT 1 FROM social_refusals WHERE actor=? OR actor IN
            (SELECT actor FROM links WHERE person=(SELECT person FROM links WHERE actor=?))""",
            (actor, actor)).fetchone()

    def contact_allowed(self, actor):
        with self.box.transaction() as db:
            return bool(actor and self._allowed(db, actor))

    def reserve(self, room, seq, action):
        """Single original route per verified root, including after failure or timeout."""
        if action not in {"models", "tools", "claimed", "sent"}:
            raise ValueError("unknown budget")
        with self.box.transaction() as db:
            r = self._get(db, room, seq)
            if not r or r["first_seq"] != seq or r["echo"] or r["automatic"]:
                return False
            if action == "sent" and (not self._allowed(db, r["actor"]) or not self._permits(db, seq, "repeat") or r["kind"] not in self.live(room).reply_kinds or r["contact"] == "none"):
                return False
            return bool(db.execute(f"UPDATE roots SET {action}=1 WHERE root=? AND {action}=0",
                                   (r["root"],)).rowcount)

    def draft(self, room, seq):
        with self.box.transaction() as db:
            r = self._get(db, room, seq)
            if (not r or r["kind"] not in self.live(room).reply_kinds or r["echo"]
                    or r["automatic"] or seq != r["first_seq"] or r["contact"] == "none"):
                return None
            handle = secrets.token_urlsafe()
            self.targets[handle] = (room, seq, r["generation"], json.loads(r["meta"])["topic"])
            return handle

    def claim(self, room, handle):
        target = self.targets.pop(handle, None)
        if not target or target[0] != room or not self.reserve(room, target[1], "sent"):
            return None
        return target

    def finish(self, seq, outcome):
        with self.box.transaction() as db:
            self.trace(db, seq, "result_" + outcome)
            db.execute("UPDATE encounters SET outcome=? WHERE seq=?", (outcome, seq))

    def deliver(self, room, handle, adapter):
        target = self.claim(room, handle)
        if not target:
            return None
        seq = target[1]
        outcome = "unknown"
        try:
            result = adapter(*target)
            if result == "failed" or (result == "confirmed" and self.live(room) and self.live(room).receipt):
                outcome = result
        finally:
            self.finish(seq, outcome)
        return outcome
