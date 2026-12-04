"""Character self revision lifecycle implementation; functions are rebound by core.character_self."""
from __future__ import annotations
from pathlib import Path
from typing import Any
from core.agent_runtime.models import TaskPrincipal
from core.safe_write import safe_append_jsonl, safe_write_bytes, safe_write_json
from core.character_self import *  # noqa: F401,F403

def _append_audit(principal: TaskPrincipal, record: dict[str, Any]) -> None:
    payload = {
        "schema": SCHEMA,
        "ts": time.time(),
        "uid": principal.uid,
        "char_id": principal.char_id,
        "realm": principal.realm,
        **record,
    }
    # Never persist file bodies or secrets.
    payload.pop("content", None)
    payload.pop("body", None)
    safe_append_jsonl(_audit_path(principal), payload)


def _load_revision_state(meta: Path, rel: str) -> dict[str, Any]:
    directory = _revision_dir(meta, rel)
    path = directory / "state.json"
    if not path.exists():
        return {"schema": REVISION_SCHEMA, "path": rel, "current": 0, "versions": []}
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise SelfError("self_path_denied") from exc
    if (
        not isinstance(state, dict)
        or state.get("schema") != REVISION_SCHEMA
        or not isinstance(state.get("versions"), list)
    ):
        raise SelfError("self_path_denied")
    return state


def _save_trash(meta: Path, state: dict[str, Any]) -> None:
    directory = meta / "trash"
    directory.mkdir(parents=True, exist_ok=True)
    if not safe_write_json(directory / "index.json", state, keep_bak=False):
        raise SelfError("atomic_write_failed")


def _revision_dir(meta: Path, rel: str) -> Path:
    return meta / "revisions" / _rel_digest(rel)


def _rel_digest(rel: str) -> str:
    return hashlib.sha256(rel.encode("utf-8")).hexdigest()


def _save_revision_state(meta: Path, rel: str, state: dict[str, Any]) -> None:
    directory = _revision_dir(meta, rel)
    directory.mkdir(parents=True, exist_ok=True)
    if not safe_write_json(directory / "state.json", state, keep_bak=False):
        raise SelfError("atomic_write_failed")


def _load_trash(meta: Path) -> dict[str, Any]:
    path = meta / "trash" / "index.json"
    if not path.exists():
        return {"schema": TRASH_SCHEMA, "items": []}
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise SelfError("self_path_denied") from exc
    if not isinstance(state, dict) or state.get("schema") != TRASH_SCHEMA or not isinstance(state.get("items"), list):
        raise SelfError("self_path_denied")
    return state


def _prune_revisions(meta: Path, rel: str, limits: dict[str, int]) -> None:
    state = _load_revision_state(meta, rel)
    items = list(state.get("versions") or [])
    now = time.time()
    ttl = limits["revision_ttl_days"] * 86400
    kept: list[dict[str, Any]] = []
    directory = _revision_dir(meta, rel)
    for item in items:
        if not isinstance(item, dict):
            continue
        created = float(item.get("created_at") or 0)
        if created and now - created > ttl:
            snap = directory / str(item.get("snapshot") or "")
            if item.get("snapshot") and snap.is_file():
                try:
                    snap.unlink()
                except OSError:
                    pass
            continue
        kept.append(item)
    overflow = kept[:-limits["max_revisions"]] if len(kept) > limits["max_revisions"] else []
    kept = kept[-limits["max_revisions"]:]
    for item in overflow:
        snap = directory / str(item.get("snapshot") or "")
        if item.get("snapshot") and snap.is_file():
            try:
                snap.unlink()
            except OSError:
                pass
    state["versions"] = kept
    _save_revision_state(meta, rel, state)


def _prune_trash(meta: Path, limits: dict[str, int]) -> None:
    state = _load_trash(meta)
    now = time.time()
    ttl = limits["trash_ttl_days"] * 86400
    kept: list[dict[str, Any]] = []
    directory = meta / "trash"
    for item in state.get("items") or []:
        if not isinstance(item, dict):
            continue
        deleted_at = float(item.get("deleted_at") or 0)
        if deleted_at and now - deleted_at > ttl:
            snap = directory / str(item.get("snapshot") or "")
            if item.get("snapshot") and snap.is_file():
                try:
                    snap.unlink()
                except OSError:
                    pass
            continue
        kept.append(item)
    overflow = kept[:-limits["max_trash"]] if len(kept) > limits["max_trash"] else []
    kept = kept[-limits["max_trash"]:]
    for item in overflow:
        snap = directory / str(item.get("snapshot") or "")
        if item.get("snapshot") and snap.is_file():
            try:
                snap.unlink()
            except OSError:
                pass
    state["items"] = kept
    _save_trash(meta, state)


def _record_revision(meta: Path, rel: str, *, previous: bytes | None, previous_exists: bool) -> int:
    state = _load_revision_state(meta, rel)
    items = state["versions"]
    current = int(state.get("current") or (items[-1]["revision"] if items else 0))
    nxt = current + 1
    snapshot = f"{nxt}.bin" if previous_exists else ""
    directory = _revision_dir(meta, rel)
    if previous_exists:
        directory.mkdir(parents=True, exist_ok=True)
        if previous is None or not safe_write_bytes(directory / snapshot, previous):
            raise SelfError("atomic_write_failed")
    items.append({
        "revision": nxt,
        "created_at": time.time(),
        "previous_exists": previous_exists,
        "previous_size": len(previous or b""),
        "previous_digest": hashlib.sha256(previous or b"").hexdigest()[:16] if previous_exists else "",
        "snapshot": snapshot,
    })
    state["current"] = nxt
    state["path"] = rel
    state["versions"] = items
    _save_revision_state(meta, rel, state)
    return nxt


def _current_revision(meta: Path, rel: str) -> int:
    state = _load_revision_state(meta, rel)
    return int(state.get("current") or 0)


def delete_self(
    path: str,
    expected_revision: int,
    *,
    user_id: str | None = None,
    char_id: str | None = None,
    origin: str = "tool",
) -> dict[str, Any]:
    try:
        rel = _normalize_rel(path)
    except SelfError as exc:
        try:
            principal = _principal(user_id, char_id)
        except SelfError:
            principal = None
        return _denied(principal, "delete", str(path or ""), origin, exc)

    def _op(principal, root, meta, grant, causation):
        target = _resolve_rel(root, meta, rel)
        if not target.is_file():
            raise SelfError("not_a_file")
        _require_revision(meta, rel, expected_revision)
        try:
            previous = target.read_bytes()
        except OSError as exc:
            raise _os_error(exc) from exc
        limits = _quota_limits(principal)
        _prune_trash(meta, limits)
        trash = _load_trash(meta)
        if len(trash["items"]) >= limits["max_trash"] and limits["max_trash"] >= HARD_MAX_TRASH:
            raise SelfError("quota_exhausted", extra=_quota_view(principal, root))
        item_id = uuid.uuid4().hex
        snapshot = f"{item_id}.bin"
        trash_dir = meta / "trash"
        trash_dir.mkdir(parents=True, exist_ok=True)
        if not safe_write_bytes(trash_dir / snapshot, previous):
            raise SelfError("atomic_write_failed")
        try:
            target.unlink()
        except OSError as exc:
            try:
                (trash_dir / snapshot).unlink()
            except OSError:
                pass
            raise _os_error(exc) from exc
        revision = _record_revision(meta, rel, previous=previous, previous_exists=True)
        trash["items"].append({
            "id": item_id,
            "path": rel,
            "revision": revision,
            "deleted_at": time.time(),
            "size": len(previous),
            "digest": hashlib.sha256(previous).hexdigest()[:16],
            "snapshot": snapshot,
        })
        _save_trash(meta, trash)
        _prune_trash(meta, limits)
        _prune_revisions(meta, rel, limits)
        return _envelope(
            principal, operation="delete", path=rel, origin=origin, causation=causation,
            revision=revision, result="deleted", ok=True,
            extra={"trash_id": item_id, "grant_revision": grant.get("revision")},
        )

    return _run(user_id, char_id, "delete", rel, origin, _op)


def move_self(
    source: str,
    dest: str,
    expected_revision: int,
    *,
    overwrite: bool = False,
    dest_expected_revision: int | None = None,
    user_id: str | None = None,
    char_id: str | None = None,
    origin: str = "tool",
) -> dict[str, Any]:
    try:
        src_rel = _normalize_rel(source)
        dest_rel = _normalize_rel(dest)
    except SelfError as exc:
        try:
            principal = _principal(user_id, char_id)
        except SelfError:
            principal = None
        return _denied(principal, "move", str(source or ""), origin, exc)

    def _op(principal, root, meta, grant, causation):
        src = _resolve_rel(root, meta, src_rel)
        dest = _resolve_rel(root, meta, dest_rel, allow_missing=True)
        _check_name(src)
        _check_name(dest)
        if not src.is_file():
            raise SelfError("not_a_file")
        _require_revision(meta, src_rel, expected_revision)
        dest_exists = dest.exists()
        if dest_exists:
            if not overwrite:
                raise SelfError("already_exists")
            if not dest.is_file():
                raise SelfError("not_a_file")
            _require_revision(meta, dest_rel, dest_expected_revision)
        try:
            data = src.read_bytes()
        except OSError as exc:
            raise _os_error(exc) from exc
        dest.parent.mkdir(parents=True, exist_ok=True)
        if _path_has_reparse(dest.parent) or _path_has_reparse(src):
            raise SelfError("reparse_denied")
        _check_write_quota(principal, root, dest, data, replacing=dest_exists)
        dest_previous = dest.read_bytes() if dest_exists and dest.is_file() else None
        if not safe_write_bytes(dest, data):
            raise SelfError("atomic_write_failed")
        try:
            src.unlink()
        except OSError as exc:
            try:
                if dest_exists and dest_previous is not None:
                    safe_write_bytes(dest, dest_previous)
                elif dest.exists():
                    dest.unlink()
            except OSError:
                pass
            raise _os_error(exc) from exc
        dest_revision = _record_revision(
            meta, dest_rel, previous=dest_previous, previous_exists=dest_exists,
        )
        src_revision = _record_revision(meta, src_rel, previous=data, previous_exists=True)
        limits = _quota_limits(principal)
        _prune_revisions(meta, src_rel, limits)
        _prune_revisions(meta, dest_rel, limits)
        return _envelope(
            principal, operation="move", path=dest_rel, origin=origin, causation=causation,
            revision=dest_revision, result="moved", ok=True,
            extra={
                "source": src_rel,
                "source_revision": src_revision,
                "overwrite": dest_exists,
                "grant_revision": grant.get("revision"),
            },
        )

    return _run(user_id, char_id, "move", dest_rel, origin, _op)


def list_self(
    path: str | None = None,
    depth: int = 1,
    *,
    user_id: str | None = None,
    char_id: str | None = None,
    origin: str = "tool",
) -> dict[str, Any]:
    try:
        rel = _normalize_rel(path, allow_empty=True)
    except SelfError as exc:
        try:
            principal = _principal(user_id, char_id)
        except SelfError:
            principal = None
        return _denied(principal, "list", str(path or ""), origin, exc)

    def _op(principal, root, meta, grant, causation):
        limits = _quota_limits(principal)
        target = _resolve_rel(root, meta, rel, allow_missing=False) if rel else root.resolve()
        if not target.exists():
            raise SelfError("path_not_found")
        if target.is_file():
            raise SelfError("not_a_directory")
        if not target.is_dir():
            raise SelfError("not_a_directory")
        configured = limits["max_list_depth"]
        try:
            requested = int(depth)
        except (TypeError, ValueError):
            requested = 1
        if requested not in (1, 2):
            requested = 1
        max_depth = min(requested, configured, 2)
        max_entries = limits["max_list_entries"]
        entries: list[dict[str, Any]] = []
        truncated = False

        def _emit(directory: Path, prefix: str, remaining: int) -> None:
            nonlocal truncated
            try:
                children = sorted(directory.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
            except PermissionError as exc:
                raise SelfError("os_permission_denied") from exc
            except OSError:
                return
            for child in children:
                if len(entries) >= max_entries:
                    truncated = True
                    return
                if child.is_symlink() or _path_has_reparse(child):
                    continue
                try:
                    final = Path(os.path.realpath(child))
                except OSError:
                    continue
                if _is_within(final, meta.resolve()):
                    continue
                if not _is_within(final, root.resolve()):
                    continue
                rel_child = str(Path(os.path.realpath(child)).relative_to(root.resolve())).replace("\\", "/")
                if child.is_dir():
                    entries.append({"path": rel_child, "kind": "directory", "size": 0})
                    if remaining > 1:
                        _emit(child, prefix, remaining - 1)
                elif child.is_file():
                    try:
                        size = child.stat().st_size
                    except OSError:
                        size = 0
                    entries.append({"path": rel_child, "kind": "file", "size": size})

        _emit(target, "", max_depth)
        extra = {
            "entries": entries,
            "truncated": truncated,
            "grant_revision": grant.get("revision"),
        }
        if truncated:
            extra["code"] = "list_limit_exceeded"
        return _envelope(
            principal, operation="list", path=rel, origin=origin, causation=causation,
            result="listed", ok=True, extra=extra,
        )

    return _run(user_id, char_id, "list", rel, origin, _op)


def restore_self(
    path: str,
    revision: int,
    *,
    user_id: str | None = None,
    char_id: str | None = None,
    origin: str = "tool",
) -> dict[str, Any]:
    try:
        rel = _normalize_rel(path)
    except SelfError as exc:
        try:
            principal = _principal(user_id, char_id)
        except SelfError:
            principal = None
        return _denied(principal, "restore", str(path or ""), origin, exc)

    def _op(principal, root, meta, grant, causation):
        if isinstance(revision, bool) or revision is None:
            raise SelfError("revision_conflict")
        try:
            wanted = int(revision)
        except (TypeError, ValueError) as exc:
            raise SelfError("revision_conflict") from exc
        trash = _load_trash(meta)
        match = None
        for item in reversed(trash.get("items") or []):
            if not isinstance(item, dict):
                continue
            if item.get("path") == rel and int(item.get("revision") or 0) == wanted:
                match = item
                break
        if match is None:
            raise SelfError("path_not_found")
        target = _resolve_rel(root, meta, rel, allow_missing=True)
        if target.exists():
            raise SelfError("already_exists")
        snap = meta / "trash" / str(match.get("snapshot") or "")
        if not snap.is_file():
            raise SelfError("path_not_found")
        try:
            data = snap.read_bytes()
        except OSError as exc:
            raise _os_error(exc) from exc
        _check_write_quota(principal, root, target, data, replacing=False)
        target.parent.mkdir(parents=True, exist_ok=True)
        if _path_has_reparse(target.parent):
            raise SelfError("reparse_denied")
        if not safe_write_bytes(target, data):
            raise SelfError("atomic_write_failed")
        if not _is_within(Path(os.path.realpath(target)), root.resolve()):
            try:
                target.unlink()
            except OSError:
                pass
            raise SelfError("self_escape_denied")
        new_revision = _record_revision(meta, rel, previous=None, previous_exists=False)
        trash["items"] = [item for item in trash["items"] if item is not match]
        _save_trash(meta, trash)
        try:
            snap.unlink()
        except OSError:
            pass
        return _envelope(
            principal, operation="restore", path=rel, origin=origin, causation=causation,
            revision=new_revision, result="restored", ok=True,
            extra={
                "restored_revision": wanted,
                "size": len(data),
                "grant_revision": grant.get("revision"),
            },
        )

    return _run(user_id, char_id, "restore", rel, origin, _op)
