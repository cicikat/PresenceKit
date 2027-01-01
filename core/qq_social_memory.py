"""Role-selected notes with room-local evidence and independently retained sources."""
import json

from core import qq_adapter
from core.social_life import Life
from core.social_relations import Relations, AXES


class Memory:
    def __init__(self, runtime):
        self.rt = runtime
        self.api = runtime.api
        self.policy = runtime.policy
        self.box = runtime.box
        self.relations = Relations(runtime.policy)
        self.life = Life(runtime.history, owner=lambda: runtime.owner, clearance=lambda room, seq: None)

    def _valid(self, db, room, ids, summary):
        if self.api.controls[room].memory == "off" or not self.rt.current():
            return False
        for seq in ids:
            ref = self.rt.policy._source(db, room, seq, "retain")
            if (not ref or ref != self.rt.policy._source(db, room, seq, "read")
                    or db.execute("SELECT 1 FROM social_forgotten WHERE seq=?", (seq,)).fetchone()):
                return False
            row = self.api._get(db, room, seq)
            if (not row or row["automatic"] or row["echo"] or not row["actor"]
                    or not self.api._allowed(db, row["actor"])
                    or (room.platform == "onebot" and qq_adapter.is_blacklisted(json.loads(row["actor"])[-1]))):
                return False
            if summary:
                if (not self.rt.policy._source(db, room, seq, "summary")
                        or not db.execute("SELECT 1 FROM digest_views WHERE seq=? AND token=?", (seq, ref[2])).fetchone()):
                    return False
            elif row["contact"] != "original":
                return False
        return True

    async def reflect(self, room, ids, *, summary=None):
        from core.qq_social_cycle import messages
        ids = tuple(dict.fromkeys(ids))
        seq = ids[0]
        control = self.api.controls[room]
        with self.box.transaction() as db:
            if not self._valid(db, room, ids, summary is not None):
                return
            if db.execute("SELECT 1 FROM social_moments WHERE seq=?", (seq,)).fetchone():
                return
            src = self.api._get(db, room, seq)
            mode = "summary" if summary is not None else (
                "participated" if src["outcome"] == "confirmed" else "original")
            text = summary if summary is not None else db.execute(
                "SELECT body FROM receipts WHERE seq=?", (seq,)).fetchone()[0]
            epoch = self.rt.policy._epoch(db)
        answer = await self.rt.ask("decision", messages(self.rt, "reflect",
            "只根据这个来源选择是否记住。返回 JSON 对象，不记返回空对象。记住则提供 gist 概述、"
            "mood (neutral/glad/tired/curious/uneasy)、interest (normal/more/less)、"
            "diary 是否作为本人日记素材。仅看摘要不能当作亲身交谈。"
            "原文可附 form (statement/observed/report/inference/joke)，changes 各维度为 1 或 -1。"
            "只有发言人自己的公开话题，适合与本人私下继续时，才可选 shared=true。"
            "不要替任何人确认约定。", dict(mode=mode, content=text, axes=sorted(AXES))))
        if not isinstance(answer, dict) or not isinstance(answer.get("gist"), str) or not answer["gist"].strip():
            return
        gist = answer["gist"].strip()
        mood, interest = answer.get("mood", "neutral"), answer.get("interest", "normal")
        if mood not in ("neutral", "glad", "tired", "curious", "uneasy"):
            mood = "neutral"
        if interest not in ("normal", "more", "less"):
            interest = "normal"
        private = room in self.rt.guests.senders
        form, changes = "summary", {}
        expires = float("inf")
        with self.box.transaction() as db:
            if (not self._valid(db, room, ids, summary is not None) or self.rt.policy._epoch(db) != epoch
                    or control != self.api.controls[room]):
                return
        if summary is None:
            async def impression(_):
                return dict(form=answer.get("form", "inference"), note=gist, changes=answer.get("changes", {}))
            await self.relations.extract(room, seq, impression)
            with self.box.transaction() as db:
                observation = db.execute("SELECT form,changes FROM social_observations WHERE seq=? AND removed=0",
                                         (seq,)).fetchone()
                form, changes = (observation[0], json.loads(observation[1])) if observation else ("inference", {})
            if not private:
                self.rt.history.record(room, seq, "heard", gist, expires=expires)
        if not private:
            async def feeling(_):
                return dict(mood=mood, interest=interest)
            await self.life.reflect(room, seq, feeling, expires=expires)
        with self.box.transaction() as db:
            if (not self._valid(db, room, ids, summary is not None) or self.rt.policy._epoch(db) != epoch
                    or control != self.api.controls[room]):
                return
            shared = (not private and control.share and answer.get("shared") is True
                      and form in ("statement", "observed") and self.rt.policy._source(db, room, seq, "repeat") is not None)
            inserted = db.execute("""INSERT OR IGNORE INTO social_moments VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (seq, room.key, src["generation"], None if summary is not None else src["actor"],
                 self.box.clock(), mode, gist, form, json.dumps(changes), mood, interest,
                 control.diary and answer.get("diary") is True, shared, control.memory == "durable")).rowcount
            if inserted:
                db.executemany("""INSERT INTO moment_sources SELECT ?,room,mid,seq FROM receipts WHERE seq=?""",
                               ((seq, i) for i in ids))
                db.executemany("""INSERT OR IGNORE INTO moment_actors SELECT ?,actor FROM encounters WHERE seq=?""",
                               ((seq, i) for i in ids))
                self.api.trace(db, seq, "memory_saved")

    def _notes(self, db, room):
        grant = self.api.live(room)
        if not grant or self.api.controls[room].memory == "off" or not self.api.current(db, room):
            return []
        self.box._trim(db, room.key)
        return [r for r in db.execute("""SELECT * FROM social_moments WHERE room=? AND version=? ORDER BY seq""",
                                      (room.key, grant.version))
                if (r["mode"] != "summary" or grant.summarize)
                and all(self.api._allowed(db, a) and (room.platform != "onebot" or not qq_adapter.is_blacklisted(json.loads(a)[-1]))
                        for a, in db.execute("SELECT actor FROM moment_actors WHERE moment=?", (r["seq"],)))]

    def personal_state(self, room):
        with self.box.transaction() as db:
            notes = self._notes(db, room)
            return (notes[-1]["mood"], notes[-1]["interest"]) if notes else ("neutral", "normal")

    def diary_candidates(self, room):
        with self.box.transaction() as db:
            return [dict(mode=r["mode"], at=r["at"], gist=r["gist"]) for r in self._notes(db, room)
                    if r["diary"] and self.api.controls[room].diary]

    def context(self, room, seq):
        with self.box.transaction() as db:
            source = self.api._get(db, room, seq)
            if not source or not source["actor"] or not self.api._allowed(db, source["actor"]):
                return {}
            actor = source["actor"]
            notes = self._notes(db, room)
            linked = {actor}
            linked.update(r[0] for r in db.execute("""SELECT actor FROM links WHERE person=(
                SELECT person FROM links WHERE actor=?)""", (actor,)))
            facts = [dict(mode=r["mode"], form=r["form"], gist=r["gist"], changes=json.loads(r["changes"]))
                     for r in notes if not r["actor"] or r["actor"] in linked]
            result = dict(experiences=facts)
            if room in self.rt.guests.senders:
                result["history"] = [dict(text=r["body"], reply=r["reply"]) for r in db.execute("""
                    SELECT r.seq,r.body,x.body AS reply FROM receipts r JOIN encounters e USING(seq)
                    LEFT JOIN social_responses x USING(seq)
                    WHERE room=? AND actor=? AND r.opened IS NOT NULL AND r.seq<? ORDER BY r.seq""",
                    (room.key, actor, seq)) if self.rt.policy._source(db, room, r["seq"], "read")]
                if self.api.controls[room].memory != "off":
                    result["shared_topics"] = [r["gist"] for group in self.rt.inbox.subs
                        if group.account == room.account and self.api.controls[group].share
                        for r in self._notes(db, group) if r["shared"] and r["actor"] in linked]
        result["names"] = [p.name for p in self.rt.attention.ids.names(room, actor)]
        result["aliases"] = [name for kind, name in self.api.visible(room, actor) if kind == "name"]
        return result

    def remember_reply(self, room, seq, text):
        if room in self.rt.guests.senders:
            with self.box.transaction() as db:
                if self.rt.policy._source(db, room, seq, "repeat"):
                    db.execute("INSERT OR REPLACE INTO social_responses VALUES(?,?,?)", (seq, text, self.box.clock()))
