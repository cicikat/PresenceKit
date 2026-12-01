import asyncio

from admin.routers.user_data import list_user_assets
from core import userdata_assets


def test_bad_character_scope_does_not_hide_global_stickers(sandbox):
    userdata_assets.store_upload(category="sticker", logical_id="wave", filename="wave.png",
                                content=b"png", emotion="happy")
    # Unicode is a valid exact ID now; use an actually unsafe identity for this negative case.
    result = asyncio.run(list_user_assets(char_id="../invalid-role", auth=None))
    assert result["partial"]
    assert any(row["logical_id"] == "wave" for row in result["assets"])
    assert {row["category"] for row in result["errors"]} == {"reference_audio", "gpt_model", "sovits_model", "live2d", "model3d"}
    assert all("path" not in row for row in result["errors"])


def test_missing_assets_are_empty_without_error(sandbox):
    result = asyncio.run(list_user_assets(char_id="role-clean", auth=None))
    assert result["assets"] == [] and result["errors"] == [] and not result["partial"]
