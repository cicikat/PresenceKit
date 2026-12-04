from __future__ import annotations

import hashlib, json, os, time, uuid
from pathlib import Path
from typing import Any
from core.agent_runtime.models import CausationRef, TaskPrincipal
from core.safe_write import safe_append_jsonl, safe_write_bytes, safe_write_json
from core.sensitive_redaction import REDACTION_VERSION, RedactionError, inspect_high_risk, observability_snapshot as redaction_observability, redact_for_export
from core.character_self import *

def create_self(
    path: str,
    content: str,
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
        return _denied(principal, "create", str(path or ""), origin, exc)

    def _op(principal, root, meta, grant, causation):
        target = _resolve_rel(root, meta, rel, allow_missing=True)
        _check_name(target)
        if target.exists():
            raise SelfError("already_exists")
        data = _encode_text(content)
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
        revision = _record_revision(meta, rel, previous=None, previous_exists=False)
        limits = _quota_limits(principal)
        _prune_revisions(meta, rel, limits)
        return _envelope(
            principal, operation="create", path=rel, origin=origin, causation=causation,
            revision=revision, result="created", ok=True,
            extra={"size": len(data), "grant_revision": grant.get("revision")},
        )

    return _run(user_id, char_id, "create", rel, origin, _op)

def update_self(
    path: str,
    content: str,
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
        return _denied(principal, "update", str(path or ""), origin, exc)

    def _op(principal, root, meta, grant, causation):
        target = _resolve_rel(root, meta, rel)
        _check_name(target)
        if not target.is_file():
            raise SelfError("not_a_file")
        _require_revision(meta, rel, expected_revision)
        data = _encode_text(content)
        _check_write_quota(principal, root, target, data, replacing=True)
        try:
            previous = target.read_bytes()
        except OSError as exc:
            raise _os_error(exc) from exc
        limits = _quota_limits(principal)
        _prune_revisions(meta, rel, limits)
        live_versions = len(_load_revision_state(meta, rel).get("versions") or [])
        if live_versions >= limits["max_revisions"] and limits["max_revisions"] >= HARD_MAX_REVISIONS:
            raise SelfError("quota_exhausted", extra=_quota_view(principal, root))
        if not safe_write_bytes(target, data):
            raise SelfError("atomic_write_failed")
        revision = _record_revision(meta, rel, previous=previous, previous_exists=True)
        _prune_revisions(meta, rel, limits)
        return _envelope(
            principal, operation="update", path=rel, origin=origin, causation=causation,
            revision=revision, result="updated", ok=True,
            extra={"size": len(data), "grant_revision": grant.get("revision")},
        )

    return _run(user_id, char_id, "update", rel, origin, _op)

def _denied(principal: TaskPrincipal | None, operation: str, rel: str, origin: str, exc: SelfError) -> dict[str, Any]:
    if principal is None:
        return {
            "ok": False,
            "operation": operation,
            "path": rel,
            "result": "denied",
            "code": exc.code,
        }
    return _envelope(
        principal,
        operation=operation,
        path=rel,
        origin=origin,
        causation=_causation(operation, rel, origin),
        result="denied",
        ok=False,
        code=exc.code,
        extra=exc.extra,
    )

def _usage(root: Path) -> dict[str, int]:
    files = _walk_files(root)
    total = 0
    for item in files:
        try:
            total += item.stat().st_size
        except OSError:
            continue
    return {"files": len(files), "bytes": total}

def _recent_ops(principal: TaskPrincipal, *, limit: int = 20) -> list[dict[str, Any]]:
    path = _audit_path(principal)
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    rows: list[dict[str, Any]] = []
    for line in lines[-max(1, min(limit, _MAX_AUDIT)):]:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if not isinstance(item, dict):
            continue
        rows.append({
            "operation": item.get("operation"),
            "result": item.get("result"),
            "code": item.get("code"),
            "path": item.get("path"),
            "revision": item.get("revision"),
            "origin": item.get("origin"),
            "ts": item.get("ts"),
        })
    return rows[-limit:]


def _causation(operation: str, path: str, origin: str) -> CausationRef:
    digest = hashlib.sha256(f"{operation}\0{path}\0{origin}".encode("utf-8")).hexdigest()
    return CausationRef("tool_request", digest)





def read_self(
    path: str,
    offset: int = 0,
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
        return _denied(principal, "read", str(path or ""), origin, exc)

    def _op(principal, root, meta, grant, causation):
        target = _resolve_rel(root, meta, rel)
        if target.is_dir():
            raise SelfError("not_a_file")
        if not target.is_file():
            raise SelfError("not_a_file")
        try:
            size = target.stat().st_size
            raw = target.read_bytes()
            after = target.stat().st_size
        except PermissionError as exc:
            raise SelfError("os_permission_denied") from exc
        except OSError as exc:
            raise _os_error(exc) from exc
        if int(after) != int(size):
            raise SelfError("path_not_found")
        redacted = _decode_and_redact(target, raw)
        limits = _quota_limits(principal)
        try:
            start = max(0, int(offset))
        except (TypeError, ValueError):
            start = 0
        max_chars = limits["max_read_chars"]
        page = redacted[start: start + max_chars]
        truncated = len(redacted) > start + max_chars
        try:
            revision = _current_revision(meta, rel)
        except SelfError:
            revision = 0
        return _envelope(
            principal, operation="read", path=rel, origin=origin, causation=causation,
            revision=revision, result="read", ok=True,
            extra={
                "content": page,
                "truncated": truncated,
                "size": len(raw),
                "redaction_version": REDACTION_VERSION,
                "grant_revision": grant.get("revision"),
            },
        )

    return _run(user_id, char_id, "read", rel, origin, _op)

def _os_error(exc: OSError) -> SelfError:
    err = getattr(exc, "winerror", None) or getattr(exc, "errno", None)
    if err in {5, 13, 32} or isinstance(exc, PermissionError):
        return SelfError("os_permission_denied")
    return SelfError("self_path_denied")

def _require_revision(meta: Path, rel: str, expected: int | None) -> None:
    current = _current_revision(meta, rel)
    if expected is None or isinstance(expected, bool):
        raise SelfError("revision_conflict", extra={"revision": current})
    try:
        exp = int(expected)
    except (TypeError, ValueError) as exc:
        raise SelfError("revision_conflict", extra={"revision": current}) from exc
    if exp != current:
        raise SelfError("revision_conflict", extra={"revision": current})



def _walk_files(root: Path) -> list[Path]:
    files: list[Path] = []
    if not root.exists():
        return files
    for item in root.rglob("*"):
        if item.is_symlink() or _path_has_reparse(item):
            continue
        if item.is_file():
            files.append(item)
    return files

def _encode_text(content: str) -> bytes:
    if not isinstance(content, str):
        raise SelfError("self_path_denied")
    return content.encode("utf-8")

def _check_write_quota(principal: TaskPrincipal, root: Path, target: Path, data: bytes, *, replacing: bool) -> None:
    limits = _quota_limits(principal)
    if len(data) > limits["max_file_bytes"]:
        raise SelfError("quota_exhausted", extra=_quota_view(principal, root))
    used = _usage(root)
    extra_files = 0 if replacing else 1
    extra_bytes = len(data)
    if replacing and target.exists() and target.is_file():
        try:
            extra_bytes -= target.stat().st_size
        except OSError:
            pass
    if used["files"] + extra_files > limits["max_files"]:
        raise SelfError("quota_exhausted", extra=_quota_view(principal, root))
    if used["bytes"] + extra_bytes > limits["max_total_bytes"]:
        raise SelfError("quota_exhausted", extra=_quota_view(principal, root))

def _run(
    user_id: str | None,
    char_id: str | None,
    operation: str,
    rel: str,
    origin: str,
    fn,
) -> dict[str, Any]:
    try:
        principal = _principal(user_id, char_id)
    except SelfError as exc:
        return _denied(None, operation, rel, origin, exc)
    causation = _causation(operation, rel, origin)
    try:
        with _lock_for(principal.uid, principal.char_id):
            grant = _require_grant(principal)
            root, meta = _ensure_space(principal)
            payload = fn(principal, root, meta, grant, causation)
    except SelfError as exc:
        payload = _envelope(
            principal,
            operation=operation,
            path=rel,
            origin=origin,
            causation=causation,
            result="denied",
            ok=False,
            code=exc.code,
            extra=exc.extra,
        )
    except PermissionError:
        payload = _envelope(
            principal, operation=operation, path=rel, origin=origin, causation=causation,
            result="denied", ok=False, code="os_permission_denied",
        )
    except OSError as exc:
        mapped = _os_error(exc)
        payload = _envelope(
            principal, operation=operation, path=rel, origin=origin, causation=causation,
            result="denied", ok=False, code=mapped.code,
        )
    try:
        _append_audit(principal, {
            "operation": operation,
            "path": rel,
            "result": payload.get("result"),
            "code": payload.get("code"),
            "revision": payload.get("revision"),
            "origin": origin,
            "causation": payload.get("causation"),
            # self_db operations report a row count (never row content).
            **({"rows": payload["rows_affected"]} if "rows_affected" in payload else {}),
        })
    except Exception:
        pass
    return payload




def _quota_view(principal: TaskPrincipal, root: Path) -> dict[str, Any]:
    limits = _quota_limits(principal)
    used = _usage(root)
    return {
        "used_files": used["files"],
        "used_bytes": used["bytes"],
        "max_files": limits["max_files"],
        "max_file_bytes": limits["max_file_bytes"],
        "max_total_bytes": limits["max_total_bytes"],
        "remaining_files": max(0, limits["max_files"] - used["files"]),
        "remaining_bytes": max(0, limits["max_total_bytes"] - used["bytes"]),
    }









def _decode_and_redact(path: Path, raw: bytes) -> str:
    decision = inspect_high_risk(name=path.name, data=raw, parts=path.parts)
    if decision.denied:
        raise SelfError(decision.code or "high_risk_secret_denied")
    if b"\x00" in raw[:4096]:
        raise SelfError("unsupported_file_type")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SelfError("unsupported_file_type") from exc
    try:
        return redact_for_export(text)
    except RedactionError as exc:
        raise SelfError("sensitive_redaction_failed") from exc
    except Exception as exc:
        raise SelfError("sensitive_redaction_failed") from exc

def _check_name(path: Path) -> None:
    suffix = path.suffix.lower()
    if suffix and suffix not in _TEXT_EXTENSIONS:
        raise SelfError("unsupported_file_type")


def _envelope(
    principal: TaskPrincipal,
    *,
    operation: str,
    path: str = "",
    origin: str = "",
    causation: CausationRef | None = None,
    revision: int | None = None,
    result: str,
    ok: bool,
    code: str = "",
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "ok": ok,
        "operation": operation,
        "path": path,
        "result": result,
        "principal": {"uid": principal.uid, "char_id": principal.char_id, "realm": principal.realm},
        "origin": origin or "tool",
        "causation": {
            "kind": causation.kind if causation else "tool_request",
            "reference": causation.reference if causation else "",
        },
    }
    if revision is not None:
        payload["revision"] = revision
    if code:
        payload["code"] = code
    if extra:
        payload.update(extra)
    return payload

def append_self_text(
    path: str,
    addition: str,
    *,
    user_id: str | None = None,
    char_id: str | None = None,
    origin: str = "tool",
) -> dict[str, Any]:
    """Append UTF-8 text via the unified self writer. Never silently trims the head."""
    if not isinstance(addition, str):
        try:
            principal = _principal(user_id, char_id)
        except SelfError:
            principal = None
        return _denied(principal, "append", str(path or ""), origin, SelfError("self_path_denied"))
    try:
        rel = _normalize_rel(path)
    except SelfError as exc:
        try:
            principal = _principal(user_id, char_id)
        except SelfError:
            principal = None
        return _denied(principal, "append", str(path or ""), origin, exc)

    def _op(principal, root, meta, grant, causation):
        target = _resolve_rel(root, meta, rel, allow_missing=True)
        _check_name(target)
        existing = ""
        previous = None
        replacing = False
        if target.exists():
            if not target.is_file():
                raise SelfError("not_a_file")
            try:
                previous = target.read_bytes()
                existing = previous.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise SelfError("unsupported_file_type") from exc
            except OSError as exc:
                raise _os_error(exc) from exc
            replacing = True
        sep = "" if (not existing or existing.endswith("\n") or addition.startswith("\n")) else "\n"
        combined = existing + sep + addition
        data = _encode_text(combined)
        _check_write_quota(principal, root, target, data, replacing=replacing)
        target.parent.mkdir(parents=True, exist_ok=True)
        if _path_has_reparse(target.parent):
            raise SelfError("reparse_denied")
        if replacing:
            limits = _quota_limits(principal)
            _prune_revisions(meta, rel, limits)
            live_versions = len(_load_revision_state(meta, rel).get("versions") or [])
            if live_versions >= limits["max_revisions"] and limits["max_revisions"] >= HARD_MAX_REVISIONS:
                raise SelfError("quota_exhausted", extra=_quota_view(principal, root))
        if not safe_write_bytes(target, data):
            raise SelfError("atomic_write_failed")
        if not _is_within(Path(os.path.realpath(target)), root.resolve()):
            try:
                target.unlink()
            except OSError:
                pass
            raise SelfError("self_escape_denied")
        revision = _record_revision(meta, rel, previous=previous, previous_exists=replacing)
        limits = _quota_limits(principal)
        _prune_revisions(meta, rel, limits)
        return _envelope(
            principal, operation="append" if replacing else "create", path=rel,
            origin=origin, causation=causation, revision=revision,
            result="updated" if replacing else "created", ok=True,
            extra={"size": len(data), "grant_revision": grant.get("revision")},
        )

    return _run(user_id, char_id, "append", rel, origin, _op)
