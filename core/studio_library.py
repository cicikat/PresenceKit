"""作品库与 self 可展示清单（桌面 v5 Phase 3A-2）。

- ``list_library``：当前范围 ``chat_artifacts`` 的可预览产物摘要
  （复用 ``chat_artifacts.public_payload``，只给元数据与预览/下载相对 URL，
  不给正文、不给绝对路径）。
- ``list_self_items``：``self`` 空间可展示条目清单。经
  ``core.character_self.list_self`` 的安全列举（相对路径、穿越拒绝、脱敏），
  再过滤内部保留名（revisions/trash/audit.jsonl/quota.json/grant.json），
  不返回审计、配置与任何绝对路径。
- ``read_self_item``：经 ``read_self`` 安全读取正文（内建脱敏与配额），
  路径穿越由 character_self 的 ``SelfError`` 拒绝并映射为明确错误码。
"""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import Any

from core.artifact_preview import preview_descriptor
from core.studio_spaces import SpaceError, _require_scope
from core.tools import chat_artifacts

_RESERVED_PARTS = frozenset({"revisions", "trash", "audit.jsonl", "quota.json", "grant.json"})
_TEXT_SUFFIXES = frozenset({
    ".md", ".txt", ".html", ".htm", ".json", ".csv", ".yaml", ".yml", ".toml", ".xml",
})


def _displayable(path: str) -> bool:
    parts = PurePosixPath(path).parts
    return bool(parts) and not any(part in _RESERVED_PARTS for part in parts)


def list_library(*, user_id: str, char_id: str, limit: int = 50) -> list[dict[str, Any]]:
    uid, cid = _require_scope(user_id, char_id)
    records = chat_artifacts.list_owner_visible_records(uid=uid, char_id=cid, limit=limit)
    out: list[dict[str, Any]] = []
    for record in records:
        payload = chat_artifacts.public_payload(record)
        payload["created_at"] = record.get("created_at")
        payload["updated_at"] = record.get("updated_at")
        payload["revision"] = int(record.get("revision") or 1)
        out.append(payload)
    return out


def list_self_items(*, user_id: str, char_id: str) -> list[dict[str, Any]]:
    from core.character_self import list_self

    uid, cid = _require_scope(user_id, char_id)
    result = list_self(path=None, depth=2, user_id=uid, char_id=cid, origin="studio")
    if not isinstance(result, dict) or not result.get("ok"):
        return []
    items: list[dict[str, Any]] = []
    for entry in result.get("entries") or []:
        if not isinstance(entry, dict):
            continue
        path = str(entry.get("path") or "")
        if not _displayable(path):
            continue
        kind = str(entry.get("kind") or "")
        items.append({
            "path": path,
            "kind": kind,
            "size": int(entry.get("size") or 0),
            "previewable": kind == "file" and PurePosixPath(path).suffix.lower() in _TEXT_SUFFIXES,
            **({"preview_v1": preview_descriptor(path, text_only=True)} if kind == "file" else {}),
        })
    return items


def read_self_item(path: str, *, user_id: str, char_id: str, offset: int = 0) -> dict[str, Any]:
    from core.character_self import SelfError, read_self

    uid, cid = _require_scope(user_id, char_id)
    rel = str(path or "").strip()
    if not rel or not _displayable(rel):
        raise SpaceError("self_item_unavailable", "该 self 条目不在可展示范围内", status=404)
    try:
        start = max(0, offset)
        result = read_self(path=rel, offset=start, user_id=uid, char_id=cid, origin="studio")
    except SelfError as exc:
        raise SpaceError(str(exc.code or "self_read_denied"), "self 条目读取被拒绝", status=403) from exc
    if not isinstance(result, dict) or not result.get("ok"):
        code = str((result or {}).get("code") or "self_read_denied")
        status = 404 if code in {"path_not_found", "not_a_file"} else 403
        raise SpaceError(code, "self 条目读取被拒绝", status=status)
    content = str(result.get("content") or "")
    truncated = bool(result.get("truncated"))
    return {
        "path": rel,
        "content": content,
        "truncated": truncated,
        "next_offset": start + len(content) if truncated else None,
        "preview_v1": preview_descriptor(rel, text_only=True),
        "size": int(result.get("size") or 0),
        "revision": int(result.get("revision") or 0),
    }
