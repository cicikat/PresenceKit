"""Operator projections. Never return native IDs, message text or model output."""
from dataclasses import asdict
import hmac
import json
import secrets

from core.social_channels import Controls

_KEY = secrets.token_bytes(32)


def token(*parts):
    return hmac.digest(_KEY, json.dumps(parts).encode(), "sha256").hex()[:24]


class Review:
    def __init__(self, adapter):
        self.adapter = adapter
        self.api = adapter.channels
        self.box = self.api.box
        self.rooms = {}
        self.actors = {}

    def overview(self):
        if self.adapter.active_character() != self.box.character:
            return []
        result = []
        views = list(self.adapter.review_rooms())
        with self.box.transaction() as db:
            for room, view in views:
                if room.character != self.box.character or not self.api.current(db, room):
                    continue
                self.box._trim(db, room.key)
                settings = self.api.controls[room]
                grant = self.api.grants[room]
                key = token(room.key, grant.version, settings.revision)
                self.rooms[key] = room
                rows = db.execute("""SELECT seq, arrived, cleared, actor, contact, directed, outcome,
                    automatic, echo, subject, person FROM receipts JOIN encounters USING(seq)
                    LEFT JOIN links USING(actor) WHERE room=? AND generation=? AND body IS NOT NULL
                    ORDER BY seq DESC""", (room.key, grant.version)).fetchall()
                filters = """ FROM social_trace t
                    JOIN receipts USING(seq) JOIN encounters USING(seq)
                    WHERE room=? AND generation=? AND body IS NOT NULL"""
                args = (room.key, grant.version)
                counts = dict(db.execute("SELECT action,count(*)" + filters + " GROUP BY action", args))
                events = db.execute("""SELECT t.seq,action,at,duration,calls FROM social_trace t
                    JOIN receipts USING(seq) JOIN encounters USING(seq)
                    WHERE room=? AND generation=? AND body IS NOT NULL ORDER BY t.rowid DESC""",
                    (room.key, grant.version)).fetchall()
                counts["received"] = len(rows)
                timeline = [dict(e) for e in events]
                timeline.extend(dict(seq=r["seq"], action="received", at=r["arrived"], duration=0, calls=0)
                                for r in rows)
                timeline.sort(key=lambda x: (x["at"], x["seq"]), reverse=True)
                live = self.api.live(room)
                people = self._people(db, room, key, rows) if live else []
                result.append(dict(id=key, label=token(room.key)[:6], platform=room.platform,
                    settings=asdict(settings), state=view["state"] if live else "disabled",
                    visibility=view["visibility"] if live else "none", configured=view["configured"],
                    live_send=bool(live and live.live_send and view["state"] == "live"),
                    stops=view.get("stops", []), route=self.api.summary_available, summary=bool(live and live.summarize), simulation=bool(live and live.reply_kinds and view["state"] == "simulation"),
                    counts=counts, unread=sum(not r["cleared"] for r in rows),
                    timeline=timeline, people=people))
        return result

    def _people(self, db, room, key, rows):
        people = {}
        for r in rows:
            actor, seq = r["actor"], r["seq"]
            if (not actor or r["contact"] == "none" or r["echo"] or r["automatic"]
                    or r["subject"] not in ("person", "unknown")
                    or json.loads(actor)[3].startswith("delegated:")
                    or not self.api._permits(db, seq, "retain")
                    or not self.api._permits(db, seq, "read")):
                continue
            if actor not in people:
                ref = token(key, actor, seq, r["person"])
                self.actors[ref] = (room, actor, seq)
                people[actor] = dict(id=ref, person=token(r["person"] or actor)[:8],
                    linked=bool(r["person"]), following=0, exchange=0, seen=0,
                    alias=False, observations=[])
            person = people[actor]
            level = "following" if r["contact"] == "follow" else "seen"
            if r["directed"] and r["outcome"] == "confirmed":
                level = "exchange"
            person[level] += 1
            person["alias"] |= bool(db.execute("""SELECT 1 FROM impressions WHERE seq=?
                AND category='name' AND destination=?""", (seq, room.key)).fetchone())
        if people and db.execute("SELECT 1 FROM sqlite_master WHERE name='social_observations'").fetchone():
            from core.social_disclosure import Disclosure
            # Read existing relations only, without initializing optional stores inside this transaction.
            policy = Disclosure(self.api, self.adapter.active_character)
            for row in db.execute("""SELECT o.*,e.actor FROM social_observations o
                    JOIN encounters e ON e.seq=o.subject JOIN receipts r ON r.seq=o.seq
                    WHERE r.room=? AND o.removed=0""", (room.key,)):
                if row["actor"] not in people:
                    continue
                if all(policy._source(db, room, ref[0], "retain") == tuple(ref)
                       and policy._source(db, room, ref[0], "read") == tuple(ref)
                       for ref in json.loads(row["refs"])):
                    people[row["actor"]]["observations"].append(dict(seq=row["seq"],
                        uncertain=row["direction"] != "outward" or row["form"] in ("report","joke","inference")))
        return list(people.values())

    def change(self, request, *, peers=()):
        data = self.overview()
        room = self.rooms.get(request.room)
        if not room or room.character != self.adapter.active_character():
            raise ValueError
        if request.action == "settings" and request.settings:
            old = self.api.controls[room]
            self.api.restrict(room, Controls(old.revision+1, **request.settings.model_dump()))
            return 1
        if request.action == "purge":
            count = self._count(room)
            self.box.purge(room)
            return count
        scope, actor, seq = self.actors[request.actor]
        if scope != room:
            raise ValueError
        if request.action == "link":
            other = self.actors.get(request.peer)
            for adapter in peers:
                if other or adapter.channels.box.path != self.box.path:
                    continue
                review = Review(adapter)
                review.overview()
                other = review.actors.get(request.peer)
            if not other or other[0].character != room.character:
                raise ValueError
            self.api.link([actor, other[1]], "manual")
        elif request.action == "split":
            self.api.split(actor)
        elif request.action == "alias" and request.alias and request.alias.strip():
            if not self.api.remember(room, seq, "name", request.alias):
                raise ValueError
        elif request.action == "correct":
            from core.social_disclosure import Disclosure
            from core.social_relations import Relations
            if not any(obs["seq"] == request.source for group in data for person in group["people"]
                       if person["id"] == request.actor for obs in person["observations"]):
                raise ValueError
            if not Relations(Disclosure(self.api, self.adapter.active_character)).forget(room, request.source):
                raise ValueError
        elif request.action == "forget":
            with self.box.transaction() as db:
                mids = db.execute("""SELECT DISTINCT mid FROM receipts JOIN encounters USING(seq)
                    WHERE room=? AND actor=?""", (room.key, actor)).fetchall()
                for mid, in mids:
                    self.box._retire(db, room.key, mid)
                for scene, actors in db.execute("SELECT seq,actors FROM social_scenes WHERE room=?",
                                                (room.key,)).fetchall():
                    if actor in json.loads(actors):
                        db.execute("DELETE FROM social_scenes WHERE seq=?", (scene,))
                return len(mids)
        else:
            raise ValueError
        return 1

    def _count(self, room):
        with self.box.transaction() as db:
            return db.execute("SELECT count(DISTINCT mid) FROM receipts WHERE room=?", (room.key,)).fetchone()[0]
