"""P0-01: synthetic, isolated admin requests; no external I/O or server startup."""
import json
import secrets
from unittest.mock import AsyncMock

import pytest
import yaml
from fastapi.testclient import TestClient

from admin import auth, config_control, token_registry
from core import config_loader


@pytest.fixture()
def admin_client(sandbox, tmp_path, monkeypatch):
    from admin.admin_server import app
    from core import llm_client

    monkeypatch.chdir(tmp_path)
    primary = tmp_path / "instance.yaml"
    primary.write_text("admin:\n  unified_owner_auth: false\n", encoding="utf-8")
    monkeypatch.setattr(config_loader, "_CONFIG_PATH", primary)
    for attr in ("_config", "_base_config", "_config_mtime", "_base_config_mtime"):
        monkeypatch.setattr(config_loader, attr, None)
    config_loader.reload_config()
    monkeypatch.setattr(llm_client, "reload_client", AsyncMock())
    monkeypatch.setattr(token_registry, "_records", None)
    monkeypatch.setattr(token_registry, "_mtime", None)
    secret = secrets.token_hex(24)
    monkeypatch.setattr(auth, "get_admin_secret", lambda: secret)
    client = TestClient(app, raise_server_exceptions=False)
    client.headers["Authorization"] = "Bearer " + secret
    yield client
    client.close()


def _at(tree, path):
    for name in path.split("."):
        tree = tree[name]
    return tree


CASES = [
    ("POST", "/settings/thinking", {"monologue_max_tokens": 923}, "thinking.monologue_max_tokens", 923),
    ("POST", "/settings/screen-peek", {"cooldown_minutes": 35}, "screen_peek.cooldown_minutes", 35),
    ("POST", "/settings/tool-loop", {"max_steps": 6}, "tool_loop.max_steps", 6),
    ("PUT", "/settings/relay", {"relay_topic": "fixture"}, "relay_topic", "fixture"),
    ("PUT", "/scheduler/config", {"max_daily_proactive": 7}, "scheduler.max_daily_proactive", 7),
    ("PUT", "/settings/feature-flags", {"flags": {"affective_engine": False}}, "affective_engine.enabled", False),
    ("PUT", "/proxy", {"model_connection_mode": "direct"}, "proxy.model_connection_mode", "direct"),
]


@pytest.fixture(params=["default", "specified"])
def target_files(admin_client, tmp_path, monkeypatch, request):
    mode = request.param
    cwd = tmp_path / "config.yaml"
    primary = config_loader.get_config_path()
    cwd.write_bytes(primary.read_bytes())
    initial = cwd.read_bytes()
    if mode == "default":
        monkeypatch.setattr(config_loader, "_CONFIG_PATH", cwd)
        primary = cwd
        config_loader.reload_config()
    return primary, cwd if mode == "specified" else tmp_path / "instance.yaml", initial


@pytest.mark.parametrize("method,url,body,target,value", CASES, ids=[c[1] for c in CASES])
def test_consumer_reads_the_committed_file(admin_client, target_files, method, url, body, target, value):
    primary, other, initial = target_files
    response = admin_client.request(method, url, json=body)
    assert response.status_code == 200
    assert other.read_bytes() == initial
    assert _at(yaml.safe_load(primary.read_bytes()), target) == value
    assert _at(config_loader.get_config(), target) == value
    current = admin_client.get(url).json()
    if url == "/settings/feature-flags":
        assert current["flags"]["affective_engine"]["enabled"] is False
    else:
        assert current[target.split(".")[-1]] == value


def test_restart_only_flag_reports_restart(admin_client):
    r = admin_client.put("/settings/feature-flags", json={"flags": {"logging_console_quiet": False}})
    assert r.status_code == 200
    assert r.json()["reload_status"] == "restart_required"
    assert r.json()["restart_required"] == ["logging_console_quiet"]
    assert admin_client.get("/settings/feature-flags").json()["flags"]["logging_console_quiet"]["enabled"] is False
    assert yaml.safe_load(config_loader.get_config_path().read_bytes())["logging"]["console_quiet"] is False


@pytest.mark.parametrize("method,url,body,target,value", CASES, ids=[c[1] for c in CASES])
@pytest.mark.parametrize("failure", ["write", "verify", "reload"])
def test_config_failure_receipts(admin_client, monkeypatch, target_files, failure, method, url, body, target, value):
    from admin.routers import scheduler

    primary, other, initial = target_files
    attempts = []

    def unavailable():
        attempts.append(1)
        raise RuntimeError("internal test context")

    if failure != "reload":
        monkeypatch.setattr(config_control, "safe_write_text", lambda *_: failure == "verify")
    monkeypatch.setattr(config_loader, "reload_config", unavailable)
    monkeypatch.setattr(scheduler, "reload_config", unavailable)
    r = admin_client.request(method, url, json=body)
    assert other.read_bytes() == initial
    assert "internal test context" not in r.text
    if failure == "reload":
        assert r.status_code == 503 and attempts == [1]
        assert r.headers.get("X-Presence-Config-Status") == "saved-reload-failed"
        assert _at(yaml.safe_load(primary.read_bytes()), target) == value
    else:
        assert r.status_code == 500 and not attempts
        assert "X-Presence-Config-Status" not in r.headers
        assert primary.read_bytes() == initial


def test_saved_but_consumer_failed(admin_client, monkeypatch, target_files):
    from core import llm_client

    primary, other, initial = target_files
    monkeypatch.setattr(llm_client, "reload_client", AsyncMock(side_effect=RuntimeError("internal test context")))
    r = admin_client.put("/proxy", json={"model_connection_mode": "direct"})
    assert r.status_code == 503
    assert r.headers.get("X-Presence-Config-Status") == "saved-reload-failed"
    assert "internal test context" not in r.text
    assert yaml.safe_load(primary.read_bytes())["proxy"]["model_connection_mode"] == "direct"
    assert other.read_bytes() == initial


def _audit(sandbox):
    return [json.loads(line)["event"] for line in sandbox.auth_audit_log().read_text(encoding="utf-8").splitlines()]


def _identity(admin_client, key):
    return admin_client.get("/auth/whoami", headers={"Authorization": "Bearer " + key}).status_code


@pytest.mark.parametrize("fault", ["false", "exception", "verify"])
@pytest.mark.parametrize("operation", ["create", "rotate", "disable", "delete"])
def test_rejected_registry_write_never_returns_success(admin_client, sandbox, monkeypatch, operation, fault):
    create = {"label": "sample", "scopes": ["state.read"]}
    route = "/auth/tokens"
    key = admin_client.post(route, json=create).json()["token"]
    assert _identity(admin_client, key) == 200
    before = sandbox.auth_tokens_file().read_bytes()
    events = _audit(sandbox)

    def fail(*_):
        if fault == "exception":
            raise OSError("storage unavailable")
        return fault == "verify"

    monkeypatch.setattr(token_registry, "safe_write_text", fail)
    if operation == "create":
        r = admin_client.post(route, json={**create, "label": "new"})
    elif operation == "rotate":
        r = admin_client.post(route + "/sample/rotate")
    elif operation == "disable":
        r = admin_client.patch(route + "/sample", json={"disabled": True})
    else:
        r = admin_client.delete(route + "/sample")
    assert r.status_code == 503
    assert "token" not in r.json()
    assert sandbox.auth_tokens_file().read_bytes() == before
    assert _identity(admin_client, key) == 200
    assert _audit(sandbox)[len(events):] == ["token_write_failed"]


def test_registry_commit_changes_next_authorization(admin_client):
    path = "/auth/tokens"
    first = admin_client.post(path, json={"label": "sample", "scopes": ["state.read"]}).json()["token"]
    assert _identity(admin_client, first) == 200
    second = admin_client.post(path + "/sample/rotate").json()["token"]
    assert (_identity(admin_client, first), _identity(admin_client, second)) == (401, 200)
    for disabled, status in ((True, 401), (False, 200)):
        assert admin_client.patch(path + "/sample", json={"disabled": disabled}).status_code == 200
        assert _identity(admin_client, second) == status
    assert admin_client.delete(path + "/sample").status_code == 200
    assert _identity(admin_client, second) == 401


@pytest.mark.parametrize("malformed", [b"tokens: [", b"tokens: not-a-list", b"wrong: []", b"\xff"])
def test_unreadable_registry_is_not_overwritten(admin_client, sandbox, malformed):
    path = sandbox.auth_tokens_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(malformed)
    r = admin_client.post("/auth/tokens", json={"label": "new", "scopes": ["state.read"]})
    assert r.status_code == 503
    assert path.read_bytes() == malformed

