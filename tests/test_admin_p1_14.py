"""G2-14 synthetic acceptance against the mounted admin app; never start work."""
from unittest.mock import Mock

import pytest
import yaml

from admin import token_registry
from core import config_loader, credential_vault
from tests.test_admin_persistence_receipts import admin_client  # noqa: F401


ROUTE = "/system/deployment-readiness"
ADVANCED = {"max_input_chars": 3100, "per_scope_daily_calls": 3, "per_scope_daily_tokens": 794,
            "call_timeout_seconds": 41, "retry_backoff_seconds": 371}


@pytest.fixture
def fixture(admin_client, monkeypatch):
    path = config_loader.get_config_path()
    path.write_text(yaml.safe_dump({"credential_vault": {"enabled": False},
        "sandbox": {"provider": "remote_http", "enabled": True, "api_key_env": "test-no-echo"},
        "mail": {"enabled": False, "smtp_user": "test-no-echo"}, "memory_consolidation": {"daily_call_budget": 29},
    }), encoding="utf8")
    config_loader.reload_config()
    from core.backup_state import ServiceState
    monkeypatch.setattr("core.backup_state.service_state", lambda *a: ServiceState.UNKNOWN)
    monkeypatch.setattr(credential_vault, "_FERNET", None)
    return admin_client, path


def test_deployment_diagnostics_do_not_open_secrets_or_expose_configuration(fixture, monkeypatch, sandbox):
    api, file = fixture
    before = file.read_bytes()
    seed = sandbox.credential_vault_seed_file()
    assert not seed.exists()
    trap = Mock(side_effect=AssertionError("no key access"))
    for name in ("_fernet", "_env_material", "_seed_material", "_admin_secret_material", "reveal_secret"):
        monkeypatch.setattr(credential_vault, name, trap)
    monkeypatch.setattr("core.agent_runtime.sandbox_contracts.sandbox_api_key", trap)
    result = api.get(ROUTE)
    assert result.status_code == 200
    assert "test-no-echo" not in result.text
    data = result.json()
    assert data["sandbox"]["missing"] == ["sandbox.endpoint"]
    assert data["sandbox"]["connection"] == "unknown"
    assert data["gateway"]["runtime"] == "unknown"
    assert data["video"]["device"] == "unknown"
    assert data["backup"] == "unknown"
    assert data["weekly"] == "disabled"
    assert data["vault"] == {"tool_permission": False, "key_service": "unknown"}
    assert api.get("/vault/credentials").json()["readiness"] == data["vault"]
    assert file.read_bytes() == before and not seed.exists()
    trap.assert_not_called()


def test_diagnostics_admin_only(fixture):
    api, _ = fixture
    token = token_registry.create_token("reader", scopes=["state.read"])
    response = api.get(ROUTE, headers={"Authorization": "Bearer " + token})
    assert response.status_code == 403
    assert "sandbox" not in response.json()


def test_advanced_settings_readback(fixture):
    api, file = fixture
    from core.memory import consolidation_worker
    response = api.patch("/settings/memory-consolidation", json=ADVANCED)
    assert response.status_code == 200
    observed = api.get("/observability/memory-consolidation").json()
    worker = consolidation_worker.config()
    saved = yaml.safe_load(file.read_bytes())["memory_consolidation"]
    assert saved["daily_call_budget"] == 29
    for name, expected in ADVANCED.items():
        assert worker[name] == saved[name] == expected
        assert observed["limits"].get(name) == expected


@pytest.mark.parametrize("mode, expected", [
    ("sent", "sent"), ("outcome_unknown", "outcome_unknown"), ("failed", "failed"),
    ("retry", "backoff"), ("not_due", "outside_window"), ("blocked", "scheduler_disabled"),
])
def test_statuses_do_not_imply_delivery_or_device_authorization(fixture, monkeypatch, mode, expected):
    from core.backup_state import ServiceState
    api, file = fixture
    weekly = {"status": mode, "failure_code": "never-project"}
    if mode == "retry":
        weekly.update(status="failed", next_attempt_ts=9_999_999_999)

    async def fake_weekly(auth):
        return {"enabled": True, "scheduler_enabled": mode != "blocked",
                "scope_ready": True, "configured": True, "weekly": weekly,
                "in_weekly_window": mode != "not_due"}

    monkeypatch.setattr("admin.routers.observability.mail_weekly_state", fake_weekly)
    monkeypatch.setattr("core.backup_state.service_state", lambda *_: ServiceState.RUNNING)
    monkeypatch.setattr("core.video_call.connection_state", lambda _: {
        "effective": False, "configured": True, "connection": "never-project",
        "blocking_reason": "never-project", "retry_after_seconds": 7,
    })
    cfg = yaml.safe_load(file.read_bytes())
    cfg["sandbox"]["endpoint"] = "https://never-project.invalid"
    file.write_text(yaml.safe_dump(cfg), encoding="utf8")
    config_loader.reload_config()
    response = api.get(ROUTE)
    assert response.status_code == 200 and "never-project" not in response.text
    data = response.json()
    assert data["weekly"] == expected and data["backup"] == "running"
    assert data["video"] == {"device": "unknown", "route": "backoff"}
    assert data["sandbox"] == {"tool_permission": True, "missing": [], "connection": "unknown"}


def test_vault_tool_gate_is_not_service_or_per_item_permission(fixture, monkeypatch):
    api, _ = fixture
    monkeypatch.setattr(credential_vault, "_FERNET", object())
    monkeypatch.setattr(credential_vault, "list_credentials", lambda **_: [])
    result = api.get("/vault/credentials").json()
    assert result["readiness"] == {"key_service": "initialized", "tool_permission": False}
    assert result["credentials"] == []


def test_unavailable_observation_is_unknown_not_a_success(fixture, monkeypatch):
    api, _ = fixture
    failure = Mock(side_effect=RuntimeError("never-project"))
    monkeypatch.setattr("core.backup_state.service_state", failure)
    monkeypatch.setattr("core.video_call.connection_state", failure)
    monkeypatch.setattr("admin.routers.observability.mail_weekly_state", failure)
    response = api.get(ROUTE)
    assert response.status_code == 200 and "never-project" not in response.text
    data = response.json()
    assert data["backup"] == data["weekly"] == "unknown"
    assert data["video"] == {}
    assert data["sandbox"]["missing"] == ["sandbox.endpoint"]


@pytest.mark.parametrize("key", list(ADVANCED))
def test_worker_rejects_out_of_bounds_without_writing(fixture, key):
    api, path = fixture
    before = path.read_bytes()
    response = api.patch("/settings/memory-consolidation", json={key: 0})
    assert response.status_code == 422 and path.read_bytes() == before
