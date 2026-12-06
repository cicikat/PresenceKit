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
)


def _error(exc: SpaceError) -> str:
    return dumps({"ok": False, "code": exc.code, "message": exc.message})


async def space_list_tool(*, user_id=None, char_id=None) -> str:
    try:
        spaces = studio_spaces.list_spaces(user_id=user_id, char_id=char_id)
    except SpaceError as exc:
        return _error(exc)
    return dumps({"ok": True, "spaces": spaces})


async def space_create_tool(name: str, layout: str = "canvas", *, user_id=None, char_id=None) -> str:
    try:
        space = studio_spaces.create_space(
            user_id=user_id, char_id=char_id, name=name, layout=layout,
        )
    except SpaceError as exc:
        return _error(exc)
    return dumps({"ok": True, "space": space})


async def space_get_tool(space_id: str, *, user_id=None, char_id=None) -> str:
    try:
        space = studio_spaces.get_space(space_id, user_id=user_id, char_id=char_id)
    except SpaceError as exc:
        return _error(exc)
    return dumps({"ok": True, "space": space})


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


_SPACE_ID_DESC = "空间 ID，取自 space_list 或 space_create 的结果。"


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
            "把已有的东西放进创作空间：引用你的笔记文件、你交付过的产物或某天的日记，"
            "也可以直接写一张便签，或放一个共写小组件。"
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
                    "enum": ["self_ref", "artifact_ref", "diary_ref", "note", "widget"],
                    "description": "元素类型：self_ref 引用笔记文件、artifact_ref 引用产物、diary_ref 引用日记、note 便签、widget 小组件。",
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
