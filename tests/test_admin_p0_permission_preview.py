"""Mounted admin app, authorized synthetic owner; no contact with a provider."""
import json
from unittest.mock import Mock

import pytest
import yaml

from admin import permission_preview, token_registry
from core import config_loader
from core.autonomy import store
from tests.test_admin_persistence_receipts import admin_client  # noqa: F401

TOOLS = "/settings/tools/enable-all-internal"
QUESTIONNAIRE = "/settings/onboarding"


@pytest.fixture
def review(admin_client, monkeypatch):
    file = config_loader.get_config_path()
    file.write_text(yaml.safe_dump({
        "scheduler": {"owner_id": "fixture"},
        "tools": {"get_time": {"enabled": False}, "read_xiaohongshu": {"enabled": False}},
        "tool_exposure": {"path_c": {"categories": ["info"], "exclude_tools": ["get_time"]}},
        "fs_access": {"backend_read": False, "external_read": False},
        "tool_loop": {"enabled": False},
    }), encoding="utf-8")
    config_loader.reload_config()
    selected = ["fixture_a"]
    monkeypatch.setattr("core.character_context.selected_character_id_or_none", lambda: selected[0])
    return admin_client, file, selected


def test_preview_is_read_only_and_the_same_at_both_entries(review):
    api, file, _ = review
    before = file.read_bytes()
    proposal = {"enable_all_internal_tools": True}
    first = api.post(TOOLS + "/preview").json()
    second = api.post(QUESTIONNAIRE + "/preview", json=proposal).json()
    for key in ["global", "routing", "role"]:
        assert first[key] == second[key]
    assert "get_time" in first["global"]["enabled"]
    assert first["global"]["paths"]["path_c"]["removed_exclusions"] == ["get_time"]
    assert "fs_access.backend_read" in first["global"]["gates"]
    assert "read_xiaohongshu" not in json.dumps(first)
    assert first["role"]["character"] == "fixture_a"
    assert first["role"]["tools"]
    proposal["confirmation"] = {"receipt": first["receipt"]}
    assert api.put(QUESTIONNAIRE, json=proposal).status_code == 409
    proposal["confirmation"] = {"receipt": second["receipt"]}
    proposal["user_display_name"] = "different"
    assert api.put(QUESTIONNAIRE, json=proposal).status_code == 409
    assert file.read_bytes() == before
    assert not store._path("fixture", "fixture_a").exists()


@pytest.mark.parametrize("case", ["target", "actor", "expired", "role_changed", "stale_config"])
def test_preview_denies_unconfirmed_changes(review, sandbox, monkeypatch, case):
    api, file, selected = review
    plan = api.post(TOOLS + "/preview").json()
    payload = {"receipt": plan["receipt"], "include_role": True}
    if case == "target":
        selected[0] = "fixture_b"
    elif case == "actor":
        other = token_registry.create_token("second", scopes=["admin"])
        api.headers["Authorization"] = "Bearer " + other
    elif case == "expired":
        monkeypatch.setattr(permission_preview, "_TTL", -1)
    elif case == "role_changed":
        initial = store.load("fixture", "fixture_a")["config"]
        initial["max_tools"] = 3
        assert store.replace_config("fixture", "fixture_a", initial)
    else:
        file.write_text(file.read_text(encoding="utf8") + "other_field: true\n", encoding="utf8")
    before = file.read_bytes()
    role = store.load("fixture", "fixture_a")
    assert api.post(TOOLS, json=payload).status_code == 409
    assert file.read_bytes() == before
    assert store.load("fixture", "fixture_a") == role
    assert not store._path("fixture", "fixture_b").exists()
    audit = sandbox.auth_audit_log().read_text(encoding="utf8")
    assert plan["receipt"] not in audit and "admin_preview_rejected" in audit


def test_damaged_role_never_replaced_with_defaults(review):
    api, file, _ = review
    role = store._path("fixture", "fixture_a")
    role.parent.mkdir(parents=True, exist_ok=True)
    role.write_bytes(b"not-json")
    before = file.read_bytes()
    assert api.post(TOOLS + "/preview").status_code == 409
    assert role.read_bytes() == b"not-json"
    assert file.read_bytes() == before


def test_partial_role_failure_is_not_success(review, monkeypatch, sandbox):
    api, file, _ = review
    plan = api.post(TOOLS + "/preview").json()
    failure = Mock(return_value=False)
    monkeypatch.setattr(store, "replace_config", failure)
    failed = api.post(TOOLS, json={"receipt": plan["receipt"], "include_role": True})
    assert failed.status_code == 503
    assert failed.headers["X-Presence-Config-Status"] == "saved-reload-failed"
    assert yaml.safe_load(file.read_bytes())["tool_loop"]["enabled"] is True
    failure.assert_called_once()
    audit = sandbox.auth_audit_log().read_text(encoding="utf8")
    assert "admin_global_tools_saved" in audit and "admin_role_tools_saved" not in audit


def test_unprivileged_review_denied(review):
    api, file, _ = review
    before = file.read_bytes()
    read = token_registry.create_token("reader", scopes=["memory.read"])
    for path in (TOOLS, QUESTIONNAIRE):
        response = api.post(path + "/preview", json={"enable_all_internal_tools": True},
                            headers={"Authorization": "Bearer " + read})
        assert response.status_code == 403 and "receipt" not in response.json()
    assert file.read_bytes() == before
