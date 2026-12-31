"""Rebuild conversation threads only from currently eligible, exposed originals."""
from dataclasses import dataclass, field
import json
import re

from core.social_disclosure import Disclosure


@dataclass
class Thread:
    key: str
    participants: set = field(default_factory=set)
    unanswered: set = field(default_factory=set)
    ids: list = field(default_factory=list)
    latest: float = 0
    participated: bool = False
    ended: bool = False


@dataclass(frozen=True)
class Attribution:
    seq: int
    thread: str
    speaker: str | None
    targets: tuple
    discussed: tuple
    forwarded_author: str | None
    missing_parent: bool
    question: bool
    evidence: str


class Topics:
    def __init__(self, policy: Disclosure, *, window=300):
        self.policy = policy
        self.api = policy.api
        self.window = window

    def snapshot(self, room, interpret=None):
        """Interpret is a bounded replay callback over visible originals, with no send authority."""
        threads, turns, by_mid, recent = {}, {}, {}, {}
        with self.api.box.transaction() as db:
            rows = db.execute("""SELECT seq,mid,meta,body,arrived,actor,refs,outcome
                FROM receipts JOIN encounters USING(seq) WHERE room=? AND opened IS NOT NULL
                AND body IS NOT NULL AND echo=0 AND automatic=0 ORDER BY seq""", (room.key,)).fetchall()
            rows = [r for r in rows if self.policy._source(db, room, r["seq"], "read")]
        for r in rows:
            seq, body = r["seq"], r["body"]
            meta = json.loads(r["meta"])
            speaker = r["actor"]
            stamp = r["arrived"]
            parent = by_mid.get(meta["reply_to"])
            missing = bool(meta["reply_to"] and not parent)
            topic = meta["topic"]
            prior, prior_time = recent.get(speaker, (None, 0))
            if stamp-prior_time > self.window:
                prior = None
            hint = interpret(body) if interpret else {}
            hint = hint if isinstance(hint, dict) else {}
            if type(hint.get("parent")) is not int:
                hint = {k: v for k, v in hint.items() if k != "parent"}
            question = bool(re.search(r"[？?]|(?:吗|呢|么)[。！ ]*$", body)) or hint.get("question") is True
            direct = tuple(dict.fromkeys(x for x in meta["mentions"] if x != "all"))
            replied = json.loads(r["refs"])[0]
            targets = direct or ((replied,) if replied else ())
            basis = "mention" if direct else "reply" if replied else "unknown"
            if parent and not targets and parent.speaker:
                targets = (json.loads(parent.speaker)[-1],)
                basis = "quote"
            key = f"native:{topic}" if topic else parent.thread if parent else None
            if not key and not missing and prior and not threads[prior.thread].ended:
                continuation = (hint.get("continues") is True or
                                bool(re.match(r"^(那|还有|以及|如果|那么|换成|再问)", body.strip())))
                if (continuation and (not targets or targets == prior.targets)
                        and not meta["forwarded_author"]):
                    key = prior.thread
                    if not targets and prior.targets and body.strip("？?。 ") != "你呢":
                        targets, basis = prior.targets, "continuation"
            if not key and not missing and hint.get("parent") in turns:
                candidate = turns[hint["parent"]]
                if stamp-threads[candidate.thread].latest <= self.window:
                    key = candidate.thread
            if not key:
                key = f"local:{seq}"
            thread = threads.setdefault(key, Thread(key))
            if thread.ended and not parent and not topic:
                key = f"local:{seq}"
                thread = threads.setdefault(key, Thread(key))
            if speaker:
                thread.participants.add(speaker)
            thread.ids.append(seq)
            thread.latest = stamp
            thread.ended = hint.get("closed") is True
            if parent and not question and hint.get("answered") is True:
                thread.unanswered.discard(parent.seq)
            if question and r["outcome"] != "confirmed":
                thread.unanswered.add(seq)
            thread.participated |= r["outcome"] == "confirmed"
            names = hint.get("discussed")
            discussed = tuple(x for x in names if isinstance(x, str)) if isinstance(names, list) else ()
            turn = Attribution(seq, key, speaker, targets, discussed, meta["forwarded_author"],
                               missing, question, basis)
            by_mid[r["mid"]] = turns[seq] = turn
            if speaker:
                recent[speaker] = (turn, stamp)
        return threads, turns

    def summary_clues(self, room):
        """Return locators only. Summary exposure does not qualify for exact attribution."""
        with self.api.box.transaction() as db:
            ids = db.execute("""SELECT seq FROM encounters JOIN receipts USING(seq)
                WHERE room=? AND contact='summary' AND opened IS NULL""", (room.key,)).fetchall()
            return [r[0] for r in ids if self.policy._source(db, room, r[0], "read")
                    and self.policy._source(db, room, r[0], "summary")]

    def revision(self, room, thread):
        """Check structural activity only; never load unread bodies."""
        with self.api.box.transaction() as db:
            rows = db.execute("""SELECT seq,mid,rev,meta,actor,arrived FROM receipts JOIN encounters USING(seq)
                WHERE room=? AND body IS NOT NULL AND echo=0 AND automatic=0 ORDER BY seq""",
                              (room.key,)).fetchall()
            result, mids = [], set()
            for row in rows:
                meta = json.loads(row["meta"])
                if not self.api._get(db, room, row["seq"]):
                    continue
                if (row["seq"] in thread.ids or meta["reply_to"] in mids or
                        (meta["topic"] and thread.key == f"native:{meta['topic']}")):
                    result.append((row["seq"], row["rev"]))
                    mids.add(row["mid"])
            return tuple(result)
