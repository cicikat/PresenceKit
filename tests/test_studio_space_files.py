"""创作空间自有文件（file 元素 + space_write_file / space_read_file）。

断言点：
- 直接在空间里写文件，不需要先在别处写好再引用；space_get 只回元数据不回正文。
- 放入后可改：逐段替换 / 追加 / 整段替换 / 改名，与便签同一套口径与 revision 守卫。
- 文件名与类型校验：同空间重名拒绝、带路径拒绝、非文本后缀拒绝；
  经通用 space_add_item 建 file 被引导到专用工具。
- 删除元素连内容一起删；删除空间连其文件目录一起清；跨空间搬家内容跟随。
- 归属隔离：他人读不到、写不进。
"""

from __future__ import annotations

import json

import pytest

from core.tools import studio_space_tools
from tests.fixtures.public_assets import TEST_CHAR_ID

OTHER_CHAR = "character_b"
UID = "u1"


def _parse(raw: str) -> dict:
    return json.loads(raw)


async def _make_space(name="文件画布") -> dict:
    result = _parse(await studio_space_tools.space_create_tool(name, user_id=UID, char_id=TEST_CHAR_ID))
    assert result["ok"]
    return result["space"]


async def _write(space_id: str, filename="清单.md", content="牛奶\n鸡蛋\n") -> dict:
    result = _parse(await studio_space_tools.space_write_file_tool(
        space_id, filename, content, user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert result["ok"], result
    return result["item"]


async def _read(space_id: str, item_id: str, char_id=TEST_CHAR_ID) -> dict:
    return _parse(await studio_space_tools.space_read_file_tool(
        space_id, item_id, user_id=UID, char_id=char_id,
    ))


@pytest.mark.asyncio
async def test_write_read_and_metadata(sandbox):
    space = await _make_space()
    item = await _write(space["id"])
    assert item["type"] == "file"
    assert item["ref"] == "清单.md"
    assert item["data"]["chars"] == len("牛奶\n鸡蛋\n")

    read = await _read(space["id"], item["id"])
    assert read["ok"]
    assert read["content"] == "牛奶\n鸡蛋\n"
    assert read["truncated"] is False

    # space_get 只带元数据，不带正文
    detail = _parse(await studio_space_tools.space_get_tool(space["id"], user_id=UID, char_id=TEST_CHAR_ID))
    shown = detail["space"]["items"][0]
    assert shown["type"] == "file"
    assert "牛奶" not in json.dumps(shown, ensure_ascii=False)

    stranger = await _read(space["id"], item["id"], char_id=OTHER_CHAR)
    assert stranger["ok"] is False
    assert stranger["code"] == "space_not_found"


@pytest.mark.asyncio
async def test_file_edit_append_replace_rename(sandbox):
    space = await _make_space()
    item = await _write(space["id"])
    rev = item["revision"]

    edited = _parse(await studio_space_tools.space_edit_item_tool(
        space["id"], item["id"], "鸡蛋", "鸭蛋", rev, user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert edited["ok"], edited
    rev = edited["item"]["revision"]
    assert (await _read(space["id"], item["id"]))["content"] == "牛奶\n鸭蛋\n"

    appended = _parse(await studio_space_tools.space_append_item_tool(
        space["id"], item["id"], "面包\n", rev, user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert appended["ok"], appended
    rev = appended["item"]["revision"]

    replaced = _parse(await studio_space_tools.space_update_item_tool(
        space["id"], item["id"], text="只有茶\n", expected_revision=rev,
        user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert replaced["ok"], replaced
    rev = replaced["item"]["revision"]
    assert (await _read(space["id"], item["id"]))["content"] == "只有茶\n"

    renamed = _parse(await studio_space_tools.space_update_item_tool(
        space["id"], item["id"], ref="茶单.md", expected_revision=rev,
        user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert renamed["ok"], renamed
    assert renamed["item"]["ref"] == "茶单.md"
    assert (await _read(space["id"], item["id"]))["content"] == "只有茶\n"


@pytest.mark.asyncio
async def test_file_validation_errors(sandbox):
    space = await _make_space()
    await _write(space["id"])

    dup = _parse(await studio_space_tools.space_write_file_tool(
        space["id"], "清单.md", "另一份", user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert dup["ok"] is False
    assert dup["code"] == "file_name_exists"

    bad_ext = _parse(await studio_space_tools.space_write_file_tool(
        space["id"], "图.png", "x", user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert bad_ext["ok"] is False
    assert bad_ext["code"] == "file_type_invalid"

    with_path = _parse(await studio_space_tools.space_write_file_tool(
        space["id"], "sub/清单.md", "x", user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert with_path["ok"] is False
    assert with_path["code"] == "file_name_invalid"

    via_add = _parse(await studio_space_tools.space_add_item_tool(
        space["id"], "file", ref="清单.md", user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert via_add["ok"] is False
    assert via_add["code"] == "file_write_required"


@pytest.mark.asyncio
async def test_file_delete_move_and_space_delete_cleanup(sandbox):
    first = await _make_space("甲")
    second = await _make_space("乙")
    item = await _write(first["id"], content="跟我走\n")

    moved = _parse(await studio_space_tools.space_move_item_tool(
        first["id"], item["id"], to_space_id=second["id"], expected_revision=item["revision"],
        user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert moved["ok"], moved
    assert (await _read(second["id"], item["id"]))["content"] == "跟我走\n"
    gone = await _read(first["id"], item["id"])
    assert gone["ok"] is False

    deleted = _parse(await studio_space_tools.space_delete_item_tool(
        second["id"], item["id"], user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert deleted == {"ok": True, "deleted": item["id"]}
    after = await _read(second["id"], item["id"])
    assert after["ok"] is False
    assert after["code"] == "item_not_found"

    # 删空间连文件内容一起清：同 scope 新空间里不应再读到旧文件
    third = await _make_space("丙")
    kept = await _write(third["id"], filename="留底.txt", content="留底内容")
    files_dir = sandbox.studio_spaces_dir(UID, char_id=TEST_CHAR_ID) / "files" / third["id"]
    assert (files_dir / kept["id"]).is_file()
    removed = _parse(await studio_space_tools.space_delete_tool(
        third["id"], user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert removed == {"ok": True, "deleted": third["id"]}
    assert not files_dir.exists()


@pytest.mark.asyncio
async def test_write_file_via_invoker_dispatch(sandbox):
    from core.tool_runtime.invoker import Invocation, invoke
    from core.tool_runtime.registry import _TOOL_REGISTRY

    space = await _make_space("分发文件画布")
    spec = _TOOL_REGISTRY["space_write_file"]
    call = Invocation(
        func=spec["func"], tool_name="space_write_file",
        tool_args={"space_id": space["id"], "filename": "分发.txt", "content": "经分发写入"},
        user_id=UID, char_id=TEST_CHAR_ID, origin="tool_loop", target_id=UID,
        is_group=False, session_state=None, allowed_tool_names=None,
        pin_reference_hashes=frozenset(), notify_status=lambda _status: None,
        has_status_observer=False,
    )
    written = _parse(await invoke(spec, call))
    assert written["ok"], written
    assert (await _read(space["id"], written["item"]["id"]))["content"] == "经分发写入"


def test_read_space_file_http_route(sandbox, monkeypatch):
    import yaml
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from admin import token_registry
    from admin.routers import studio as studio_router
    from admin.token_registry import hash_token
    from core import studio_spaces

    token_registry._records = None
    token_registry._mtime = None
    monkeypatch.setattr("admin.auth.get_admin_secret", lambda: "different-secret")
    monkeypatch.setattr(
        "admin.auth.get_config", lambda: {"admin": {"unified_owner_auth": False}},
    )
    monkeypatch.setattr(
        studio_router, "get_config",
        lambda: {"scheduler": {"owner_id": UID}},
    )
    monkeypatch.setattr(studio_router, "active_char_id", lambda: TEST_CHAR_ID)
    monkeypatch.setattr(
        studio_router, "resolve_requested_char_id",
        lambda requested, fallback: requested or fallback(),
    )

    desktop_token = "emt_desktop_file_route_test"
    sensor_token = "emt_sensor_file_route_test"
    tokens_file = sandbox.auth_tokens_file()
    tokens_file.parent.mkdir(parents=True, exist_ok=True)
    tokens_file.write_text(yaml.safe_dump({"tokens": [
        {
            "label": "desktop", "hash": hash_token(desktop_token),
            "scopes": ["profile:desktop"], "disabled": False, "expires_at": None,
        },
        {
            "label": "sensor", "hash": hash_token(sensor_token),
            "scopes": ["sensor.write"], "disabled": False, "expires_at": None,
        },
    ]}), encoding="utf-8")

    space = studio_spaces.create_space(user_id=UID, char_id=TEST_CHAR_ID, name="文件路由画布")
    file_item = studio_spaces.create_file_item(
        space["id"], user_id=UID, char_id=TEST_CHAR_ID,
        filename="随身储物格.md", content="第一行\n第二行\n", title="随身储物格与道具箱",
    )
    note_item = studio_spaces.add_item(
        space["id"], user_id=UID, char_id=TEST_CHAR_ID,
        item_type="note", data={"text": "普通便签"},
    )

    app = FastAPI()
    app.include_router(studio_router.router)
    try:
        with TestClient(app) as client:
            assert client.get(f"/spaces/{space['id']}/items/{file_item['id']}/file").status_code == 401
            assert client.get(
                f"/spaces/{space['id']}/items/{file_item['id']}/file",
                headers={"Authorization": f"Bearer {sensor_token}"},
            ).status_code == 403

            ok = client.get(
                f"/spaces/{space['id']}/items/{file_item['id']}/file",
                headers={"Authorization": f"Bearer {desktop_token}"},
            )
            assert ok.status_code == 200
            body = ok.json()
            assert body["content"] == "第一行\n第二行\n"
            assert body["truncated"] is False
            assert body["chars"] == len("第一行\n第二行\n")

            paged = client.get(
                f"/spaces/{space['id']}/items/{file_item['id']}/file?offset=4",
                headers={"Authorization": f"Bearer {desktop_token}"},
            )
            assert paged.status_code == 200
            assert paged.json()["content"] == "第二行\n"

            wrong_type = client.get(
                f"/spaces/{space['id']}/items/{note_item['id']}/file",
                headers={"Authorization": f"Bearer {desktop_token}"},
            )
            assert wrong_type.status_code == 422

            other_char = client.get(
                f"/spaces/{space['id']}/items/{file_item['id']}/file?char_id={OTHER_CHAR}",
                headers={"Authorization": f"Bearer {desktop_token}"},
            )
            assert other_char.status_code == 404
    finally:
        token_registry._records = None
        token_registry._mtime = None
