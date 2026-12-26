"""Per-archive decisions for owner-confirmed historical Dream sessions."""
import hashlib
import json
import secrets
import threading
import time
from collections import Counter
from itertools import islice

from core.data_paths import safe_character_id, safe_user_id
from core.dream.dream_state import read_state_checked
from core.dream.session_control import validated_dream_id
from core.safe_write import safe_write_json
from core.sandbox import get_paths

_LOCK = threading.Lock()
_KEY = secrets.token_bytes(32)


def _hash(*values, key=b""):
    return hashlib.blake2s(json.dumps(values, sort_keys=True).encode(), key=key).hexdigest()


def _path(uid, cid, did):
    return get_paths().dream_recall_access_dir(char_id=cid) / (_hash(uid, cid, did) + ".json")


def resolve(uid, cid, did, summary, records, digest, info):
    """Only evidence for this exact session may grant access. Missing fields need review."""
    matched = [r for r in records if r.get("dream_id") == did]
    evidence = matched + ([summary] if summary else [])
    if not evidence or not any(r.get("uid") == uid for r in evidence):
        raise ValueError("isolated")
    modes, proofs = set(), []
    for row in evidence:
        if (row.get("uid", uid) != uid or row.get("user_id", uid) != uid
                or row.get("char_id", cid) != cid or row.get("branch_from")
                or any(row.get(k) for k in ("deleted", "forgotten", "tombstone", "group_id", "mirror_core", "recall_isolated"))
                or row.get("archive_ok") is False):
            raise ValueError("isolated")
        if row.get("dream_mode"):
            modes.add(row["dream_mode"])
        proof = row.get("recall")
        if proof is not None:
            if not isinstance(proof, dict) or proof.get("digest") != digest:
                raise ValueError("conflict")
            modes.add(proof["mode"])
            proofs.append(proof)
    if modes - {"sandbox", "scenario"} or len(modes) > 1 or any(p != proofs[0] for p in proofs):
        raise ValueError("isolated")
    if proofs and not any(r.get("uid") == uid and r.get("char_id") == cid and r.get("recall") for r in evidence):
        raise ValueError("conflict")
    if not proofs and not summary:
        raise ValueError("missing")
    mode = next(iter(modes), "")
    source = proofs[0] if proofs else summary
    world = source.get("world", source.get("world_id")) or "未知"
    result = dict(mode=mode, world=str(world)[:96], completion=source.get("completion") or "unknown",
                  status="available", revision="", reviewable=False)
    # Authorship proves scope, never consent to recall scripted dialogue.
    if mode == "sandbox" and (proofs or (summary.get("char_id") == cid and summary.get("archive_ok") is True)):
        return result
    version = _hash(uid, cid, did, digest, info.st_ino, info.st_mtime_ns, info.st_ctime_ns, source)
    path = _path(uid, cid, did)
    if path.resolve() != path.absolute():
        raise ValueError("isolated")
    decision = {}
    if path.exists():
        from core.dream.archive_reader import _read
        data = json.loads(_read(path, 4096)[0])
        if data["version"] == version:
            decision = data
    revision = decision.get("revision", "")
    enabled = decision.get("enabled") is True
    return dict(result, status="available" if enabled else "pending", reviewable=True,
                version=version, revision=revision, decision=decision)


def _preview(version, revision, expires):
    return f"{expires}." + _hash(version, revision, expires, key=_KEY)


def inspect_access(uid, cid, did="", *, enabled=None, preview=""):
    from core.dream.archive_reader import _MAX, _read, _evidence, _rows
    uid, cid = safe_user_id(uid), safe_character_id(cid)
    state, ok = read_state_checked(uid)
    if not ok:
        raise ValueError("unavailable")
    paths = get_paths()
    root = paths.dreams_archive_dir(char_id=cid)
    summaries = paths.dreams_summaries_dir(char_id=cid)
    ledger = paths.dreams_exit_lifecycle_path(char_id=cid)
    records = json.loads(_read(ledger, _MAX)[0]) if ledger.exists() else []
    if not isinstance(records, list) or not all(isinstance(row, dict) for row in records):
        raise ValueError("unavailable")
    counts, reasons = Counter(), Counter()
    files = [root / f"dream_{validated_dream_id(did)}.jsonl"] if did else list(islice(root.glob("dream_*.jsonl"), 257))
    scanned = 0
    for path in files[:256]:
        try:
            name = validated_dream_id(path.stem[6:])
            if name == state.get("dream_id"):
                raise ValueError("active")
            raw, info = _read(path, _MAX)
            scanned += len(raw)
            if scanned > 32 * 1024 * 1024:
                break
            with _LOCK:
                proof = _evidence(summaries, records, uid, cid, name, hashlib.sha256(raw).hexdigest(), info)
                rows = _rows(raw, name, uid, cid, proof["mode"])
                if did:
                    result = dict(char_id=cid, status=proof["status"], reviewable=proof["reviewable"],
                                  visible_turns=len(rows), world=proof["world"])
                    if proof["reviewable"]:
                        version = proof["version"]
                        if enabled is not None:
                            expires = int(preview.split(".")[0])
                            if expires <= time.time():
                                raise ValueError("expired")
                            decision = proof["decision"]
                            if decision.get("request") == preview and decision.get("enabled") is enabled:
                                return {"status": proof["status"]}
                            if not secrets.compare_digest(preview, _preview(version, proof["revision"], expires)):
                                raise ValueError("expired")
                            if not safe_write_json(_path(uid, cid, did), dict(
                                version=version, enabled=enabled, request=preview, revision=secrets.token_hex(16)
                            )):
                                raise OSError("write")
                            return {"status": "available" if enabled else "pending"}
                        result["preview"] = _preview(version, proof["revision"], int(time.time()) + 600)
                    elif enabled is not None:
                        raise ValueError("isolated")
                    return result
                counts[proof["status"]] += 1
        except (ValueError, TypeError, AttributeError, KeyError, OSError, OverflowError, RecursionError) as exc:
            reason = str(exc) if str(exc) in {"isolated", "missing", "active", "conflict"} else "damaged"
            status = "isolated" if reason in {"isolated", "missing", "active"} else "damaged"
            if did:
                if enabled is not None:
                    raise ValueError("unavailable") from None
                return dict(char_id=cid, status=status, reviewable=False)
            counts[status] += 1
            reasons[reason] += 1
    return dict(counts=counts, reasons=reasons, partial=len(files) > 256 or scanned > 32 * 1024 * 1024)
