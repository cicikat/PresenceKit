"""Verify the same credential still opens admin after actual policy reload."""
import pytest
import yaml

from admin import token_registry
from core import config_loader
from tests.test_admin_persistence_receipts import admin_client  # noqa: F401


@pytest.mark.parametrize("use_bootstrap", [False, True])
def test_strict_mode_has_recoverable_sign_in(admin_client, sandbox, use_bootstrap):
    api = admin_client
    file = config_loader.get_config_path()
    file.write_text("admin:\n  unified_owner_auth: true\n", encoding="utf-8")
    config_loader.reload_config()
    original = file.read_bytes()
    recovery = dict(api.headers)
    if not use_bootstrap:
        credential = token_registry.create_token("recover", scopes=["profile:panel"])
        recovery = {"Authorization": "Bearer " + credential}
    delegated = token_registry.create_token("temporary", scopes=["profile:owner-input"])
    dependent = {"Authorization": "Bearer " + delegated}
    assert api.get("/auth/tokens", headers=dependent).status_code == 200
    assert api.get("/auth/tokens", headers=recovery).status_code == 200
    changes = {"flags": {"unified_owner_auth": False, "affective_engine": False}}
    route = "/settings/feature-flags"
    denied = api.put(route, json=changes, headers=dependent)
    assert denied.status_code == 403
    assert file.read_bytes() == original
    assert "scope_denied" in sandbox.auth_audit_log().read_text(encoding="utf8")
    assert api.put(route, json=changes, headers=recovery).status_code == 200
    assert yaml.safe_load(file.read_bytes())["admin"]["unified_owner_auth"] is False
    assert config_loader.get_config()["admin"]["unified_owner_auth"] is False
    assert api.get("/auth/tokens", headers=dependent).status_code == 403
    assert api.get("/auth/tokens", headers=recovery).status_code == 200
    assert api.get("/auth/tokens").status_code == 200
