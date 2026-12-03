"""Read-only fs_list / fs_read with backend vs external classification.

Writes stay out of this module. Sensitive export goes through
``core.sensitive_redaction`` before any truncate or model-facing cache.
Path, reparse-point, principal and isolation checks live in :mod:`fs_guard`.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

from core.sensitive_redaction import (
    REDACTION_VERSION,
    RedactionError,
    inspect_high_risk,
    observability_snapshot as redaction_observability,
    redact_for_export,
)
from core.tools.fs_guard import (
    FsAccessError,
    _allow_roots, _backend_enabled, _external_enabled, _fs_config,
    _high_risk_or_raise, _isolation_denial, _lexical_denial,
    _path_has_reparse, _principal, _project_data_dir,
    _repo_root, _resolve_and_guard, _resolve_candidate, _final_path,
    _is_backend, _classify, _remote_blocks, _require_kind, _legacy_enabled,
)

_DEFAULT_MAX_READ_CHARS = 12_000
_HARD_MAX_READ_CHARS = 32_000
_DEFAULT_MAX_FILE_BYTES = 5 * 1024 * 1024
_HARD_MAX_FILE_BYTES = 8 * 1024 * 1024
_DEFAULT_MAX_LIST_ENTRIES = 100
_HARD_MAX_LIST_ENTRIES = 200
_DEFAULT_MAX_DEPTH = 2
_HARD_MAX_DEPTH = 3
_DEFAULT_READ_SECONDS = 5.0
_HARD_READ_SECONDS = 15.0
_OFFICE_EXTENSIONS: frozenset[str] = frozenset({".docx", ".doc"})

def _clamp_int(value, default: int, lo: int, hi: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = default
    return max(lo, min(hi, number))


def _clamp_float(value, default: float, lo: float, hi: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = default
    return max(lo, min(hi, number))
def _max_read_chars() -> int:
    return _clamp_int(
        _fs_config().get("max_read_chars", _DEFAULT_MAX_READ_CHARS),
        _DEFAULT_MAX_READ_CHARS, 1, _HARD_MAX_READ_CHARS,
    )


def _max_file_bytes() -> int:
    return _clamp_int(
        _fs_config().get("max_file_bytes", _DEFAULT_MAX_FILE_BYTES),
        _DEFAULT_MAX_FILE_BYTES, 1, _HARD_MAX_FILE_BYTES,
    )


def _max_list_entries() -> int:
    return _clamp_int(
        _fs_config().get("max_list_entries", _DEFAULT_MAX_LIST_ENTRIES),
        _DEFAULT_MAX_LIST_ENTRIES, 1, _HARD_MAX_LIST_ENTRIES,
    )


def _max_depth(requested: int) -> int:
    configured = _clamp_int(_fs_config().get("max_list_depth", _DEFAULT_MAX_DEPTH), _DEFAULT_MAX_DEPTH, 1, _HARD_MAX_DEPTH)
    try:
        depth = int(requested)
    except (TypeError, ValueError):
        depth = 1
    if depth not in (1, 2, 3):
        depth = 1
    return min(depth, configured)

def _read_seconds() -> float:
    return _clamp_float(_fs_config().get("max_read_seconds", _DEFAULT_READ_SECONDS), _DEFAULT_READ_SECONDS, 0.1, _HARD_READ_SECONDS)



def _fail(exc: BaseException) -> str:
    code = getattr(exc, "code", None)
    if isinstance(code, str) and code:
        return code
    if isinstance(exc, PermissionError):
        return "os_permission_denied"
    if isinstance(exc, RedactionError):
        return "sensitive_redaction_failed"
    if isinstance(exc, TimeoutError):
        return "read_budget_exceeded"
    return "path_not_found"


def fs_list(
    path: str | None = None,
    depth: int = 1,
    *,
    user_id: str | None = None,
    char_id: str | None = None,
) -> str:
    started = time.monotonic()
    budget = _read_seconds()
    try:
        if not path:
            return _discovery_map()
        resolved, _kind = _resolve_and_guard(path, user_id=user_id, char_id=char_id)
        if time.monotonic() - started > budget:
            raise FsAccessError("read_budget_exceeded")
        if not resolved.exists():
            raise FsAccessError("path_not_found")
        if resolved.is_file():
            size_kb = resolved.stat().st_size / 1024
            return f"{resolved.name}（文件，{size_kb:.1f} KB）"
        if not resolved.is_dir():
            raise FsAccessError("not_a_directory")
        max_entries = _max_list_entries()
        lines, truncated = _list_dir_entries(
            resolved, _max_depth(depth), max_entries, started, budget,
            user_id=user_id, char_id=char_id,
        )
        if not lines:
            return "（空目录）"
        text = "\n".join(lines)
        if truncated:
            text += f"\n（已达 {max_entries} 条上限，未列出全部）\nlist_limit_exceeded"
        return text
    except FsAccessError as exc:
        return _fail(exc)
    except PermissionError:
        return "os_permission_denied"
    except OSError as exc:
        return _fail(exc)


def _discovery_map() -> str:
    lines = ["可浏览入口（发现提示，不是唯一准入）："]
    if _backend_enabled():
        lines.append("backend: 本进程仓库与内部文件（脱敏后只读）")
    else:
        lines.append("backend_read_disabled")
    if _external_enabled():
        from core.deployment_capabilities import is_remote_server
        if is_remote_server():
            lines.append("external: disabled_remote_server_local_capability")
        else:
            roots = _fs_config().get("allow_roots") or []
            if roots:
                lines.append("external 常用目录：")
                for raw in roots:
                    lines.append(f"{raw}/")
            else:
                lines.append("external: 提供绝对路径读取本机普通文件；不枚举全盘")
    else:
        lines.append("external_read_disabled")
    if len(lines) == 1:
        return "backend_read_disabled"
    return "\n".join(lines)


def _list_dir_entries(
    root: Path,
    depth: int,
    max_entries: int,
    started: float,
    budget: float,
    *,
    user_id: str | None,
    char_id: str | None,
) -> tuple[list[str], bool]:
    lines: list[str] = []
    truncated = False
    uid, cid = _principal(user_id, char_id)

    def _emit(directory: Path, prefix: str, remaining_depth: int) -> None:
        nonlocal truncated
        if time.monotonic() - started > budget:
            raise FsAccessError("read_budget_exceeded")
        try:
            children = sorted(directory.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except PermissionError as exc:
            raise FsAccessError("os_permission_denied") from exc
        except OSError:
            return
        for child in children:
            if len(lines) >= max_entries:
                truncated = True
                return
            if child.is_symlink() or _path_has_reparse(child):
                continue
            try:
                final = _final_path(child)
            except OSError:
                continue
            isolated = _isolation_denial(final, uid, cid)
            if isolated:
                continue
            risk = inspect_high_risk(name=child.name, parts=child.parts)
            if risk.denied:
                continue
            if child.is_dir():
                lines.append(f"{prefix}{child.name}/")
                if remaining_depth > 1:
                    _emit(child, prefix + "  ", remaining_depth - 1)
            else:
                try:
                    size_kb = child.stat().st_size / 1024
                except OSError:
                    size_kb = 0.0
                lines.append(f"{prefix}{child.name}（{size_kb:.1f} KB）")

    _emit(root, "", depth)
    return lines, truncated


def _decode_text(raw: bytes) -> str | None:
    if b"\x00" in raw[:4096]:
        return None
    for encoding in ("utf-8", "gbk"):
        try:
            text = raw.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "\x00" in text:
            return None
        return text
    return None


def _parse_non_text(raw: bytes, filename: str, suffix: str) -> str | None:
    if suffix in _OFFICE_EXTENSIONS:
        from core.media_processor import MediaIngestError, parse_file_bytes
        try:
            return parse_file_bytes(raw, filename)
        except MediaIngestError:
            return None
    return None


def fs_read(
    path: str,
    offset: int = 0,
    *,
    user_id: str | None = None,
    char_id: str | None = None,
) -> str:
    started = time.monotonic()
    budget = _read_seconds()
    try:
        resolved, _kind = _resolve_and_guard(path, user_id=user_id, char_id=char_id)
        if time.monotonic() - started > budget:
            raise FsAccessError("read_budget_exceeded")
        if not resolved.exists():
            raise FsAccessError("path_not_found")
        if resolved.is_dir():
            raise FsAccessError("not_a_file")
        if not resolved.is_file():
            raise FsAccessError("not_a_file")
        size = resolved.stat().st_size
        limit = _max_file_bytes()
        if size > limit:
            raise FsAccessError("file_size_limit_exceeded")
        raw = resolved.read_bytes()
        try:
            after = resolved.stat()
        except OSError as exc:
            raise FsAccessError("path_not_found") from exc
        if int(after.st_size) != int(size):
            raise FsAccessError("path_not_found")
        _high_risk_or_raise(resolved, raw)
        if time.monotonic() - started > budget:
            raise FsAccessError("read_budget_exceeded")
        suffix = resolved.suffix.lower()
        if suffix in _OFFICE_EXTENSIONS:
            parsed = _parse_non_text(raw, resolved.name, suffix)
            if parsed is None:
                raise FsAccessError("unsupported_file_type")
            text = parsed
        else:
            text = _decode_text(raw)
            if text is None:
                raise FsAccessError("unsupported_file_type")
        try:
            redacted = redact_for_export(text)
        except RedactionError as exc:
            raise FsAccessError("sensitive_redaction_failed") from exc
        except Exception as exc:
            raise FsAccessError("sensitive_redaction_failed") from exc
        try:
            start = max(0, int(offset))
        except (TypeError, ValueError):
            start = 0
        max_chars = _max_read_chars()
        page = redacted[start: start + max_chars]
        if len(redacted) > start + max_chars:
            return page + f"\n（文件共 {len(redacted)} 字，已截断，可指定更精确的问题）"
        return page
    except FsAccessError as exc:
        return _fail(exc)
    except PermissionError:
        return "os_permission_denied"
    except RedactionError:
        return "sensitive_redaction_failed"
    except OSError as exc:
        return _fail(exc)


def effective_state() -> dict:
    from core.deployment_capabilities import is_remote_server
    cfg = _fs_config()
    remote = is_remote_server()
    backend_configured = True
    backend_on = _backend_enabled()
    if remote:
        backend_reason = "" if backend_on else "backend_read_disabled"
        backend_effective = backend_on
    else:
        backend_reason = "" if backend_on else "backend_read_disabled"
        backend_effective = backend_on
    external_on = _external_enabled()
    if remote:
        external_reason = "disabled_remote_server_local_capability"
        external_effective = False
    elif not external_on:
        external_reason = "external_read_disabled"
        external_effective = False
    else:
        external_reason = ""
        external_effective = True
    roots = _allow_roots()
    return {
        "enabled": backend_effective or external_effective,
        "configured": bool(roots) or backend_configured,
        "effective": backend_effective or external_effective,
        "blocking_reason": (
            "" if (backend_effective or external_effective)
            else (external_reason or backend_reason or "disabled")
        ),
        "source": "fs_access",
        "allow_roots": [str(p) for p in roots],
        "legacy_enabled": _legacy_enabled(),
        "backend_read": {
            "configured": backend_configured,
            "effective": backend_effective,
            "blocking_reason": backend_reason,
        },
        "external_read": {
            "configured": bool(roots) or ("external_read" in cfg) or _legacy_enabled(),
            "effective": external_effective,
            "blocking_reason": external_reason,
            "allow_roots_count": len(roots),
        },
        "limits": {
            "max_read_chars": _max_read_chars(),
            "max_file_bytes": _max_file_bytes(),
            "max_list_entries": _max_list_entries(),
            "max_read_seconds": _read_seconds(),
        },
        "redaction": {
            "version": REDACTION_VERSION,
            "counts": redaction_observability()["counts"],
        },
        "note": (
            "backend 默认只读；allow_roots 是外部发现提示而不是唯一准入。"
            "秘密出口先脱敏再截断。工具还需在当前角色和模型中可见。"
        ),
    }


def observability_snapshot() -> dict:
    state = effective_state()
    return {
        "capability": "backend-read.v1",
        "backend_read": state["backend_read"],
        "external_read": {
            "configured": state["external_read"]["configured"],
            "effective": state["external_read"]["effective"],
            "blocking_reason": state["external_read"]["blocking_reason"],
            "allow_roots_count": state["external_read"]["allow_roots_count"],
        },
        "legacy_enabled": state["legacy_enabled"],
        "limits": state["limits"],
        "redaction": state["redaction"],
        "effective": state["effective"],
        "blocking_reason": state["blocking_reason"],
        "note": "metadata only; no file bodies, secrets, or full paths",
    }
