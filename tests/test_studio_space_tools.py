"""创作空间角色工具（space_list / space_create / space_get / space_add_item）。

覆盖工单断言点：
- 注册可见性：四件工具进唯一 _TOOL_REGISTRY，经 get_tools_schema() 以
  category=self 暴露，参数 schema 与注册表一致。
- 端到端：建空间 → 把既有 self 文件 / 产物 / 日记以引用方式放进空间 →
  列表与详情可读回；便签经 text 参数写入。
- 归属隔离：其他 char_id / uid 看不到、读不到、加不进本范围的空间，
  工具层以 ok=False + 契约错误码拒绝，不抛异常。
- 互不串扰：space 操作不改动 self 文件内容与 revision、不新增 self 条目；
  错误形状：不存在的引用、非法 type、空名称、缺 scope 都给明确错误码。
- 英文 annotation：tools-en.json 中四件工具的 source 与注册描述逐字一致、
  en 无中文；每个参数 description 在 schema-en.json 有英文译文。
"""

from __future__ import annotations

import json
import re

import pytest

from core.tools import chat_artifacts, studio_space_tools
from tests.fixtures.public_assets import TEST_CHAR_ID

OTHER_CHAR = "character_b"
UID = "u1"
SPACE_TOOLS = ("space_list", "space_create", "space_get", "space_add_item")


def _parse(raw: str) -> dict:
    return json.loads(raw)


async def _make_space(char_id=TEST_CHAR_ID, uid=UID, name="我们的画布") -> dict:
    result = _parse(await studio_space_tools.space_create_tool(name, user_id=uid, char_id=char_id))
    assert result["ok"]
    return result["space"]


@pytest.mark.asyncio
async def test_space_tools_registered_and_schema_visible(sandbox):
    from core.tool_runtime.exposure import get_tools_schema
    from core.tool_runtime.registry import _TOOL_REGISTRY

    for name in SPACE_TOOLS:
        assert name in _TOOL_REGISTRY
        assert _TOOL_REGISTRY[name]["category"] == "self"

    schemas = get_tools_schema(categories=["self"], uid=UID, char_id=TEST_CHAR_ID)
    by_name = {s["function"]["name"]: s for s in schemas}
    for name in SPACE_TOOLS:
        assert name in by_name, name
        # 暴露参数须包含注册声明的全部属性且逐字一致；允许中心注册处统一
        # 注入的可选参数（如 summary 工单的 purpose）在输出侧多出。
        exposed = by_name[name]["function"]["parameters"]
        declared = _TOOL_REGISTRY[name]["parameters"]
        for prop, spec in (declared.get("properties") or {}).items():
            assert exposed["properties"][prop] == spec, (name, prop)
        assert exposed.get("required") == declared.get("required")


@pytest.mark.asyncio
async def test_space_tool_end_to_end_publish_existing_content(sandbox):
    from core.character_self import create_self, read_self

    created = create_self("notes/plan.md", "# plan\n一起去看海。", user_id=UID, char_id=TEST_CHAR_ID, origin="tool")
    assert created["ok"]
    before = read_self(path="notes/plan.md", user_id=UID, char_id=TEST_CHAR_ID, origin="tool")

    space = await _make_space()
    assert space["items"] == []

    # self 内容以引用发布，不复制正文
    added = _parse(await studio_space_tools.space_add_item_tool(
        space["id"], "self_ref", ref="notes/plan.md", title="看海计划",
        user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert added["ok"]
    assert added["item"]["type"] == "self_ref"
    assert added["item"]["ref"] == "notes/plan.md"

    # 产物以引用发布
    artifact = json.loads(chat_artifacts.write_artifact(
        "page.html", "<p>hi</p>", user_id=UID, char_id=TEST_CHAR_ID,
    ))
    added = _parse(await studio_space_tools.space_add_item_tool(
        space["id"], "artifact_ref", ref=artifact["id"],
        user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert added["ok"]
    assert added["item"]["ref"] == artifact["id"]

    # 日记以引用发布
    diary_dir = sandbox.yexuan_inner_diary(char_id=TEST_CHAR_ID)
    diary_dir.mkdir(parents=True, exist_ok=True)
    (diary_dir / "2026-12-05.md").write_text("# 2026-12-05\n今天很好。", encoding="utf-8")
    added = _parse(await studio_space_tools.space_add_item_tool(
        space["id"], "diary_ref", ref="2026-12-05",
        user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert added["ok"]

    # 便签经 text 便捷参数写入
    added = _parse(await studio_space_tools.space_add_item_tool(
        space["id"], "note", text="记得买牛奶",
        user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert added["ok"]
    assert added["item"]["data"]["text"] == "记得买牛奶"

    detail = _parse(await studio_space_tools.space_get_tool(space["id"], user_id=UID, char_id=TEST_CHAR_ID))
    assert detail["ok"]
    assert [i["type"] for i in detail["space"]["items"]] == ["self_ref", "artifact_ref", "diary_ref", "note"]

    listed = _parse(await studio_space_tools.space_list_tool(user_id=UID, char_id=TEST_CHAR_ID))
    assert listed["ok"]
    assert [s["id"] for s in listed["spaces"]] == [space["id"]]
    assert listed["spaces"][0]["item_count"] == 4

    # 发布动作没有改动被引用的 self 文件
    after = read_self(path="notes/plan.md", user_id=UID, char_id=TEST_CHAR_ID, origin="tool")
    assert after["content"] == before["content"]
    assert after["revision"] == before["revision"]


@pytest.mark.asyncio
async def test_space_tool_ownership_isolation(sandbox):
    space = await _make_space(name="只属于 fixture")

    other_list = _parse(await studio_space_tools.space_list_tool(user_id=UID, char_id=OTHER_CHAR))
    assert other_list == {"ok": True, "spaces": []}

    other_get = _parse(await studio_space_tools.space_get_tool(space["id"], user_id=UID, char_id=OTHER_CHAR))
    assert other_get["ok"] is False
    assert other_get["code"] == "space_not_found"

    other_add = _parse(await studio_space_tools.space_add_item_tool(
        space["id"], "note", text="别人的便签", user_id=UID, char_id=OTHER_CHAR,
    ))
    assert other_add["ok"] is False
    assert other_add["code"] == "space_not_found"

    stranger_list = _parse(await studio_space_tools.space_list_tool(user_id="someone_else", char_id=TEST_CHAR_ID))
    assert stranger_list == {"ok": True, "spaces": []}

    # 原范围完好
    detail = _parse(await studio_space_tools.space_get_tool(space["id"], user_id=UID, char_id=TEST_CHAR_ID))
    assert detail["ok"]
    assert detail["space"]["items"] == []


@pytest.mark.asyncio
async def test_space_tool_error_shapes(sandbox):
    space = await _make_space()

    missing_ref = _parse(await studio_space_tools.space_add_item_tool(
        space["id"], "self_ref", ref="notes/missing.md", user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert missing_ref["ok"] is False
    assert missing_ref["code"] == "self_ref_not_found"

    bad_type = _parse(await studio_space_tools.space_add_item_tool(
        space["id"], "iframe", user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert bad_type["ok"] is False
    assert bad_type["code"] == "item_type_invalid"

    empty_name = _parse(await studio_space_tools.space_create_tool("  ", user_id=UID, char_id=TEST_CHAR_ID))
    assert empty_name["ok"] is False
    assert empty_name["code"] == "name_required"

    no_scope = _parse(await studio_space_tools.space_list_tool())
    assert no_scope["ok"] is False
    assert no_scope["code"] == "scope_missing"


@pytest.mark.asyncio
async def test_space_tools_do_not_touch_self_space(sandbox):
    from core.character_self import create_self, list_self

    assert create_self("notes/keep.md", "原文", user_id=UID, char_id=TEST_CHAR_ID, origin="tool")["ok"]
    entries_before = list_self(path=None, depth=2, user_id=UID, char_id=TEST_CHAR_ID, origin="tool")

    space = await _make_space()
    added = _parse(await studio_space_tools.space_add_item_tool(
        space["id"], "self_ref", ref="notes/keep.md", user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert added["ok"]

    entries_after = list_self(path=None, depth=2, user_id=UID, char_id=TEST_CHAR_ID, origin="tool")
    assert entries_after["entries"] == entries_before["entries"]


def test_space_tools_have_invocation_adapters(sandbox):
    """回归：四个空间工具必须在 INVOCATION_ADAPTERS 里登记 invoke 适配器。

    没登记时 invoker 落到默认分支 func(**tool_args)，冻结注入的
    user_id/char_id 传不进来，线上表现为 scope_missing。
    """
    from core.tool_runtime.registry import _TOOL_REGISTRY
    from core.tools import files_agents_definitions

    for name in SPACE_TOOLS:
        spec = _TOOL_REGISTRY[name]
        assert spec.get("invoke") is files_agents_definitions._invoke_fs_list, name


@pytest.mark.asyncio
async def test_space_tools_via_invoker_dispatch(sandbox):
    """回归：经 invoker 分发真跑 space_create + space_list 全链路。

    之前的用例都直调工具函数、绕过 invoker，所以 scope_missing 没被测
    出来；这里必须从 build_registry 拿 spec、用带真实风格 user_id /
    char_id 的 Invocation 走 core.tool_runtime.invoker.invoke 分发。
    """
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

    spec, call = _call("space_create", {"name": "经分发新建"})
    created = _parse(await invoke(spec, call))
    assert created["ok"], created
    assert created["space"]["name"] == "经分发新建"

    spec, call = _call("space_list", {})
    listed = _parse(await invoke(spec, call))
    assert listed["ok"], listed
    assert [s["id"] for s in listed["spaces"]] == [created["space"]["id"]]


def test_space_tools_english_annotations(sandbox, monkeypatch):
    from core import prompt_language as locale
    from core.tool_runtime.registry import _TOOL_REGISTRY

    config = {"prompt_language": "en", "scheduler": {"owner_id": UID}}
    monkeypatch.setattr("core.config_loader.get_config", lambda: config)

    for name in SPACE_TOOLS:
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
