"""Independent private relay store. Only deployment settings may select a path."""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import stat
import tempfile

ADMIN_DIR = "PRESENCEKIT_MOBILE_RELAY_ADMIN_DIR"
FILE_ENV = "PRESENCEKIT_MOBILE_RELAY_FILE"
INSTANCE_ENV = "PRESENCEKIT_INSTANCE_ID"
_LIMIT = 8192
_REPO = Path(__file__).resolve().parents[1]


def source() -> str:
    if FILE_ENV in os.environ:
        return "operator"
    return "panel" if ADMIN_DIR in os.environ else "legacy"


def _private(info, *, directory=False):
    return (os.name != "posix" or
            (not info.st_mode & 0o077 and (not directory or info.st_uid == os.geteuid())))


def panel_path() -> Path:
    root = Path(os.environ[ADMIN_DIR])
    if (not root.is_absolute() or root != root.resolve(strict=True) or not root.is_dir()
            or root.is_relative_to(_REPO) or not _private(root.stat(), directory=True)):
        raise ValueError
    return root / "mobile-relay.json"


def _read(path: Path) -> dict:
    if not path.is_absolute() or path.is_symlink() or not path.is_file():
        raise ValueError
    with path.open("rb") as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or not _private(info):
            raise ValueError
        data = f.read(_LIMIT + 1)
    if len(data) > _LIMIT:
        raise ValueError
    value = json.loads(data)
    if not isinstance(value, dict):
        raise ValueError
    return value


def read_panel(path: Path) -> dict:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return {}
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError
    db = _read(path)
    if (db.get("instance_id") != os.environ.get(INSTANCE_ENV) or not db.get("revision")
            or not all(isinstance(db.get(k), dict) for k in ("active", "pending"))):
        raise ValueError
    return db


def active() -> dict:
    if source() == "operator":
        return _read(Path(os.environ[FILE_ENV]))
    return read_panel(panel_path()).get("active", {})


@contextmanager
def transaction(path: Path):
    # A lock on the JSON inode itself does not survive atomic replacement.
    lock = path.with_suffix(".lock")
    if lock.is_symlink() or (lock.exists() and not lock.is_file()):
        raise ValueError
    with lock.open("a+b") as f:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield read_panel(path)


def write(path: Path, db: dict):
    data = json.dumps(db, ensure_ascii=False, separators=(",", ":")).encode()
    if len(data) > _LIMIT:
        raise ValueError
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".relay-")
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)
