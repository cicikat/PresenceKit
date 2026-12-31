"""Persistent OneBot safety ledger. Never stores payloads or retries a write."""
from contextlib import closing, contextmanager
import hashlib
import json
import logging
import sqlite3
import time
import unicodedata

from core.sandbox import get_paths


def digest(value):
    if isinstance(value, str):
        value = " ".join(value.split())
    text = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(unicodedata.normalize("NFKC", text).strip().casefold().encode()).hexdigest()


@contextmanager
def transaction():
    path = get_paths().qq_outbound_store()
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=2)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS attempts (
            request TEXT PRIMARY KEY, generation TEXT, account TEXT, target TEXT, source TEXT,
            payload TEXT, peer TEXT, at REAL, state TEXT, cost INTEGER)""")
        db.execute("CREATE INDEX IF NOT EXISTS recent ON attempts(account, at)")
        db.execute("""CREATE TABLE IF NOT EXISTS stops (
            account TEXT, target TEXT, reason TEXT, until REAL, PRIMARY KEY(account,target))""")
        db.execute("""CREATE TABLE IF NOT EXISTS fences (
            account TEXT, target TEXT, at REAL, PRIMARY KEY(account,target))""")
        db.execute("CREATE TABLE IF NOT EXISTS risk_fences(account TEXT PRIMARY KEY, generation INTEGER)")
        db.execute("CREATE TABLE IF NOT EXISTS rejects (account TEXT PRIMARY KEY, total INTEGER)")
        db.execute("UPDATE attempts SET state='unknown' WHERE state IN ('reserved','written') AND at<?",
                   (time.time()-120,))
        db.execute("DELETE FROM attempts WHERE at < ?", (time.time()-86400,))
        db.execute("DELETE FROM fences WHERE at < ?", (time.time()-86400,))
        db.execute("DELETE FROM stops WHERE until > 0 AND until <= ?", (time.time(),))
        yield db


def _stop(db, account, target, reason, until=0):
    if not target and reason != "manual":
        db.execute("""INSERT INTO risk_fences VALUES(?,1) ON CONFLICT(account)
                      DO UPDATE SET generation=generation+1""", (account,))
        db.execute("UPDATE stops SET reason=? WHERE account=? AND target='' AND reason='manual'",
                   (reason, account))
    db.execute("INSERT OR REPLACE INTO fences VALUES(?,?,?)", (account, target, time.time()))
    db.execute("""INSERT INTO stops VALUES(?,?,?,?) ON CONFLICT(account,target) DO UPDATE SET
        reason=excluded.reason, until=excluded.until WHERE stops.until>0 AND
        (excluded.until=0 OR excluded.until>stops.until)""", (account, target, reason, until))
    logging.getLogger(__name__).warning("QQ outbound paused: %s", reason)


def control(account, target="", *, resume=False, reason="manual"):
    with transaction() as db:
        if resume:
            if db.execute("DELETE FROM stops WHERE account=? AND target=? AND until=0", (account, target)).rowcount:
                db.execute("INSERT OR REPLACE INTO fences VALUES(?,?,?)", (account, target, time.time()))
        else:
            _stop(db, account, target, reason)


def snapshot(account):
    with transaction() as db:
        stops = [dict(target=t, reason=r, until=u) for t, r, u in db.execute(
            "SELECT target,reason,until FROM stops WHERE account=?", (account,))]
        count = db.execute("SELECT total FROM rejects WHERE account=?", (account,)).fetchone()
        states = dict(db.execute("SELECT state,count(*) FROM attempts WHERE account=? GROUP BY state",
                                 (account,)))
        return dict(account=account, stops=stops, denied=count[0] if count else 0, states=states)


def reserve(request, generation, account, target, body, source="", peer="", cost=1, created=None):
    group = target.startswith("g:")
    now = time.time()
    payload = digest(body)
    with transaction() as db:
        paused = db.execute("SELECT 1 FROM stops WHERE account=? AND target IN ('',?)",
                            (account, target)).fetchone()
        if created is not None:
            paused = paused or db.execute("SELECT 1 FROM fences WHERE account=? AND target IN ('',?) AND at>=?",
                                          (account, target, created)).fetchone()
        rows = db.execute("""SELECT target,source,payload,peer,at,cost FROM attempts
            WHERE account=? AND at>?""", (account, now-300)).fetchall()
        recent = [r for r in rows if r[4] > now-60]
        blocked = (paused or cost < 1 or sum(r[5] for r in recent)+cost > 30
                   or sum(r[5] for r in recent if r[0] == target)+cost > (3 if group else 20)
                   or any(r[2] == payload and (group or r[0] == target) for r in recent))
        if group:
            blocked = (blocked or sum(r[5] for r in recent if r[0].startswith("g:"))+cost > 8
                       or any(r[0] == target and (r[4] > now-10 or (source and r[1] == source))
                              for r in rows)
                       or (peer and sum(r[0] == target and r[3] == peer for r in rows) >= 2))
        if source:
            # A group event owns one write. Private turns may have several distinct parts.
            blocked = blocked or db.execute("""SELECT 1 FROM attempts WHERE account=? AND target=?
                AND source=? AND (? OR payload=?)""", (account, target, source, group, payload)).fetchone()
        if blocked:
            db.execute("""INSERT INTO rejects VALUES(?,1) ON CONFLICT(account)
                          DO UPDATE SET total=total+1""", (account,))
            return False
        db.execute("INSERT INTO attempts VALUES(?,?,?,?,?,?,?,?,?,?)",
                   (request, generation, account, target, source, payload, peer, now, "reserved", cost))
        return True


def finish(request, state, response=None):
    with transaction() as db:
        row = db.execute("""SELECT account,target FROM attempts WHERE request=?
                            AND state IN ('reserved','written')""", (request,)).fetchone()
        if not row:
            return
        db.execute("UPDATE attempts SET state=? WHERE request=?", (state, request))
        if state != "rejected":
            return
        account, target = row
        detail = " ".join(str(response.get(k, "")) for k in ("wording", "message", "msg")).lower()
        if any(s in detail for s in ("验证", "登录", "风险", "账号", "风控", "captcha", "login", "risk")):
            _stop(db, account, "", "risk")
        elif target.startswith("g:") and any(s in detail for s in ("禁言", "不在群", "移出", "muted", "not a member")):
            _stop(db, account, target, "group")
        elif any(s in detail for s in ("频率", "频繁", "rate limit", "too many")) or response.get("retcode") == 429:
            delay = response.get("retry_after")
            if type(delay) in (int, float) and delay > 0:
                _stop(db, account, "", "rate", time.time()+max(60, delay))
            else:
                _stop(db, account, "", "rate")
        elif any(s in detail for s in ("拒收", "拉黑", "blocked by")):
            _stop(db, account, target, "refused")
        else:
            _stop(db, account, "", "unclassified")
