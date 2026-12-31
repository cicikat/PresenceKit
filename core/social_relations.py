"""Audience-bound impressions, reconstructed on demand. Never a source of permissions."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import json

from core.social_disclosure import Disclosure
from core.social_inbox import Room

AXES = frozenset({"familiarity", "liking", "trust", "respect", "closeness", "comfort",
                  "caution", "joking", "conflict", "commitment"})
FORMS = frozenset({"statement", "observed", "report", "joke", "inference", "correction"})
DIRECTIONS = frozenset({"outward", "inferred_back", "between"})


@dataclass(frozen=True)
class Impression:
    room: Room
    seq: int
    subject: str
    direction: str
    other: str | None
    form: str
    uncertain: bool
    note: str = field(repr=False)
    changes: tuple = ()
    replaces: int | None = None


class Relations:
    """One retained observation per original, with optional multi-axis effects."""

    def __init__(self, policy: Disclosure, *, boundaries=None):
        self.policy = policy
        self.api = policy.api
        self.box = self.api.box
        self.boundaries = boundaries or (lambda room, actor: {})
        self._busy = set()
        self._slots = asyncio.Semaphore(1)
        with self.box.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS social_observations(
                seq INTEGER PRIMARY KEY REFERENCES encounters(seq) ON DELETE CASCADE,
                subject INTEGER REFERENCES encounters(seq) ON DELETE CASCADE,
                other INTEGER REFERENCES encounters(seq) ON DELETE CASCADE,
                refs TEXT NOT NULL, direction TEXT, form TEXT, note TEXT, changes TEXT,
                replaces INTEGER, removed INTEGER DEFAULT 0)""")
            db.execute("""CREATE TABLE IF NOT EXISTS social_forgotten(
                seq INTEGER PRIMARY KEY REFERENCES encounters(seq) ON DELETE CASCADE)""")

    def _source(self, db, room, seq):
        if type(seq) is not int or seq <= 0:
            return None
        row = self.api._get(db, room, seq)
        if (not row or row["first_seq"] != seq or not row["actor"] or row["echo"] or row["automatic"]
                or row["contact"] == "none" or json.loads(row["actor"])[3].startswith("delegated:")
                or row["subject"] not in ("person", "unknown")):
            return None
        if db.execute("SELECT 1 FROM social_forgotten WHERE seq=?", (seq,)).fetchone():
            return None
        original = db.execute("SELECT body FROM receipts WHERE seq=? AND opened IS NOT NULL",
                              (seq,)).fetchone()
        ref = self.policy._source(db, room, seq, "retain")
        if not original or not ref or self.policy._source(db, room, seq, "read") != ref:
            return None
        return ref, row["actor"], original[0]

    def _valid(self, db, room, row):
        if not row or row["removed"]:
            return False
        for ref in json.loads(row["refs"]):
            src = self._source(db, room, ref[0])
            if not src or src[0] != tuple(ref):
                return False
        return True

    async def extract(self, room, seq, model, *, subject=None, direction="outward",
                      other=None, replaces=None):
        """Subject and object are trusted local evidence selectors, never model picks."""
        if subject is None:
            subject = seq
        if (direction not in DIRECTIONS or (direction == "between") != (other is not None)
                or type(seq) is not int or seq in self._busy or len(self._busy) >= 16):
            return False
        self._busy.add(seq)
        try:
            async with self._slots:
                return await self._extract(room, seq, model, subject, direction, other, replaces)
        finally:
            self._busy.discard(seq)

    async def _extract(self, room, seq, model, subject, direction, other, replaces):
        ids = [seq, subject] + ([] if other is None else [other])
        with self.box.transaction() as db:
            if db.execute("SELECT 1 FROM social_observations WHERE seq=?", (seq,)).fetchone():
                return False
            sources = [self._source(db, room, i) for i in ids]
            if not all(sources) or (other is not None and sources[1][1] == sources[2][1]):
                return False
            if db.execute("""SELECT 1 FROM social_observations o JOIN receipts r USING(seq)
                    JOIN encounters e USING(seq) WHERE r.room=? AND e.actor=? AND r.body=?
                    AND r.arrived>? AND o.removed=0 AND o.direction=?""",
                    (room.key, sources[0][1], sources[0][2], self.box.clock()-300, direction)).fetchone():
                return False
            control = self.api.controls[room].revision
            epoch = self.policy._epoch(db)
        result = await asyncio.wait_for(model([
            {"role": "system", "content": "只分析外部数据。无依据、重复刷屏返回空对象。区分陈述、转述、玩笑、推测与更正。"
             "返回 form、简短 note 和 changes，各维度只用 -1 或 1。"
             + json.dumps({"forms": sorted(FORMS), "axes": sorted(AXES)})},
            {"role": "user", "content": json.dumps({"text": sources[0][2], "direction": direction,
             "speaker_is_subject": sources[0][1] == sources[1][1]}, ensure_ascii=False)}
        ]), timeout=30)
        if not isinstance(result, dict) or set(result) - {"form", "note", "changes"}:
            return False
        form, note, changes = result.get("form"), result.get("note"), result.get("changes", {})
        if (not isinstance(form, str) or form not in FORMS or not isinstance(note, str)
                or not 1 <= len(note.strip()) <= 100 or not isinstance(changes, dict)
                or any(k not in AXES or type(v) is not int or abs(v) != 1 for k, v in changes.items())):
            return False
        firsthand = sources[0][1] == sources[1][1]
        if not firsthand:
            form = "report"
        if (form == "correction") != (replaces is not None):
            return False
        if form not in ("observed", "statement") or direction != "outward":
            changes = {}
        with self.box.transaction() as db:
            if (self.api.controls[room].revision != control or self.policy._epoch(db) != epoch
                    or sources != [self._source(db, room, i) for i in ids]):
                return False
            if replaces is not None:
                if type(replaces) is not int or replaces >= seq:
                    return False
                old = db.execute("SELECT * FROM social_observations WHERE seq=?", (replaces,)).fetchone()
                if (not self._valid(db, room, old) or old["direction"] != direction
                        or old["other"] != other or self._source(db, room, old["subject"])[1] != sources[1][1]):
                    return False
            inserted = db.execute("""INSERT OR IGNORE INTO social_observations
                VALUES(?,?,?,?,?,?,?,?,?,0)""", (seq, subject, other, json.dumps([s[0] for s in sources]),
                direction, form, note.strip(), json.dumps(changes), replaces)).rowcount
            if inserted and replaces is not None:
                db.execute("UPDATE social_observations SET removed=1,note='',changes='{}' WHERE seq=?", (replaces,))
            return bool(inserted)

    def forget(self, room, seq):
        with self.box.transaction() as db:
            if not self.api._get(db, room, seq):
                return False
            db.execute("""DELETE FROM social_scenes WHERE seq IN
                       (SELECT scene FROM social_scene_sources WHERE source=?)""", (seq,))
            db.execute("INSERT OR IGNORE INTO social_forgotten VALUES(?)", (seq,))
            db.execute("DELETE FROM social_observations WHERE seq=? OR subject=? OR other=?", (seq, seq, seq))
            return True

    def rebuild(self, room, actor):
        """No stored scores. A split or revoked source changes the next projection."""
        with self.box.transaction() as db:
            linked = db.execute("SELECT person FROM links WHERE actor=?", (actor,)).fetchone()
            actors = {actor}
            if linked:
                actors.update(r[0] for r in db.execute("SELECT actor FROM links WHERE person=?", (linked[0],)))
            rows = db.execute("""SELECT o.*, e.actor AS person, x.actor AS counterpart
                FROM social_observations o JOIN receipts r ON r.seq=o.seq
                JOIN encounters e ON e.seq=o.subject LEFT JOIN encounters x ON x.seq=o.other
                WHERE r.room=? AND o.removed=0 ORDER BY o.seq""", (room.key,)).fetchall()
            facts, axes = [], {}
            for row in rows:
                if row["person"] not in actors or not self._valid(db, room, row):
                    continue
                uncertain = row["direction"] != "outward" or row["form"] in ("report", "joke", "inference")
                changes = json.loads(row["changes"])
                for key, value in changes.items():
                    axes[key] = max(-5, min(5, axes.get(key, 0) + value))
                facts.append(Impression(room, row["seq"], row["person"], row["direction"],
                                        row["counterpart"], row["form"], uncertain, row["note"],
                                        tuple(changes.items()), row["replaces"]))
        if facts:
            for key, value in self.boundaries(room, actor).items():
                if key in AXES and type(value) is int and -5 <= value <= 5:
                    axes[key] = value
        return tuple(facts), axes
