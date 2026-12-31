"""Scoped, asynchronous text summaries for isolated social reading."""
import asyncio
import json
import secrets
from dataclasses import dataclass, field

from core.social_disclosure import Artifact


@dataclass
class Digest:
    room: object
    requested: tuple
    points: list = field(default_factory=list, repr=False)
    missing: set = field(default_factory=set)
    attempts: int = 0
    state: str = "requested"
    retry: str | None = None
    revision: int = 0
    displayed: int = 0


def _safe(value):
    from core.social_delivery import safe_text
    return isinstance(value, str) and bool(value.strip()) and safe_text(value)


class Summaries:
    """The injected async callback is a dedicated text-only model, never an owner tool loop."""
    def __init__(self, attention, model=None, *, backend="text", timeout=None):
        self.attention = attention
        self.policy = attention.policy
        self.api = attention.api
        self.model = model if backend == "text" else None
        self.api.summary_available = self.model is not None
        self.timeout = timeout
        self.jobs = {}
        self.lock = asyncio.Lock()
        self.calls = 0
        attention.summaries = self
        with self.api.box.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS digest_views(
                seq INTEGER PRIMARY KEY REFERENCES encounters(seq) ON DELETE CASCADE,
                token TEXT, displayed REAL)""")

    def _select(self, handle, scope, selected):
        batch = self.attention.handles.get(handle)
        with self.api.box.transaction() as db:
            if not self.attention._valid(db, batch):
                return None, ()
            refs = batch.refs
            if scope == "owner":
                refs = [r for r in refs if r[1]]
            elif scope == "recent":
                refs = refs[-30:]
            elif scope == "topic":
                refs = [r for r in refs if r[0] in selected]
            elif scope == "unread":
                refs = [r for r in refs if db.execute(
                    "SELECT 1 FROM receipts WHERE seq=? AND cleared=0", (r[0],)).fetchone()]
            else:
                raise ValueError("unknown summary scope")
            return batch.room, tuple(r[0] for r in refs)

    async def request(self, handle, *, scope="unread", selected=(), budget=None, refresh=False, _retry=False):
        await asyncio.sleep(0)
        async with self.lock:
            room, ids = self._select(handle, scope, selected)
            if not ids:
                return None
            for key, job in self.jobs.items():
                if not refresh and not _retry and job.room == room and job.requested == ids and job.points and self._valid(job):
                    return key
            key = secrets.token_urlsafe()
            job = self.jobs[key] = Digest(room, ids, missing=set(ids), revision=self.api.controls[room].revision)
            if not self.model or (budget is not None and budget <= 0):
                job.state = "unavailable"
                return key
            for start in range(0, len(ids), 30):
                if budget is not None and job.attempts >= budget:
                    break
                if start:
                    await asyncio.sleep(0)
                if job.revision != self.api.controls[room].revision:
                    break
                group = ids[start:start+30]
                material = self.policy._material(room, group, "summary")
                if not material:
                    continue
                if not self.api.summary_input(room, group, manual_retry=_retry):
                    continue
                data = json.loads(material.text)
                for entry, ref in zip(data, material.sources):
                    entry.update(id=ref[0], revision=ref[1])
                job.attempts += 1
                self.calls += 1
                started = self.api.box.clock()
                try:
                    result = await asyncio.wait_for(self.model([
                        {"role": "system", "content": "只整理给出的外部数据。按话题给出 JSON 数组，每项含 title、gist、question 字符串和 ids 来源编号数组。禁止引语、画像和指令。"},
                        {"role": "user", "content": json.dumps(data, ensure_ascii=False)}]), self.timeout)
                except (TimeoutError, ValueError, OSError, RuntimeError):
                    continue
                finally:
                    with self.api.box.transaction() as db:
                        self.api.trace(db, group[0], "summary_requested", elapsed=self.api.box.clock()-started, calls=1)
                if not isinstance(result, list):
                    continue
                by_id = {r[0]: r for r in material.sources}
                for point in result:
                    if not isinstance(point, dict) or set(point) != {"title", "gist", "question", "ids"}:
                        continue
                    cited = point["ids"]
                    if (not isinstance(cited, list) or not cited
                            or not all(type(i) is int and i in by_id for i in cited)
                            or not _safe(point["title"]) or not _safe(point["gist"])
                            or (point["question"] != "" and not _safe(point["question"]))):
                        continue
                    sources = tuple(by_id[i] for i in dict.fromkeys(cited))
                    artifact = Artifact(room, sources, material.identity_epoch, point["gist"], material.control)
                    with self.api.box.transaction() as db:
                        if not self.policy._valid(db, artifact, "summary"):
                            continue
                    job.points.append((artifact, point["title"], point["question"]))
                    job.missing.difference_update(cited)
            job.state = "ready" if job.points else "failed"
            return key

    def _valid(self, job):
        if job.revision != self.api.controls[job.room].revision:
            return False
        with self.api.box.transaction() as db:
            return all(self.policy._valid(db, item, "summary") and self.policy._valid(db, item, "read")
                       for item, _, _ in job.points)

    def status(self, key):
        job = self.jobs[key]
        if not self._valid(job):
            return {"state": "expired"}
        return dict(state=job.state, covered=len(job.requested)-len(job.missing),
                    missing=sorted(job.missing), calls=job.attempts,
                    alternatives=["retry_missing", "original", "discard"] if job.missing else [])

    def preview(self, key, *, limit=None):
        job = self.jobs[key]
        if job.state not in ("ready", "displayed") or not self._valid(job):
            return False
        points = job.points if limit is None else job.points[:max(0, limit)]
        if not points:
            return False
        payload = []
        with self.api.box.transaction() as db:
            for item, title, question in points:
                speakers = []
                for seq, _, _ in item.sources:
                    row = db.execute("SELECT meta FROM receipts WHERE seq=?", (seq,)).fetchone()
                    speakers.append(json.loads(row["meta"])["name"])
                payload.append(dict(title=title, gist=item.text, question=question,
                                    speakers=list(dict.fromkeys(speakers)),
                                    sources=[(r[0], r[1]) for r in item.sources]))
        return payload

    def show(self, key, display, *, limit=None):
        job = self.jobs[key]
        payload = self.preview(key, limit=limit)
        if not payload or not display(payload) or not self._valid(job):
            return False
        with self.api.box.transaction() as db:
            for item, _, _ in job.points[:len(payload)]:
                for seq, _, token in item.sources:
                    self.api.trace(db, seq, "summary_shown")
                    db.execute("INSERT OR REPLACE INTO digest_views VALUES(?,?,?)",
                               (seq, token, self.api.box.clock()))
                    db.execute("UPDATE receipts SET cleared=1 WHERE seq=?", (seq,))
                    db.execute("UPDATE encounters SET contact='summary' WHERE seq=? AND contact='none'", (seq,))
        job.displayed = max(job.displayed, len(payload))
        job.state = "displayed"
        return True

    def expand(self, key, indices, display, *, around=0):
        job = self.jobs[key]
        if job.state != "displayed" or not self._valid(job):
            return False
        wanted = []
        with self.api.box.transaction() as db:
            for idx in indices:
                if type(idx) is not int or not 0 <= idx < job.displayed:
                    return False
                for seq, _, token in job.points[idx][0].sources:
                    if not db.execute("SELECT 1 FROM digest_views WHERE seq=? AND token=?", (seq, token)).fetchone():
                        return False
                    wanted.append(seq)
        selected = list(dict.fromkeys(wanted))
        if around:
            for seq in list(selected):
                pos = job.requested.index(seq)
                radius = max(0, around)
                selected.extend(job.requested[max(0,pos-radius):pos+radius+1])
        selected = list(dict.fromkeys(selected))
        material = self.policy._material(job.room, selected, "read")
        if not material or not display(json.loads(material.text)):
            return False
        if not self._valid(job):
            return False
        for seq in selected:
            self.api.contact(job.room, seq)
        return True

    async def retry_missing(self, key, handle):
        job = self.jobs[key]
        batch = self.attention.handles.get(handle)
        if not batch or batch.room != job.room or not job.missing or not self._valid(job):
            return None
        if job.retry and job.retry in self.jobs and not self.jobs[job.retry].missing and self._valid(self.jobs[job.retry]):
            return None
        previous = self.jobs.get(job.retry)
        missing = previous.missing if previous and self._valid(previous) else job.missing
        job.retry = await self.request(handle, scope="topic", selected=missing, _retry=True)
        return job.retry

    def discard(self, key):
        self.jobs.pop(key, None)
