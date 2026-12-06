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

并发保护：带结构化数据的元素（widget/structured 与 note）修改必须携带
``expected_revision``，与当前 revision 不符返回 ``revision_conflict``，
不静默覆盖；其他类型元素若提供 ``expected_revision`` 同样校验。
"""

from __future__ import annotations

import re
import threading
import time
import uuid
from typing import Any

from core.data_paths import DEFAULT_CHAR_ID, safe_character_id, safe_user_id
from core.safe_write import safe_write_json
from core.sandbox import get_paths

REALM = "reality"
MAX_SPACES_PER_SCOPE = 50
MAX_ITEMS_PER_SPACE = 200
MAX_NAME_CHARS = 80
LAYOUT_TYPES = ("canvas", "grid", "list")
ITEM_TYPES = ("artifact_ref", "self_ref", "diary_ref", "note", "widget")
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
    msg_id = str(hydrated_value.get("message_id") or "").strip()
    try:
        from core.memory.event_query import get_event
        from core.memory.scope import MemoryScope
        scope = MemoryScope.reality_scope(uid, char_id)
        ev = get_event(scope, msg_id) if msg_id else None
        hydrated_value["source_available"] = bool(ev and not ev.get("tombstoned"))
        related = hydrated_value.get("related_memories")
        if isinstance(related, list):
            new_related = []
            for entry in related:
                if isinstance(entry, dict) and entry.get("event_id"):
                    rel_ev = get_event(scope, str(entry["event_id"]))
                    new_related.append({**entry, "source_available": bool(rel_ev and not rel_ev.get("tombstoned"))})
                else:
                    new_related.append(entry)
            hydrated_value["related_memories"] = new_related
    except Exception:
        hydrated_value.setdefault("source_available", False)
    if hydrated_value.get("author") == "assistant" and isinstance(hydrated_value.get("text"), str):
        try:
            from core.memory.short_term import _sanitize_assistant_message
            hydrated_value["text"] = _sanitize_assistant_message(hydrated_value["text"])
        except Exception:
            pass
    out = dict(item)
    out["data"] = {**data, "value": hydrated_value}
    return out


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
        out["items"] = [
            _hydrate_quote_item(uid, char_id, item) if uid and char_id else dict(item)
            for item in space.get("items") or []
        ]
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


def _artifact_exists(uid: str, char_id: str, artifact_id: Any) -> bool:
    from core.tools.chat_artifacts import ArtifactError, get_artifact_record

    try:
        return get_artifact_record(str(artifact_id or ""), uid=uid, char_id=char_id) is not None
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


def _validate_item_payload(uid: str, char_id: str, item_type: Any, ref: Any, data: Any) -> tuple[str, str, dict]:
    kind = str(item_type or "")
    if kind not in ITEM_TYPES:
        raise SpaceError("item_type_invalid", f"type 仅支持 {'/'.join(ITEM_TYPES)}")
    ref_value = str(ref or "").strip()
    data_dict = data if isinstance(data, dict) else {}
    if data is not None and not isinstance(data, dict):
        raise SpaceError("item_data_invalid", "data 必须是对象")
    if kind == "artifact_ref":
        if not _artifact_exists(uid, char_id, ref_value):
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
            if not _artifact_exists(uid, char_id, data_dict.get("artifact_id")):
                raise SpaceError("artifact_not_found", "小组件引用的 HTML 产物不存在", status=404)
        elif widget_kind == "structured":
            if "value" not in data_dict:
                raise SpaceError("widget_value_required", "结构化小组件必须提供 data.value")
            if data_dict.get("template") == "quote_collection":
                val = data_dict.get("value")
                if not isinstance(val, dict):
                    raise SpaceError("quote_value_invalid", "quote_collection 模板的 value 必须是对象")
                msg_id = str(val.get("message_id") or "").strip()
                if not msg_id or len(msg_id) > 256:
                    raise SpaceError("quote_message_id_required", "quote_collection 必须包含有效的 message_id")
                text = str(val.get("text") or "")
                if not text or len(text) > 20000:
                    raise SpaceError("quote_text_invalid", "quote_collection 原话快照不能为空且不能超过 20000 字符")
                note = val.get("note", "")
                if not isinstance(note, str) or len(note) > 2000:
                    raise SpaceError("quote_note_limit_2000", "quote_collection 注释不能超过 2000 字符")
                related = val.get("related_memories") or []
                if not isinstance(related, list) or len(related) > 3:
                    raise SpaceError("quote_related_limit_3", "quote_collection 关联记忆最多 3 条")
                normalized_val = {
                    **val,
                    "message_id": msg_id,
                    "owner_id": uid,
                    "char_id": char_id,
                    "session_id": str(val.get("session_id") or f"reality:{uid}:{char_id}"),
                    "author": str(val.get("author") or ""),
                    "message_ts": float(val.get("message_ts") or 0),
                    "saved_at": float(val.get("saved_at") or time.time()),
                    "text": text,
                    "note": note,
                    "related_memories": list(related),
                }
                data_dict = {**data_dict, "value": normalized_val}
        else:
            raise SpaceError("widget_kind_invalid", "widget 的 data.kind 仅支持 html_artifact / structured")
    return kind, ref_value, data_dict


def _is_structured(item: dict) -> bool:
    if item.get("type") == "note":
        return True
    return item.get("type") == "widget" and (item.get("data") or {}).get("kind") == "structured"


# ── 空间 CRUD ────────────────────────────────────────────────────────────────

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


def get_space(space_id: str, *, user_id: str, char_id: str) -> dict:
    uid, cid = _require_scope(user_id, char_id)
    space = _find_space(_load(uid, cid), str(space_id or ""))
    return _public_space(space, with_items=True, uid=uid, char_id=cid)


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
) -> dict:
    uid, cid = _require_scope(user_id, char_id)
    kind, ref_value, data_dict = _validate_item_payload(uid, cid, item_type, ref, data)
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
        new_ref = item.get("ref")
        new_data = item.get("data") or {}
        if ref is not None or data is not None:
            _, new_ref, new_data = _validate_item_payload(
                uid, cid, item.get("type"),
                ref if ref is not None else item.get("ref"),
                data if data is not None else item.get("data"),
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
        kept = [i for i in items if i.get("id") != str(item_id or "")]
        if len(kept) == len(items):
            raise SpaceError("item_not_found", "空间元素不存在", status=404)
        space["items"] = kept
        space["revision"] = int(space.get("revision") or 1) + 1
        space["updated_at"] = time.time()
        _store(uid, cid, spaces)
    return {"deleted": str(item_id)}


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
