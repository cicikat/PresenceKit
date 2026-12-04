"""Per-character Reality self file space (work order 256 C).

User content lives under ``character_self_root``; revisions/trash/audit/quota
live under ``character_self_meta_root`` and are not writable via self tools.
Writes use a per-bucket lock, atomic replace, and expected_revision CAS.
Creating executable text is not a process grant.
"""

from __future__ import annotations
from core.data_paths import safe_character_id

import hashlib
import json
import os
import stat
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from core.agent_runtime.models import CausationRef, TaskPrincipal
from core.data_paths import DEFAULT_CHAR_ID, safe_user_id
from core.safe_write import safe_append_jsonl, safe_write_bytes, safe_write_json
from core.sandbox import get_paths
from core.sensitive_redaction import (
    REDACTION_VERSION,
    RedactionError,
    inspect_high_risk,
    observability_snapshot as redaction_observability,
    redact_for_export,
)

SCHEMA = "character-self.v1"
GRANT_SCHEMA = "character-self-grant.v1"
QUOTA_SCHEMA = "character-self-quota.v1"
REVISION_SCHEMA = "character-self-revision.v1"
TRASH_SCHEMA = "character-self-trash.v1"
OBSERVABILITY_CAPABILITY = "character-self.v1"

DEFAULT_MAX_FILE_BYTES = 256 * 1024
HARD_MAX_FILE_BYTES = 2 * 1024 * 1024
DEFAULT_MAX_TOTAL_BYTES = 8 * 1024 * 1024
HARD_MAX_TOTAL_BYTES = 64 * 1024 * 1024
DEFAULT_MAX_FILES = 200
HARD_MAX_FILES = 2000
DEFAULT_MAX_REVISIONS = 20
HARD_MAX_REVISIONS = 100
DEFAULT_REVISION_TTL_DAYS = 14
HARD_REVISION_TTL_DAYS = 90
DEFAULT_MAX_TRASH = 50
HARD_MAX_TRASH = 200
DEFAULT_TRASH_TTL_DAYS = 30
HARD_TRASH_TTL_DAYS = 90
DEFAULT_MAX_LIST_ENTRIES = 100
HARD_MAX_LIST_ENTRIES = 200
DEFAULT_MAX_DEPTH = 2
HARD_MAX_DEPTH = 3
DEFAULT_MAX_READ_CHARS = 12_000
HARD_MAX_READ_CHARS = 32_000
DEFAULT_AGENT_MD_CHARS = 2_000
HARD_AGENT_MD_CHARS = 4_000
AGENT_MD_REL = "AGENT.md"
AGENT_MD_LAYER = "6i_self_agent_md"
AGENT_MD_DROP_PRIORITY = 75
_MAX_PATH_CHARS = 1024
_MAX_AUDIT = 200
_DEVICE_NAMES = frozenset({
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
})
_TEXT_EXTENSIONS = frozenset({
    ".txt", ".md", ".json", ".yaml", ".yml", ".toml", ".csv", ".log",
    ".html", ".htm", ".css", ".xml", ".ini", ".cfg", ".conf",
    ".py", ".js", ".ts", ".sh", ".bat", ".ps1", ".cmd", ".c", ".h",
    ".cpp", ".hpp", ".rs", ".go", ".java", ".rb", ".php", ".sql",
    ".r", ".lua",
})

_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


class SelfError(ValueError):
    def __init__(self, code: str, *, extra: dict[str, Any] | None = None):
        super().__init__(code)
        self.code = code
        self.extra = extra or {}


def observability_snapshot(uid: str | None = None, char_id: str | None = None) -> dict[str, Any]:
    """Metadata-only projection: quotas, grant, counts, recent ops. No note bodies."""
    if not uid or not char_id:
        return {
            "capability": OBSERVABILITY_CAPABILITY,
            "configured": True,
            "effective": True,
            "note": "pass uid and char_id for a scoped bucket; no private notes",
            "redaction": {"version": REDACTION_VERSION, "counts": redaction_observability()["counts"]},
            "legacy_toy": _legacy_toy_obs(),
        }
    principal = _principal(uid, char_id)
    root, meta = _ensure_space(principal)
    try:
        grant = load_grant(principal.uid, principal.char_id)
        revoked = not bool(grant.get("allowed"))
        quota = _quota_view(principal, root)
        trash = _load_trash(meta)
        agent_md = load_agent_md_snapshot(principal.uid, principal.char_id)
        payload = {
            "capability": OBSERVABILITY_CAPABILITY,
            "configured": True,
            "effective": not revoked,
            "blocking_reason": "self_revoked" if revoked else "",
            "grant_revision": grant.get("revision"),
            "grant_source": grant.get("source"),
            "quota": quota,
            "file_count": quota["used_files"],
            "trash_count": len(trash.get("items") or []),
            "recent_ops": _recent_ops(principal, limit=20),
            "self_db": _self_db_obs(principal.uid, principal.char_id),
            "self_tools": _self_tools_obs(principal.uid, principal.char_id),
            "agent_md": {
                "present": agent_md.get("present"),
                "revision": agent_md.get("revision"),
                "status": agent_md.get("status"),
                "code": agent_md.get("code") or "",
                "chars": agent_md.get("chars"),
                "inject_chars": agent_md.get("inject_chars"),
                "truncated": agent_md.get("truncated"),
                "budget_chars": agent_md.get("budget_chars"),
                "hard_cap_chars": agent_md.get("hard_cap_chars"),
            },
            "legacy_toy": _legacy_toy_obs(),
            "redaction": {
                "version": REDACTION_VERSION,
                "counts": redaction_observability()["counts"],
            },
            "note": "metadata only; no file bodies, secrets, or absolute paths",
        }
    except SelfError as exc:
        payload = {
            "capability": OBSERVABILITY_CAPABILITY,
            "configured": True,
            "effective": False,
            "blocking_reason": exc.code,
            "redaction": {"version": REDACTION_VERSION, "counts": redaction_observability()["counts"]},
            "note": "metadata only; no file bodies, secrets, or absolute paths",
        }
    blob = json.dumps(payload)
    if str(root) in blob or str(meta) in blob:
        raise RuntimeError("character-self observability leaked an absolute path")
    return payload


def _self_db_obs(uid: str, char_id: str) -> dict[str, Any]:
    """Structured-library metadata: table names, row counts, file size. No row content."""
    try:
        from core.character_self_db import observability
        return observability(uid, char_id)
    except Exception as exc:
        return {"present": False, "error": type(exc).__name__}


def _self_tools_obs(uid: str, char_id: str) -> dict[str, Any]:
    """Names of the character's declarative recipes (``self/tools/*.json``); no step contents."""
    try:
        from core.self_tool_recipes import MAX_RECIPES, recipe_names
        names = recipe_names(uid, char_id, limit=MAX_RECIPES)
        return {"count": len(names), "names": names, "max_recipes": MAX_RECIPES}
    except Exception as exc:
        return {"count": 0, "names": [], "error": type(exc).__name__}


def dumps(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False)


def _legacy_toy_obs() -> dict[str, Any]:
    try:
        from core.character_self_migration import observability_projection
        return observability_projection().get("legacy_toy") or {}
    except Exception:
        return {"status": "unavailable"}

# Focused implementations bind into this facade namespace so legacy monkeypatch seams remain live.
from core.character_self_guard import *  # noqa: F401,F403
from core.character_self_fs import *  # noqa: F401,F403
from core.facade_compat import bind_module_functions
import core.character_self_guard as _guard_impl
import core.character_self_fs as _fs_impl
import core.character_self_revisions as _revisions_impl
import core.character_self_agent_md as _agent_md_impl
_guard_impl._LOCKS = _LOCKS
_guard_impl._LOCKS_GUARD = _LOCKS_GUARD
_fs_impl._LOCKS = _LOCKS
_fs_impl._LOCKS_GUARD = _LOCKS_GUARD
for _impl in (_revisions_impl, _agent_md_impl):
    _impl._LOCKS = _LOCKS
    _impl._LOCKS_GUARD = _LOCKS_GUARD
from core.character_self_revisions import *  # noqa: F401,F403
from core.character_self_agent_md import *  # noqa: F401,F403
bind_module_functions(globals(), _guard_impl, _fs_impl, _revisions_impl, _agent_md_impl)
