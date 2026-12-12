"""G1-02. Exercise only a synthetic registry in the isolated admin app."""
import secrets
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from admin import token_registry


@pytest.fixture
def fixture_api(sandbox, monkeypatch):
    from admin import auth
    from admin.admin_server import app

    admin_key = secrets.token_hex(32)
    monkeypatch.setattr(auth, "get_admin_secret", lambda: admin_key)
    monkeypatch.setattr(token_registry, "_records", None)
    monkeypatch.setattr(token_registry, "_mtime", None)
    auth.reset_rate_limit_state_for_test()
    try:
        with TestClient(app) as client:
            yield client, {"Authorization": "Bearer " + admin_key}
    finally:
        auth.reset_rate_limit_state_for_test()


def test_questionnaire_returns_static_shell_only(fixture_api):
    client, _ = fixture_api
    path = Path(__file__).parents[1] / "admin/static/onboarding.html"
    assert client.get("/onboarding").content == path.read_bytes()
    assert client.get("/settings/onboarding").status_code == 401
    assert client.put("/settings/onboarding", json={}).status_code == 401


@pytest.mark.parametrize("unified", [False, True])
def test_access_decision_uses_source_not_expanded_scopes(fixture_api, sandbox, monkeypatch, unified):
    client, admin = fixture_api
    monkeypatch.setattr("admin.auth.unified_owner_auth_enabled", lambda: unified)
    assert client.get("/auth/whoami", headers=admin).json()["access"]["source"] == "bootstrap"
    for name, scopes, expected in [
        ("from-profile", ["profile:owner-input"], unified),
        ("explicit", ["chat"], False),
        ("panel", ["profile:panel"], True),
    ]:
        value = token_registry.create_token(name, scopes=scopes, expires_at="2099-01-01T00:00:00Z")
        headers = {"Authorization": "Bearer " + value}
        info = client.get("/auth/whoami", headers=headers).json()
        assert info["capabilities"]["panel_admin"] is expected
        assert info["access"]["admin"] is expected
        assert info["access"]["expires_at"] == "2099-01-01T00:00:00Z"
        if name != "panel":
            assert info["scopes"] == ["chat"]
        response = client.get("/auth/tokens", headers=headers)
        assert response.status_code == (200 if expected else 403)
        if not expected:
            assert "tokens" not in response.json()
            audit = sandbox.auth_audit_log().read_text(encoding="utf-8")
            redacted = value not in audit
            assert redacted and "scope_denied" in audit
        rows = client.get("/auth/tokens", headers=admin).json()["tokens"]
        assert next(row["access"] for row in rows if row["label"] == name) == info["access"]


def test_invalid_expiry_not_issued_and_existing_record_inactive(fixture_api, sandbox):
    client, headers = fixture_api
    response = client.post("/auth/tokens", json={
        "label": "invalid", "profile": "panel", "expires_at": "wrong-date"
    }, headers=headers)
    assert response.status_code == 422
    assert not token_registry.list_records()
    path = sandbox.auth_tokens_file()
    path.parent.mkdir(exist_ok=True, parents=True)
    value = secrets.token_hex(32)
    path.write_text(yaml.safe_dump({"tokens": [{
        "label": "legacy", "hash": token_registry.hash_token(value),
        "scopes": ["profile:panel"], "expires_at": "invalid",
    }]}), encoding="utf8")
    assert client.get("/auth/whoami", headers={"Authorization": "Bearer " + value}).status_code == 401
    snapshot = client.get("/auth/tokens", headers=headers).json()
    assert snapshot["bootstrap_configured"] is True
    assert snapshot["tokens"][0]["access"]["status"] == "invalid_expiry"
    assert snapshot["tokens"][0]["access"]["admin"] is False
