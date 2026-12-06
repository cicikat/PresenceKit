"""创作空间功能开关（studio_spaces）：总览可见、默认开启、关闭热生效拒绝角色工具。"""

from __future__ import annotations

import json

import pytest
import yaml

from core.tools import studio_space_tools
from tests.fixtures.public_assets import TEST_CHAR_ID

UID = "u1"


def test_flag_registered_and_default_on():
    from admin.routers.settings_feature_flags import FLAGS, _DEFAULT_ENABLED_FLAGS

    assert FLAGS["studio_spaces"] == ("studio_spaces", "enabled", "创作空间（角色共创画布、便签与空间文件）")
    assert "studio_spaces" in _DEFAULT_ENABLED_FLAGS


@pytest.mark.asyncio
async def test_tools_reject_when_flag_off(sandbox, monkeypatch):
    import core.config_loader as config_loader

    monkeypatch.setattr(config_loader, "get_config", lambda: {"studio_spaces": {"enabled": False}})
    listed = json.loads(await studio_space_tools.space_list_tool(user_id=UID, char_id=TEST_CHAR_ID))
    assert listed["ok"] is False
    assert listed["code"] == "studio_spaces_disabled"
    written = json.loads(await studio_space_tools.space_write_file_tool(
        "any", "a.txt", "x", user_id=UID, char_id=TEST_CHAR_ID,
    ))
    assert written["ok"] is False
    assert written["code"] == "studio_spaces_disabled"

    monkeypatch.setattr(config_loader, "get_config", lambda: {"studio_spaces": {"enabled": True}})
    listed = json.loads(await studio_space_tools.space_list_tool(user_id=UID, char_id=TEST_CHAR_ID))
    assert listed["ok"] is True


def test_capability_projection_lists_space_tools(sandbox, monkeypatch):
    import core.config_loader as config_loader
    from core.deployment_capabilities import capability_projection

    monkeypatch.setattr(config_loader, "get_config", lambda: {})
    rows = {d.logical_name: d for d in capability_projection()}
    assert rows["space_write_file"].status == "enabled"
    assert rows["space_delete"].status == "enabled"

    monkeypatch.setattr(config_loader, "get_config", lambda: {"studio_spaces": {"enabled": False}})
    rows = {d.logical_name: d for d in capability_projection()}
    assert rows["space_write_file"].status == "disabled"


@pytest.fixture()
def _flags_harness(tmp_path, monkeypatch, sandbox):
    from admin.routers import settings_feature_flags as mod

    path = tmp_path / "config.yaml"
    path.write_text("scheduler:\n  owner_id: fixture-owner\n", encoding="utf-8")
    read = lambda: yaml.safe_load(path.read_text(encoding="utf-8"))
    monkeypatch.setattr(mod, "CONFIG_FILE", path)
    monkeypatch.setattr(mod, "get_config", read)

    from core import config_loader, qq_service
    from core.perception import screen_observation

    monkeypatch.setattr(config_loader, "get_config", lambda: mod.get_config() or {})
    monkeypatch.setattr(config_loader, "reload_config", lambda: None)
    monkeypatch.setattr(qq_service, "get_config", lambda: mod.get_config() or {})
    monkeypatch.setattr(
        screen_observation, "state",
        lambda: {"enabled": False, "active_device": None},
    )
    from admin.auth import TokenInfo

    monkeypatch.setattr(
        "admin.auth.resolve_token",
        lambda token: TokenInfo("fixture", frozenset({"admin"})),
    )
    return mod, path, read


def test_feature_flags_endpoint_roundtrip(_flags_harness):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    mod, path, read = _flags_harness
    app = FastAPI()
    app.include_router(mod.router)
    headers = {"Authorization": "Bearer <redacted>"}
    with TestClient(app) as client:
        initial = client.get("/settings/feature-flags", headers=headers).json()["flags"]
        assert "studio_spaces" in initial
        assert initial["studio_spaces"]["enabled"] is True
        assert initial["studio_spaces"]["effective_state"] == "enabled"
        saved = client.put(
            "/settings/feature-flags",
            json={"flags": {"studio_spaces": False}},
            headers=headers,
        )
        assert saved.status_code == 200
        assert saved.json()["flags"]["studio_spaces"]["enabled"] is False
        assert read()["studio_spaces"] == {"enabled": False}
