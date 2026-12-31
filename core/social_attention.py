"""Private decision surface for a character's social inbox, independent of sending."""
import json
import secrets
from dataclasses import dataclass

from core.social_disclosure import Disclosure
from core.social_identity import Identities
from core.social_inbox import Room


@dataclass(frozen=True)
class Batch:
    room: Room
    generation: int
    binding: str | None
    refs: tuple
    expires: float
    revision: int


class Attention:
    def __init__(self, identities: Identities, policy: Disclosure, *, life=None):
        if life and life.policy is not policy:
            raise ValueError("foreign character")
        self.life = life
        self.ids = identities
        self.api = identities.api
        self.policy = policy
        self.box = self.api.box
        self.handles = {}
        self.watch = {}
        with self.box.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS attention(
                seq INTEGER PRIMARY KEY REFERENCES encounters(seq) ON DELETE CASCADE,
                state TEXT, due REAL, shown REAL, special INTEGER)""")
            db.execute("""CREATE TABLE IF NOT EXISTS rotation(
                id INTEGER PRIMARY KEY, turns INTEGER DEFAULT 0)""")
            db.execute("INSERT OR IGNORE INTO rotation(id) VALUES(1)")

    def _rows(self, db, room, history):
        key = self.box._scope(room)
        self.box._trim(db, key)
        binding = self.ids._binding(room)
        grant = self.api.live(room)
        if not grant or not self.api.current(db, room):
            return []
        rows = db.execute("""SELECT seq,actor,meta,arrived,cleared,state,due,shown,special,refs
            FROM receipts JOIN encounters USING(seq) JOIN roots USING(root)
            LEFT JOIN attention USING(seq) WHERE room=? AND generation=? AND audience=?
            AND meta IS NOT NULL AND first_seq=seq AND echo=0 AND automatic=0 AND cleared<=?
            AND generation=(SELECT version FROM channel_versions WHERE room=?)
            ORDER BY seq""", (key, grant.version, grant.audience, int(history), key))
        result = []
        for row in rows:
            special = bool(binding and row["actor"] == binding)
            info = json.loads(row["meta"])
            direct = room.account in info["mentions"]
            reply = json.loads(row["refs"])[0] == room.account
            pending = (not row["cleared"] and (not row["state"]
                       or (row["state"] == "later" and row["due"] <= self.box.clock())
                       or (row["state"] == "shown" and special != row["special"])))
            result.append((row["seq"], special, direct, reply, pending, row["arrived"], row["shown"],
                           row["actor"] in self.watch.get(room, ())))
        return result

    def menu(self, *, limit=None, browse=False, history=False, include_letters=False):
        """Preparing a menu is not evidence of presentation. Commit only surviving handles."""
        if (limit is not None and limit <= 0) or self.policy.active_character() != self.box.character:
            return []
        now = self.box.clock()
        self.handles = {k: b for k, b in self.handles.items() if b.expires > now}
        rooms = [r for r, grant in self.api.grants.items() if include_letters or "letter" not in grant.events]
        if limit is None:
            limit = len(rooms)
        interests = {}
        if self.life:
            for room in rooms:
                _, interest = self.life.personal_state(room)
                interests[room] = {"less": 1, "normal": 0, "more": -1}[interest]
        with self.box.transaction() as db:
            groups = []
            for room in rooms:
                rows = self._rows(db, room, history and browse)
                available = [r for r in rows if browse or r[4]]
                if not available:
                    continue
                priority = 0 if any(r[1] or r[7] for r in available) else 1 if any(r[2] or r[3] for r in available) else 2
                groups.append((priority, min(r[0] for r in available), room, available))
            groups.sort(key=lambda g: (g[0], interests.get(g[2], 0), g[1]))
            turns = db.execute("SELECT turns FROM rotation").fetchone()[0]
            if len(groups) > limit and (limit > 1 or turns % 3 == 2):
                ordinary = next((g for g in groups if g[0] == 2), None)
                if ordinary and ordinary not in groups[:limit]:
                    groups.insert(limit-1, groups.pop(groups.index(ordinary)))
            choices = []
            for _, _, room, rows in groups[:limit]:
                generation = self.api.live(room).version
                binding = self.ids._binding(room)
                revision = self.api.controls[room].revision
                refs = tuple(rows)
                key = next((k for k, batch in reversed(self.handles.items())
                            if batch.room == room and batch.generation == generation
                            and batch.binding == binding and batch.revision == revision
                            and batch.refs == refs), None)
                if key is None:
                    key = secrets.token_urlsafe()
                    self.handles[key] = Batch(room, generation, binding, refs, now+300, revision)
                choices.append(dict(handle=key, group=room.place, platform=room.platform,
                                    latest=rows[-1][5], count=len(rows), owner=sum(r[1] for r in rows),
                                    watched=sum(r[7] for r in rows), mentions=sum(r[2] for r in rows), replies=sum(r[3] for r in rows),
                                    ordinary=sum(not (any(r[1:4]) or r[7]) for r in rows),
                                    actions=["later", "skip", "clear", "clear_ordinary", "recent",
                                             "owner", "mentions", "replies"]))
                if getattr(self, "summaries", None) and self.api.live(room).summarize:
                    choices[-1]["actions"].append("summary")
            return choices

    def _valid(self, db, batch):
        if not batch:
            return False
        room = batch.room
        grant = self.api.live(room)
        return (grant and self.api.current(db, room) and self.api.controls[room].revision == batch.revision and grant.version == batch.generation and self.ids._binding(room) == batch.binding
                and room.character == self.policy.active_character()
                and db.execute("SELECT version FROM channel_versions WHERE room=?", (room.key,)).fetchone()[0]
                == batch.generation)

    def decide(self, handle, action, *, delay=3600, limit=None, chars=None, display=None):
        batch = self.handles.get(handle)
        now = self.box.clock()
        with self.box.transaction() as db:
            if not self._valid(db, batch):
                return False
            self.box._trim(db, batch.room.key)
            refs = batch.refs
            if action in ("shown", "later", "skip", "clear", "clear_ordinary"):
                for ref in refs:
                    if action != "clear_ordinary" or not (any(ref[1:4]) or ref[7]):
                        self.api.trace(db, ref[0], action)
            if action in ("shown", "later", "skip"):
                if action == "shown":
                    db.execute("UPDATE rotation SET turns=turns+1")
                db.executemany("""INSERT OR REPLACE INTO attention(seq,state,due,shown,special)
                    SELECT seq,?,?,?,? FROM receipts WHERE seq=? AND cleared=0 AND body IS NOT NULL""",
                    ((action, now+max(1, delay), now, r[1], r[0]) for r in refs))
                if action != "shown":
                    self.handles.pop(handle)
                return True
            if action in ("clear", "clear_ordinary"):
                db.executemany("UPDATE receipts SET cleared=1 WHERE seq=?",
                               ((r[0],) for r in refs if action == "clear" or not (any(r[1:4]) or r[7])))
                self.handles.pop(handle)
                return True
            if action not in ("recent", "owner", "mentions", "replies") or not display or (limit is not None and limit <= 0):
                return False
            index = {"recent": None, "owner": 1, "mentions": 2, "replies": 3}[action]
            selected = [r[0] for r in refs if index is None or r[index]][-(limit or len(refs)):]
            page = []
            for seq in reversed(selected):
                ref = self.policy._source(db, batch.room, seq, "read")
                if not ref:
                    continue
                row = db.execute("SELECT meta,body FROM receipts WHERE seq=?", (seq,)).fetchone()
                name = json.loads(row["meta"])["name"]
                if chars is not None:
                    chars -= len(row["body"]) + len(name or "")
                    if chars < 0:
                        break
                page.append((ref, {"name": name, "text": row["body"]}))
        if not page:
            return False
        page.reverse()
        if not display([item for _, item in page]):
            return False
        with self.box.transaction() as db:
            if not self._valid(db, batch):
                return False
            for ref, _ in page:
                if self.policy._source(db, batch.room, ref[0], "read") != ref:
                    continue
                self.api.trace(db, ref[0], "original")
                db.execute("UPDATE receipts SET opened=coalesce(opened,?),cleared=1 WHERE seq=?", (now, ref[0]))
                db.execute("UPDATE encounters SET contact='original' WHERE seq=?", (ref[0],))
        self.handles.pop(handle, None)
        return True
