"""桌面 v5 交付物 1：GET /capabilities/mcp 只读脱敏投影。

覆盖工单断言点：
- 无 admin scope（仅 state.read）的 token 可读；无相关 scope 的 token 403；无 token 401。
- 响应字段白名单：每项只有 name/display_name/category/connected/tool_count，
  序列化结果里不出现 url/headers/token/command 等敏感字段与配置里的真实 URL。
- 空配置时空列表；未连接时 connected=false、tool_count=0（如实，不编造）。
"""

from __future__ import annotations

import json

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from admin import token_registry
from admin.routers import capabilities as capabilities_router
from core import mcp_projection

_DESKTOP_TOKEN = "emt_desktop_test_token"
_SENSOR_TOKEN = "emt_sensor_test_token"
_SECRET_URL = "https://mcp.internal.example/secret-path"
_SECRET_HEADER = "Bearer <redacted>"


@pytest.fixture(autouse=True)
def _reset_registry_cache():
    token_registry._records = None
    token_registry._mtime = None
    yield
    token_registry._records = None
    token_registry._mtime = None


@pytest.fixture(autouse=True)
def _patch_legacy_secret(monkeypatch):
    monkeypatch.setattr("admin.auth.get_admin_secret", lambda: "a-different-legacy-secret")


@pytest.fixture(autouse=True)
def _strict_scopes(monkeypatch):
    monkeypatch.setattr(
        "admin.auth.get_config", lambda: {"admin": {"unified_owner_auth": False}},
    )


def _write_tokens(sandbox, entries: list[dict]):
    path = sandbox.auth_tokens_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump({"tokens": entries}), encoding="utf-8")


def _client(sandbox) -> TestClient:
    from admin.token_registry import hash_token

    _write_tokens(sandbox, [
        {"label": "desktop", "hash": hash_token(_DESKTOP_TOKEN),
         "scopes": ["profile:desktop"], "disabled": False, "expires_at": None},
        {"label": "sensor", "hash": hash_token(_SENSOR_TOKEN),
         "scopes": ["sensor.write"], "disabled": False, "expires_at": None},
    ])
    app = FastAPI()
    app.include_router(capabilities_router.router)
    return TestClient(app)


def _patch_mcp(monkeypatch, *, servers, runtimes):
    monkeypatch.setattr(
        "core.config_loader.get_config",
        lambda: {"mcp_servers": {"enabled": True, "servers": servers}},
    )
    monkeypatch.setattr(
        "core.mcp_client.server_runtime",
        lambda name: runtimes.get(name, {"connected": False, "tools": []}),
    )


_SERVER_CFG = {
    "name": "cedar_forum",
    "transport": "streamable-http",
    "url": _SECRET_URL,
    "headers": {"Authorization": _SECRET_HEADER},
    "enabled": True,
    "allow_tools": ["forum_read"],
}


def test_projection_whitelist_and_values(monkeypatch):
    _patch_mcp(
        monkeypatch,
        servers=[_SERVER_CFG],
        runtimes={"cedar_forum": {"connected": True, "tools": [{"name": "forum_read", "final_domains": ["forum"]}]}},
    )
    out = mcp_projection.list_mcp_capabilities()
    assert out == [{
        "name": "cedar_forum",
        "display_name": "cedar_forum",
        "category": "forum",
        "connected": True,
        "tool_count": 1,
    }]
    blob = json.dumps(out, ensure_ascii=False)
    for forbidden in ("url", "headers", "token", "command", _SECRET_URL, _SECRET_HEADER):
        assert forbidden not in blob


def test_projection_empty_config(monkeypatch):
    _patch_mcp(monkeypatch, servers=[], runtimes={})
    assert mcp_projection.list_mcp_capabilities() == []


def test_projection_disconnected_is_honest(monkeypatch):
    _patch_mcp(monkeypatch, servers=[_SERVER_CFG], runtimes={})
    out = mcp_projection.list_mcp_capabilities()
    assert out[0]["connected"] is False
    assert out[0]["tool_count"] == 0


def test_projection_skips_disabled_servers(monkeypatch):
    _patch_mcp(monkeypatch, servers=[{**_SERVER_CFG, "enabled": False}], runtimes={})
    assert mcp_projection.list_mcp_capabilities() == []


def test_http_state_read_token_can_read_without_admin(sandbox, monkeypatch):
    _patch_mcp(monkeypatch, servers=[_SERVER_CFG], runtimes={})
    client = _client(sandbox)
    resp = client.get(
        "/capabilities/mcp",
        headers={"Authorization": f"Bearer {_DESKTOP_TOKEN}"},
    )
    assert resp.status_code == 200
    assert resp.json()["servers"][0]["name"] == "cedar_forum"
    assert _SECRET_URL not in resp.text


def test_http_unrelated_scope_forbidden_and_no_token_unauthorized(sandbox, monkeypatch):
    _patch_mcp(monkeypatch, servers=[], runtimes={})
    client = _client(sandbox)
    forbidden = client.get(
        "/capabilities/mcp",
        headers={"Authorization": f"Bearer {_SENSOR_TOKEN}"},
    )
    assert forbidden.status_code == 403
    anonymous = client.get("/capabilities/mcp")
    assert anonymous.status_code == 401
