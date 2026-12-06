"""Cross-instance and cross-process lock for a single persisted resource."""
from contextlib import contextmanager
from pathlib import Path
import os
import threading

_locks = {}
_guard = threading.Lock()


@contextmanager
def file_lock(path):
    path = Path(path).resolve()
    with _guard:
        lock = _locks.setdefault(str(path), threading.RLock())
    with lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a+b") as stream:
            stream.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
            try:
                # A Windows byte-range lock also prevents another process from
                # reading that byte. Initialize only after acquiring the lock;
                # locking an empty file's first byte is supported by the CRT.
                if os.fstat(stream.fileno()).st_size == 0:
                    stream.write(b"0")
                    stream.flush()
                yield
            finally:
                if os.name == "nt":
                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
