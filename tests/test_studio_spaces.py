"""桌面 v5 交付物 2：/spaces 创作空间 CRUD 与元素编排。

覆盖工单断言点：
- 空间与元素 CRUD 全链（建/读/改/删、列表）。
- 隔离：他人 char_id 看不到本范围的空间（404 / 空列表）。
- revision 冲突：结构化共写数据不带 expected_revision 被拒、带错版本 409
  revision_conflict、不静默覆盖；正确版本可改。
- 元素类型校验：未知 type、引用不存在的 artifact/self/diary、便签缺正文、
  widget kind 非法都被明确拒绝。
"""

from __future__ import annotations

import json

import pytest

from core import studio_spaces
from core.studio_spaces import SpaceError
from core.tools import chat_artifacts
from tests.fixtures.public_assets import TEST_CHAR_ID

OTHER_CHAR = "character_b"
UID = "u1"


def _write_artifact(uid=UID, char_id=TEST_CHAR_ID, filename="page.html", content="<p>hi</p>"):
    return json.loads(chat_artifacts.write_artifact(
        filename, content, user_id=uid, char_id=char_id,
    ))


def test_space_crud_chain(sandbox):
    created = studio_spaces.create_space(user_id=UID, char_id=TEST_CHAR_ID, name="记账本")
    assert created["name"] == "记账本"
    assert created["layout"] == "canvas"
    assert created["revision"] == 1
    assert created["items"] == []

    listed = studio_spaces.list_spaces(user_id=UID, char_id=TEST_CHAR_ID)
    assert [s["id"] for s in listed] == [created["id"]]
    assert listed[0]["item_count"] == 0

    updated = studio_spaces.update_space(
        created["id"], user_id=UID, char_id=TEST_CHAR_ID, name="共同记账本",
    )
    assert updated["name"] == "共同记账本"
    assert updated["revision"] == 2

    deleted = studio_spaces.delete_space(created["id"], user_id=UID, char_id=TEST_CHAR_ID)
    assert deleted == {"deleted": created["id"]}
    assert studio_spaces.list_spaces(user_id=UID, char_id=TEST_CHAR_ID) == []
    with pytest.raises(SpaceError) as exc:
        studio_spaces.get_space(created["id"], user_id=UID, char_id=TEST_CHAR_ID)
    assert exc.value.code == "space_not_found"
    assert exc.value.status == 404


def test_space_isolation_other_char(sandbox):
    created = studio_spaces.create_space(user_id=UID, char_id=TEST_CHAR_ID, name="只属于 fixture")
    assert studio_spaces.list_spaces(user_id=UID, char_id=OTHER_CHAR) == []
    with pytest.raises(SpaceError) as exc:
        studio_spaces.get_space(created["id"], user_id=UID, char_id=OTHER_CHAR)
    assert exc.value.status == 404
    with pytest.raises(SpaceError):
        studio_spaces.delete_space(created["id"], user_id=UID, char_id=OTHER_CHAR)
    # 原范围仍完好
    assert studio_spaces.get_space(created["id"], user_id=UID, char_id=TEST_CHAR_ID)["name"] == "只属于 fixture"


def test_note_item_and_revision_rules(sandbox):
    space = studio_spaces.create_space(user_id=UID, char_id=TEST_CHAR_ID, name="便签墙")
    item = studio_spaces.add_item(
        space["id"], user_id=UID, char_id=TEST_CHAR_ID,
        item_type="note", data={"text": "记得买牛奶"},
    )
    assert item["revision"] == 1

    # 结构化数据（note）不带 expected_revision → 拒绝
    with pytest.raises(SpaceError) as exc:
        studio_spaces.update_item(
            space["id"], item["id"], user_id=UID, char_id=TEST_CHAR_ID,
            data={"text": "被覆盖"},
        )
    assert exc.value.code == "expected_revision_required"

    # 带错版本 → 409 revision_conflict，且内容未被静默覆盖
    with pytest.raises(SpaceError) as exc:
        studio_spaces.update_item(
            space["id"], item["id"], user_id=UID, char_id=TEST_CHAR_ID,
            data={"text": "被覆盖"}, expected_revision=99,
        )
    assert exc.value.code == "revision_conflict"
    assert exc.value.status == 409
    current = studio_spaces.get_space(space["id"], user_id=UID, char_id=TEST_CHAR_ID)
    assert current["items"][0]["data"]["text"] == "记得买牛奶"

    # 正确版本可改
    changed = studio_spaces.update_item(
        space["id"], item["id"], user_id=UID, char_id=TEST_CHAR_ID,
        data={"text": "记得买牛奶和鸡蛋"}, expected_revision=1,
    )
    assert changed["revision"] == 2
    assert changed["data"]["text"] == "记得买牛奶和鸡蛋"

    removed = studio_spaces.delete_item(space["id"], item["id"], user_id=UID, char_id=TEST_CHAR_ID)
    assert removed == {"deleted": item["id"]}
    assert studio_spaces.get_space(space["id"], user_id=UID, char_id=TEST_CHAR_ID)["items"] == []


def test_structured_widget_revision_conflict(sandbox):
    space = studio_spaces.create_space(user_id=UID, char_id=TEST_CHAR_ID, name="学习板")
    item = studio_spaces.add_item(
        space["id"], user_id=UID, char_id=TEST_CHAR_ID,
        item_type="widget",
        data={"kind": "structured", "value": {"rows": [{"name": "牛奶", "cost": 12}]}},
    )
    with pytest.raises(SpaceError) as exc:
        studio_spaces.update_item(
            space["id"], item["id"], user_id=UID, char_id=TEST_CHAR_ID,
            data={"kind": "structured", "value": {"rows": []}}, expected_revision=7,
        )
    assert exc.value.code == "revision_conflict"
    ok = studio_spaces.update_item(
        space["id"], item["id"], user_id=UID, char_id=TEST_CHAR_ID,
        data={"kind": "structured", "value": {"rows": [{"name": "鸡蛋", "cost": 8}]}},
        expected_revision=1,
    )
    assert ok["data"]["value"]["rows"][0]["name"] == "鸡蛋"


def test_artifact_ref_must_exist(sandbox):
    space = studio_spaces.create_space(user_id=UID, char_id=TEST_CHAR_ID, name="作品墙")
    with pytest.raises(SpaceError) as exc:
        studio_spaces.add_item(
            space["id"], user_id=UID, char_id=TEST_CHAR_ID,
            item_type="artifact_ref", ref="0" * 32,
        )
    assert exc.value.code == "artifact_not_found"

    artifact = _write_artifact()
    item = studio_spaces.add_item(
        space["id"], user_id=UID, char_id=TEST_CHAR_ID,
        item_type="artifact_ref", ref=artifact["id"], title="小网页",
    )
    assert item["ref"] == artifact["id"]

    widget = studio_spaces.add_item(
        space["id"], user_id=UID, char_id=TEST_CHAR_ID,
        item_type="widget", data={"kind": "html_artifact", "artifact_id": artifact["id"]},
    )
    assert widget["type"] == "widget"


def test_self_and_diary_ref_validation(sandbox):
    from core.character_self import create_self

    space = studio_spaces.create_space(user_id=UID, char_id=TEST_CHAR_ID, name="引用区")
    with pytest.raises(SpaceError) as exc:
        studio_spaces.add_item(
            space["id"], user_id=UID, char_id=TEST_CHAR_ID,
            item_type="self_ref", ref="notes/missing.md",
        )
    assert exc.value.code == "self_ref_not_found"

    created = create_self("notes/plan.md", "# plan", user_id=UID, char_id=TEST_CHAR_ID, origin="tool")
    assert created["ok"]
    item = studio_spaces.add_item(
        space["id"], user_id=UID, char_id=TEST_CHAR_ID,
        item_type="self_ref", ref="notes/plan.md",
    )
    assert item["ref"] == "notes/plan.md"

    with pytest.raises(SpaceError) as exc:
        studio_spaces.add_item(
            space["id"], user_id=UID, char_id=TEST_CHAR_ID,
            item_type="diary_ref", ref="2026-12-05",
        )
    assert exc.value.code == "diary_not_found"

    diary_dir = sandbox.yexuan_inner_diary(char_id=TEST_CHAR_ID)
    diary_dir.mkdir(parents=True, exist_ok=True)
    (diary_dir / "2026-12-05.md").write_text("# 2026-12-05\n今天很好。", encoding="utf-8")
    diary_item = studio_spaces.add_item(
        space["id"], user_id=UID, char_id=TEST_CHAR_ID,
        item_type="diary_ref", ref="2026-12-05",
    )
    assert diary_item["ref"] == "2026-12-05"


def test_item_type_and_payload_validation(sandbox):
    space = studio_spaces.create_space(user_id=UID, char_id=TEST_CHAR_ID, name="校验")
    with pytest.raises(SpaceError) as exc:
        studio_spaces.add_item(
            space["id"], user_id=UID, char_id=TEST_CHAR_ID, item_type="iframe",
        )
    assert exc.value.code == "item_type_invalid"

    with pytest.raises(SpaceError) as exc:
        studio_spaces.add_item(
            space["id"], user_id=UID, char_id=TEST_CHAR_ID,
            item_type="note", data={"text": "  "},
        )
    assert exc.value.code == "note_text_required"

    with pytest.raises(SpaceError) as exc:
        studio_spaces.add_item(
            space["id"], user_id=UID, char_id=TEST_CHAR_ID,
            item_type="widget", data={"kind": "raw_html", "html": "<script>1</script>"},
        )
    assert exc.value.code == "widget_kind_invalid"
