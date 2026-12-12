"""Offline, one-role PK-24 cleanup. No arguments imply no access; a scoped run defaults to audit.

Stop writers and review the printed plan before apply. Store the full backup outside
runtime directories; restore accepts only that exact plan and unchanged outputs.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from core.memory.session_working_memory import WorkingMemoryStore, _scope_key
from core.scoped_file_lock import file_lock

FIELDS = ("goal", "decisions", "open_questions", "commitments")
NAME = re.compile(r"session_working_[0-9a-f]{20}\.json")


def _write(path, body):
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(body)
        f.flush()
        os.fsync(f.fileno())
    Path(f.name).replace(path)
    if path.read_bytes() != body:
        raise ValueError("content changed after write")


def _inventory(directory, owner, character):
    counts = Counter({key: 0 for key in (*FIELDS, "files", "threads", "changed_files")})
    rows = []
    for path in sorted(directory.glob("session_working_*.json")):
        if not NAME.fullmatch(path.name):
            continue
        if not path.is_file() or path.is_symlink() or path.resolve() != path:
            raise ValueError("not a regular scoped working file")
        raw = path.read_bytes()
        state = json.loads(raw)
        if (state["owner_id"], state["character_id"]) != (owner, character):
            continue
        key = _scope_key(owner, character, state["session_id"], state.get("space_id"))
        if WorkingMemoryStore(directory)._path_for(key) != path:
            raise ValueError("scope mismatch")
        counts["files"] += 1
        changed = False
        for thread in [state.get("active_thread"), *state.get("suspended_threads", []),
                       *state.get("closed_threads", [])]:
            if thread is None:
                continue
            if not isinstance(thread, dict):
                raise ValueError("invalid thread")
            if not any(k in thread for k in FIELDS):
                continue
            changed = True
            counts["threads"] += 1
            for key in FIELDS:
                value = thread.pop(key, None)
                if value and not isinstance(value, str if key == "goal" else list):
                    raise ValueError("unexpected legacy value")
                counts[key] += len(value) if isinstance(value, list) else int(bool(value))
        if changed:
            counts["changed_files"] += 1
            state["version"] = int(state.get("version", 0)) + 1
            clean = json.dumps(state, ensure_ascii=False).encode()
            rows.append((path.name, raw, clean))
    return counts, rows


def _digest(root, owner, character, rows):
    pairs = [(name, hashlib.sha256(raw).hexdigest(), hashlib.sha256(clean).hexdigest())
             for name, raw, clean in rows]
    return hashlib.sha256(json.dumps([str(root), owner, character, pairs]).encode()).hexdigest()


def run(root, owner, character, *, backup=None, apply=None, restore=None):
    root = Path(root).resolve(strict=True)
    if not owner or not character or not root.is_dir() or (apply and restore):
        raise ValueError("one valid scope and mode required")
    if apply or restore:
        if not backup:
            raise ValueError("explicit private backup directory required")
        backup = Path(backup).resolve()
        if backup == root or root in backup.parents or backup in root.parents:
            raise ValueError("backup must be outside working directory")
    counts, rows = _inventory(backup if restore else root, owner, character)
    plan = _digest(root, owner, character, rows)
    report = dict(mode="audit", plan=plan, items=sum(counts[k] for k in FIELDS), **counts)
    if not (apply or restore):
        return report
    if (apply or restore) != plan or not rows:
        raise ValueError("missing, empty or stale plan")
    with ExitStack() as locks:
        for name, _, _ in rows:
            path = root / name
            lock = path.with_suffix(".lock")
            if path.resolve() != path or lock.resolve() != lock or path.is_symlink() or lock.is_symlink():
                raise ValueError("symlink not permitted")
            locks.enter_context(file_lock(lock))
        for name, raw, clean in rows:
            if (root / name).read_bytes() not in ((clean, raw) if restore else (raw,)):
                raise ValueError("scoped data changed; refusing overwrite")
        if apply:
            backup.mkdir(mode=0o700, exist_ok=False)
            for name, raw, _ in rows:
                _write(backup / name, raw)
            if _inventory(backup, owner, character)[1] != rows:
                raise ValueError("backup verification failed")
        for name, raw, clean in rows:
            _write(root / name, raw if restore else clean)
    report.update(mode="restored" if restore else "applied", verified=True)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("root", "owner", "character", "backup"):
        parser.add_argument("--" + field, required=field != "backup")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", metavar="AUDITED_DIGEST")
    mode.add_argument("--restore", metavar="AUDITED_DIGEST")
    try:
        print(json.dumps(run(**vars(parser.parse_args()))))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.exit(2, f"PK-24: check scope, plan and backups ({type(exc).__name__}); do not retry blindly.\\n")
