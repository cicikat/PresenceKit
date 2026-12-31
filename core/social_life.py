"""One-way, retractable social experience projections. No real diary or owner writes."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import json
import hashlib

from core.social_history import History


@dataclass(frozen=True)
class Clearance:
    """Server-reviewed copy and audience. Never selected by the extraction callback."""
    owner: str
    text: str
    diary: bool = False


@dataclass(frozen=True)
class Experience:
    at: float
    mode: str
    text: str = field(repr=False)


class Life:
    def __init__(self, history: History, *, owner, clearance):
        self.history = history
        self.policy = history.policy
        self.api = history.api
        self.box = history.box
        self.owner = owner
        self.clearance = clearance
        self._busy = False
        with self.box.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS social_experiences(
                seq INTEGER PRIMARY KEY REFERENCES encounters(seq) ON DELETE CASCADE,
                room TEXT, evidence TEXT, epoch INTEGER, at REAL, mode TEXT, mood TEXT,
                interest TEXT, expires REAL, approval TEXT)""")

    def _evidence(self, db, room, seq):
        ref = self.policy._source(db, room, seq, "retain")
        if not ref or self.policy._source(db, room, seq, "read") != ref:
            return None
        src = self.api._get(db, room, seq)
        if (not src or src["echo"] or src["automatic"] or src["first_seq"] != seq
                or src["kind"] not in ("text", "group_text")):
            return None
        if src["contact"] == "summary":
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='digest_views'").fetchone():
                return None
            view = db.execute("SELECT displayed FROM digest_views WHERE seq=? AND token=?", (seq, ref[2])).fetchone()
            if not view or not self.policy._source(db, room, seq, "summary"):
                return None
            return ref, view[0], "summary", None
        scene = self.history._get(db, room, seq)
        if not scene or scene.archived:
            return None
        opened = db.execute("SELECT opened FROM receipts WHERE seq=?", (seq,)).fetchone()[0]
        mode = "participated" if scene.participated else "original"
        return ref, opened, mode, scene

    @staticmethod
    def _signature(evidence):
        ref, _, mode, scene = evidence
        return json.dumps([ref, mode, scene.kind if scene else None, scene.previous if scene else None])

    def _approval(self, db, room, seq, evidence):
        grant = self.clearance(room, seq)
        if not isinstance(grant, Clearance) or not grant.owner or grant.owner != self.owner():
            return None
        if not isinstance(grant.text, str) or not 0 < len(grant.text.strip()) <= 100:
            return None
        if not self.policy._source(db, room, seq, "repeat"):
            return None
        if evidence[3] and not self.history._get(db, room, seq, public=True):
            return None
        return json.dumps([grant.owner, grant.text, grant.diary])

    @staticmethod
    def _digest(approved):
        return hashlib.sha256(approved.encode()).hexdigest() if approved else None

    async def reflect(self, room, seq, decide, *, expires):
        if self._busy or not self.box.clock() < expires <= self.box.clock()+7*86400:
            return False
        with self.box.transaction() as db:
            evidence = self._evidence(db, room, seq)
            if not evidence or db.execute("SELECT 1 FROM social_experiences WHERE seq=?", (seq,)).fetchone():
                return False
            control = self.api.controls[room].revision
            epoch = self.policy._epoch(db)
            approval = self._approval(db, room, seq, evidence)
        self._busy = True
        try:
            # Summary-only reflection gets a contact marker, never the unseen original.
            scene = evidence[3]
            result = await asyncio.wait_for(decide({"mode": evidence[2],
                "kind": scene.kind if scene else None, "gist": scene.gist if scene else None}), 20)
        finally:
            self._busy = False
        if (not isinstance(result, dict) or set(result) != {"mood", "interest"}
                or result["mood"] not in ("neutral", "glad", "tired", "curious", "uneasy")
                or result["interest"] not in ("less", "normal", "more")):
            return False
        with self.box.transaction() as db:
            if (self.api.controls[room].revision != control or self.box.clock() >= expires or epoch != self.policy._epoch(db)
                    or self._evidence(db, room, seq) != evidence
                    or self._approval(db, room, seq, evidence) != approval):
                return False
            return bool(db.execute("INSERT OR IGNORE INTO social_experiences VALUES(?,?,?,?,?,?,?,?,?,?)",
                (seq, room.key, self._signature(evidence), epoch, evidence[1], evidence[2],
                 result["mood"], result["interest"], expires, self._digest(approval))).rowcount)

    def _rows(self, db, room):
        rows = db.execute("""SELECT * FROM social_experiences WHERE room=? AND epoch=?
            AND expires>? ORDER BY at DESC, seq DESC LIMIT 100""",
            (self.box._scope(room), self.policy._epoch(db), self.box.clock())).fetchall()
        for row in rows:
            evidence = self._evidence(db, room, row["seq"])
            if evidence and row["evidence"] == self._signature(evidence):
                yield row, evidence

    def personal_state(self, room):
        """Scene-local influence only. No inferred facts about peers or the owner."""
        with self.box.transaction() as db:
            for row, _ in self._rows(db, room):
                return row["mood"], row["interest"]
        return "neutral", "normal"

    def recall(self, room, *, owner, diary=False):
        if not owner or owner != self.owner():
            return ()
        result = []
        with self.box.transaction() as db:
            for row, evidence in self._rows(db, room):
                current = self._approval(db, room, row["seq"], evidence)
                if not current or row["approval"] != self._digest(current):
                    continue
                uid, text, allowed = json.loads(current)
                if owner == uid and (not diary or allowed is True):
                    result.append(Experience(row["at"], row["mode"], text))
        return tuple(result)
