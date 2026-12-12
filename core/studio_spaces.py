"""Muse 创作空间存储与校验（桌面 v5 Phase 3A-1）。

空间 = 角色与用户共创的画布元数据 + 元素编排，落盘于
``get_paths().studio_spaces_file(uid, char_id)``（owner + char_id + realm=reality 隔离）。
元素只保存引用与结构化共写数据，不复制被引用内容的正文：

- ``artifact_ref``：引用 ``chat_artifacts``（按 id 在同 scope 索引中校验存在）
- ``self_ref``：引用 ``self`` 空间相对路径（经 character_self 安全读校验存在）
- ``diary_ref``：引用日记日期（YYYY-MM-DD，校验日记文件存在）
- ``note``：便签，``data.text``
- ``widget``：受控交互小组件，``data.kind`` 二选一：
  ``html_artifact``（``data.artifact_id`` 校验存在）或
  ``structured``（结构化共写数据，如清单/记账表，``data.value``）
- ``file``：空间自有文本文件，内容不进 spaces.json，落盘于同 scope 目录
  ``files/{space_id}/{item_id}``（``ref`` 为文件名，``data`` 只存 size/chars
  元数据）；经专用 create/read 入口读写，不走通用 add_item 校验。

并发保护：带结构化数据的元素（widget/structured、note 与 file）修改必须携带
``expected_revision``，与当前 revision 不符返回 ``revision_conflict``，
不静默覆盖；其他类型元素若提供 ``expected_revision`` 同样校验。
"""

from __future__ import annotations

import re
import threading
import time
import uuid
from typing import Any

from core.artifact_preview import preview_descriptor
from core.data_paths import DEFAULT_CHAR_ID, safe_character_id, safe_user_id
from core.safe_write import safe_write_bytes, safe_write_json
from core.sandbox import get_paths

REALM = "reality"
MAX_SPACES_PER_SCOPE = 50
MAX_ITEMS_PER_SPACE = 200
MAX_NAME_CHARS = 80
LAYOUT_TYPES = ("canvas", "grid", "list")
ITEM_TYPES = ("artifact_ref", "self_ref", "diary_ref", "note", "widget", "file")
MAX_SPACE_FILE_BYTES = 256 * 1024
MAX_SPACE_FILE_READ_CHARS = 32_000
MAX_FILENAME_CHARS = 120
_FILE_EXTENSIONS = frozenset({
    ".txt", ".md", ".json", ".yaml", ".yml", ".toml", ".csv", ".log",
    ".html", ".htm", ".css", ".xml", ".ini", ".cfg", ".conf",
    ".py", ".js", ".mjs", ".ts", ".sh", ".c", ".h", ".cpp", ".hpp",
    ".rs", ".go", ".java", ".rb", ".php", ".sql", ".r", ".lua",
})
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


class SpaceError(ValueError):
    """业务校验失败；``code`` 是契约错误码，``status`` 是 HTTP 状态。"""

    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code = code
        self.status = status
        self.message = message


def _lock_for(uid: str, char_id: str) -> threading.Lock:
    key = f"{uid}:{char_id}"
    with _locks_guard:
        lock = _locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _locks[key] = lock
        return lock


def _require_scope(user_id: str | None, char_id: str | None) -> tuple[str, str]:
    if not user_id or not char_id:
        raise SpaceError("scope_missing", "当前请求没有可用的用户与角色范围")
    try:
        return safe_user_id(user_id), safe_character_id(char_id)
    except ValueError as exc:
        raise SpaceError("scope_invalid", "用户或角色标识不合法") from exc


def _load(uid: str, char_id: str) -> list[dict]:
    path = get_paths().studio_spaces_file(uid, char_id=char_id)
    if not path.exists():
        return []
    try:
        import json
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return []
    spaces = data.get("spaces") if isinstance(data, dict) else data
    if not isinstance(spaces, list):
        return []
    return [s for s in spaces if isinstance(s, dict) and s.get("id")]


def _store(uid: str, char_id: str, spaces: list[dict]) -> None:
    path = get_paths().studio_spaces_file(uid, char_id=char_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not safe_write_json(path, {"spaces": spaces}):
        raise OSError("创作空间存储写入失败")


def _canonical_event_text(ev: dict) -> str:
    text = str(ev.get("visible_text") or ev.get("raw_text") or ev.get("memory_text") or "")
    if ev.get("actor") == "assistant" and text:
        try:
            from core.memory.short_term import _sanitize_assistant_message
            text = _sanitize_assistant_message(text)
        except Exception:
            pass
    return text


def _raw_and_sanitized_event_texts(ev: dict) -> set[str]:
    texts: set[str] = set()
    for field in ("visible_text", "raw_text", "memory_text"):
        raw = ev.get(field)
        if isinstance(raw, str) and raw:
            texts.add(raw)
            if ev.get("actor") == "assistant":
                try:
                    from core.memory.short_term import _sanitize_assistant_message
                    sanitized = _sanitize_assistant_message(raw)
                    if sanitized:
                        texts.add(sanitized)
                except Exception:
                    pass
    return texts


def _hydrate_quote_item(uid: str, char_id: str, item: dict) -> dict:
    data = item.get("data")
    if item.get("type") != "widget" or not isinstance(data, dict):
        return dict(item)
    if data.get("kind") != "structured" or data.get("template") != "quote_collection":
        return dict(item)
    value = data.get("value")
    if not isinstance(value, dict):
        return dict(item)
    hydrated_value = dict(value)
    if "source_origin" not in hydrated_value:
        hydrated_value["source_origin"] = (
            "legacy_migration_snapshot" if hydrated_value.get("migration_key") else "event_store"
        )
    msg_id = str(hydrated_value.get("message_id") or "").strip()
    try:
        from core.memory.event_query import get_event
        from core.memory.scope import MemoryScope
        scope = MemoryScope.reality_scope(uid, char_id)
        ev = get_event(scope, msg_id) if msg_id else None
        ev_live = bool(ev and not ev.get("tombstoned") and ev.get("kind") != "legacy_unknown")
        hydrated_value["source_available"] = ev_live
        hydrated_value["source_verified"] = bool(
            ev_live and hydrated_value.get("text") in _raw_and_sanitized_event_texts(ev)
        )
        related = hydrated_value.get("related_memories")
        if isinstance(related, list):
            new_related = []
            for entry in related:
                if isinstance(entry, dict) and entry.get("event_id"):
                    rel_ev = get_event(scope, str(entry["event_id"]))
                    rel_live = bool(rel_ev and not rel_ev.get("tombstoned") and rel_ev.get("kind") != "legacy_unknown")
                    new_related.append({
                        **entry,
                        "source_available": rel_live,
                        "source_verified": bool(
                            rel_live and (
                                not entry.get("text")
                                or entry.get("text") in _raw_and_sanitized_event_texts(rel_ev)
                            )
                        ),
                    })
                else:
                    new_related.append(entry)
            hydrated_value["related_memories"] = new_related
    except Exception:
        hydrated_value.setdefault("source_available", False)
        hydrated_value.setdefault("source_verified", False)
    if hydrated_value.get("author") == "assistant" and isinstance(hydrated_value.get("text"), str):
        try:
            from core.memory.short_term import _sanitize_assistant_message
            hydrated_value["text"] = _sanitize_assistant_message(hydrated_value["text"])
        except Exception:
            pass
    out = dict(item)
    out["data"] = {**data, "value": hydrated_value}
    return out


def _public_file_item(item: dict) -> dict:
    return {**item, "data": {
        **(item.get("data") or {}),
        "preview_v1": preview_descriptor(str(item.get("ref") or ""), text_only=True),
    }}


def _public_artifact_ref(item: dict, records: dict[str, dict]) -> dict:
    from core.tools.chat_artifacts import public_payload

    # The stored canvas data is not authoritative for a referenced artifact.
    data = {k: v for k, v in (item.get("data") or {}).items() if k not in {
        "filename", "mime", "size", "previewable", "preview_v1", "download_url", "preview_url",
    }}
    record = records.get(str(item.get("ref") or "").lower())
    if record:
        payload = public_payload(record)
        data.update({k: payload[k] for k in ("filename", "mime", "size", "previewable", "preview_v1")})
    else:
        data.update(previewable=False, preview_v1=preview_descriptor(""))
    return {**item, "data": data}


def _public_space(space: dict, *, with_items: bool, uid: str = "", char_id: str = "") -> dict:
    out = {
        "id": space["id"],
        "name": space.get("name") or "",
        "layout": space.get("layout") or "canvas",
        "revision": int(space.get("revision") or 1),
        "created_at": space.get("created_at"),
        "updated_at": space.get("updated_at"),
        "item_count": len(space.get("items") or []),
    }
    if with_items:
        items = space.get("items") or []
        records: dict[str, dict] = {}
        if uid and char_id and any(item.get("type") == "artifact_ref" for item in items):
            from core.tools.chat_artifacts import MAX_FILES_PER_SCOPE, list_artifact_records

            records = {
                str(record["id"]).lower(): record
                for record in list_artifact_records(uid=uid, char_id=char_id, limit=MAX_FILES_PER_SCOPE)
                if record.get("id")
            }
        public_items = []
        for item in items:
            if item.get("type") == "file":
                public_items.append(_public_file_item(item))
            elif item.get("type") == "artifact_ref":
                public_items.append(_public_artifact_ref(item, records))
            else:
                public_items.append(_hydrate_quote_item(uid, char_id, item) if uid and char_id else dict(item))
        out["items"] = public_items
        if "_presentation" in space:
            from core.studio_views import published
            view = published(space, uid, char_id)
            if view:
                out["view_v1"] = view
    return out


def _find_space(spaces: list[dict], space_id: str) -> dict:
    for space in spaces:
        if space.get("id") == space_id:
            return space
    raise SpaceError("space_not_found", "创作空间不存在", status=404)


def _check_revision(current: int, expected: Any, *, required: bool) -> None:
    if expected is None:
        if required:
            raise SpaceError(
                "expected_revision_required",
                "修改结构化共写数据必须携带 expected_revision",
            )
        return
    try:
        expected_int = int(expected)
    except (TypeError, ValueError) as exc:
        raise SpaceError("expected_revision_invalid", "expected_revision 必须是整数") from exc
    if expected_int != int(current):
        raise SpaceError(
            "revision_conflict",
            f"版本冲突：当前 revision={int(current)}，提交 expected_revision={expected_int}，请先重新读取再修改",
            status=409,
        )


def _validate_name(name: Any) -> str:
    value = str(name or "").strip()
    if not value:
        raise SpaceError("name_required", "空间名称不能为空")
    if len(value) > MAX_NAME_CHARS:
        raise SpaceError("name_too_long", f"空间名称不能超过 {MAX_NAME_CHARS} 个字符")
    return value


def _validate_layout(layout: Any) -> str:
    value = str(layout or "canvas")
    if value not in LAYOUT_TYPES:
        raise SpaceError("layout_invalid", f"layout 仅支持 {'/'.join(LAYOUT_TYPES)}")
    return value


def _artifact_exists(uid: str, char_id: str, artifact_id: Any, *, visible_refs: dict | None = None) -> bool:
    from core.tools.chat_artifacts import ArtifactError, get_artifact_record, is_owner_visible

    try:
        record = get_artifact_record(str(artifact_id or ""), uid=uid, char_id=char_id)
        # A web-image request authorizes the originating chat, not a shared-space publication.
        return (record is not None and not record.get("source_host")
                and (visible_refs is None or is_owner_visible(record, refs=visible_refs)))
    except ArtifactError:
        return False


def _self_ref_exists(uid: str, char_id: str, rel_path: Any) -> bool:
    from core.character_self import list_self, read_self

    path = str(rel_path or "").strip()
    if not path:
        return False
    read_result = read_self(path=path, user_id=uid, char_id=char_id, origin="studio")
    if isinstance(read_result, dict) and read_result.get("ok"):
        return True
    list_result = list_self(path=path, user_id=uid, char_id=char_id, origin="studio")
    return isinstance(list_result, dict) and bool(list_result.get("ok"))


def _diary_exists(char_id: str, date: Any) -> bool:
    value = str(date or "").strip()
    if not _DATE_RE.fullmatch(value):
        return False
    return (get_paths().yexuan_inner_diary(char_id=char_id) / f"{value}.md").exists()


def _validate_quote_related_entry(scope, entry: Any) -> dict:
    from core.memory.event_query import EventQueryError, get_event

    if isinstance(entry, str):
        entry_dict: dict[str, Any] = {"event_id": entry}
    elif isinstance(entry, dict):
        entry_dict = dict(entry)
    else:
        raise SpaceError("quote_related_invalid", "quote_collection 关联记忆条目必须是对象或事件 ID")
    rel_id = str(entry_dict.get("event_id") or "").strip()
    if not rel_id or len(rel_id) > 256:
        raise SpaceError("quote_related_invalid", "quote_collection 关联记忆必须包含有效的 event_id")
    try:
        rel_ev = get_event(scope, rel_id)
    except EventQueryError as exc:
        raise SpaceError("quote_related_unavailable", "无法验证关联记忆来源事件", status=422) from exc
    if rel_ev is None or rel_ev.get("tombstoned") or rel_ev.get("kind") == "legacy_unknown":
        raise SpaceError("quote_related_unavailable", "关联记忆不存在、已撤回或不属于当前角色", status=404)
    if any(f in (rel_ev.get("truncated_fields") or []) for f in ("visible_text", "raw_text")):
        raise SpaceError("quote_related_too_long", "关联记忆原文超过可读长度上限")
    rel_text = _canonical_event_text(rel_ev)
    rel_ts = float(rel_ev.get("occurred_at") or 0)
    if not rel_text:
        raise SpaceError("quote_related_unavailable", "关联记忆没有可用原文", status=422)
    submitted_text = entry_dict.get("text")
    if submitted_text not in (None, ""):
        if not isinstance(submitted_text, str) or submitted_text not in _raw_and_sanitized_event_texts(rel_ev):
            raise SpaceError("quote_related_mismatch", "关联记忆正文与 Event Store 真实记录不一致")
    submitted_ts = entry_dict.get("occurred_at")
    if submitted_ts not in (None, "", 0, 0.0):
        try:
            parsed_ts = float(submitted_ts)
        except (TypeError, ValueError) as exc:
            raise SpaceError("quote_related_mismatch", "关联记忆时间格式无效") from exc
        if abs(parsed_ts - rel_ts) > 1e-3:
            raise SpaceError("quote_related_mismatch", "关联记忆时间与 Event Store 真实记录不一致")
    return {
        "event_id": rel_id,
        "occurred_at": rel_ts,
        "actor": str(rel_ev.get("actor") or ""),
        "text": rel_text,
        "source_origin": "event_store",
    }


def _validate_quote_value(
    uid: str,
    char_id: str,
    val: Any,
    *,
    existing_val: dict | None = None,
    migration_snapshot: bool = False,
) -> dict:
    if not isinstance(val, dict):
        raise SpaceError("quote_value_invalid", "quote_collection 模板的 value 必须是对象")
    msg_id = str(val.get("message_id") or "").strip()
    if not msg_id or len(msg_id) > 256:
        raise SpaceError("quote_message_id_required", "quote_collection 必须包含有效的 message_id")
    note = val.get("note", "")
    if not isinstance(note, str) or len(note) > 2000:
        raise SpaceError("quote_note_limit_2000", "quote_collection 注释不能超过 2000 字符")

    raw_related = val.get("related_memories")
    if raw_related is None and val.get("related_event_ids") is not None:
        raw_ids = val.get("related_event_ids")
        if not isinstance(raw_ids, list):
            raise SpaceError("quote_related_limit_3", "quote_collection 关联记忆必须是列表")
        raw_related = [{"event_id": eid} for eid in raw_ids]
    related = [] if raw_related is None else raw_related
    if not isinstance(related, list) or len(related) > 3:
        raise SpaceError("quote_related_limit_3", "quote_collection 关联记忆最多 3 条")

    # Legacy migration snapshot path (explicit migration helper or updating note on an existing snapshot)
    is_existing_snapshot = (
        isinstance(existing_val, dict)
        and (
            existing_val.get("source_origin") == "legacy_migration_snapshot"
            or (bool(existing_val.get("migration_key")) and existing_val.get("source_origin") != "event_store")
        )
    )
    if migration_snapshot:
        if not str(val.get("migration_key") or "").strip():
            raise SpaceError("quote_migration_key_required", "迁移快照必须包含 migration_key")
        text = str(val.get("text") or "")
        if not text or len(text) > 20000:
            raise SpaceError("quote_text_invalid", "quote_collection 原话快照不能为空且不能超过 20000 字符")
        normalized_val = {
            **val,
            "message_id": msg_id,
            "owner_id": uid,
            "char_id": char_id,
            "session_id": f"reality:{uid}:{char_id}",
            "author": str(val.get("author") or ""),
            "message_ts": float(val.get("message_ts") or 0),
            "saved_at": float(val.get("saved_at") or time.time()),
            "text": text,
            "note": note,
            "related_memories": list(related),
            "source_origin": "legacy_migration_snapshot",
            "source_verified": False,
        }
        normalized_val.pop("related_event_ids", None)
        return normalized_val

    if is_existing_snapshot:
        assert existing_val is not None
        if msg_id != str(existing_val.get("message_id") or ""):
            raise SpaceError("quote_source_immutable", "不能修改历史收藏快照的 message_id")
        if "text" in val and val.get("text") not in (None, "", existing_val.get("text")):
            raise SpaceError("quote_source_immutable", "不能篡改历史收藏快照的原话正文")
        if "author" in val and val.get("author") not in (None, "", existing_val.get("author")):
            raise SpaceError("quote_source_immutable", "不能篡改历史收藏快照的作者")
        if "message_ts" in val and val.get("message_ts") not in (None, "", 0, 0.0):
            try:
                if abs(float(val["message_ts"]) - float(existing_val.get("message_ts") or 0)) > 1e-3:
                    raise SpaceError("quote_source_immutable", "不能篡改历史收藏快照的时间")
            except (TypeError, ValueError) as exc:
                raise SpaceError("quote_source_immutable", "历史收藏快照的时间格式无效") from exc
        existing_related = list(existing_val.get("related_memories") or [])
        if related != existing_related:
            from core.memory.scope import MemoryScope
            scope = MemoryScope.reality_scope(uid, char_id)
            verified_related = [_validate_quote_related_entry(scope, entry) for entry in related]
        else:
            verified_related = existing_related
        normalized_val = {
            **existing_val,
            "note": note,
            "note_updated_at": float(val.get("note_updated_at") or time.time()),
            "note_changes": list(val.get("note_changes") if val.get("note_changes") is not None else (existing_val.get("note_changes") or [])),
            "related_memories": verified_related,
            "owner_id": uid,
            "char_id": char_id,
            "session_id": f"reality:{uid}:{char_id}",
            "source_origin": "legacy_migration_snapshot",
        }
        normalized_val.pop("related_event_ids", None)
        return normalized_val

    from core.memory.event_query import EventQueryError, get_event
    from core.memory.scope import MemoryScope
    scope = MemoryScope.reality_scope(uid, char_id)

    # Updating an already-verified Event-Store quote: keep immutable source if unchanged (e.g. note edit after event tombstone),
    # otherwise re-verify through Event Store.
    same_verified_source = (
        isinstance(existing_val, dict)
        and existing_val.get("source_origin") == "event_store"
        and msg_id == str(existing_val.get("message_id") or "")
        and val.get("text") in (None, "", existing_val.get("text"))
        and val.get("author") in (None, "", existing_val.get("author"))
        and (
            val.get("message_ts") in (None, "", 0, 0.0)
            or (
                isinstance(val.get("message_ts"), (int, float))
                and abs(float(val["message_ts"]) - float(existing_val.get("message_ts") or 0)) <= 1e-3
            )
        )
    )
    if same_verified_source:
        assert existing_val is not None
        canonical_text = str(existing_val.get("text") or "")
        canonical_author = str(existing_val.get("author") or "")
        canonical_ts = float(existing_val.get("message_ts") or 0)
        saved_at = float(existing_val.get("saved_at") or val.get("saved_at") or time.time())
        existing_related = list(existing_val.get("related_memories") or [])
        if related == existing_related:
            verified_related = existing_related
        else:
            verified_related = [_validate_quote_related_entry(scope, entry) for entry in related]
    else:
        try:
            ev = get_event(scope, msg_id)
        except EventQueryError as exc:
            raise SpaceError("quote_source_unavailable", "无法验证原话来源事件", status=422) from exc
        if ev is None or ev.get("tombstoned") or ev.get("kind") == "legacy_unknown":
            raise SpaceError("quote_source_unavailable", "引用的消息不存在、已撤回或不属于当前角色", status=404)
        if any(f in (ev.get("truncated_fields") or []) for f in ("visible_text", "raw_text")):
            raise SpaceError("quote_text_too_long", "原消息超过可读长度上限，拒绝截断收藏")
        canonical_text = _canonical_event_text(ev)
        if not canonical_text or len(canonical_text) > 20000:
            raise SpaceError("quote_text_invalid", "原话正文为空或超过 20000 字符限制")
        canonical_author = str(ev.get("actor") or "")
        canonical_ts = float(ev.get("occurred_at") or 0)
        allowed_texts = _raw_and_sanitized_event_texts(ev)

        submitted_text = val.get("text")
        if submitted_text not in (None, ""):
            if not isinstance(submitted_text, str) or submitted_text not in allowed_texts:
                raise SpaceError("quote_source_mismatch", "提交的原话正文与 Event Store 真实记录不一致")
        submitted_author = val.get("author")
        if submitted_author not in (None, ""):
            if str(submitted_author) != canonical_author:
                raise SpaceError("quote_source_mismatch", "提交的作者与 Event Store 真实记录不一致")
        submitted_ts = val.get("message_ts")
        if submitted_ts not in (None, "", 0, 0.0):
            try:
                parsed_ts = float(submitted_ts)
            except (TypeError, ValueError) as exc:
                raise SpaceError("quote_source_mismatch", "提交的消息时间格式无效") from exc
            if abs(parsed_ts - canonical_ts) > 1e-3:
                raise SpaceError("quote_source_mismatch", "提交的消息时间与 Event Store 真实记录不一致")

        verified_related = [_validate_quote_related_entry(scope, entry) for entry in related]
        saved_at = float(val.get("saved_at") or time.time())

    normalized_val = {
        **val,
        "message_id": msg_id,
        "owner_id": uid,
        "char_id": char_id,
        "session_id": f"reality:{uid}:{char_id}",
        "author": canonical_author,
        "message_ts": canonical_ts,
        "saved_at": saved_at,
        "text": canonical_text,
        "note": note,
        "related_memories": verified_related,
        "source_origin": "event_store",
        "source_verified": True,
    }
    normalized_val.pop("related_event_ids", None)
    return normalized_val


def _validate_item_payload(
    uid: str,
    char_id: str,
    item_type: Any,
    ref: Any,
    data: Any,
    *,
    existing_item: dict | None = None,
    migration_snapshot: bool = False,
    visible_refs: dict | None = None,
) -> tuple[str, str, dict]:
    kind = str(item_type or "")
    if kind not in ITEM_TYPES:
        raise SpaceError("item_type_invalid", f"type 仅支持 {'/'.join(ITEM_TYPES)}")
    ref_value = str(ref or "").strip()
    data_dict = data if isinstance(data, dict) else {}
    if data is not None and not isinstance(data, dict):
        raise SpaceError("item_data_invalid", "data 必须是对象")
    if kind == "artifact_ref":
        if not _artifact_exists(uid, char_id, ref_value, visible_refs=visible_refs):
            raise SpaceError("artifact_not_found", "引用的产物不存在于当前范围", status=404)
    elif kind == "self_ref":
        if not _self_ref_exists(uid, char_id, ref_value):
            raise SpaceError("self_ref_not_found", "引用的 self 空间路径不存在", status=404)
    elif kind == "diary_ref":
        if not _diary_exists(char_id, ref_value):
            raise SpaceError("diary_not_found", "引用的日记不存在", status=404)
    elif kind == "note":
        if not str(data_dict.get("text") or "").strip():
            raise SpaceError("note_text_required", "便签元素必须提供 data.text")
    elif kind == "widget":
        widget_kind = str(data_dict.get("kind") or "")
        if widget_kind == "html_artifact":
            if not _artifact_exists(uid, char_id, data_dict.get("artifact_id"), visible_refs=visible_refs):
                raise SpaceError("artifact_not_found", "小组件引用的 HTML 产物不存在", status=404)
        elif widget_kind == "structured":
            if "value" not in data_dict:
                raise SpaceError("widget_value_required", "结构化小组件必须提供 data.value")
            if data_dict.get("template") == "quote_collection":
                existing_val = ((existing_item or {}).get("data") or {}).get("value") if existing_item else None
                normalized_val = _validate_quote_value(
                    uid,
                    char_id,
                    data_dict.get("value"),
                    existing_val=existing_val,
                    migration_snapshot=migration_snapshot,
                )
                data_dict = {**data_dict, "value": normalized_val}
        else:
            raise SpaceError("widget_kind_invalid", "widget 的 data.kind 仅支持 html_artifact / structured")
    elif kind == "file":
        raise SpaceError(
            "file_write_required",
            "文件元素不能经通用 add 创建，请用 space_write_file 直接在空间里写文件",
        )
    return kind, ref_value, data_dict


def _is_structured(item: dict) -> bool:
    if item.get("type") in ("note", "file"):
        return True
    return item.get("type") == "widget" and (item.get("data") or {}).get("kind") == "structured"


# ── 空间自有文件（file 元素的内容存储）─────────────────────────────────────

def _validate_filename(name: Any) -> str:
    value = str(name or "").strip()
    if not value:
        raise SpaceError("file_name_required", "文件名不能为空")
    if len(value) > MAX_FILENAME_CHARS or "\x00" in value or "/" in value or "\\" in value:
        raise SpaceError("file_name_invalid", "文件名只能是单个文件名，不能带路径")
    if value in {".", ".."} or value.startswith("."):
        raise SpaceError("file_name_invalid", "文件名不合法")
    suffix = "." + value.rsplit(".", 1)[-1].lower() if "." in value else ""
    if suffix not in _FILE_EXTENSIONS:
        raise SpaceError("file_type_invalid", f"文件只支持文本类型，后缀须为 {'/'.join(sorted(_FILE_EXTENSIONS))}")
    return value


def _file_store_path(uid: str, char_id: str, space_id: str, item_id: str):
    # space_id / item_id 只取已在 spaces.json 中命中的真实 id（内部 uuid），不直接拼用户输入
    return get_paths().studio_spaces_dir(uid, char_id=char_id) / "files" / str(space_id) / str(item_id)


def _read_file_content(uid: str, char_id: str, space: dict, item: dict, *, max_bytes: int | None = None) -> str:
    path = _file_store_path(uid, char_id, space["id"], item["id"])
    if not path.is_file():
        raise SpaceError("file_content_missing", "文件内容不存在（可能已被外部清理）", status=404)
    try:
        with path.open("rb") as handle:
            raw = handle.read() if max_bytes is None else handle.read(max_bytes + 1)
        if max_bytes is not None and len(raw) > max_bytes:
            raise SpaceError("file_too_large", "Keyword reference file exceeds the recall limit.")
    except OSError as exc:
        raise SpaceError("file_content_missing", "文件内容读取失败", status=404) from exc
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SpaceError("file_type_invalid", "文件内容不是 UTF-8 文本") from exc


def _write_file_content(uid: str, char_id: str, space: dict, item: dict, content: str) -> dict:
    data_bytes = content.encode("utf-8")
    if len(data_bytes) > MAX_SPACE_FILE_BYTES:
        raise SpaceError("file_too_large", f"文件不能超过 {MAX_SPACE_FILE_BYTES // 1024} KB")
    path = _file_store_path(uid, char_id, space["id"], item["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    if not safe_write_bytes(path, data_bytes):
        raise OSError("创作空间文件写入失败")
    return {"size": len(data_bytes), "chars": len(content)}


def _remove_file_content(uid: str, char_id: str, space: dict, item: dict) -> None:
    try:
        _file_store_path(uid, char_id, space["id"], item["id"]).unlink(missing_ok=True)
    except OSError:
        pass


def _remove_space_files(uid: str, char_id: str, space_id: str) -> None:
    import shutil

    target = get_paths().studio_spaces_dir(uid, char_id=char_id) / "files" / str(space_id)
    shutil.rmtree(target, ignore_errors=True)


# ── 空间 CRUD ────────────────────────────────────────────────────────────────

def self_work_key(path: str) -> str:
    from os.path import normcase
    from core.character_self import SelfError, _normalize_rel

    try:
        return normcase(_normalize_rel(path)).replace("\\", "/")
    except SelfError:
        return ""


def _work_refs(spaces: list[dict]) -> dict[tuple[str, str], list[str]]:
    refs: dict[tuple[str, str], list[str]] = {}
    for space in spaces:
        space_id = space["id"]
        for entry in space.get("items") or []:
            if not isinstance(entry, dict):
                continue
            kind = entry.get("type")
            ref = str(entry.get("ref") or "").strip()
            if kind == "widget":
                data = entry.get("data")
                if isinstance(data, dict) and data.get("kind") == "html_artifact":
                    kind, ref = "artifact_ref", str(data.get("artifact_id") or "").strip()
            if kind == "artifact_ref":
                ref = ref.lower()
            elif kind == "self_ref":
                ref = self_work_key(ref)
            if ref and kind in {"artifact_ref", "self_ref"}:
                bucket = refs.setdefault((kind, ref), [])
                if space_id not in bucket:
                    bucket.append(space_id)
    return refs


def work_space_ids(*, user_id: str, char_id: str) -> dict[tuple[str, str], list[str]]:
    uid, cid = _require_scope(user_id, char_id)
    with _lock_for(uid, cid):
        return _work_refs(_load(uid, cid))


def list_spaces(*, user_id: str, char_id: str) -> list[dict]:
    uid, cid = _require_scope(user_id, char_id)
    spaces = _load(uid, cid)
    return [_public_space(s, with_items=False) for s in spaces]


def create_space(*, user_id: str, char_id: str, name: Any, layout: Any = "canvas") -> dict:
    uid, cid = _require_scope(user_id, char_id)
    name = _validate_name(name)
    layout = _validate_layout(layout)
    now = time.time()
    space = {
        "id": uuid.uuid4().hex,
        "name": name,
        "layout": layout,
        "realm": REALM,
        "revision": 1,
        "created_at": now,
        "updated_at": now,
        "items": [],
    }
    with _lock_for(uid, cid):
        spaces = _load(uid, cid)
        if len(spaces) >= MAX_SPACES_PER_SCOPE:
            raise SpaceError("space_limit", f"每个范围最多 {MAX_SPACES_PER_SCOPE} 个创作空间")
        spaces.append(space)
        _store(uid, cid, spaces)
    return _public_space(space, with_items=True, uid=uid, char_id=cid)


def get_space(space_id: str, *, user_id: str, char_id: str, include_view_project: bool = False) -> dict:
    uid, cid = _require_scope(user_id, char_id)
    project = None
    with _lock_for(uid, cid):
        space = _find_space(_load(uid, cid), str(space_id or ""))
        if include_view_project and space.get("_project_v1"):
            from core.studio_project import for_desktop
            try:
                project = for_desktop(space, uid, cid)
            except (SpaceError, ValueError, OSError, KeyError, TypeError, AttributeError, RecursionError):
                pass
    result = _public_space(space, with_items=True, uid=uid, char_id=cid)
    if project:
        result["view_project_v1"] = project
    return result


def update_space(
    space_id: str,
    *,
    user_id: str,
    char_id: str,
    name: Any = None,
    layout: Any = None,
    expected_revision: Any = None,
) -> dict:
    uid, cid = _require_scope(user_id, char_id)
    with _lock_for(uid, cid):
        spaces = _load(uid, cid)
        space = _find_space(spaces, str(space_id or ""))
        _check_revision(int(space.get("revision") or 1), expected_revision, required=False)
        if name is not None:
            space["name"] = _validate_name(name)
        if layout is not None:
            space["layout"] = _validate_layout(layout)
        space["revision"] = int(space.get("revision") or 1) + 1
        space["updated_at"] = time.time()
        _store(uid, cid, spaces)
    return _public_space(space, with_items=True, uid=uid, char_id=cid)


def delete_space(space_id: str, *, user_id: str, char_id: str) -> dict:
    uid, cid = _require_scope(user_id, char_id)
    with _lock_for(uid, cid):
        spaces = _load(uid, cid)
        space = _find_space(spaces, str(space_id or ""))
        spaces = [s for s in spaces if s.get("id") != space.get("id")]
        _store(uid, cid, spaces)
    _remove_space_files(uid, cid, space["id"])
    return {"deleted": space["id"]}


# ── 元素 CRUD ────────────────────────────────────────────────────────────────

def add_item(
    space_id: str,
    *,
    user_id: str,
    char_id: str,
    item_type: Any,
    ref: Any = None,
    title: Any = None,
    data: Any = None,
    owner_visible_only: bool = False,
) -> dict:
    uid, cid = _require_scope(user_id, char_id)
    with _lock_for(uid, cid):
        spaces = _load(uid, cid)
        kind, ref_value, data_dict = _validate_item_payload(
            uid, cid, item_type, ref, data,
            visible_refs=_work_refs(spaces) if owner_visible_only else None,
        )
        now = time.time()
        item = {
            "id": uuid.uuid4().hex,
            "type": kind,
            "ref": ref_value,
            "title": str(title or ""),
            "data": data_dict,
            "revision": 1,
            "created_at": now,
            "updated_at": now,
        }
        space = _find_space(spaces, str(space_id or ""))
        items = space.setdefault("items", [])
        if len(items) >= MAX_ITEMS_PER_SPACE:
            raise SpaceError("item_limit", f"每个空间最多 {MAX_ITEMS_PER_SPACE} 个元素")
        items.append(item)
        space["revision"] = int(space.get("revision") or 1) + 1
        space["updated_at"] = now
        _store(uid, cid, spaces)
    return dict(item)


def add_migrated_quote_item(
    space_id: str,
    *,
    user_id: str,
    char_id: str,
    title: Any = None,
    data: Any = None,
) -> dict:
    """Offline-migration-only entry for preserving legacy quote snapshots."""
    uid, cid = _require_scope(user_id, char_id)
    if not isinstance(data, dict) or data.get("kind") != "structured" or data.get("template") != "quote_collection":
        raise SpaceError("quote_value_invalid", "迁移元素必须是 quote_collection 结构化小组件")
    kind, ref_value, data_dict = _validate_item_payload(
        uid, cid, "widget", None, data, migration_snapshot=True,
    )
    now = time.time()
    item = {
        "id": uuid.uuid4().hex,
        "type": kind,
        "ref": ref_value,
        "title": str(title or ""),
        "data": data_dict,
        "revision": 1,
        "created_at": now,
        "updated_at": now,
    }
    with _lock_for(uid, cid):
        spaces = _load(uid, cid)
        space = _find_space(spaces, str(space_id or ""))
        items = space.setdefault("items", [])
        if len(items) >= MAX_ITEMS_PER_SPACE:
            raise SpaceError("item_limit", f"每个空间最多 {MAX_ITEMS_PER_SPACE} 个元素")
        items.append(item)
        space["revision"] = int(space.get("revision") or 1) + 1
        space["updated_at"] = now
        _store(uid, cid, spaces)
    return dict(item)


def read_keyword_recall_files(
    *, user_id: str, char_id: str, suffix: str, limit: int, max_bytes: int,
    space_id: str | None = None,
) -> list[str]:
    uid, cid = _require_scope(user_id, char_id)
    notes = []
    remaining = limit
    with _lock_for(uid, cid):
        for space in _load(uid, cid):
            if space_id and space["id"] != space_id:
                continue
            for item in space.get("items", ()):
                if remaining <= 0:
                    return notes
                if item.get("type") != "file" or not str(item.get("ref") or "").endswith(suffix):
                    continue
                size = (item.get("data") or {}).get("size")
                if type(size) is not int or not 0 < size <= max_bytes:
                    continue
                remaining -= 1
                try:
                    notes.append(_read_file_content(uid, cid, space, item, max_bytes=max_bytes))
                except SpaceError:
                    continue
    return notes


def create_file_item(
    space_id: str,
    *,
    user_id: str,
    char_id: str,
    filename: Any,
    content: Any,
    title: Any = None,
) -> dict:
    """直接在空间里新建一个自有文本文件（file 元素），内容落盘、不进 spaces.json。"""
    uid, cid = _require_scope(user_id, char_id)
    name = _validate_filename(filename)
    if not isinstance(content, str):
        raise SpaceError("item_data_invalid", "文件内容必须是文本")
    now = time.time()
    item = {
        "id": uuid.uuid4().hex,
        "type": "file",
        "ref": name,
        "title": str(title or ""),
        "data": {},
        "revision": 1,
        "created_at": now,
        "updated_at": now,
    }
    with _lock_for(uid, cid):
        spaces = _load(uid, cid)
        space = _find_space(spaces, str(space_id or ""))
        items = space.setdefault("items", [])
        if len(items) >= MAX_ITEMS_PER_SPACE:
            raise SpaceError("item_limit", f"每个空间最多 {MAX_ITEMS_PER_SPACE} 个元素")
        for other in items:
            if other.get("type") == "file" and other.get("ref") == name:
                raise SpaceError("file_name_exists", "该空间里已有同名文件；改名，或用编辑工具改已有文件")
        item["data"] = _write_file_content(uid, cid, space, item, content)
        items.append(item)
        space["revision"] = int(space.get("revision") or 1) + 1
        space["updated_at"] = now
        _store(uid, cid, spaces)
    return dict(item)


def read_file_item(
    space_id: str,
    item_id: str,
    *,
    user_id: str,
    char_id: str,
    offset: Any = 0,
) -> dict:
    """读取空间自有文件的内容（分页，口径同 self_read）。"""
    uid, cid = _require_scope(user_id, char_id)
    space = _find_space(_load(uid, cid), str(space_id or ""))
    item = _find_item(space, item_id)
    if item.get("type") != "file":
        raise SpaceError("item_not_editable", "该元素不是空间文件")
    content = _read_file_content(uid, cid, space, item)
    try:
        start = max(0, int(offset))
    except (TypeError, ValueError):
        start = 0
    page = content[start:start + MAX_SPACE_FILE_READ_CHARS]
    return {
        "item": _public_file_item(item),
        "content": page,
        "truncated": len(content) > start + len(page),
        "next_offset": start + len(page) if len(content) > start + len(page) else None,
        "size": len(content.encode("utf-8")),
        "chars": len(content),
    }


def update_item(
    space_id: str,
    item_id: str,
    *,
    user_id: str,
    char_id: str,
    title: Any = None,
    ref: Any = None,
    data: Any = None,
    expected_revision: Any = None,
    owner_visible_only: bool = False,
) -> dict:
    uid, cid = _require_scope(user_id, char_id)
    with _lock_for(uid, cid):
        spaces = _load(uid, cid)
        space = _find_space(spaces, str(space_id or ""))
        item = next(
            (i for i in space.get("items") or [] if i.get("id") == str(item_id or "")),
            None,
        )
        if item is None:
            raise SpaceError("item_not_found", "空间元素不存在", status=404)
        _check_revision(
            int(item.get("revision") or 1),
            expected_revision,
            required=_is_structured(item),
        )
        if item.get("type") == "file":
            # 文件元素：ref 是文件名（可改名，同空间内不可重名）；data 只接受
            # {text: 完整新内容} 做整段替换，其余形状拒绝。
            if ref is not None:
                new_name = _validate_filename(ref)
                for other in space.get("items") or []:
                    if other is not item and other.get("type") == "file" and other.get("ref") == new_name:
                        raise SpaceError("file_name_exists", "该空间里已有同名文件")
                item["ref"] = new_name
            if data is not None:
                if not isinstance(data, dict) or set(data) - {"text"}:
                    raise SpaceError("item_data_invalid", "文件元素的数据只接受 {text: 完整新内容}")
                if "text" in data:
                    if not isinstance(data["text"], str):
                        raise SpaceError("item_data_invalid", "文件新内容必须是文本")
                    item["data"] = _write_file_content(uid, cid, space, item, data["text"])
            if title is not None:
                item["title"] = str(title)
            item["revision"] = int(item.get("revision") or 1) + 1
            item["updated_at"] = time.time()
            space["revision"] = int(space.get("revision") or 1) + 1
            space["updated_at"] = item["updated_at"]
            _store(uid, cid, spaces)
            return dict(item)
        new_ref = item.get("ref")
        new_data = item.get("data") or {}
        if ref is not None or data is not None:
            _, new_ref, new_data = _validate_item_payload(
                uid, cid, item.get("type"),
                ref if ref is not None else item.get("ref"),
                data if data is not None else item.get("data"),
                existing_item=item,
                visible_refs=_work_refs(spaces) if owner_visible_only else None,
            )
        if title is not None:
            item["title"] = str(title)
        item["ref"] = new_ref
        item["data"] = new_data
        item["revision"] = int(item.get("revision") or 1) + 1
        item["updated_at"] = time.time()
        space["revision"] = int(space.get("revision") or 1) + 1
        space["updated_at"] = item["updated_at"]
        _store(uid, cid, spaces)
    return dict(item)


def delete_item(space_id: str, item_id: str, *, user_id: str, char_id: str) -> dict:
    uid, cid = _require_scope(user_id, char_id)
    with _lock_for(uid, cid):
        spaces = _load(uid, cid)
        space = _find_space(spaces, str(space_id or ""))
        items = space.get("items") or []
        removed = next((i for i in items if i.get("id") == str(item_id or "")), None)
        if removed is None:
            raise SpaceError("item_not_found", "空间元素不存在", status=404)
        space["items"] = [i for i in items if i.get("id") != str(item_id or "")]
        space["revision"] = int(space.get("revision") or 1) + 1
        space["updated_at"] = time.time()
        _store(uid, cid, spaces)
        if removed.get("type") == "file":
            _remove_file_content(uid, cid, space, removed)
    return {"deleted": str(item_id)}


def _find_item(space: dict, item_id: str) -> dict:
    item = next(
        (i for i in space.get("items") or [] if i.get("id") == str(item_id or "")),
        None,
    )
    if item is None:
        raise SpaceError("item_not_found", "空间元素不存在", status=404)
    return item


def _text_field(item: dict) -> str:
    """返回元素可做文本编辑的数据字段名：note 的 text、structured widget 的 value（仅字符串）。"""
    if item.get("type") == "note":
        return "text"
    if item.get("type") == "widget" and (item.get("data") or {}).get("kind") == "structured":
        if isinstance((item.get("data") or {}).get("value"), str):
            return "value"
    raise SpaceError(
        "item_not_editable",
        "只有便签（note）和值为字符串的结构化小组件可以做文本编辑；引用类元素请改引用或整段更新",
    )


def _apply_text_op(
    space_id: str,
    item_id: str,
    *,
    user_id: str,
    char_id: str,
    expected_revision: Any,
    op,
) -> dict:
    uid, cid = _require_scope(user_id, char_id)
    with _lock_for(uid, cid):
        spaces = _load(uid, cid)
        space = _find_space(spaces, str(space_id or ""))
        item = _find_item(space, item_id)
        _check_revision(int(item.get("revision") or 1), expected_revision, required=True)
        if item.get("type") == "file":
            new_content = op(_read_file_content(uid, cid, space, item))
            item["data"] = _write_file_content(uid, cid, space, item, new_content)
            item["revision"] = int(item.get("revision") or 1) + 1
            item["updated_at"] = time.time()
            space["revision"] = int(space.get("revision") or 1) + 1
            space["updated_at"] = item["updated_at"]
            _store(uid, cid, spaces)
            return dict(item)
        field = _text_field(item)
        data = dict(item.get("data") or {})
        current = data.get(field)
        if not isinstance(current, str):
            raise SpaceError("item_not_editable", "该元素当前没有可编辑的文本内容")
        data[field] = op(current)
        item["data"] = data
        item["revision"] = int(item.get("revision") or 1) + 1
        item["updated_at"] = time.time()
        space["revision"] = int(space.get("revision") or 1) + 1
        space["updated_at"] = item["updated_at"]
        _store(uid, cid, spaces)
    return dict(item)


def edit_item_text(
    space_id: str,
    item_id: str,
    *,
    user_id: str,
    char_id: str,
    old_text: Any,
    new_text: Any,
    expected_revision: Any = None,
) -> dict:
    """逐段替换：old_text 必须在元素文本中恰好出现一次（与文件 edit 同口径）。"""
    old = old_text if isinstance(old_text, str) else ""
    if not old:
        raise SpaceError("edit_old_text_required", "逐段替换必须提供非空的 old_text")
    new = new_text if isinstance(new_text, str) else ""

    def _op(current: str) -> str:
        count = current.count(old)
        if count == 0:
            raise SpaceError("edit_old_text_not_found", "old_text 在元素当前文本中找不到，未做任何修改")
        if count > 1:
            raise SpaceError(
                "edit_old_text_not_unique",
                f"old_text 在元素文本中出现了 {count} 次，请把 old_text 写长一点、带上上下文使其唯一",
            )
        return current.replace(old, new, 1)

    return _apply_text_op(
        space_id, item_id, user_id=user_id, char_id=char_id,
        expected_revision=expected_revision, op=_op,
    )


def replace_item_text(
    space_id: str,
    item_id: str,
    *,
    user_id: str,
    char_id: str,
    text: Any,
    expected_revision: Any = None,
) -> dict:
    """整段替换：元素文本整体换成 text（与文件 write/overwrite 同口径）。"""
    new = text if isinstance(text, str) else ""
    if not new.strip():
        raise SpaceError("note_text_required", "整段替换的新文本不能为空；要清空请删除元素")
    return _apply_text_op(
        space_id, item_id, user_id=user_id, char_id=char_id,
        expected_revision=expected_revision, op=lambda _current: new,
    )


def append_item_text(
    space_id: str,
    item_id: str,
    *,
    user_id: str,
    char_id: str,
    text: Any,
    expected_revision: Any = None,
) -> dict:
    """末尾追加：把 text 接到元素文本末尾（与文件 write append 同口径）。"""
    extra = text if isinstance(text, str) else ""
    if not extra:
        raise SpaceError("note_text_required", "要追加的文本不能为空")
    return _apply_text_op(
        space_id, item_id, user_id=user_id, char_id=char_id,
        expected_revision=expected_revision, op=lambda current: current + extra,
    )


def move_item(
    space_id: str,
    item_id: str,
    *,
    user_id: str,
    char_id: str,
    to_space_id: Any = None,
    position: Any = None,
    expected_revision: Any = None,
) -> dict:
    """移动元素：跨空间搬家，或在同一空间内按 position（0 起）调整顺序。

    to_space_id 省略或等于原空间时只调顺序；跨空间时元素 id 与内容不变，
    revision +1。两个空间都必须属于当前 scope。
    """
    uid, cid = _require_scope(user_id, char_id)
    target_id = str(to_space_id or "").strip() or str(space_id or "")
    with _lock_for(uid, cid):
        spaces = _load(uid, cid)
        source = _find_space(spaces, str(space_id or ""))
        item = _find_item(source, item_id)
        _check_revision(
            int(item.get("revision") or 1), expected_revision,
            required=_is_structured(item),
        )
        target = source if target_id == source.get("id") else _find_space(spaces, target_id)
        index: int | None = None
        if position is not None:
            try:
                index = int(position)
            except (TypeError, ValueError) as exc:
                raise SpaceError("position_invalid", "position 必须是 0 起的整数") from exc
        source_items = source.setdefault("items", [])
        target_items = target.setdefault("items", [])
        if target is not source and len(target_items) >= MAX_ITEMS_PER_SPACE:
            raise SpaceError("item_limit", f"每个空间最多 {MAX_ITEMS_PER_SPACE} 个元素")
        source_items.remove(item)
        if index is None:
            target_items.append(item)
        else:
            target_items.insert(max(0, min(index, len(target_items))), item)
        if item.get("type") == "file" and target is not source:
            import os

            old_path = _file_store_path(uid, cid, source["id"], item["id"])
            new_path = _file_store_path(uid, cid, target["id"], item["id"])
            if old_path.is_file():
                new_path.parent.mkdir(parents=True, exist_ok=True)
                os.replace(old_path, new_path)
        now = time.time()
        item["revision"] = int(item.get("revision") or 1) + 1
        item["updated_at"] = now
        source["revision"] = int(source.get("revision") or 1) + 1
        source["updated_at"] = now
        if target is not source:
            target["revision"] = int(target.get("revision") or 1) + 1
            target["updated_at"] = now
        _store(uid, cid, spaces)
    return dict(item)


def spaces_updated_between(*, user_id: str, char_id: str, start_ts: float, end_ts: float) -> list[dict]:
    """供 /moments/today 聚合：时间窗内有更新的空间（只读）。"""
    uid, cid = _require_scope(user_id, char_id)
    out = []
    for space in _load(uid, cid):
        updated = float(space.get("updated_at") or 0)
        created = float(space.get("created_at") or 0)
        stamp = max(updated, created)
        if start_ts <= stamp < end_ts:
            out.append({
                "id": space["id"],
                "name": space.get("name") or "",
                "updated_at": updated,
                "created_at": created,
            })
    return out
