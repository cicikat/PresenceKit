"""Scope-bound studio page review and publication. No new content grants."""
from __future__ import annotations

import hashlib
import json
import time

from core import studio_spaces as spaces
from core.studio_spaces import SpaceError
from core.studio_view_layout import compile_template, normalize, require


def _feature(char_id):
    from core.config_loader import get_config
    from core.feature_flag_scope import flag_enabled_for_character

    cfg = get_config() or {}
    section = cfg.get("studio_spaces") or {}
    return flag_enabled_for_character(cfg, "studio_spaces",
                                      global_enabled=bool(section.get("enabled", True)),
                                      char_id=char_id)


def can_design(uid, cid):
    from core.character_reference_notes import allows_tools

    try:
        return bool(uid and cid and _feature(cid) and allows_tools(uid, cid, "space_get", "space_update"))
    except (ValueError, TypeError, OSError, KeyError, AttributeError):
        return False


def _self_revision(uid, cid, path):
    from core import character_self as store

    with store._lock_for(uid, cid):
        owner = store._principal(uid, cid)
        grant = store._require_grant(owner)
        root, meta = store._ensure_space(owner)
        rel = store._normalize_rel(path)
        target = store._resolve_rel(root, meta, rel)
        require(target.is_file(), "笔记引用失效", code="view_reference")
        return [grant["revision"], store._current_revision(meta, rel)]


def _source(uid, cid, space_id, item):
    kind, ref = item["type"], item.get("ref")
    if kind == "self_ref":
        return _self_revision(uid, cid, ref)
    if kind == "diary_ref":
        require(spaces._diary_exists(cid, ref), "日记引用失效", code="view_reference")
        return ref
    if kind == "file":
        require(spaces._file_store_path(uid, cid, space_id, item["id"]).is_file(),
                "空间文件已不在原处", code="view_reference")
    if kind == "widget" and item.get("data", {}).get("kind") == "html_artifact":
        kind, ref = "artifact_ref", item["data"].get("artifact_id")
    if kind == "artifact_ref":
        from core.tools.chat_artifacts import get_artifact_record, artifact_file_path
        # The item itself must be present in THIS space. Never create an artifact
        # link, look up an unplaced draft, or call back into work_space_ids here.
        record = get_artifact_record(ref, uid=uid, char_id=cid)
        require(record and not record.get("source_host") and artifact_file_path(record).is_file(),
                "作品引用失效", code="view_reference")
        return [ref, record.get("revision", 1)]
    return None


def _bindings(space, page, uid, cid):
    items = {item["id"]: item for item in space["items"]}
    result = {}
    for section in page["sections"]:
        for slot in section["items"]:
            key = slot["item_id"]
            item = items.get(key)
            require(item, f"该空间没有元素 {key}，请先刷新空间", code="view_reference")
            try:
                result[key] = [item["revision"], _source(uid, cid, space["id"], item)]
            except (ValueError, OSError, TypeError, AttributeError, KeyError) as exc:
                raise SpaceError("view_reference", f"元素 {key} 已失效或无权读取") from exc
    return result


def _validate(record, space, uid, cid):
    page = normalize(record["page"])
    require(record["bindings"] == _bindings(space, page, uid, cid),
            "元素或授权已变，请重新预览", code="view_outdated")
    return page


def published(space, uid, cid):
    """Never expose HTML, draft, history, permission state or internal tokens."""
    try:
        current = space.get("_presentation", {}).get("current")
        if not current or not uid or not cid or not _feature(cid):
            return None
        rev = current["revision"]
        if type(rev) is not int or not 0 < rev <= space["revision"]:
            return None
        return dict(version=1, revision=rev, **_validate(current, space, uid, cid))
    except (ValueError, OSError, AttributeError, KeyError, TypeError, RecursionError):
        return None


def _receipt(space, record):
    body = json.dumps([space["id"], space["revision"], record], ensure_ascii=True, sort_keys=True)
    return hashlib.sha256(body.encode()).hexdigest()[:24]


def _compile(request):
    if "html" in request:
        require(request.keys() <= {"action", "html", "css"}, "模板只允许 html 和 css")
        return compile_template(request["html"], request.get("css", ""))
    require(request.keys() == {"action", "page"}, "草稿需 page，或 html 与可选 css")
    return normalize(request["page"])


def _preview(space, draft, uid, cid, offset=0):
    page = _validate(draft, space, uid, cid)
    require(draft["revision"] == space["revision"], "预览已过期，请重新提交草稿", code="view_outdated")
    # The dispatcher truncates text at 2k. Return complete JSON including the
    # receipt, never partial JSON with the proof hidden beyond the cut.
    slots = [(i, section["title"], item) for i, section in enumerate(page["sections"])
             for item in section["items"]]
    require(type(offset) is int and 0 <= offset < len(slots), "offset 已超出预览范围")
    partial = dict(page, sections=[])
    result = dict(revision=space["revision"], receipt=_receipt(space, draft),
                  checks={"references": len(slots), "desktop_columns": page["columns"],
                          "mobile_columns": 1, "scripts": False},
                  preview=partial, next="确认版面后用本次 revision 和 receipt 发布，有 next_offset 时可传 inspect + offset 继续。")
    last = None
    for n, (index, title, item) in enumerate(slots[offset:], offset):
        if len(json.dumps(result, ensure_ascii=False)) >= 1350:
            result["next_offset"] = n
            break
        if last != index:
            partial["sections"].append(dict(title=title, items=[]))
            last = index
        partial["sections"][-1]["items"].append(item)
    return result


def change_view(space_id, request, expected_revision, *, user_id, char_id):
    uid, cid = spaces._require_scope(user_id, char_id)
    require(can_design(uid, cid), "当前角色没有设计权限", code="view_forbidden")
    require(isinstance(request, dict), "view 必须是对象")
    action = request.get("action")
    require(action in ("draft", "inspect", "publish", "rollback", "reset"), "未知版面操作")
    if action == "inspect":
        require(request.keys() <= {"action", "offset"}, "查看预览只接受 action 和 offset")
    elif action not in ("draft", "publish"):
        require(request.keys() == {"action"}, "该操作只需 action")
    if action == "publish":
        require(request.keys() == {"action", "receipt"}, "请传入预览返回的 receipt")
    if expected_revision is not None:
        require(type(expected_revision) is int, "expected_revision 必须为整数")
    with spaces._lock_for(uid, cid):
        all_spaces = spaces._load(uid, cid)
        space = spaces._find_space(all_spaces, space_id)
        spaces._check_revision(space["revision"], expected_revision, required=True)
        state = space.setdefault("_presentation", {})
        revision = space["revision"] + 1
        if action == "inspect":
            require(state.get("draft"), "尚无草稿", code="view_no_draft")
            return _preview(space, state["draft"], uid, cid, request.get("offset", 0))
        if action == "draft":
            page = _compile(request)
            draft = dict(page=page, bindings=_bindings(space, page, uid, cid), revision=revision)
            state["draft"] = draft
            space["revision"] = revision
            result = _preview(space, draft, uid, cid)
        else:
            prior = state.get("current")
            if action == "publish":
                draft = state.get("draft")
                require(draft and draft["revision"] == space["revision"] and
                        request["receipt"] == _receipt(space, draft),
                        "草稿或版面已更新，请重新预览", code="view_outdated")
                _validate(draft, space, uid, cid)
                new = dict(draft, revision=revision)
            elif action == "rollback":
                require("previous" in state, "没有可恢复的版面", code="view_no_previous")
                new = state["previous"]
                if new:
                    _validate(new, space, uid, cid)
                    new = dict(new, revision=revision)
            else:
                new = None
            state.update(previous=prior, current=new)
            state.pop("draft", None)
            space.update(revision=revision, updated_at=time.time())
            result = dict(revision=revision, mode="designed" if new else "default")
        require(can_design(uid, cid), "设计权限已变", code="view_forbidden")
        spaces._store(uid, cid, all_spaces)
        return result
