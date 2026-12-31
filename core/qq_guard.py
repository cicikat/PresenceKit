"""Persistent OneBot safety ledger. Never stores payloads or retries a write."""
from contextlib import closing, contextmanager
import hashlib
import json
import logging
import math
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
        if not any(row[1] == "part" for row in db.execute("PRAGMA table_info(attempts)")):
            db.execute("ALTER TABLE attempts ADD COLUMN part TEXT DEFAULT ''")
        db.execute("CREATE INDEX IF NOT EXISTS origin ON attempts(account,target,source,part)")
        db.execute("""CREATE TABLE IF NOT EXISTS outcomes (
            account TEXT, target TEXT, reason TEXT, at REAL, PRIMARY KEY(account,target))""")
        db.execute("DELETE FROM outcomes WHERE at < ?", (time.time()-86400,))
        db.execute("CREATE INDEX IF NOT EXISTS recent ON attempts(account, at)")
        old = list(db.execute("PRAGMA table_info(stops)"))
        migrate = old and not any(row[1] == "reason" and row[5] for row in old)
        if migrate:
            db.execute("ALTER TABLE stops RENAME TO old_stops")
        db.execute("""CREATE TABLE IF NOT EXISTS stops (
            account TEXT, target TEXT, reason TEXT, until REAL, PRIMARY KEY(account,target,reason))""")
        if migrate:
            db.execute("INSERT INTO stops SELECT * FROM old_stops")
            db.execute("DROP TABLE old_stops")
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
    db.execute("INSERT OR REPLACE INTO fences VALUES(?,?,?)", (account, target, time.time()))
    db.execute("""INSERT INTO stops VALUES(?,?,?,?) ON CONFLICT(account,target,reason) DO UPDATE SET
        until=excluded.until WHERE stops.until>0 AND
        (excluded.until=0 OR excluded.until>stops.until)""", (account, target, reason, until))
    logging.getLogger(__name__).warning("QQ outbound paused: %s", reason)


def control(account, target="", *, resume=False, reason="manual"):
    with transaction() as db:
        if resume:
            if db.execute("DELETE FROM stops WHERE account=? AND target=? AND until=0", (account, target)).rowcount:
                db.execute("INSERT OR REPLACE INTO fences VALUES(?,?,?)", (account, target, time.time()))
        else:
            _stop(db, account, target, reason)


def group_notice(account, target, raw):
    duration = raw.get("duration") if raw.get("notice_type") == "group_ban" else None
    with transaction() as db:
        if raw.get("sub_type") == "lift_ban" or duration == 0:
            if db.execute("DELETE FROM stops WHERE account=? AND target=? AND reason='group'",
                          (account, target)).rowcount:
                db.execute("INSERT OR REPLACE INTO fences VALUES(?,?,?)", (account, target, time.time()))
        else:
            until = time.time()+duration if type(duration) is int and duration > 0 else 0
            _stop(db, account, target, "group", until)


def snapshot(account):
    with transaction() as db:
        stops = [dict(target=t, reason=r, until=u) for t, r, u in db.execute(
            "SELECT target,reason,until FROM stops WHERE account=?", (account,))]
        count = db.execute("SELECT total FROM rejects WHERE account=?", (account,)).fetchone()
        states = dict(db.execute("SELECT state,count(*) FROM attempts WHERE account=? GROUP BY state",
                                 (account,)))
        outcomes = [dict(target=t, reason=r, at=a) for t, r, a in db.execute(
            "SELECT target,reason,at FROM outcomes WHERE account=? ORDER BY at DESC", (account,))]
        return dict(account=account, stops=stops, denied=count[0] if count else 0, states=states,
                    outcomes=outcomes)


def _outcome(db, account, target, reason):
    db.execute("INSERT OR REPLACE INTO outcomes VALUES(?,?,?,?)", (account, target, reason, time.time()))


def _quota(db, account, target, now, cost):
    from core.qq_service import get_config
    cfg = get_config()
    limits = (cfg.get("qq") or {}).get("limits") or {}
    owner = str((cfg.get("scheduler") or {}).get("owner_id") or "").strip()
    scopes = ("group", "groups") if target.startswith("g:") else ("owner" if target == "p:"+owner else "guest",)
    for scope in scopes:
        limit = limits.get(scope)
        if type(limit) is not int or limit <= 0:
            continue
        used, = db.execute("""SELECT coalesce(sum(cost),0) FROM attempts
            WHERE account=? AND target LIKE ? AND at>? AND state!='cancelled'""",
            (account, "g:%" if scope == "groups" else target, now-60)).fetchone()
        if used + cost > limit:
            return "quota_" + scope
    return None


def reserve(request, generation, account, target, body, source="", peer="", cost=1, created=None, *, part=""):
    now = time.time()
    payload = digest(body)
    with transaction() as db:
        paused = db.execute("SELECT 1 FROM stops WHERE account=? AND target IN ('',?)",
                            (account, target)).fetchone()
        if created is not None:
            paused = paused or db.execute("SELECT 1 FROM fences WHERE account=? AND target IN ('',?) AND at>=?",
                                          (account, target, created)).fetchone()
        duplicate = source and db.execute("""SELECT 1 FROM attempts WHERE account=? AND target=?
            AND source=? AND (part=? OR part='')""", (account, target, source, part)).fetchone()
        reason = ("paused" if paused else "duplicate" if duplicate else "format" if cost < 1
                  else _quota(db, account, target, now, cost))
        if reason:
            _outcome(db, account, target, reason)
            db.execute("""INSERT INTO rejects VALUES(?,1) ON CONFLICT(account)
                          DO UPDATE SET total=total+1""", (account,))
            return False
        db.execute("INSERT INTO attempts VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                   (request, generation, account, target, source, payload, peer, now, "reserved", cost, part))
        return True


def finish(request, state, response=None):
    with transaction() as db:
        row = db.execute("""SELECT account,target FROM attempts WHERE request=?
                            AND state IN ('reserved','written')""", (request,)).fetchone()
        if not row:
            return
        db.execute("UPDATE attempts SET state=? WHERE request=?", (state, request))
        account, target = row
        if state != "rejected":
            if state in ("unknown", "failed", "cancelled"):
                _outcome(db, account, target, state)
            return
        response = response or {}
        detail = " ".join(str(response.get(k, "")) for k in ("wording", "message", "msg")).lower()
        delay = response.get("retry_after")
        until = time.time()+delay if type(delay) in (int, float) and delay > 0 and math.isfinite(delay) else 0
        if any(s in detail for s in ("账号验证", "安全验证", "验证码", "登录", "风险", "账号异常", "冻结", "风控",
                                     "captcha", "login", "risk", "verification required")) or detail.strip() == "验证":
            reason = "risk"
            _stop(db, account, "", reason)
        elif target.startswith("g:") and any(s in detail for s in ("禁言", "不在群", "移出", "muted", "not a member")):
            reason = "group"
            _stop(db, account, target, reason, until)
        elif any(s in detail for s in ("拒收", "拉黑", "blocked by", "refused")):
            reason = "refused"
            _stop(db, account, target, reason)
        elif any(s in detail for s in ("频率", "频繁", "限流", "rate limit", "too many")) or str(response.get("retcode")) == "429":
            reason = "rate" if until else "rate_pending"
            scope = target if response.get("scope") in ("target", "group", "user") else ""
            _stop(db, account, scope, reason, until)
        elif str(response.get("retcode")) in ("400", "413", "422") or any(
                s in detail for s in ("格式", "参数", "消息段", "过长", "format", "invalid param", "bad request", "too long")):
            reason = "format"
        else:
            reason = "unclassified"
        _outcome(db, account, target, reason)
