from __future__ import annotations

import asyncio
import base64
import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core import sticker_pack_import as imports, userdata_assets
from core.sticker_assets import EMOTION_FOLDERS, sticker_candidates
from core.sticker_catalog import parse_sticker_label, read_sticker_metadata


def _run_import(**kwargs):
    return asyncio.run(imports.import_retro_blob_pack(**kwargs))


def test_command_import_is_offline_idempotent_and_visible_in_asset_api(sandbox):
    script = Path(__file__).resolve().parents[1] / "scripts" / "import_retro_blob_stickers.py"
    args = [sys.executable, str(script), "--project-root", str(sandbox.userdata_root().parent),
            "--pack", "retro-blob"]

    def invoke(*extra):
        return json.loads(subprocess.run([*args, *extra], check=True, capture_output=True).stdout)

    assert invoke() == {"status": "dry_run", "pack": "retro-blob", "items": 30,
                        "new_images": 30, "model_requests": 0}
    assert not sandbox.sticker_catalog_root().exists()
    assert not sandbox.user_stickers_dir().exists()
    assert not sandbox.sticker_packs_root().exists()
    assert invoke("--apply")["new_images"] == 30
    assert invoke("--apply")["new_images"] == 0
    assert len(list(sandbox.sticker_catalog_root().rglob("*.json"))) == 30
    assert (sandbox.sticker_catalog_root() / "licenses" / "retro-blob-Apache-2.0.txt").is_file()

    from admin.routers.user_data import router

    app = FastAPI()
    app.include_router(router)
    route = next(route for route in router.routes if route.path == "/user-data/assets" and "GET" in route.methods)
    app.dependency_overrides[route.dependant.dependencies[0].call] = lambda: None
    with TestClient(app) as client:
        result = client.get("/user-data/assets", params={"category": "sticker_pack"})
    assert result.status_code == 200
    rows = result.json()["assets"]
    assert len(rows) == 30
    assert {r["scope"]["emotion"] for r in rows} == set(EMOTION_FOLDERS)
    assert {r["scope"]["pack"] for r in rows} == {"retro-blob"}
    assert all(r["valid"] and r["name"].endswith(".png") for r in rows)
    candidates = {path for emotion in EMOTION_FOLDERS for path in sticker_candidates(emotion, "retro-blob")}
    assert len(candidates) == 30
    assert all(read_sticker_metadata(path) for path in candidates)
    assert sticker_candidates("happy", None) == []


def test_existing_asset_conflict_blocks_entire_import_and_labels_invalidate_on_replace(sandbox):
    a_sticker = imports.load_retro_blob_pack()[0]
    alternate = b"existing-upload"
    userdata_assets.store_upload(category="sticker", logical_id=a_sticker.logical_id,
                                 filename="user.png", content=alternate, emotion=a_sticker.emotion)
    with pytest.raises(FileExistsError):
        _run_import(apply=True)
    target = sandbox.user_stickers_dir() / a_sticker.emotion / f"{a_sticker.logical_id}.png"
    assert target.read_bytes() == alternate
    assert not sandbox.sticker_catalog_root().exists()
    assert len(userdata_assets.list_assets(category="sticker")) == 1
    target.unlink()

    assert _run_import(apply=True)["new_images"] == 30
    assert read_sticker_metadata(target).short_id == a_sticker.label.short_id
    userdata_assets.store_upload(category="sticker", logical_id=a_sticker.logical_id,
                                 filename="user.png", content=alternate, emotion=a_sticker.emotion, replace=True)
    assert read_sticker_metadata(target) is None
    assert read_sticker_metadata(sandbox.userdata_root() / "outside.png") is None


def test_model_labels_use_configured_role_helper_only_when_explicit_and_write_once(sandbox, monkeypatch):
    from core import llm_client, role_helper

    attempts = []

    async def chat(messages, *, call_category, char_id, max_tokens_override):
        assert call_category == "role_helper" and char_id == "role_one" and max_tokens_override == 120
        [message] = messages
        assert message["role"] == "user"
        [instruction, image] = message["content"]
        index = len(attempts) + 1
        short_id = f"B{index:02}"
        assert f"{short_id}|" in instruction["text"]
        content = base64.b64decode(image["image_url"]["url"].split(",", 1)[1], validate=True)
        assert content == sticker_bytes[index - 1]
        attempts.append(short_id)
        return f"{short_id}|好笑,小团子|小团子的短描述"

    sticker_bytes = [item.content for item in imports.load_retro_blob_pack()]
    monkeypatch.setattr(llm_client, "chat", chat)
    monkeypatch.setattr(role_helper, "role_helper_ready", lambda char_id: False)
    assert _run_import(pack="label-test", model_labels=True)["new_images"] == 30
    assert attempts == []
    with pytest.raises(ValueError, match="unconfigured"):
        _run_import(pack="label-test", char_id="role_one", model_labels=True, apply=True)
    assert not sandbox.sticker_catalog_root().exists()
    assert not sandbox.user_stickers_dir().exists()
    assert not sandbox.sticker_packs_root().exists()
    monkeypatch.setattr(role_helper, "role_helper_ready", lambda char_id: True)
    report = _run_import(pack="label-test", char_id="role_one", model_labels=True, apply=True)
    assert report["model_requests"] == report["new_images"] == len(set(attempts)) == 30
    assert _run_import(pack="label-test", char_id="role_one", model_labels=True, apply=True)["model_requests"] == 0
    for meta in sandbox.sticker_catalog_root().rglob("*.json"):
        assert json.loads(meta.read_text(encoding="utf-8"))["label_source"] == "role_helper"


def test_bad_provider_label_leaves_fresh_target_unchanged(sandbox, monkeypatch):
    from core import role_helper

    async def ask(messages, **kwargs):
        return "B01|开心|微笑\nB02|开心|微笑"

    monkeypatch.setattr(role_helper, "ask_role_helper", ask)
    with pytest.raises(ValueError, match="one sticker label line"):
        _run_import(apply=True, model_labels=True)
    assert not sandbox.sticker_catalog_root().exists()
    assert not sandbox.user_stickers_dir().exists()
    assert not sandbox.sticker_packs_root().exists()


@pytest.mark.parametrize("value", [
    "B02|安静|小猫发呆",
    "B01|安静,安静|小猫发呆",
    "B01||小猫发呆",
    "B01|安静|小猫\u2028发呆",
    "B01|安静|<img>",
    "B01|安静|x|x",
    "B01|安静|",
])
def test_sticker_label_is_strict(value):
    with pytest.raises(ValueError):
        parse_sticker_label(value, expected_id="B01")
