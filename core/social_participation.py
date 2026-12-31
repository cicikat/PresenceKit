"""Voluntary involvement after reading. No private tools, generation or network."""
from dataclasses import dataclass
import secrets
import json

from core.social_inbox import Room
from core.social_topics import Topics

SPEECH = frozenset({"reply", "join", "clarify", "decline"})
QUIET = frozenset({"listen", "remember", "leave", "silent"})


@dataclass(frozen=True)
class Situation:
    interest: str
    relationship: str
    atmosphere: str
    energy: str
    answer: str = "unknown"


@dataclass(frozen=True)
class Proposal:
    room: Room
    seq: int
    source: tuple
    revision: tuple
    epoch: int
    action: str
    deadline: float
    remaining: int
    control: int


class Participation:
    def __init__(self, topics: Topics, *, cooldown=60, relations=None):
        self.topics = topics
        self.policy = topics.policy
        self.api = topics.api
        self.box = self.api.box
        if relations is not None and relations.policy is not self.policy:
            raise ValueError("foreign social context")
        self.relations = relations
        self.cooldown = cooldown
        self.pending = {}
        self.memory = {}
        with self.box.transaction() as db:
            db.execute("CREATE TABLE IF NOT EXISTS social_last(room TEXT PRIMARY KEY, at REAL)")

    def _context(self, room, seq):
        threads, turns = self.topics.snapshot(room)
        turn = turns.get(seq)
        if not turn:
            return None
        thread = threads[turn.thread]
        revision = self.topics.revision(room, thread)
        if any(i not in turns for i, _ in revision):
            return None
        with self.box.transaction() as db:
            ref = self.policy._source(db, room, seq, "read")
            row = self.api._get(db, room, seq)
            if not ref or not row or row["echo"] or row["automatic"] or row["first_seq"] != seq:
                return None
            last = db.execute("SELECT at FROM social_last WHERE room=?", (room.key,)).fetchone()
            return turn, thread, ref, revision, self.policy._epoch(db), last[0] if last else None

    def choose(self, room, seq, situation, decide, *, remember=False, _previous=None):
        context = self._context(room, seq)
        if not context:
            return None
        turn, thread, source, revision, epoch, last = context
        now = self.box.clock()
        deadline = _previous.deadline if _previous else now+120
        remaining = _previous.remaining-1 if _previous else 2
        axes = self.relations.rebuild(room, turn.speaker)[1] if self.relations and turn.speaker else {}
        control = self.api.controls[room].revision
        material = self.policy._material(room, thread.ids, "read")
        if not material:
            return None
        decision = decide(dict(situation=situation, targets=turn.targets, question=turn.question,
                               messages=json.loads(material.text), reply_index=thread.ids.index(seq),
                               relationship_axes=axes,
                               unanswered=tuple(thread.unanswered), recent=last,
                               participated=thread.participated, missing_parent=turn.missing_parent))
        if not isinstance(decision, str) or decision not in SPEECH | QUIET | {"wait"}:
            return None
        with self.box.transaction() as db:
            if control != self.api.controls[room].revision or not self.api.current(db, room):
                return None
            self.api.trace(db, seq, decision, elapsed=self.box.clock()-now)
        if remember or decision == "remember":
            with self.box.transaction() as db:
                if self.policy._source(db, room, seq, "retain") == source:
                    self.memory[(room, seq)] = (source, epoch, control)
        if decision in QUIET or self.box.clock() >= deadline:
            return None
        if decision == "wait" and remaining <= 0:
            return None
        if decision in SPEECH and last is not None and now-last < self.cooldown:
            return None
        key = secrets.token_urlsafe()
        self.pending[key] = Proposal(room, seq, source, revision, epoch, decision, deadline, remaining, control)
        return key

    async def remember_impression(self, room, seq, model, **selectors):
        intent = self.memory.pop((room, seq), None)
        if not intent or not self.relations:
            return False
        with self.box.transaction() as db:
            if intent != (self.policy._source(db, room, seq, "retain"), self.policy._epoch(db),
                          self.api.controls[room].revision):
                return False
        return await self.relations.extract(room, seq, model, **selectors)

    def cancel(self, handle):
        old = self.pending.pop(handle, None)
        if old:
            with self.box.transaction() as db:
                self.api.trace(db, old.seq, "cancel")

    def state(self, handle):
        proposal = self.pending.get(handle)
        if (not proposal or self.box.clock() >= proposal.deadline
                or self.api.controls[proposal.room].revision != proposal.control):
            self.cancel(handle)
            return "cancelled"
        room, seq = proposal.room, proposal.seq
        with self.box.transaction() as db:
            if (self.policy._epoch(db) != proposal.epoch
                    or self.policy._source(db, room, seq, "read") != proposal.source):
                self.pending.pop(handle, None)
                self.api.trace(db, seq, "cancel")
                return "cancelled"
        context = self._context(room, seq)
        if not context or context[3] != proposal.revision:
            return "updated"
        return "waiting" if proposal.action == "wait" else "ready"

    def reconsider(self, handle, situation, decide):
        if self.state(handle) not in ("updated", "waiting"):
            return None
        previous = self.pending.pop(handle)
        if previous.remaining <= 0:
            return None
        return self.choose(previous.room, previous.seq, situation, decide, _previous=previous)

    def take(self, handle):
        """Single use, immediately before simulated delivery. Updates invalidate the old draft."""
        if self.state(handle) != "ready":
            self.cancel(handle)
            return None
        proposal = self.pending.pop(handle)
        now = self.box.clock()
        with self.box.transaction() as db:
            room = proposal.room
            if self.policy._source(db, room, proposal.seq, "repeat") != proposal.source:
                return None
            if not db.execute("""INSERT INTO social_last VALUES(?,?) ON CONFLICT(room)
                    DO UPDATE SET at=excluded.at WHERE at<=?""",
                    (room.key, now, now-self.cooldown)).rowcount:
                return None
        return proposal
