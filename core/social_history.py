"""Local group culture and bounded shared events, not legacy nickname history."""
from dataclasses import dataclass, field
import json

from core.social_topics import Topics

CULTURE = frozenset({"purpose", "mood", "topic", "agreement", "name", "public_relation"})
EVENTS = frozenset({"heard", "invited", "accepted", "completed", "cancelled"})


@dataclass(frozen=True)
class Scene:
    seq: int
    kind: str
    thread: str
    participants: tuple
    contact: str
    participated: bool
    explicit: bool
    audience: str
    gist: str = field(repr=False)
    archived: bool = False
    previous: int | None = None


class History:
    def __init__(self, topics: Topics, *, allows=None):
        self.topics = topics
        self.policy = topics.policy
        self.api = topics.api
        self.box = self.api.box
        self.allows = allows or (lambda room, actor, kind: True)

    def _evidence(self, db, room, seq):
        if type(seq) is not int:
            return None
        row = self.api._get(db, room, seq)
        ref = self.policy._source(db, room, seq, "retain")
        if (not row or not ref or row["echo"] or row["automatic"] or not row["actor"]
                or row["kind"] not in {"group_text", "text"} or row["first_seq"] != seq
                or self.policy._source(db, room, seq, "read") != ref):
            return None
        seen = db.execute("SELECT body FROM receipts WHERE seq=? AND opened IS NOT NULL", (seq,)).fetchone()
        if not seen or row["contact"] == "none":
            return None
        return row, ref, seen[0]

    def record(self, room, seq, kind, gist, *, expires, explicit=False, participants=(),
               previous=None, correction=False, accepted=False):
        """Trusted, reviewed selection. No model has authority to confirm a commitment."""
        if (kind not in CULTURE | EVENTS or not isinstance(gist, str) or not 0 < len(gist.strip()) <= 100
                or not self.box.clock() < expires <= self.box.clock()+90*86400
                or (kind in {"agreement", "name", "public_relation"} and not explicit)
                or (correction and previous is None) or len(participants) > 12):
            return False
        threads, turns = self.topics.snapshot(room)
        turn = turns.get(seq)
        if not turn or (kind == "invited" and room.account not in turn.targets):
            return False
        ids = tuple(dict.fromkeys((seq, *participants)))
        if any(i not in threads[turn.thread].ids for i in ids):
            return False
        with self.box.transaction() as db:
            evidence = [self._evidence(db, room, i) for i in ids]
            if not all(evidence):
                return False
            source = evidence[0][0]
            direct = source["outcome"] == "confirmed"
            if kind == "accepted" and (not direct or not accepted or previous is None):
                return False
            if kind in {"completed", "cancelled"} and previous is None:
                return False
            if previous is not None:
                old = self._get(db, room, previous)
                if not old or old.thread != turn.thread or previous >= seq:
                    return False
                if not correction and (kind not in {"accepted", "completed", "cancelled"}
                                       or old.kind != ("invited" if kind == "accepted" else "accepted")):
                    return False
                if correction and old.kind != kind:
                    return False
            actors = tuple(dict.fromkeys(r["actor"] for r, _, _ in evidence))
            if any(not self.api._allowed(db, a) or not self.allows(room, a, kind) for a in actors):
                return False
            refs = [(ref, json.loads(row["meta"])["native_id"]) for row, ref, _ in evidence]
            if previous is not None and not correction:
                refs.extend(json.loads(db.execute("SELECT refs FROM social_scenes WHERE seq=?", (previous,)).fetchone()[0]))
            control = self.api.controls[room]
            if control.hours < 168:
                expires = min(expires, self.box.clock()+control.hours*3600)
            values = (room.key, seq, source["generation"], source["audience"], kind, gist.strip(),
                      turn.thread, json.dumps(actors), json.dumps(refs), int(direct), int(explicit),
                      expires, previous)
            inserted = db.execute("""INSERT OR IGNORE INTO social_scenes
                      VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,0,0)""", values).rowcount
            if inserted:
                db.executemany("INSERT OR IGNORE INTO social_scene_sources VALUES(?,?,?,?)",
                               ((seq, room.key, mid, ref[0]) for ref, mid in refs))
            if inserted and correction:
                db.execute("""UPDATE social_scenes SET removed=1,gist='' WHERE seq IN
                    (SELECT scene FROM social_scene_sources WHERE source=?)""", (previous,))
            return bool(inserted)

    def archive(self, room, seq, approved_gist):
        """Independent, explicit summary authorization, never a copy of the original."""
        if not isinstance(approved_gist, str) or not 1 <= len(approved_gist.strip()) <= 80:
            return False
        with self.box.transaction() as db:
            item = self._get(db, room, seq)
            if not item or item.archived or item.kind not in EVENTS:
                return False
            for ref, _ in json.loads(db.execute("SELECT refs FROM social_scenes WHERE seq=?", (seq,)).fetchone()[0]):
                src = self._evidence(db, room, ref[0])
                if not src or src[2].strip() in approved_gist or approved_gist in src[2]:
                    return False
            db.execute("UPDATE social_scenes SET archived=1,gist=? WHERE seq=?", (approved_gist.strip(), seq))
            return True

    def _get(self, db, room, seq, *, public=False):
        grant = self.api.live(room)
        if not grant or not self.api.current(db, room) or self.policy.active_character() != room.character:
            return None
        r = db.execute("""SELECT s.* FROM social_scenes s JOIN channel_versions v ON v.room=s.room
            WHERE s.room=? AND s.seq=? AND s.removed=0 AND s.version=v.version AND s.version=?
            AND s.audience=? AND s.expires>?""",
            (room.key, seq, grant.version, grant.audience, self.box.clock())).fetchone()
        if not r:
            return None
        actors = tuple(json.loads(r["actors"]))
        if any(not self.api._allowed(db, a) or not self.allows(room, a, r["kind"]) for a in actors):
            return None
        archived = False
        for ref, mid in json.loads(r["refs"]):
            src = self._evidence(db, room, ref[0])
            if src and tuple(ref) == src[1]:
                if public and self.policy._source(db, room, ref[0], "repeat") != tuple(ref):
                    return None
            elif r["archived"] and not public and not db.execute(
                    "SELECT 1 FROM receipts WHERE seq=?", (ref[0],)).fetchone():
                archived = True
            else:
                return None
        return Scene(seq, r["kind"], r["thread"], actors, "original", bool(r["participated"]),
                     bool(r["explicit"]), r["audience"], r["gist"], archived, r["previous"])

    def review(self, room, *, public=False):
        with self.box.transaction() as db:
            self.box._trim(db, self.box._scope(room))
            db.execute("DELETE FROM social_scenes WHERE expires<=?", (self.box.clock(),))
            rows = db.execute("SELECT seq FROM social_scenes WHERE room=? ORDER BY seq DESC LIMIT 200", (room.key,))
            return tuple(item for seq, in rows if (item := self._get(db, room, seq, public=public)))

    def name(self, room, actor):
        return next((s.gist for s in self.review(room, public=True)
                     if s.kind == "name" and s.participants == (actor,)), None)
