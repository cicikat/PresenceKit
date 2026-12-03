from __future__ import annotations

from pathlib import Path
from typing import Any
import json, os, stat, threading
from core.agent_runtime.models import TaskPrincipal
from core.data_paths import DEFAULT_CHAR_ID, safe_character_id, safe_user_id
from core.safe_write import safe_write_json
from core.sandbox import get_paths
from core.character_self import SelfError

def _resolve_rel(root: Path, meta: Path, rel: str, *, allow_missing: bool = False) -> Path:
    if rel == "":
        candidate = root
    else:
        candidate = root.joinpath(*rel.split("/"))
    if _path_has_reparse(candidate):
        raise SelfError("reparse_denied")
    try:
        resolved = Path(os.path.realpath(candidate)) if candidate.exists() else candidate.resolve(strict=False)
    except OSError as exc:
        err = getattr(exc, "winerror", None) or getattr(exc, "errno", None)
        if err in {5, 13, 32}:
            raise SelfError("os_permission_denied") from exc
        raise SelfError("self_path_denied") from exc
    if _path_has_reparse(resolved):
        raise SelfError("reparse_denied")
    root_res = root.resolve()
    meta_res = meta.resolve()
    if _is_within(resolved, meta_res) or _is_within(candidate.resolve(strict=False), meta_res):
        raise SelfError("audit_store_denied")
    if not _is_within(resolved, root_res):
        raise SelfError("self_escape_denied")
    if resolved.exists() and _hardlink_escape(resolved, root_res):
        raise SelfError("self_escape_denied")
    _forbid_foreign_targets(resolved, root_res)
    if not allow_missing and not resolved.exists():
        raise SelfError("path_not_found")
    return resolved

def _lock_for(uid: str, char_id: str) -> threading.RLock:
    key = f"{uid}:{char_id}"
    with _LOCKS_GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _LOCKS[key] = lock
        return lock

def _hardlink_escape(path: Path, root: Path) -> bool:
    try:
        st = path.lstat()
    except OSError:
        return False
    if not stat.S_ISREG(st.st_mode):
        return False
    # Extra names can alias a file outside the bucket; refuse rather than
    # guess which link is the live self path.
    if int(getattr(st, "st_nlink", 1) or 1) > 1:
        return True
    try:
        resolved = Path(os.path.realpath(path))
    except OSError:
        return True
    return not _is_within(resolved, root)

def load_grant(uid: str, char_id: str = DEFAULT_CHAR_ID) -> dict[str, Any]:
    principal = _principal(uid, char_id)
    _root, meta = _ensure_space(principal)
    path = _grant_path(meta)
    if not path.exists():
        return {
            "schema": GRANT_SCHEMA,
            "allowed": True,
            "revision": 0,
            "source": "default",
        }
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise SelfError("self_path_denied") from exc
    if not isinstance(raw, dict) or raw.get("schema") != GRANT_SCHEMA:
        raise SelfError("self_path_denied")
    return {
        "schema": GRANT_SCHEMA,
        "allowed": bool(raw.get("allowed", False)),
        "revision": int(raw.get("revision") or 0),
        "source": "file",
    }

def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False

def set_grant(uid: str, char_id: str, allowed: bool, *, expected_revision: int | None = None) -> dict[str, Any]:
    """Admin/test helper: persist the bucket-level self grant."""
    principal = _principal(uid, char_id)
    with _lock_for(principal.uid, principal.char_id):
        _root, meta = _ensure_space(principal)
        current = load_grant(principal.uid, principal.char_id)
        if expected_revision is not None and int(current["revision"]) != int(expected_revision):
            raise SelfError("revision_conflict")
        state = {
            "schema": GRANT_SCHEMA,
            "allowed": bool(allowed),
            "revision": int(current["revision"]) + 1,
            "source": "file",
        }
        if not safe_write_json(_grant_path(meta), state, keep_bak=False):
            raise SelfError("atomic_write_failed")
        return state

def _ensure_space(principal: TaskPrincipal) -> tuple[Path, Path]:
    paths = get_paths()
    root = paths.character_self_root(principal.uid, char_id=principal.char_id)
    meta = paths.character_self_meta_root(principal.uid, char_id=principal.char_id)
    root.mkdir(parents=True, exist_ok=True)
    meta.mkdir(parents=True, exist_ok=True)
    (meta / "revisions").mkdir(parents=True, exist_ok=True)
    (meta / "trash").mkdir(parents=True, exist_ok=True)
    return root, meta

def _quota_limits(principal: TaskPrincipal) -> dict[str, int]:
    cfg = _cfg()
    stored: dict[str, Any] = {}
    path = _quota_path(get_paths().character_self_meta_root(principal.uid, char_id=principal.char_id))
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and raw.get("schema") == QUOTA_SCHEMA:
                stored = raw
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            raise SelfError("self_path_denied") from exc
    return {
        "max_file_bytes": _clamp_int(
            stored.get("max_file_bytes", cfg.get("max_file_bytes", DEFAULT_MAX_FILE_BYTES)),
            DEFAULT_MAX_FILE_BYTES, 1, HARD_MAX_FILE_BYTES,
        ),
        "max_total_bytes": _clamp_int(
            stored.get("max_total_bytes", cfg.get("max_total_bytes", DEFAULT_MAX_TOTAL_BYTES)),
            DEFAULT_MAX_TOTAL_BYTES, 1, HARD_MAX_TOTAL_BYTES,
        ),
        "max_files": _clamp_int(
            stored.get("max_files", cfg.get("max_files", DEFAULT_MAX_FILES)),
            DEFAULT_MAX_FILES, 1, HARD_MAX_FILES,
        ),
        "max_revisions": _clamp_int(
            stored.get("max_revisions", cfg.get("max_revisions", DEFAULT_MAX_REVISIONS)),
            DEFAULT_MAX_REVISIONS, 1, HARD_MAX_REVISIONS,
        ),
        "revision_ttl_days": _clamp_int(
            stored.get("revision_ttl_days", cfg.get("revision_ttl_days", DEFAULT_REVISION_TTL_DAYS)),
            DEFAULT_REVISION_TTL_DAYS, 1, HARD_REVISION_TTL_DAYS,
        ),
        "max_trash": _clamp_int(
            stored.get("max_trash", cfg.get("max_trash", DEFAULT_MAX_TRASH)),
            DEFAULT_MAX_TRASH, 1, HARD_MAX_TRASH,
        ),
        "trash_ttl_days": _clamp_int(
            stored.get("trash_ttl_days", cfg.get("trash_ttl_days", DEFAULT_TRASH_TTL_DAYS)),
            DEFAULT_TRASH_TTL_DAYS, 1, HARD_TRASH_TTL_DAYS,
        ),
        "max_list_entries": _clamp_int(
            cfg.get("max_list_entries", DEFAULT_MAX_LIST_ENTRIES),
            DEFAULT_MAX_LIST_ENTRIES, 1, HARD_MAX_LIST_ENTRIES,
        ),
        "max_list_depth": _clamp_int(
            cfg.get("max_list_depth", DEFAULT_MAX_DEPTH),
            DEFAULT_MAX_DEPTH, 1, HARD_MAX_DEPTH,
        ),
        "max_read_chars": _clamp_int(
            cfg.get("max_read_chars", DEFAULT_MAX_READ_CHARS),
            DEFAULT_MAX_READ_CHARS, 1, HARD_MAX_READ_CHARS,
        ),
        "agent_md_chars": _clamp_int(
            cfg.get("agent_md_chars", DEFAULT_AGENT_MD_CHARS),
            DEFAULT_AGENT_MD_CHARS, 1, HARD_AGENT_MD_CHARS,
        ),
    }

def _quota_path(meta: Path) -> Path:
    return meta / "quota.json"

def _path_has_reparse(path: Path) -> bool:
    parts = path.parts
    if not parts:
        return False
    cursor = Path(parts[0])
    chain = [cursor]
    for part in parts[1:]:
        cursor = cursor / part
        chain.append(cursor)
    for item in chain:
        try:
            if item.exists() and item.is_symlink():
                return True
            st = item.lstat()
        except OSError:
            continue
        mode = getattr(st, "st_file_attributes", 0)
        if mode & 0x400:
            return True
        if stat.S_ISLNK(st.st_mode):
            return True
    return False

def _forbid_foreign_targets(resolved: Path, self_root: Path) -> None:
    from core.agent_runtime import workspace as workspace_mod
    try:
        for root in workspace_mod._roots():
            if _is_within(resolved, root) and not _is_within(self_root, root):
                raise SelfError("self_escape_denied")
    except SelfError:
        raise
    except Exception:
        pass
    paths = get_paths()
    data_root = paths.root_dir().resolve()
    if not _is_within(resolved, data_root):
        raise SelfError("self_escape_denied")
    rel = resolved.relative_to(data_root)
    parts = rel.parts
    if len(parts) >= 2 and parts[0] == "runtime" and parts[1] == "self_meta":
        raise SelfError("audit_store_denied")
    if not _is_within(resolved, self_root):
        raise SelfError("self_escape_denied")

def _cfg() -> dict[str, Any]:
    from core.config_loader import get_config
    return get_config().get("self_access", {}) or {}

def _clamp_int(value, default: int, lo: int, hi: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = default
    return max(lo, min(hi, number))

def _audit_path(principal: TaskPrincipal) -> Path:
    return get_paths().character_self_audit(principal.uid, char_id=principal.char_id)

def _require_grant(principal: TaskPrincipal) -> dict[str, Any]:
    grant = load_grant(principal.uid, principal.char_id)
    if not grant.get("allowed"):
        raise SelfError("self_revoked", extra={"grant_revision": grant.get("revision")})
    return grant

def _grant_path(meta: Path) -> Path:
    return meta / "grant.json"

def _normalize_rel(raw: str | None, *, allow_empty: bool = False) -> str:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        if allow_empty:
            return ""
        raise SelfError("self_path_denied")
    if not isinstance(raw, str) or len(raw) > _MAX_PATH_CHARS or "\x00" in raw:
        raise SelfError("self_path_denied")
    stripped = raw.strip()
    lowered = stripped.replace("/", "\\").lower()
    if (
        stripped.startswith("\\\\")
        or stripped.startswith("//")
        or lowered.startswith("\\\\")
        or lowered.startswith("unc\\")
        or lowered.startswith("unc/")
    ):
        raise SelfError("unc_network_denied")
    unified = stripped.replace("\\", "/")
    if unified.startswith("/"):
        raise SelfError("self_escape_denied")
    if len(unified) >= 2 and unified[1] == ":":
        raise SelfError("self_escape_denied")
    parts: list[str] = []
    for part in unified.split("/"):
        if part in {"", "."}:
            continue
        if part == "..":
            raise SelfError("self_escape_denied")
        if Path(part).name != part:
            raise SelfError("self_escape_denied")
        if ":" in part:
            raise SelfError("ads_denied")
        stem = part.split(".")[0].lower()
        if stem in _DEVICE_NAMES:
            raise SelfError("device_path_denied")
        if part.endswith(".tmp") or part in {"revisions", "trash", "audit.jsonl", "quota.json", "grant.json"}:
            raise SelfError("self_path_denied")
        parts.append(part)
    if not parts:
        if allow_empty:
            return ""
        raise SelfError("self_path_denied")
    return "/".join(parts)

def _principal(user_id: str | None, char_id: str | None) -> TaskPrincipal:
    uid = str(user_id or "").strip()
    cid = str(char_id or "")
    if not uid or not cid:
        raise SelfError("grant_principal_mismatch")
    try:
        return TaskPrincipal.reality(safe_user_id(uid), safe_character_id(cid))
    except ValueError as exc:
        raise SelfError("grant_principal_mismatch") from exc
