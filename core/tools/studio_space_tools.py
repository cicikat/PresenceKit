"""Character-callable creation-space (Studio Spaces) tools.

The service layer is ``core.studio_spaces`` / ``core.studio_library`` (the same
layer the desktop REST routes use). These tools only adapt it to the tool
registry: frozen uid/char come from the dispatcher, never from model JSON, and
items are stored as references (self file / artifact / diary) or small
structured payloads (note / widget) — content is never copied into a space.

This is a third, distinct store: it is neither the agent file workspace
(``workspace_*``) nor the character self file space (``self_*``).
"""

from __future__ import annotations

from typing import Any

from core import studio_spaces
from core.character_self import dumps
from core.studio_spaces import SpaceError

_SPACE_TOOL_NAMES = (
    "space_list",
    "space_create",
    "space_get",
    "space_add_item",
    "space_update",
    "space_delete",
    "space_update_item",
    "space_edit_item",
    "space_append_item",
    "space_delete_item",
    "space_move_item",
    "space_write_file",
    "space_read_file",
)


def _error(exc: SpaceError) -> str:
    return dumps({"ok": False, "code": exc.code, "message": exc.message})


def _spaces_enabled(char_id=None) -> bool:
    """创作空间功能开关（Admin 功能开关总览的 studio_spaces，默认开启，热生效）。

    Work order 02: resolves through the shared flag resolver — a character
    override (feature_flag_overrides.<char_id>.studio_spaces) wins over the
    global configured value; no override inherits the global default.
    """
    try:
        from core.config_loader import get_config
        from core.feature_flag_scope import flag_enabled_for_character

        cfg = get_config() or {}
        section = cfg.get("studio_spaces") if isinstance(cfg, dict) else None
        global_enabled = bool((section or {}).get("enabled", True))
        return flag_enabled_for_character(
            cfg, "studio_spaces", global_enabled=global_enabled, char_id=char_id
        )
    except Exception:
        return True


_SPACES_DISABLED = dumps({
    "ok": False,
    "code": "studio_spaces_disabled",
    "message": "创作空间已在功能开关中关闭，空间工具暂不可用",
})


async def space_list_tool(*, user_id=None, char_id=None) -> str:
    if not _spaces_enabled(char_id):
        return _SPACES_DISABLED
    try:
        spaces = studio_spaces.list_spaces(user_id=user_id, char_id=char_id)
    except SpaceError as exc:
        return _error(exc)
    return dumps({"ok": True, "spaces": spaces})


async def space_create_tool(name: str, layout: str = "canvas", *, user_id=None, char_id=None) -> str:
    if not _spaces_enabled(char_id):
        return _SPACES_DISABLED
    try:
        space = studio_spaces.create_space(
            user_id=user_id, char_id=char_id, name=name, layout=layout,
        )
    except SpaceError as exc:
        return _error(exc)
    return dumps({"ok": True, "space": space})


async def space_get_tool(space_id: str, view_offset: int | None = None, *, user_id=None, char_id=None) -> str:
    if not _spaces_enabled(char_id):
        return _SPACES_DISABLED
    try:
        space = studio_spaces.get_space(space_id, user_id=user_id, char_id=char_id)
    except SpaceError as exc:
        return _error(exc)
    from core.studio_views import can_design
    payload = {"ok": True}
    if can_design(user_id, char_id):
        from core.prompt_language import choose
        payload["view_hint"] = choose(
            "可以用 space_update 的 view 设计整个空间：先 draft 预览，再按回执 publish；只排已有元素。长列表可按 view_offset=0 分页取 ID。",
            "Design the whole space with space_update.view. Preview with draft, then publish using the receipt. Use existing items; view_offset=0 pages through IDs.",
        )
    if view_offset is None:
        return dumps({**payload, "space": space})
    if type(view_offset) is not int or not 0 <= view_offset <= len(space["items"]):
        return _error(SpaceError("view_offset", "请传入有效的元素序号"))
    batch = [{"id": row["id"], "type": row["type"], "title": "".join(c for c in str(row.get("title") or "")[:36] if c.isprintable())}
             for row in space["items"][view_offset:view_offset + 7]]
    end = view_offset + len(batch)
    return dumps({**payload, "revision": space["revision"], "items": batch,
                  "next_offset": end if end < len(space["items"]) else None})


async def space_add_item_tool(
    space_id: str,
    type: str,  # noqa: A002 - mirrors the service item field name
    ref: str | None = None,
    title: str | None = None,
    text: str | None = None,
    data: dict | None = None,
    *,
    user_id=None,
    char_id=None,
) -> str:
    payload: dict[str, Any] | None = data
    if text is not None and str(type or "") == "note":
        payload = dict(data or {})
        payload.setdefault("text", text)
    if not _spaces_enabled(char_id):
        return _SPACES_DISABLED
    try:
        item = studio_spaces.add_item(
            space_id,
            user_id=user_id,
            char_id=char_id,
            item_type=type,
            ref=ref,
            title=title,
            data=payload,
        )
    except SpaceError as exc:
        return _error(exc)
    return dumps({"ok": True, "item": item})


def _classify_update(result, _tool_result):
    import json
    from core.tool_runtime.outcome import ResultDisposition

    if json.loads(result).get("ok") is not True:
        return ResultDisposition("tool_failed", "failed", "failed")
    return None


def _admit_space_update(args, scope, allowed):
    from core.studio_project import admit
    return admit(args, scope, allowed)


async def space_update_tool(
    space_id: str,
    name: str | None = None,
    layout: str | None = None,
    expected_revision: int | None = None,
    view: dict | None = None,
    *,
    user_id=None,
    char_id=None,
) -> str:
    if not _spaces_enabled(char_id):
        return _SPACES_DISABLED
    try:
        if view is not None:
            from core.studio_views import change_view
            if name is not None or layout is not None:
                raise SpaceError("view_invalid", "设计版面时请单独提交 view")
            from core import studio_project
            handler = (studio_project.change if isinstance(view, dict) and view.get("action")
                       in studio_project.ACTIONS else change_view)
            result = handler(space_id, view, expected_revision, user_id=user_id, char_id=char_id)
            return dumps({"ok": True, **result})
        space = studio_spaces.update_space(
            space_id, user_id=user_id, char_id=char_id,
            name=name, layout=layout, expected_revision=expected_revision,
        )
    except SpaceError as exc:
        return _error(exc)
    return dumps({"ok": True, "space": space})


async def space_delete_tool(space_id: str, *, user_id=None, char_id=None) -> str:
    if not _spaces_enabled(char_id):
        return _SPACES_DISABLED
    try:
        result = studio_spaces.delete_space(space_id, user_id=user_id, char_id=char_id)
    except SpaceError as exc:
        return _error(exc)
    return dumps({"ok": True, **result})


async def space_update_item_tool(
    space_id: str,
    item_id: str,
    title: str | None = None,
    ref: str | None = None,
    text: str | None = None,
    data: dict | None = None,
    expected_revision: int | None = None,
    *,
    user_id=None,
    char_id=None,
) -> str:
    payload: dict[str, Any] | None = data
    if text is not None:
        payload = dict(data or {})
        payload["text"] = text
    if not _spaces_enabled(char_id):
        return _SPACES_DISABLED
    try:
        item = studio_spaces.update_item(
            space_id, item_id, user_id=user_id, char_id=char_id,
            title=title, ref=ref, data=payload, expected_revision=expected_revision,
        )
    except SpaceError as exc:
        return _error(exc)
    return dumps({"ok": True, "item": item})


async def space_edit_item_tool(
    space_id: str,
    item_id: str,
    old_text: str,
    new_text: str,
    expected_revision: int,
    *,
    user_id=None,
    char_id=None,
) -> str:
    if not _spaces_enabled(char_id):
        return _SPACES_DISABLED
    try:
        item = studio_spaces.edit_item_text(
            space_id, item_id, user_id=user_id, char_id=char_id,
            old_text=old_text, new_text=new_text, expected_revision=expected_revision,
        )
    except SpaceError as exc:
        return _error(exc)
    return dumps({"ok": True, "item": item})


async def space_append_item_tool(
    space_id: str,
    item_id: str,
    text: str,
    expected_revision: int,
    *,
    user_id=None,
    char_id=None,
) -> str:
    if not _spaces_enabled(char_id):
        return _SPACES_DISABLED
    try:
        item = studio_spaces.append_item_text(
            space_id, item_id, user_id=user_id, char_id=char_id,
            text=text, expected_revision=expected_revision,
        )
    except SpaceError as exc:
        return _error(exc)
    return dumps({"ok": True, "item": item})


async def space_delete_item_tool(space_id: str, item_id: str, *, user_id=None, char_id=None) -> str:
    if not _spaces_enabled(char_id):
        return _SPACES_DISABLED
    try:
        result = studio_spaces.delete_item(space_id, item_id, user_id=user_id, char_id=char_id)
    except SpaceError as exc:
        return _error(exc)
    return dumps({"ok": True, **result})


async def space_move_item_tool(
    space_id: str,
    item_id: str,
    to_space_id: str | None = None,
    position: int | None = None,
    expected_revision: int | None = None,
    *,
    user_id=None,
    char_id=None,
) -> str:
    if not _spaces_enabled(char_id):
        return _SPACES_DISABLED
    try:
        item = studio_spaces.move_item(
            space_id, item_id, user_id=user_id, char_id=char_id,
            to_space_id=to_space_id, position=position, expected_revision=expected_revision,
        )
    except SpaceError as exc:
        return _error(exc)
    return dumps({"ok": True, "item": item})


async def space_write_file_tool(
    space_id: str,
    filename: str,
    content: str,
    title: str | None = None,
    *,
    user_id=None,
    char_id=None,
) -> str:
    if not _spaces_enabled(char_id):
        return _SPACES_DISABLED
    try:
        item = studio_spaces.create_file_item(
            space_id, user_id=user_id, char_id=char_id,
            filename=filename, content=content, title=title,
        )
    except SpaceError as exc:
        return _error(exc)
    return dumps({"ok": True, "item": item})


async def space_read_file_tool(
    space_id: str,
    item_id: str,
    offset: int = 0,
    *,
    user_id=None,
    char_id=None,
) -> str:
    if not _spaces_enabled(char_id):
        return _SPACES_DISABLED
    try:
        result = studio_spaces.read_file_item(
            space_id, item_id, user_id=user_id, char_id=char_id, offset=offset,
        )
    except SpaceError as exc:
        return _error(exc)
    return dumps({"ok": True, **result})


_SPACE_ID_DESC = "空间 ID，取自 space_list 或 space_create 的结果。"
_ITEM_ID_DESC = "元素 ID，取自 space_get 返回的 items 里对应元素的 id。"
_ITEM_REVISION_DESC = "元素当前 revision，取自 space_get 的结果；不一致会被拒绝并提示先重新读取。"


def register_tools(registry: dict) -> None:
    registry["space_list"] = {
        "func": space_list_tool,
        "description": (
            "列出你名下的创作空间：名称、布局、元素数量与版本。"
            "创作空间是你和用户在桌面端共创的画布；把已有的东西放进空间、或新建空间之前，先用它确认现状。"
            "它不是你的笔记空间，也不是工作区。"
        ),
        "dangerous": False,
        "category": "self",
        "effect": "read",
        "parameters": {"type": "object", "properties": {}, "required": []},
        "examples": ["看看我们有哪些创作空间", "列一下共创画布"],
        "keywords": ["创作空间", "共创画布", "空间列表"],
    }
    registry["space_create"] = {
        "func": space_create_tool,
        "description": (
            "新建一个创作空间，作为你和用户共创的画布。"
            "建好后用 space_add_item 把已有的笔记、产物、日记放进去，或直接写便签。"
            "空间归你当前角色所有，其他角色看不到。"
        ),
        "dangerous": False,
        "category": "self",
        "effect": "write",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "空间名称，最多 80 个字符。"},
                "layout": {
                    "type": "string",
                    "enum": ["canvas", "grid", "list"],
                    "description": "空间布局：canvas 画布、grid 网格、list 列表；省略时用 canvas。",
                },
            },
            "required": ["name"],
        },
        "examples": ["新建一个创作空间放我们的画", "建个空间整理旅行计划"],
        "keywords": ["新建空间", "创建创作空间", "共创画布"],
        "trace_args": ["name"],
    }
    registry["space_get"] = {
        "func": space_get_tool,
        "description": "读取一个创作空间的详情与全部元素：每个元素的类型、引用与数据。",
        "dangerous": False,
        "category": "self",
        "effect": "read",
        "parameters": {
            "type": "object",
            "properties": {
                "space_id": {"type": "string", "description": _SPACE_ID_DESC},
                "view_offset": {"type": "integer", "description": "仅取元素 ID 和标题索引，0 起按 next_offset 翻页。"},
            },
            "required": ["space_id"],
        },
        "examples": ["看看那个空间里放了什么", "打开我们的共创画布"],
        "keywords": ["空间详情", "空间里的元素", "共创画布"],
        "trace_args": ["space_id"],
    }
    registry["space_add_item"] = {
        "func": space_add_item_tool,
        "description": (
            "把笔记、产物或日记放进可见的创作空间；仅在明确要分享时放入私稿。"
            "也可以直接写便签或放小组件。"
            "空间里只保存引用，不复制原文；被引用的东西不存在时会被拒绝。"
        ),
        "dangerous": False,
        "category": "self",
        "effect": "write",
        "parameters": {
            "type": "object",
            "properties": {
                "space_id": {"type": "string", "description": _SPACE_ID_DESC},
                "type": {
                    "type": "string",
                    "enum": ["self_ref", "artifact_ref", "diary_ref", "note", "widget", "file"],
                    "description": "元素类型：self_ref 引用笔记文件、artifact_ref 引用产物、diary_ref 引用日记、note 便签、widget 小组件、file 空间自有文件（file 不能经此工具创建，请用 space_write_file）。",
                },
                "ref": {
                    "type": "string",
                    "description": "引用目标：self_ref 时是笔记的相对路径，artifact_ref 时是产物 ID，diary_ref 时是日期 YYYY-MM-DD；note 与 widget 不用填。",
                },
                "title": {"type": "string", "description": "元素标题；省略时留空。"},
                "text": {"type": "string", "description": "便签正文；type 为 note 时必填，也可以改用 data.text。"},
                "data": {
                    "type": "object",
                    "description": (
                        "元素数据对象：note 可用 {text: 正文}；widget 必须带 kind，"
                        "html_artifact 时带 artifact_id，structured 时带 value（收藏原话用 "
                        "template='quote_collection' 且 value 只需 message_id 与可选 note / related_memories，"
                        "原文/作者/时间由 Event Store 权威填充与校验，拒绝伪造或跨角色事件）。"
                    ),
                },
            },
            "required": ["space_id", "type"],
        },
        "examples": ["把这篇笔记放进我们的空间", "把刚做的网页放进画布", "在空间里贴一张便签"],
        "keywords": ["放进空间", "发布到空间", "加入画布", "贴便签"],
        "trace_args": ["space_id", "type"],
    }
    registry["space_update"] = {
        "func": space_update_tool,
        "pre_invoke": _admit_space_update,
        "classify_result": _classify_update,
        "description": (
            "修改空间名称或基础布局；也能用 view 美化整个空间。先用 space_get 读取当前 revision。"
        ),
        "dangerous": False,
        "category": "self",
        "effect": "write",
        "parameters": {
            "type": "object",
            "properties": {
                "space_id": {"type": "string", "description": _SPACE_ID_DESC},
                "name": {"type": "string", "description": "新名称，最多 80 个字符；省略时不改名。"},
                "layout": {
                    "type": "string",
                    "enum": ["canvas", "grid", "list"],
                    "description": "新布局：canvas 画布、grid 网格、list 列表；省略时不改。",
                },
                "expected_revision": {"type": "integer", "description": "当前空间 revision。设计时必填，取最新版回执。"},
                "view": {"type": "object", "description": (
                    "整页设计，单独传 view。action=draft 自动预检，传 page:{title,theme:paper/night/forest/rose,"
                    "columns:1-3,sections:[{title,items:[{item_id,preview:title/excerpt/full,span}]}]}。"
                    "或传 html:闭合 main[title,data-theme]>section[title]>article[data-item,data-preview,data-span]，"
                    "css:main{column-count:2;color:#112233;background-color:#ffffff;accent-color:#225577}。"
                    "模板只排已有元素，不执行脚本。inspect 看草稿；publish 带 receipt；rollback 回上一版；reset 恢复原版。"
                    "桌面自由整页 action=project_draft，entry_id 为 HTML 文件元素 ID，item_ids 含入口及同空间相对文件（平铺 HTML/CSS/JS/MJS/JSON，≤32 个、共 1 MiB；离线 import three）。仅验清单；project_inspect/project_publish(带 receipt)/project_rollback/project_reset。"
                )},
            },
            "required": ["space_id"],
        },
        "examples": ["给这个空间改个名字", "把空间换成列表布局"],
        "keywords": ["改空间名", "重命名空间", "换布局", "美化空间", "设计首页"],
        "private_receipt": True,
        "trace_args": ["space_id"],
    }
    registry["space_delete"] = {
        "func": space_delete_tool,
        "description": (
            "删除一整个创作空间及其全部元素，删了不可恢复。"
            "只删你名下的空间；拿不准时先用 space_get 看清里面有什么再删。"
            "只想去掉空间里的某一张便签或某个元素，用 space_delete_item，不要删整个空间。"
        ),
        "dangerous": False,
        "category": "self",
        "effect": "write",
        "parameters": {
            "type": "object",
            "properties": {
                "space_id": {"type": "string", "description": _SPACE_ID_DESC},
            },
            "required": ["space_id"],
        },
        "examples": ["这个空间不要了，删掉", "把那个废弃的画布删了"],
        "keywords": ["删除空间", "删掉画布", "不要这个空间了"],
        "trace_args": ["space_id"],
    }
    registry["space_update_item"] = {
        "func": space_update_item_tool,
        "description": (
            "整段更新空间里的一个元素：改标题、换引用目标，或整体替换它的数据。"
            "便签和空间文件用 text 给出新的完整正文（整段替换，文件还可以用 ref 改名），也可以用 data 给出完整数据对象；"
            "只改其中一段文字用 space_edit_item，只往末尾补内容用 space_append_item。"
            "便签和结构化小组件必须带 expected_revision（先 space_get 读取）。"
            "改引用类元素只换它指向的目标，不会改动被引用的原文件。"
        ),
        "dangerous": False,
        "category": "self",
        "effect": "write",
        "parameters": {
            "type": "object",
            "properties": {
                "space_id": {"type": "string", "description": _SPACE_ID_DESC},
                "item_id": {"type": "string", "description": _ITEM_ID_DESC},
                "title": {"type": "string", "description": "新标题；省略时不改。"},
                "ref": {"type": "string", "description": "新的引用目标：self_ref 时是笔记相对路径，artifact_ref 时是产物 ID，diary_ref 时是日期 YYYY-MM-DD；省略时不改。"},
                "text": {"type": "string", "description": "便签或空间文件的新完整正文（整段替换）；仅 type 为 note 或 file 时使用。"},
                "data": {"type": "object", "description": "元素的完整新数据对象（整体替换，不是合并）：note 为 {text: 正文}，widget 带 kind，html_artifact 时带 artifact_id，structured 时带 value。"},
                "expected_revision": {"type": "integer", "description": _ITEM_REVISION_DESC},
            },
            "required": ["space_id", "item_id"],
        },
        "examples": ["把那张便签的内容全换掉", "给空间里那幅画换个标题", "把引用换成另一篇笔记"],
        "keywords": ["改元素", "更新便签", "整段替换", "换引用"],
        "trace_args": ["space_id", "item_id"],
    }
    registry["space_edit_item"] = {
        "func": space_edit_item_tool,
        "description": (
            "逐段修改便签正文或空间文件内容：把 old_text 恰好出现一次的那一段换成 new_text，其余内容原样不动，"
            "就像改文件时只替换一小段。old_text 找不到、或出现不止一次，都会拒绝并说明原因；"
            "出现多次时把 old_text 写长一点、带上前后文让它唯一。先用 space_get 读到当前正文和 revision 再改。"
        ),
        "dangerous": False,
        "category": "self",
        "effect": "write",
        "parameters": {
            "type": "object",
            "properties": {
                "space_id": {"type": "string", "description": _SPACE_ID_DESC},
                "item_id": {"type": "string", "description": _ITEM_ID_DESC},
                "old_text": {"type": "string", "description": "要被替换的原文片段，必须与元素当前正文逐字一致且只出现一次。"},
                "new_text": {"type": "string", "description": "替换成的新片段；可为空字符串，表示删掉这一段。"},
                "expected_revision": {"type": "integer", "description": _ITEM_REVISION_DESC},
            },
            "required": ["space_id", "item_id", "old_text", "new_text", "expected_revision"],
        },
        "examples": ["把便签里那句话改一下", "给便签补上日期那一行"],
        "keywords": ["改一段", "逐段替换", "修改便签内容"],
        "trace_args": ["space_id", "item_id"],
    }
    registry["space_append_item"] = {
        "func": space_append_item_tool,
        "description": (
            "往便签正文或空间文件末尾追加内容，原有内容不动。补时间戳、续写、往末尾加一行都用它；"
            "需要换行时在 text 开头自己带换行符。先用 space_get 读到当前 revision 再追加。"
        ),
        "dangerous": False,
        "category": "self",
        "effect": "write",
        "parameters": {
            "type": "object",
            "properties": {
                "space_id": {"type": "string", "description": _SPACE_ID_DESC},
                "item_id": {"type": "string", "description": _ITEM_ID_DESC},
                "text": {"type": "string", "description": "要追加到正文末尾的文本。"},
                "expected_revision": {"type": "integer", "description": _ITEM_REVISION_DESC},
            },
            "required": ["space_id", "item_id", "text", "expected_revision"],
        },
        "examples": ["在便签末尾补上今天的日期", "往那张便签后面再续一行"],
        "keywords": ["追加", "续写便签", "补时间戳"],
        "trace_args": ["space_id", "item_id"],
    }
    registry["space_delete_item"] = {
        "func": space_delete_item_tool,
        "description": (
            "把一个元素从创作空间里撕下来：便签、引用、小组件都可以，删了不可恢复。"
            "删引用类元素只是不再引用它，被引用的笔记、产物、日记原件都还在，不受影响。"
        ),
        "dangerous": False,
        "category": "self",
        "effect": "write",
        "parameters": {
            "type": "object",
            "properties": {
                "space_id": {"type": "string", "description": _SPACE_ID_DESC},
                "item_id": {"type": "string", "description": _ITEM_ID_DESC},
            },
            "required": ["space_id", "item_id"],
        },
        "examples": ["把那张便签撕掉", "删掉空间里那个引用", "去掉画布上那幅旧图"],
        "keywords": ["删便签", "删除元素", "撕下便签", "移除元素"],
        "trace_args": ["space_id", "item_id"],
    }
    registry["space_move_item"] = {
        "func": space_move_item_tool,
        "description": (
            "移动一个元素：给 to_space_id 把它搬到另一个你名下的空间；"
            "不给 to_space_id、只给 position（0 起）就是在当前空间里调整它的顺序。"
            "搬家后元素的 id 和内容不变。便签和结构化小组件要带 expected_revision。"
        ),
        "dangerous": False,
        "category": "self",
        "effect": "write",
        "parameters": {
            "type": "object",
            "properties": {
                "space_id": {"type": "string", "description": "元素当前所在的空间 ID。"},
                "item_id": {"type": "string", "description": _ITEM_ID_DESC},
                "to_space_id": {"type": "string", "description": "目标空间 ID；省略时留在当前空间，只调顺序。"},
                "position": {"type": "integer", "description": "放进目标后的位置下标，0 表示第一个；省略时放到末尾。"},
                "expected_revision": {"type": "integer", "description": _ITEM_REVISION_DESC},
            },
            "required": ["space_id", "item_id"],
        },
        "examples": ["把这张便签搬到另一个空间", "把这个元素挪到最前面"],
        "keywords": ["搬元素", "移动便签", "调整顺序"],
        "trace_args": ["space_id", "item_id"],
    }
    registry["space_write_file"] = {
        "func": space_write_file_tool,
        "description": (
            "直接在创作空间里新建一个属于这个空间的文本文件：给文件名和完整内容就行，不用先去别处写好再放进来。"
            "文件内容存在空间自己的存储里，可以用 space_read_file 读、space_edit_item 逐段改、space_append_item 追加、"
            "space_update_item 整段替换或改名。同一个空间里文件名不能重复；只支持文本类文件，单个不超过 256 KB。"
            "需要按关键词回看时，文件名用 名称.recall.md，首行 keywords: 关键词一, 关键词二，下面写参考正文；只有私聊命中才使用。"
        ),
        "dangerous": False,
        "category": "self",
        "effect": "write",
        "parameters": {
            "type": "object",
            "properties": {
                "space_id": {"type": "string", "description": _SPACE_ID_DESC},
                "filename": {"type": "string", "description": "文件名，只能是单个文件名不带路径，如 旅行清单.md、notes.txt；后缀须为文本类型。"},
                "content": {"type": "string", "description": "文件的完整文本内容。"},
                "title": {"type": "string", "description": "元素标题；省略时留空。"},
            },
            "required": ["space_id", "filename", "content"],
        },
        "examples": ["在空间里新建一个文件写我们的旅行清单", "把这篇稿子直接写成空间里的文件"],
        "keywords": ["在空间里写文件", "新建空间文件", "空间自有文件"],
        "trace_args": ["space_id", "filename"],
    }
    registry["space_read_file"] = {
        "func": space_read_file_tool,
        "description": (
            "读取空间自有文件的内容（space_write_file 写的那种）：按字符分页，内容太长时带 offset 继续读。"
            "引用类元素的内容不在这里读：笔记引用去读原笔记，产物和日记各有读法。"
        ),
        "dangerous": False,
        "category": "self",
        "effect": "read",
        "parameters": {
            "type": "object",
            "properties": {
                "space_id": {"type": "string", "description": _SPACE_ID_DESC},
                "item_id": {"type": "string", "description": _ITEM_ID_DESC},
                "offset": {"type": "integer", "description": "字符偏移，用于分页续读；省略时从头读。"},
            },
            "required": ["space_id", "item_id"],
        },
        "examples": ["读一下空间里那个文件", "看看我们在空间里写的那篇稿子"],
        "keywords": ["读空间文件", "打开空间里的文件"],
        "trace_args": ["space_id", "item_id"],
    }
