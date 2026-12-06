"""创作空间角色工具补全（space_update / space_delete / 元素改删移）。

在既有四件（list/create/get/add_item）之上补齐与文件操作同口径的能力：
- space_update / space_delete：改名换布局、整空间删除。
- space_update_item：整段替换（标题 / 引用 / 数据 / 便签正文）。
- space_edit_item：逐段替换，old_text 必须逐字命中且唯一（同 muse.edit 口径）。
- space_append_item：末尾追加。
- space_delete_item：撕下单个元素；删引用不伤原件。
- space_move_item：跨空间搬家与同空间内调序。

断言点：注册与 invoker 适配器齐全（防 scope_missing 复发）、revision CAS
守卫、错误码形状、归属隔离、英文 annotation。
"""

from __future__ import annotations

import json
import re

import pytest

from core.tools import studio_space_tools
from tests.fixtures.public_assets import TEST_CHAR_ID

OTHER_CHAR = "character_b"
UID = "u1"
NEW_TOOLS = (
    "space_update",
    "space_delete",
    "space_update_item",
    "space_edit_item",
    "space_append_item",
    "space_delete_item",
    "space_move_item",
)
FILE_TOOLS = ("space_write_file", "space_read_file")
ALL_NEW_TOOLS = NEW_TOOLS + FILE_TOOLS


def _parse(raw: str) -> dict:
    return json.loads(raw)


async def _make_space(name="画布", char_id=TEST_CHAR_ID, uid=UID) -> dict:
    result = _parse(await studio_space_tools.space_create_tool(name, user_id=uid, char_id=char_id))
    assert result["ok"]
    return result["space"]


async def _add_note(space_id: str, text: str, char_id=TEST_CHAR_ID, uid=UID) -> dict:
    result = _parse(await studio_space_tools.space_add_item_tool(
        space_id=space_id, type="note", text=text, user_id=uid, char_id=char_id,
    ))
    assert result["ok"], result
    return result["item"]


async def _get(space_id: str, char_id=TEST_CHAR_ID, uid=UID) -> dict:
    result = _parse(await studio_space_tools.space_get_tool(space_id, user_id=uid, char_id=char_id))
    assert result["ok"], result
    return result["space"]


def test_new_space_tools_registered_with_adapters(sandbox):
    from core.tool_runtime.registry import _TOOL_REGISTRY
    from core.tools import files_agents_definitions

    for name in ALL_NEW_TOOLS:
        assert name in _TOOL_REGISTRY, name
        assert _TOOL_REGISTRY[name]["category"] == "self", name
        assert _TOOL_REGISTRY[name]["effect"] in ("write", "read"), name
        # 没登记适配器时分发传不进冻结 scope，线上表现为 scope_missing
        assert _TOOL_REGISTRY[name].get("invoke") is files_agents_definitions._invoke_fs_list, name


@pytest.mark.asyncio
async def test_space_update_and_delete(sandbox):
    space = await _make_space("旧名字")
    updated = _parse(await studio_space_tools.space_update_tool(
        space["id"], name="新名字", layout="list", user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert updated["ok"]
    assert updated["space"]["name"] == "新名字"
    assert updated["space"]["layout"] == "list"
    assert updated["space"]["revision"] == space["revision"] + 1

    conflict = _parse(await studio_space_tools.space_update_tool(
        space["id"], name="又改", expected_revision=space["revision"],
        user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert conflict["ok"] is False
    assert conflict["code"] == "revision_conflict"

    other = _parse(await studio_space_tools.space_delete_tool(
        space["id"], user_id=UID, char_id=OTHER_CHAR,
    ))
    assert other["ok"] is False
    assert other["code"] == "space_not_found"

    deleted = _parse(await studio_space_tools.space_delete_tool(
        space["id"], user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert deleted == {"ok": True, "deleted": space["id"]}
    listed = _parse(await studio_space_tools.space_list_tool(user_id=UID, char_id=TEST_CHAR_ID))
    assert listed == {"ok": True, "spaces": []}


@pytest.mark.asyncio
async def test_note_edit_append_and_whole_replace(sandbox):
    space = await _make_space()
    note = await _add_note(space["id"], "第一行\n买牛奶\n买牛奶很重要")
    rev = note["revision"]

    # 逐段替换：唯一命中
    edited = _parse(await studio_space_tools.space_edit_item_tool(
        space["id"], note["id"], "第一行", "置顶：周末计划", rev,
        user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert edited["ok"], edited
    assert edited["item"]["data"]["text"] == "置顶：周末计划\n买牛奶\n买牛奶很重要"
    rev = edited["item"]["revision"]

    # 逐段替换：多次命中拒绝
    dup = _parse(await studio_space_tools.space_edit_item_tool(
        space["id"], note["id"], "买牛奶", "买咖啡", rev,
        user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert dup["ok"] is False
    assert dup["code"] == "edit_old_text_not_unique"

    # 逐段替换：找不到拒绝
    missing = _parse(await studio_space_tools.space_edit_item_tool(
        space["id"], note["id"], "不存在的句子", "x", rev,
        user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert missing["ok"] is False
    assert missing["code"] == "edit_old_text_not_found"

    # 旧 revision 拒绝
    stale = _parse(await studio_space_tools.space_append_item_tool(
        space["id"], note["id"], "\n追加行", rev - 1 if rev > 1 else 99,
        user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert stale["ok"] is False
    assert stale["code"] == "revision_conflict"

    # 末尾追加
    appended = _parse(await studio_space_tools.space_append_item_tool(
        space["id"], note["id"], "\n2026-12-06 19:26", rev,
        user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert appended["ok"], appended
    assert appended["item"]["data"]["text"].endswith("\n2026-12-06 19:26")
    rev = appended["item"]["revision"]

    # 整段替换（space_update_item 的 text）
    replaced = _parse(await studio_space_tools.space_update_item_tool(
        space["id"], note["id"], text="全新的正文", expected_revision=rev,
        user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert replaced["ok"], replaced
    assert replaced["item"]["data"]["text"] == "全新的正文"


@pytest.mark.asyncio
async def test_delete_item_keeps_referenced_original(sandbox):
    from core.character_self import create_self, read_self

    assert create_self("notes/keep.md", "原件还在", user_id=UID, char_id=TEST_CHAR_ID, origin="tool")["ok"]
    space = await _make_space()
    ref_item = _parse(await studio_space_tools.space_add_item_tool(
        space["id"], "self_ref", ref="notes/keep.md", user_id=UID, char_id=TEST_CHAR_ID,
    ))["item"]
    note = await _add_note(space["id"], "临时便签")

    # 引用类元素不能做文本逐段编辑
    not_editable = _parse(await studio_space_tools.space_edit_item_tool(
        space["id"], ref_item["id"], "原件", "改了", ref_item["revision"],
        user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert not_editable["ok"] is False
    assert not_editable["code"] == "item_not_editable"

    deleted = _parse(await studio_space_tools.space_delete_item_tool(
        space["id"], ref_item["id"], user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert deleted == {"ok": True, "deleted": ref_item["id"]}
    # 原件完好
    after = read_self(path="notes/keep.md", user_id=UID, char_id=TEST_CHAR_ID, origin="tool")
    assert after["content"] == "原件还在"

    detail = await _get(space["id"])
    assert [i["id"] for i in detail["items"]] == [note["id"]]

    again = _parse(await studio_space_tools.space_delete_item_tool(
        space["id"], ref_item["id"], user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert again["ok"] is False
    assert again["code"] == "item_not_found"


@pytest.mark.asyncio
async def test_move_item_between_spaces_and_reorder(sandbox):
    first = await _make_space("甲")
    second = await _make_space("乙")
    a = await _add_note(first["id"], "甲一")
    b = await _add_note(first["id"], "甲二")

    moved = _parse(await studio_space_tools.space_move_item_tool(
        first["id"], a["id"], to_space_id=second["id"], expected_revision=a["revision"],
        user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert moved["ok"], moved
    assert moved["item"]["id"] == a["id"]
    assert [i["id"] for i in (await _get(first["id"]))["items"]] == [b["id"]]
    assert [i["id"] for i in (await _get(second["id"]))["items"]] == [a["id"]]

    c = await _add_note(second["id"], "乙二")
    reordered = _parse(await studio_space_tools.space_move_item_tool(
        second["id"], c["id"], position=0, expected_revision=c["revision"],
        user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert reordered["ok"], reordered
    assert [i["id"] for i in (await _get(second["id"]))["items"]] == [c["id"], a["id"]]

    stranger = _parse(await studio_space_tools.space_move_item_tool(
        second["id"], c["id"], to_space_id=first["id"], expected_revision=999,
        user_id=UID, char_id=OTHER_CHAR,
    ))
    assert stranger["ok"] is False
    assert stranger["code"] == "space_not_found"


@pytest.mark.asyncio
async def test_new_tools_via_invoker_dispatch(sandbox):
    """经 invoker 分发真跑 edit + delete_item，防冻结 scope 注入回归。"""
    from core.tool_runtime.invoker import Invocation, invoke
    from core.tool_runtime.registry import _TOOL_REGISTRY

    def _call(name, tool_args):
        spec = _TOOL_REGISTRY[name]
        return spec, Invocation(
            func=spec["func"], tool_name=name, tool_args=tool_args,
            user_id=UID, char_id=TEST_CHAR_ID, origin="tool_loop", target_id=UID,
            is_group=False, session_state=None, allowed_tool_names=None,
            pin_reference_hashes=frozenset(), notify_status=lambda _status: None,
            has_status_observer=False,
        )

    space = await _make_space("分发画布")
    note = await _add_note(space["id"], "你好世界")
    spec, call = _call("space_edit_item", {
        "space_id": space["id"], "item_id": note["id"],
        "old_text": "世界", "new_text": "瑄", "expected_revision": note["revision"],
    })
    edited = _parse(await invoke(spec, call))
    assert edited["ok"], edited
    assert edited["item"]["data"]["text"] == "你好瑄"

    spec, call = _call("space_delete_item", {"space_id": space["id"], "item_id": note["id"]})
    deleted = _parse(await invoke(spec, call))
    assert deleted == {"ok": True, "deleted": note["id"]}


def test_new_space_tools_english_annotations(sandbox, monkeypatch):
    from core import prompt_language as locale
    from core.tool_runtime.registry import _TOOL_REGISTRY

    config = {"prompt_language": "en", "scheduler": {"owner_id": UID}}
    monkeypatch.setattr("core.config_loader.get_config", lambda: config)

    for name in ALL_NEW_TOOLS:
        info = _TOOL_REGISTRY[name]
        row = locale._tools().get(name)
        assert row and row["source"] == info["description"], name
        assert not re.search(r"[\u4e00-\u9fff]", row["en"]), name

        def descriptions(value):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key == "description" and isinstance(item, str):
                        yield item
                    else:
                        yield from descriptions(item)
            elif isinstance(value, list):
                for item in value:
                    yield from descriptions(item)

        translated = locale.tool_parameters(info["parameters"], tool_name=name)
        for text in descriptions(translated):
            assert not re.search(r"[\u4e00-\u9fff]", text), (name, text)
