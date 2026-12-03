"""Filesystem path, reparse-point, principal and isolation guards for fs_browse."""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

from core.data_paths import safe_character_id
from core.sensitive_redaction import HighRiskDecision, inspect_high_risk

_MAX_PATH_CHARS = 1024
_DEVICE_NAMES: frozenset[str] = frozenset({
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
})

class FsAccessError(ValueError):
    """fs_list/fs_read guard rejection; ``code`` is the frozen deny code."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code

def _legacy_facade_override(name: str, fallback):
    compat = sys.modules.get("core.tools.fs_browse")
    candidate = getattr(compat, name, fallback) if compat else fallback
    return candidate if callable(candidate) and candidate is not fallback else fallback


def _fs_config() -> dict:
    override = _legacy_facade_override("_fs_config", _fs_config)
    if override is not _fs_config:
        return override()
    from core.config_loader import get_config
    return get_config().get("fs_access", {}) or {}


def _legacy_enabled() -> bool:
    return bool(_fs_config().get("enabled", False))


def _backend_enabled() -> bool:
    cfg = _fs_config()
    if "backend_read" in cfg:
        return bool(cfg.get("backend_read"))
    return True


def _external_enabled() -> bool:
    cfg = _fs_config()
    if "external_read" in cfg:
        return bool(cfg.get("external_read"))
    return _legacy_enabled()


def _allow_roots() -> list[Path]:
    override = _legacy_facade_override("_allow_roots", _allow_roots)
    if override is not _allow_roots:
        return override()
    roots = _fs_config().get("allow_roots") or []
    resolved: list[Path] = []
    for raw in roots:
        try:
            path = Path(str(raw)).expanduser()
            if _lexical_denial(str(path)) is not None:
                continue
            resolved.append(path.resolve())
        except OSError:
            continue
    return resolved

def _project_data_dir() -> Path:
    compat = sys.modules.get("core.tools.fs_browse")
    override = getattr(compat, "_project_data_dir", None) if compat else None
    if override is not None and override is not _project_data_dir:
        return override()
    from core.sandbox import get_paths
    return get_paths().root_dir().resolve()


def _repo_root() -> Path:
    compat = sys.modules.get("core.tools.fs_browse")
    override = getattr(compat, "_repo_root", None) if compat else None
    if override is not None and override is not _repo_root:
        return override()
    return Path(__file__).resolve().parents[2]


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _lexical_denial(raw: str) -> str | None:
    if not isinstance(raw, str) or not raw.strip() or len(raw) > _MAX_PATH_CHARS:
        return "path_not_found"
    if "\x00" in raw:
        return "path_not_found"
    unified = raw.replace("/", "\\")
    lowered = unified.lower()
    if lowered.startswith("\\\\.\\") or lowered.startswith("//./"):
        return "device_path_denied"
    if lowered.startswith("\\\\?\\unc\\") or lowered.startswith("//?/unc/"):
        return "unc_network_denied"
    if lowered.startswith("\\\\") or lowered.startswith("//"):
        rest = unified.lstrip("\\/")
        if rest.lower().startswith("?\\"):
            # \\?\C:\... long path, not UNC
            inner = rest[2:] if rest.lower().startswith("?\\") else rest
            if inner.lower().startswith("unc\\"):
                return "unc_network_denied"
        else:
            return "unc_network_denied"
    stem = Path(raw).name.split(".")[0].lower()
    if stem in _DEVICE_NAMES:
        return "device_path_denied"
    # ADS: extra colon after the drive letter (C:\file.txt:stream)
    compat = sys.modules.get("core.tools.fs_browse")
    os_module = getattr(compat, "os", os) if compat else os
    if os_module.name == "nt":
        body = unified
        if len(body) >= 2 and body[1] == ":":
            body = body[2:]
        if ":" in body:
            return "ads_denied"
    return None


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
        if mode & 0x400:  # FILE_ATTRIBUTE_REPARSE_POINT
            return True
        if stat.S_ISLNK(st.st_mode):
            return True
    return False


def _final_path(path: Path) -> Path:
    try:
        return Path(os.path.realpath(path))
    except OSError:
        return path.resolve(strict=False)


def _principal(user_id: str | None, char_id: str | None) -> tuple[str, str]:
    uid = str(user_id or "").strip()
    cid = str(char_id or "")
    if not uid or not cid:
        raise FsAccessError("grant_principal_mismatch")
    from core.data_paths import safe_user_id
    try:
        return safe_user_id(uid), safe_character_id(cid)
    except ValueError as exc:
        raise FsAccessError("grant_principal_mismatch") from exc


def _isolation_denial(resolved: Path, uid: str, char_id: str) -> str | None:
    from core.sandbox import get_paths
    paths = get_paths()
    data_root = _project_data_dir()
    if not _is_within(resolved, data_root):
        return None

    def _root(fn, *args, **kwargs) -> Path | None:
        try:
            return fn(*args, **kwargs).resolve()
        except Exception:
            return None

    auth = _root(paths.auth_dir)
    if auth is not None and _is_within(resolved, auth):
        return "credential_store_denied"

    dreams = _root(lambda: paths._p("runtime", "dreams"))
    if dreams is not None and _is_within(resolved, dreams):
        return "dream_isolation_denied"

    private = _root(paths.private_exchange_dir)
    if private is not None and _is_within(resolved, private):
        return "dream_isolation_denied"

    meta = _root(lambda: paths._p("runtime", "self_meta"))
    if meta is not None and _is_within(resolved, meta):
        return "audit_store_denied"

    own_memory = _root(paths.user_memory_root, uid, char_id=char_id)
    own_library = _root(paths.character_document_root, uid, char_id=char_id)
    own_artifacts = _root(paths.chat_artifacts_dir, uid, char_id=char_id)
    own_identity = _root(paths.user_identity_dir, char_id=char_id)
    own_runtime_char = _root(paths.runtime_character_dir, char_id=char_id)
    own_chars = _root(lambda: paths._p("chars", char_id))

    scoped_roots = (
        ("runtime", "memory"),
        ("runtime", "character_library"),
        ("runtime", "chat_artifacts"),
        ("runtime", "self"),
    )
    rel = resolved.relative_to(data_root)
    rel_parts = rel.parts
    for prefix in scoped_roots:
        if rel_parts[: len(prefix)] != prefix:
            continue
        rest = rel_parts[len(prefix):]
        if not rest:
            return None
        if rest[0] != char_id:
            return "cross_char_denied"
        if len(rest) >= 2 and rest[1] != uid:
            return "cross_owner_denied"
        return None

    if rel_parts[:1] == ("chars",) and len(rel_parts) >= 2 and rel_parts[1] != char_id:
        return "cross_char_denied"
    if rel_parts[:2] == ("runtime", "characters") and len(rel_parts) >= 3 and rel_parts[2] != char_id:
        return "cross_char_denied"

    for own in (own_memory, own_library, own_artifacts, own_identity, own_runtime_char, own_chars):
        if own is not None and _is_within(resolved, own):
            return None
    return None


def _is_backend(resolved: Path) -> bool:
    if _is_within(resolved, _project_data_dir()):
        return True
    if _is_within(resolved, _repo_root()):
        return True
    try:
        from core.data_paths import _CONFIG_PATH
        return resolved == Path(_CONFIG_PATH).resolve()
    except Exception:
        return False


def _classify(resolved: Path) -> str:
    return "backend" if _is_backend(resolved) else "external"


def _remote_blocks(kind: str) -> None:
    from core.deployment_capabilities import is_remote_server
    if is_remote_server() and kind == "external":
        raise FsAccessError("disabled_remote_server_local_capability")


def _require_kind(kind: str) -> None:
    _remote_blocks(kind)
    if kind == "backend" and not _backend_enabled():
        raise FsAccessError("backend_read_disabled")
    if kind == "external" and not _external_enabled():
        raise FsAccessError("external_read_disabled")


def _high_risk_or_raise(path: Path, data: bytes | None = None) -> None:
    decision: HighRiskDecision = inspect_high_risk(
        name=path.name, data=data, parts=path.parts,
    )
    if decision.denied:
        raise FsAccessError(decision.code or "high_risk_secret_denied")


def _resolve_candidate(raw_path: str) -> Path:
    denial = _lexical_denial(raw_path)
    if denial:
        raise FsAccessError(denial)
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        roots = _allow_roots()
        matches = []
        for root in roots:
            probe = root / candidate
            try:
                if probe.exists():
                    matches.append(probe)
            except OSError:
                continue
        if len(matches) > 1:
            raise FsAccessError("path_not_found")
        if matches:
            candidate = matches[0]
        elif len(roots) == 1:
            candidate = roots[0] / candidate
        else:
            raise FsAccessError("path_not_found")
    try:
        if _path_has_reparse(candidate):
            raise FsAccessError("reparse_denied")
        resolved = _final_path(candidate)
    except FsAccessError:
        raise
    except OSError as exc:
        err = getattr(exc, "winerror", None) or getattr(exc, "errno", None)
        if err in {5, 13, 32}:
            raise FsAccessError("os_permission_denied") from exc
        raise FsAccessError("path_not_found") from exc
    if _path_has_reparse(resolved):
        raise FsAccessError("reparse_denied")
    lexical = _lexical_denial(str(resolved))
    if lexical:
        raise FsAccessError(lexical)
    return resolved


def _resolve_and_guard(
    raw_path: str,
    *,
    user_id: str | None,
    char_id: str | None,
) -> tuple[Path, str]:
    uid, cid = _principal(user_id, char_id)
    resolved = _resolve_candidate(raw_path)
    kind = _classify(resolved)
    _require_kind(kind)
    isolated = _isolation_denial(resolved, uid, cid)
    if isolated:
        raise FsAccessError(isolated)
    _high_risk_or_raise(resolved)
    return resolved, kind
