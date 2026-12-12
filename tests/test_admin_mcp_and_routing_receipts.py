"""P0-07: in-process admin requests, synthetic config and an offline two-tool server."""
import secrets
from unittest.mock import AsyncMock

import pytest
import yaml
from fastapi.testclient import TestClient

from admin import auth
from core import config_loader

MCP = "/settings/mcp"
SERVER = MCP + "/sample"
PROFILES = "/model-presets/routing-profiles/"
PRESETS = [{"name": "first", "tools": ["lookup"]}, {"name": "second", "tools": ["lookup", "notes"]}]
GUARD = {"effect": "read", "require_confirm": True}


@pytest.fixture
def panel(sandbox, tmp_path, monkeypatch):
    from admin.admin_server import app
    from admin.routers import settings_llm
    from core import llm_client, mcp_client

    monkeypatch.chdir(tmp_path)
    config = tmp_path / "fixture.yaml"
    server = {
        "enabled": True, "name": "sample", "transport": "http", "url": "https://fixture.invalid/mcp",
        "allow_tools": ["lookup"], "tool_policy": {"lookup": GUARD},
        "tool_presets": PRESETS, "active_tool_preset": "first",
    }
    settings = {
        "admin": {"unified_owner_auth": False},
        "mcp_servers": {"enabled": True, "require_local_policy": True, "servers": [server]},
        "model_presets": {
            "presets": {k: {"model": k, "provider_kind": "deepseek"} for k in ("alpha", "beta")},
            "routing_profiles": {"default": {"chat": "beta"}, "main": {"chat": "alpha"}},
            "active_routing": "main",
            "fallback_routes": {"main": {"chat": "beta"}},
        },
    }
    config.write_text(yaml.safe_dump(settings, sort_keys=False), encoding="utf-8")
    monkeypatch.setattr(settings_llm, "CONFIG_FILE", config)
    monkeypatch.setattr(config_loader, "_CONFIG_PATH", config)
    for attr in ("_config", "_base_config", "_config_mtime", "_base_config_mtime"):
        monkeypatch.setattr(config_loader, attr, None)
    config_loader.reload_config()
    monkeypatch.setattr(llm_client, "reload_client", AsyncMock())
    monkeypatch.setattr(mcp_client, "reload_server_from_config", AsyncMock(return_value=True))
    monkeypatch.setattr(mcp_client, "server_runtime", lambda name: {
        "connected": True,
        "tools": [{"name": k, "suggestion": {"effect": "read"}} for k in ("lookup", "notes")],
    })
    secret = secrets.token_hex(32)
    monkeypatch.setattr(auth, "get_admin_secret", lambda: secret)
    client = TestClient(app, raise_server_exceptions=False)
    client.headers["Authorization"] = "Bearer " + secret
    try:
        assert client.get("/auth/whoami").status_code == 200
        yield client
    finally:
        client.close()


def _disk():
    return yaml.safe_load(config_loader.get_config_path().read_bytes())


def _server_state(panel):
    return [
        _disk()["mcp_servers"]["servers"][0],
        config_loader.get_config()["mcp_servers"]["servers"][0],
        panel.get(MCP).json()["servers"][0],
    ]


@pytest.mark.parametrize(("change", "expected", "active"), [
    ({"bulk_authorize": "default"}, {"lookup", "notes"}, ""),
    ({"tool_presets": [{"name": "first", "tools": ["notes"]}]}, {"lookup"}, ""),
    ({"tool_presets": PRESETS[:1]}, {"lookup"}, "first"),
    ({"allow_tools": ["lookup", "notes"]}, {"lookup", "notes"}, ""),
    ({"active_tool_preset": "second"}, {"lookup", "notes"}, "second"),
    ({"tool_presets": PRESETS[1:]}, {"lookup"}, ""),
], ids=["bulk", "edit-only", "delete-inactive", "manual", "apply", "delete-active"])
def test_mcp_preset_follows_actual_tool_set(panel, change, expected, active):
    response = panel.patch(SERVER, json=change)
    assert response.status_code == 200
    payload = response.json()
    assert payload["reload_status"] == "reloaded"
    states = _server_state(panel) + [payload["server"]]
    for server in states:
        assert set(server["allow_tools"]) == expected
        assert server["tool_policy"]["lookup"] == GUARD
        if "tool_states" in server:
            assert {t["name"] for t in server["tool_states"] if t["authorized"]} == expected
    assert [s.get("active_tool_preset", "") for s in states] == [active] * len(states)


def test_mcp_legacy_marker_read_does_not_mutate_or_mislead(panel):
    settings = _disk()
    settings["mcp_servers"]["servers"][0]["active_tool_preset"] = "second"
    path = config_loader.get_config_path()
    path.write_text(yaml.safe_dump(settings), encoding="utf-8")
    before = path.read_bytes()
    config_loader.reload_config()
    current = panel.get(MCP).json()["servers"][0]
    assert path.read_bytes() == before
    assert current["allow_tools"] == ["lookup"]
    assert not current.get("active_tool_preset")


@pytest.mark.parametrize("result,expected", [(True, "reloaded"), (False, "connection_failed"), (None, "restart_required")])
def test_mcp_reconnect_reports_runtime_without_writing(panel, result, expected):
    from core import mcp_client

    mcp_client.reload_server_from_config.return_value = result
    before = config_loader.get_config_path().read_bytes()
    response = panel.post(SERVER + "/reconnect")
    assert response.status_code == 200
    assert response.json()["reload_status"] == expected
    assert config_loader.get_config_path().read_bytes() == before
    mcp_client.reload_server_from_config.assert_awaited_once_with("sample")
