"""Operator projections. Never return native IDs, message text or model output."""
from dataclasses import asdict
import hmac
import json
import secrets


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
                entry = getattr(self.adapter, "entries", {}).get(room, {})
                watched = set(entry.get("watch", ()))
                notes = [dict(source=r["seq"], mode=r["mode"], permanent=bool(r["permanent"]),
                              diary=bool(r["diary"] and settings.diary), shared=bool(r["shared"] and settings.share),
                              person=token(r["actor"])[:8] if r["actor"] else None)
                         for r in db.execute("SELECT * FROM social_moments WHERE room=? AND version=? ORDER BY seq DESC",
                                             args) if live and settings.memory != "off"]
                if live:
                    self._archived(db, room, key, people)
                result.append(dict(id=key, managed=bool(entry), title=entry.get("label", ""), moments=notes,
                    watched_unread=sum(1 for r in rows if not r["cleared"] and r["actor"]
                                       and json.loads(r["actor"])[-1] in watched),
                    label=token(room.key)[:6], platform=room.platform,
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
                    alias=False, observations=[], names=[], archived=False, blocked=not self.api._allowed(db, actor),
                    refused=bool(db.execute("SELECT 1 FROM social_refusals WHERE actor=?", (actor,)).fetchone()),
                    watched=json.loads(actor)[-1] in getattr(self.adapter, "entries", {}).get(room, {}).get("watch", ()))
            person = people[actor]
            if r["contact"] == "original" and getattr(self.adapter, "entries", None):
                name = json.loads(db.execute("SELECT meta FROM receipts WHERE seq=?", (seq,)).fetchone()[0])["name"]
                if name and name not in person["names"]:
                    person["names"].append(name)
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

    def _archived(self, db, room, key, people):
        known = {a[1] for a in self.actors.values() if a[0] == room}
        for row in db.execute("""SELECT m.actor,max(m.seq),l.person FROM social_moments m
                LEFT JOIN links l USING(actor) WHERE m.room=? AND m.version=? AND m.actor IS NOT NULL
                GROUP BY m.actor""", (room.key, self.api.live(room).version)):
            actor, seq, linked = row
            if actor in known:
                continue
            ref = token(key, actor, seq, linked, "archive")
            self.actors[ref] = (room, actor, seq)
            people.append(dict(id=ref, person=token(linked or actor)[:8], linked=bool(linked),
                following=0, exchange=0, seen=0, alias=False, observations=[], names=[], archived=True,
                blocked=not self.api._allowed(db, actor),
                refused=bool(db.execute("SELECT 1 FROM social_refusals WHERE actor=?", (actor,)).fetchone())))

        if getattr(self.adapter, "entries", {}).get(room):
            known = {a[1] for a in self.actors.values() if a[0] == room}
            for actor, in db.execute("SELECT actor FROM social_refusals"):
                if actor in known or json.loads(actor)[:3] != [room.character, room.platform, room.account]:
                    continue
                ref = token(key, actor, "refused")
                self.actors[ref] = (room, actor, None)
                people.append(dict(id=ref, person=token(actor)[:8], linked=False, following=0, exchange=0,
                    seen=0, alias=False, observations=[], names=[], archived=True, blocked=True, refused=True,
                    refusal_only=True))

    def change(self, request, *, peers=()):
        data = self.overview()
        room = self.rooms.get(request.room)
        if not room or room.character != self.adapter.active_character():
            raise ValueError
        if request.action == "settings" and request.settings:
            old = self.api.controls[room]
            from dataclasses import replace
            settings = replace(old, revision=old.revision+1, **request.settings.model_dump(exclude_unset=True))
            if settings.share and (room.platform != "onebot" or room in getattr(self.adapter, "private_views", {})):
                raise ValueError
            self.api.restrict(room, settings)
            return 1
        if request.action == "retract":
            if not any(m["source"] == request.source for r in data if r["id"] == request.room for m in r["moments"]):
                raise ValueError
            from core.social_relations import Relations
            from core.social_disclosure import Disclosure
            if not Relations(Disclosure(self.api, self.adapter.active_character)).forget(room, request.source):
                with self.box.transaction() as db:
                    db.execute("DELETE FROM social_moments WHERE room=? AND seq=?", (room.key, request.source))
            return 1
        if request.action == "purge":
            count = self._count(room)
            self.box.purge(room)
            return count
        scope, actor, seq = self.actors[request.actor]
        if scope != room or (seq is None and request.action != "resume"):
            raise ValueError
        if request.action == "refuse":
            self.api.stop_contact(actor)
        elif request.action == "resume":
            with self.box.transaction() as db:
                db.execute("DELETE FROM social_refusals WHERE actor=?", (actor,))
        elif request.action == "link":
            other = self.actors.get(request.peer)
            for adapter in peers:
                if other or adapter.channels.box.path != self.box.path:
                    continue
                review = Review(adapter)
                review.overview()
                other = review.actors.get(request.peer)
            if not other or other[2] is None or other[0].character != room.character:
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
                archived = db.execute("""DELETE FROM social_moments WHERE room=? AND seq IN (
                    SELECT moment FROM moment_actors WHERE actor=?) AND seq NOT IN (SELECT seq FROM receipts)""",
                                      (room.key, actor)).rowcount
                for mid, in mids:
                    self.box._retire(db, room.key, mid)
                for scene, actors in db.execute("SELECT seq,actors FROM social_scenes WHERE room=?",
                                                (room.key,)).fetchall():
                    if actor in json.loads(actors):
                        db.execute("DELETE FROM social_scenes WHERE seq=?", (scene,))
                return len(mids) + archived
        else:
            raise ValueError
        return 1

    def _count(self, room):
        with self.box.transaction() as db:
            return db.execute("SELECT count(DISTINCT mid) FROM receipts WHERE room=?", (room.key,)).fetchone()[0]
