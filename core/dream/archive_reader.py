"""Bounded dream-only projection. The caller supplies a frozen, authorized subject."""
import hashlib
import json
import math
import re
import secrets
import stat
import time
from collections import Counter
from itertools import islice

from core.data_paths import safe_character_id, safe_user_id
from core.dream.dream_state import DREAM_ARTIFACT_SENTINEL, read_state_checked
from core.dream.session_control import validated_dream_id
from core.memory.temporal_query import parse_query_time_range
from core.sandbox import get_paths

_KEY = secrets.token_bytes(32)
_MAX = 2 * 1024 * 1024
_CONTROL = re.compile(r"<(dream_control|scenario_control|think|tool_call)\b[^>]*>.*?(?:</\1\s*>|\Z)", re.I | re.S)


def _read(path, limit):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
        raise ValueError("invalid")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) != info.st_size or path.lstat().st_mtime_ns != info.st_mtime_ns:
        raise ValueError("changed")
    return data, info


def close_evidence(cid, did, world, completion, scripted):
    try:
        folder = get_paths().dreams_archive_dir(char_id=cid)
        raw, _ = _read(folder / f"dream_{validated_dream_id(did)}.jsonl", _MAX)
        return dict(mode="scenario" if scripted else "sandbox", world=world[:96],
                    completion=completion, digest=hashlib.sha256(raw).hexdigest())
    except (ValueError, OSError):
        return None  # never obstruct a hard exit


def _reference(expiry, *values):
    payload = json.dumps([expiry, *values], ensure_ascii=True).encode()
    return f"{expiry}." + hashlib.blake2s(payload, key=_KEY, digest_size=16).hexdigest()


def _rows(data, did, uid, cid):
    result = []
    for index, raw in enumerate(data.splitlines(), 1):
        row = json.loads(raw)
        if (not isinstance(row, dict) or row.get("dream_id") != did
                or row.get("uid", uid) != uid or row.get("user_id", uid) != uid
                or row.get("char_id", cid) != cid or row.get("branch_from")
                or row.get("dream_mode", "sandbox") != "sandbox"
                or any(row.get(k) != v for k, v in DREAM_ARTIFACT_SENTINEL.items())):
            raise ValueError("conflict")
        if row.get("role") not in ("user", "assistant") or row.get("hidden") or row.get("private"):
            continue
        ts = float(row["ts"])
        if not math.isfinite(ts) or ts <= 0 or not isinstance(row["content"], str):
            raise ValueError("corrupt")
        text = _CONTROL.sub("", row["content"]).strip().replace(did, "[梦境]")
        if text:
            result.append((index, row["role"], text, ts))
    if not result:
        raise ValueError("empty")
    return result


def _fragment(meta, row, pos=0):
    index, role, text, _ = row
    start = max(0, min(pos - 90, len(text) - 260))
    return dict(meta, line=index, role=role, text=text[start:start+260],
                truncated=len(text) > 260)


def _evidence(summaries, records, uid, cid, did):
    matched = [r for r in records if r.get("dream_id") == did and r.get("recall")]
    path = summaries / f"dream_{did}.summary.json"
    try:
        summary = json.loads(_read(path, 256 * 1024)[0])
    except FileNotFoundError:
        summary = None
    else:
        if (not isinstance(summary, dict) or summary.get("dream_id") != did
                or summary.get("dream_mode") != "sandbox" or summary.get("branch_from")
                or summary.get("archive_ok") is not True):
            raise ValueError("isolated")
        matched.append(summary)
    if not matched:
        raise ValueError("missing")
    proof = matched[0]["recall"]
    if any(r.get("uid") != uid or r.get("char_id") != cid or r.get("recall") != proof for r in matched):
        raise ValueError("conflict")
    if not isinstance(proof, dict) or proof.get("mode") != "sandbox":
        raise ValueError("isolated")
    return proof


def query(uid, cid, *, keyword="", time_filter="", world="", ref="", line=0,
          window=2, page=0, diagnostics=None):
    """No text or identifiers in diagnostics. Page is zero based."""
    counts = diagnostics if diagnostics is not None else Counter()
    empty = dict(items=[], more=False)
    now = time.time()
    try:
        uid, cid = safe_user_id(uid), safe_character_id(cid)
        state, ok = read_state_checked(uid)
        if not ok:
            return dict(empty, status="unavailable")
        paths = get_paths()
        folder = paths.dreams_archive_dir(char_id=cid)
        summaries = paths.dreams_summaries_dir(char_id=cid)
        lifecycle = paths.dreams_exit_lifecycle_path(char_id=cid)
        records = json.loads(_read(lifecycle, _MAX)[0]) if lifecycle.exists() else []
        if not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
            return dict(empty, status="unavailable")
        files = list(islice(folder.glob("dream_*.jsonl"), 257))
        period = parse_query_time_range(time_filter, now)
        if time_filter and not period and time_filter not in ("上次", "上一次", "最近"):
            return dict(empty, status="invalid")
        if not (0 <= page <= 256 and 0 <= window <= 3 and 0 <= line and len(keyword) <= 96):
            return dict(empty, status="invalid")
    except (OSError, ValueError, TypeError, RecursionError):
        return dict(empty, status="unavailable")
    expiry = int(now) + 900
    if ref:
        if not re.fullmatch(r"\d{1,12}\.[a-f0-9]{32}", ref):
            return dict(empty, status="expired")
        expiry = int(ref.split(".")[0])
        if expiry <= now:
            return dict(empty, status="expired")
    hits = []
    partial = len(files) > 256
    scanned = 0
    for path in files[:256]:
        try:
            did = validated_dream_id(path.stem[6:])
            if did == state.get("dream_id"):
                counts["active"] = counts.get("active", 0) + 1
                continue
            proof = _evidence(summaries, records, uid, cid, did)
            raw, info = _read(path, _MAX)
            scanned += len(raw)
            if scanned > 32 * 1024 * 1024:
                partial = True
                break
            digest = hashlib.sha256(raw).hexdigest()
            if digest != proof["digest"]:
                raise ValueError("conflict")
            token = _reference(expiry, uid, cid, did, digest, info.st_ino, info.st_mtime_ns)
            if ref and token != ref:
                continue
            rows = _rows(raw, did, uid, cid)
            ts = rows[0][3]
            place = proof["world"].replace(did, "[梦境]")
            if world not in place or (period and not period[0] <= ts < period[1]):
                continue
            meta = dict(ref=token, started_at=ts, world=place, completion=proof["completion"])
            if ref and not keyword:
                center = next((i for i, r in enumerate(rows) if r[0] == line), -1) if line else len(rows)-1
                if center < 0:
                    return dict(empty, status="invalid")
                start, end = max(0, center-window), center+window+1
                return dict(items=[_fragment(meta, r, len(r[2]) if r[0] == line else 0)
                                   for r in rows[start:end]], status="ok", before=start > 0, more=end < len(rows))
            if not keyword:
                hits.append((0, -ts, _fragment(meta, rows[0])))
                continue
            terms = keyword.split()
            best = None
            for row in rows:
                pos = row[2].lower().find(keyword.lower())
                if pos >= 0:
                    best = (0, -ts, _fragment(meta, row, pos))
                elif best is None and terms and all(t in row[2] for t in terms):
                    best = (1, -ts, _fragment(meta, row, row[2].find(terms[0])))
            if best:
                hits.append(best)
            elif keyword in place:
                hits.append((2, -ts, _fragment(meta, rows[0])))
        except (ValueError, TypeError, AttributeError, KeyError, OSError, OverflowError, RecursionError) as exc:
            reason = str(exc) if str(exc) in ("conflict", "missing", "isolated") else "damaged"
            counts[reason] = counts.get(reason, 0) + 1
            partial |= reason == "damaged"
    counts["bytes"] = scanned
    hits.sort(key=lambda h: (h[0], h[1], h[2]["ref"]))
    if time_filter in ("上次", "上一次"):
        hits = sorted(hits, key=lambda h: h[1])[:1]
    size = 3 if keyword else 5
    items = [h[2] for h in hits[page*size:(page+1)*size]]
    return dict(items=items, more=len(hits) > (page+1)*size,
                status="partial" if partial else "ok" if items else "expired" if ref else "empty")
