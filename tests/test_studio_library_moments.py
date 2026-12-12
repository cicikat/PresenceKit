"""桌面 v5 交付物 3/4：/studio/library、/studio/self-item、/moments/today。

覆盖工单断言点：
- library 只给产物摘要（无正文、无绝对路径），self 清单过滤内部保留名。
- self-item 安全读取真实正文；路径穿越（../ 与保留名）被明确拒绝。
- moments 只汇总真实事件（今日日记/产物/空间），今日无动态返回空列表。
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime

import pytest

from core import studio_library, studio_moments, studio_spaces
from core.studio_spaces import SpaceError
from core.tools import chat_artifacts
from tests.fixtures.public_assets import TEST_CHAR_ID

UID = "u1"


def test_library_lists_artifact_summaries_only(sandbox):
    written = json.loads(chat_artifacts.write_artifact(
        "essay.md", "# 秘密正文", user_id=UID, char_id=TEST_CHAR_ID,
    ))
    items = studio_library.list_library(user_id=UID, char_id=TEST_CHAR_ID)
    assert len(items) == 1
    item = items[0]
    assert item["id"] == written["id"]
    assert item["filename"] == "essay.md"
    assert item["previewable"] is True
    blob = json.dumps(items, ensure_ascii=False)
    assert "秘密正文" not in blob
    assert str(sandbox._base) not in blob


def test_self_items_listing_filters_reserved_and_reads_safely(sandbox):
    from core.character_self import create_self

    assert create_self("notes/todo.md", "买牛奶", user_id=UID, char_id=TEST_CHAR_ID, origin="tool")["ok"]
    items = studio_library.list_self_items(user_id=UID, char_id=TEST_CHAR_ID)
    paths = {item["path"] for item in items}
    assert "notes/todo.md" in paths
    assert not any(
        part in {"audit.jsonl", "quota.json", "grant.json", "revisions", "trash"}
        for path in paths for part in path.split("/")
    )
    for item in items:
        assert not os.path.isabs(item["path"])

    read = studio_library.read_self_item("notes/todo.md", user_id=UID, char_id=TEST_CHAR_ID)
    assert read["content"] == "买牛奶"
    assert read["path"] == "notes/todo.md"


def test_self_item_traversal_rejected(sandbox):
    for bad in ("../config.yaml", "..\\..\\secret", "audit.jsonl", "notes/../../etc/passwd"):
        with pytest.raises(SpaceError):
            studio_library.read_self_item(bad, user_id=UID, char_id=TEST_CHAR_ID)


def test_moments_empty_when_no_events(sandbox):
    result = studio_moments.list_today_moments(user_id=UID, char_id=TEST_CHAR_ID)
    assert result["moments"] == []
    assert result["date"]


def test_moments_aggregate_real_events(sandbox):
    now = datetime.now().astimezone()
    date_str = now.strftime("%Y-%m-%d")

    diary_dir = sandbox.yexuan_inner_diary(char_id=TEST_CHAR_ID)
    diary_dir.mkdir(parents=True, exist_ok=True)
    (diary_dir / f"{date_str}.md").write_text("# 今日\n去看了海。", encoding="utf-8")

    json.loads(chat_artifacts.write_artifact(
        "today.html", "<p>today</p>", user_id=UID, char_id=TEST_CHAR_ID,
    ))
    studio_spaces.create_space(user_id=UID, char_id=TEST_CHAR_ID, name="今日空间")

    result = studio_moments.list_today_moments(user_id=UID, char_id=TEST_CHAR_ID, now=now)
    kinds = {m["kind"] for m in result["moments"]}
    assert kinds == {"diary", "artifact", "space"}
    assert result["date"] == date_str
    # 按时间倒序
    stamps = [m["at"] for m in result["moments"]]
    assert stamps == sorted(stamps, reverse=True)


def test_moments_ignore_yesterday_events(sandbox):
    now = datetime.now().astimezone()
    yesterday = time.time() - 24 * 3600
    written = json.loads(chat_artifacts.write_artifact(
        "old.md", "old", user_id=UID, char_id=TEST_CHAR_ID,
    ))
    # 把产物索引里的时间戳改到昨天，模拟旧事件
    index_path = sandbox.chat_artifacts_index(UID, char_id=TEST_CHAR_ID)
    data = json.loads(index_path.read_text(encoding="utf-8"))
    data["items"][0]["created_at"] = yesterday
    index_path.write_text(json.dumps(data), encoding="utf-8")

    result = studio_moments.list_today_moments(user_id=UID, char_id=TEST_CHAR_ID, now=now)
    assert result["moments"] == []
    assert written["id"]

@pytest.mark.asyncio
async def test_role_self_file_reports_actual_space_references(sandbox):
    from core.character_self import create_self
    from core.tools.character_self import self_list_tool

    scope = {"user_id": UID, "char_id": TEST_CHAR_ID}
    path = "notes/todo.md"
    assert create_self(path, "memo", **scope)["ok"]

    async def inspect():
        result = json.loads(await self_list_tool(path="notes", **scope))
        return next(entry for entry in result["entries"] if entry["path"] == path)

    assert (await inspect())["visibility"] == "library_only"
    space = studio_spaces.create_space(name="wall", **scope)
    item = studio_spaces.add_item(space["id"], item_type="self_ref", ref="notes/./todo.md", **scope)
    assert (await inspect())["visibility"] == "in_space"
    assert (await inspect())["space_ids"] == [space["id"]]
    studio_spaces.delete_item(space["id"], item["id"], **scope)
    assert (await inspect())["visibility"] == "library_only"
