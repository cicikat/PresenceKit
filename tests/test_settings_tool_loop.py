"""Tool-loop settings limits exposed by the admin control plane."""

from __future__ import annotations

import asyncio

import yaml

from admin.routers import settings_tool_loop as mod


def test_total_timeout_accepts_hardware_sequence_budget(tmp_path, monkeypatch):
    path = tmp_path / "config.yaml"
    path.write_text("tool_loop: {}\n", encoding="utf-8")
    monkeypatch.setattr(mod, "CONFIG_FILE", path)
    monkeypatch.setattr(mod, "_chat_preset_supports_fc", lambda: True)
    monkeypatch.setattr("core.config_loader.reload_config", lambda: {})

    result = asyncio.run(mod.update_tool_loop(
        mod.ToolLoopUpdate(total_timeout_s=999), auth=None,
    ))

    assert result["tool_loop"]["total_timeout_s"] == 720
    assert yaml.safe_load(path.read_text(encoding="utf-8"))["tool_loop"]["total_timeout_s"] == 720


def test_http_categories_remain_projection_of_new_schema_only(tmp_path, monkeypatch):
    """Existing API callers keep their fields; saving cannot resurrect legacy YAML."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from core import config_loader
    path = tmp_path / "config.yaml"
    path.write_bytes(b"tool_loop: {}\ntool_exposure:\n  path_a:\n    categories: [fs]\n")
    monkeypatch.setattr(mod, "CONFIG_FILE", path)
    monkeypatch.setattr(mod, "_chat_preset_supports_fc", lambda: True)
    monkeypatch.setattr(config_loader, "reload_config", lambda: {})
    read = lambda: yaml.safe_load(path.read_text(encoding="utf-8"))
    monkeypatch.setattr(config_loader, "get_config", read)
    monkeypatch.setattr(mod, "get_config", read)
    app = FastAPI()
    app.include_router(mod.router)
    # Resolve the actual scope dependency through the normal synthetic admin key.
    monkeypatch.setattr("admin.auth.get_admin_secret", lambda: "t6-test-admin")
    with TestClient(app) as client:
        headers = {"Authorization": "Bearer t6-test-admin"}
        saved = client.post("/settings/tool-loop", headers=headers,
                            json={"categories": ["info"], "exclude_tools": ["get_time"]})
        assert saved.status_code == 200
        loaded = client.get("/settings/tool-loop", headers=headers)
        assert loaded.status_code == 200
        assert loaded.json()["categories"] == ["info"]
        assert loaded.json()["exclude_tools"] == ["get_time"]
        assert saved.json()["tool_loop"]["categories"] == ["info"]
    document = read()
    assert document["tool_loop"] == {}
    assert document["tool_exposure"]["path_a"]["categories"] == ["fs"]
    assert document["tool_exposure"]["path_c"] == {"categories": ["info"], "exclude_tools": ["get_time"]}
