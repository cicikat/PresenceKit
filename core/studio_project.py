"""Desktop-only project manifests. No private paths, URL resolution, execution or built-in server."""
from __future__ import annotations

import hashlib
import re
import time
import unicodedata

from core import studio_spaces as spaces
from core.studio_view_layout import require
from core.studio_views import _receipt, can_design

TOOLS = frozenset({"space_read_file", "space_get", "space_update"})
ACTIONS = ("project_draft", "project_inspect", "project_publish", "project_reset", "project_rollback")


def project_allowed(uid, cid):
    from core.tool_runtime.exposure import get_tools_schema
    from core.character_reference_notes import allows_tools
    if not can_design(uid, cid) or not allows_tools(uid, cid, 'space_read_file'):
        return False
    authorized = get_tools_schema(categories=["self"], uid=uid, char_id=cid, only_names=TOOLS)
    return TOOLS.issubset(s["function"]["name"] for s in authorized)


def admit(args, scope, allowed):
    """Never use a write-only ticket to read the space's project files."""
    from core.tool_runtime.outcome import failure_outcome
    request = args.get("view")
    if not isinstance(request, dict) or request.get("action") not in ACTIONS:
        return None
    if scope.is_group or (allowed is not None and not TOOLS.issubset(allowed)):
        return failure_outcome("tool_not_allowed", "本次调用不具备创作空间项目权限。", status="tool_failed")
    return None


def _filename(name):
    if not isinstance(name, str) or len(name) > 96 or unicodedata.normalize("NFC", name) != name:
        return False
    stem, _, suffix = name.rpartition(".")
    return (stem and stem.strip(" .") == stem
            and all(c.isalnum() or c in "-_. " for c in stem)
            and not re.fullmatch(r"(CON|PRN|AUX|NUL|COM\d|LPT\d)", stem.split(".")[0].rstrip(), re.I)
            and suffix.lower() in ("html", "htm", "css", "js", "mjs", "json"))


def _snapshot(space, record, uid, cid):
    """Read only selected, already-placed file elements, under the writer lock."""
    require(project_allowed(uid, cid), "当前角色没有项目文件权限", code="view_forbidden")
    keys, entry_id = record["item_ids"], record["entry_id"]
    require(isinstance(keys, list) and 1 <= len(keys) <= 32 and entry_id in keys
            and all(isinstance(k, str) and re.fullmatch(r"[0-9a-f]{32}", k) for k in keys)
            and len(set(keys)) == len(keys), "需要同一空间内 1–32 个唯一文件元素 ID，包含入口")
    by_id = {item["id"]: item for item in space["items"] if item["type"] == "file"}
    names = set()
    files, bindings = {}, {}
    total = 0
    for key in keys:
        item = by_id.get(key)
        require(item, "只允许当前空间已放入的 file 元素，不接受路径、私稿或其他引用", code="view_reference")
        name = item["ref"]
        require(_filename(name) and name.casefold() not in names, "文件名无效或重名，请使用平铺文本文件")
        names.add(name.casefold())
        if key == entry_id:
            require(name.lower().endswith((".html", ".htm")), "项目入口必须是 HTML 文件")
        path = spaces._file_store_path(uid, cid, space["id"], key)
        require(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1,
                "项目文件缺失或不可读取", code="view_reference")
        body = spaces._read_file_content(uid, cid, space, item, max_bytes=spaces.MAX_SPACE_FILE_BYTES)
        raw = body.encode("utf8")
        total += len(name.encode("utf8")) + len(raw)
        require(total <= 1024 * 1024, "项目总大小不得超过 1 MiB")
        require(key != entry_id or body.strip(), "入口文件没有正文")
        bindings[key] = [name, item["revision"], hashlib.sha256(raw).hexdigest()]
        files[name] = body
    require(bindings == record.get("bindings", bindings), "项目文件已变化，请重新预览", code="view_outdated")
    require(project_allowed(uid, cid), "项目文件权限已变化", code="view_forbidden")
    return by_id[entry_id]["ref"], files, bindings, total


def for_desktop(space, uid, cid):
    current = (space.get("_project_v1") or {}).get("current")
    if not current:
        return None
    rev = current["revision"]
    require(type(rev) is int and 0 < rev <= space["revision"] and "bindings" in current,
            "项目版本无效")
    entry, files, _, _ = _snapshot(space, current, uid, cid)
    return {"version": 1, "revision": rev, "entry": entry, "files": files}


def change(space_id, request, expected_revision, *, user_id, char_id):
    uid, cid = spaces._require_scope(user_id, char_id)
    action = request["action"]
    fields = {"project_draft": {"entry_id", "item_ids"}, "project_publish": {"receipt"}}
    require(request.keys() == fields.get(action, set()) | {"action"}, "请按项目操作提供所需参数")
    require(type(expected_revision) is int, "请先读取当前空间版本")
    try:
        with spaces._lock_for(uid, cid):
            require(project_allowed(uid, cid), "当前角色没有项目文件权限", code="view_forbidden")
            all_spaces = spaces._load(uid, cid)
            space = spaces._find_space(all_spaces, space_id)
            spaces._check_revision(space["revision"], expected_revision, required=True)
            state = space.setdefault("_project_v1", {})
            draft = state.get("draft")
            if action == "project_draft":
                draft = dict(entry_id=request["entry_id"], item_ids=request["item_ids"],
                             revision=space["revision"] + 1)
                space["revision"] += 1
            if action in ("project_draft", "project_inspect", "project_publish"):
                require(draft and draft["revision"] == space["revision"],
                        "请重新生成项目草稿", code="view_outdated")
                entry, files, bindings, size = _snapshot(space, draft, uid, cid)
                draft["bindings"] = bindings
                proof = _receipt(space, draft)
                if action != "project_publish":
                    if action == "project_draft":
                        state["draft"] = draft
                        space["updated_at"] = time.time()
                        spaces._store(uid, cid, all_spaces)
                    return dict(revision=space["revision"], receipt=proof, entry=entry,
                                file_count=len(files), bytes=size, manifest_checked=True, executed=False,
                                next="已检查资源清单，未执行脚本；project_publish 需本次 revision 和 receipt。")
                require(request["receipt"] == proof, "请核对草稿回执", code="view_outdated")
                current = draft
            elif action == "project_rollback":
                require("previous" in state, "没有可恢复的项目", code="view_no_previous")
                current = state["previous"]
                if current:
                    _snapshot(space, current, uid, cid)
            else:
                current = None
            space["revision"] += 1
            space["updated_at"] = time.time()
            state.update(previous=state.get("current"),
                         current={**current, "revision": space["revision"]} if current else None)
            state.pop("draft", None)
            spaces._store(uid, cid, all_spaces)
            return dict(revision=space["revision"], mode="project" if current else "native")
    except OSError as exc:
        raise spaces.SpaceError("view_unavailable", "项目文件不可用，请刷新后重试") from exc
