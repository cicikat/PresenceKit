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
def review(admin_client, monkeypatch, sandbox):
    file = config_loader.get_config_path()
    file.write_text(yaml.safe_dump({
        "scheduler": {"owner_id": "fixture"},
        "tools": {"get_time": {"enabled": False}, "read_xiaohongshu": {"enabled": False}},
        "tool_exposure": {"path_c": {"categories": ["info"], "exclude_tools": ["get_time"]}},
        "fs_access": {"backend_read": False, "external_read": False},
        "tool_loop": {"enabled": False},
    }), encoding="utf-8")
    config_loader.reload_config()
    from core.asset_registry import reload_registry
    for cid in ("fixture_a", "fixture_b"):
        card = sandbox.character_card_write_path(cid)
        card.parent.mkdir(parents=True, exist_ok=True)
        card.write_text(json.dumps({"name": cid, "description": "fixture",
                                    "presence_ext": {"tool_categories_path_c": [],
                                                     "tool_tools_path_c": [],
                                                     "tool_exclude_path_c": ["weather", "get_time", "browser_automation"]}}),
                        encoding="utf-8")
    reload_registry()
    selected = ["fixture_a"]
    monkeypatch.setattr("core.character_context.selected_character_id_or_none", lambda: selected[0])
    return admin_client, file, selected


def test_preview_is_read_only_and_global_change_matches_onboarding(review):
    api, file, _ = review
    before = file.read_bytes()
    proposal = {"enable_all_internal_tools": True}
    first = api.post(TOOLS + "/preview", json={"mode": "global"}).json()
    second = api.post(QUESTIONNAIRE + "/preview", json=proposal).json()
    for key in ["global", "routing"]:
        assert first[key] == second[key]
    assert "get_time" in first["global"]["enabled"]
    assert first["global"]["paths"]["path_c"]["removed_exclusions"] == ["get_time"]
    assert "fs_access.backend_read" in first["global"]["gates"]
    assert "read_xiaohongshu" not in json.dumps(first)
    assert first["role"] == {"character": None, "tools": []}
    assert second["role"]["character"] == "fixture_a"
    assert second["role"]["tools"]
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
    plan = api.post(TOOLS + "/preview", json={"mode": "running"}).json()
    payload = {"receipt": plan["receipt"], "target": plan["target"]}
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
    assert api.post(TOOLS + "/preview", json={"mode": "running"}).status_code == 409
    assert role.read_bytes() == b"not-json"
    assert file.read_bytes() == before


def test_partial_role_failure_is_not_success(review, monkeypatch, sandbox):
    api, file, _ = review
    plan = api.post(TOOLS + "/preview", json={"mode": "running"}).json()
    failure = Mock(return_value=False)
    monkeypatch.setattr(store, "replace_config", failure)
    before = file.read_bytes()
    failed = api.post(TOOLS, json={"receipt": plan["receipt"], "target": plan["target"]})
    assert failed.status_code == 503
    assert "X-Presence-Config-Status" not in failed.headers
    assert before == file.read_bytes()
    assert yaml.safe_load(file.read_bytes())["tool_loop"]["enabled"] is False
    failure.assert_called_once()
    audit = sandbox.auth_audit_log().read_text(encoding="utf8")
    assert "admin_role_tools_failed" in audit
    assert "admin_global_tools_saved" not in audit and "admin_role_tools_saved" not in audit


def test_unprivileged_review_denied(review):
    api, file, _ = review
    before = file.read_bytes()
    read = token_registry.create_token("reader", scopes=["memory.read"])
    for path in (TOOLS, QUESTIONNAIRE):
        response = api.post(path + "/preview", json={"enable_all_internal_tools": True},
                            headers={"Authorization": "Bearer " + read})
        assert response.status_code == 403 and "receipt" not in response.json()
    assert file.read_bytes() == before

def test_inactive_editor_changes_only_its_own_chat_exposure_and_autonomy(review, sandbox):
    from core.tool_exposure import resolve
    from core.tool_runtime.policy import tool_enabled_for_character
    api, file, selected = review
    a, b = (sandbox.character_card_write_path(cid) for cid in ("fixture_a", "fixture_b"))
    original = file.read_bytes(), a.read_bytes(), b.read_bytes()
    untouched = resolve("path_c", char_id="fixture_a")
    target = {"mode": "character", "char_id": "fixture_b"}
    preview = api.post(TOOLS + "/preview", json=target)
    assert preview.status_code == 200, preview.text
    plan = preview.json()
    assert plan["global"] == {} and plan["role"]["character"] == "fixture_b"
    assert "weather" in plan["role"]["paths"]["path_c"]["added"]
    assert "get_time" not in plan["role"]["tools"]
    assert not store._path("fixture", "fixture_b").exists()
    assert original == (file.read_bytes(), a.read_bytes(), b.read_bytes())
    payload = {"target": target, "receipt": plan["receipt"]}
    assert api.post(TOOLS, json={**payload, "include_role": True}).status_code == 409
    assert api.post(TOOLS, json={**payload, "target": {"mode": "global"}}).status_code == 409
    assert api.post(TOOLS, json={**payload, "target": {"mode": "running"}}).status_code == 409
    assert api.post(TOOLS, json={**payload, "target": {**target, "char_id": "fixture_a"}}).status_code == 409
    saved = api.post(TOOLS, json=payload)
    assert saved.status_code == 200, saved.text
    assert not store._path("fixture", "fixture_a").exists()
    assert (file.read_bytes(), a.read_bytes()) == original[:2]
    assert selected[0] == "fixture_a"
    assert resolve("path_c", char_id="fixture_a") == untouched
    exposure = resolve("path_c", char_id="fixture_b")
    assert "weather" in exposure.tools and "info" in exposure.categories
    assert "weather" not in exposure.exclude_tools
    assert "browser_automation" in exposure.exclude_tools
    assert "get_time" in exposure.exclude_tools and not tool_enabled_for_character("get_time", "fixture_b")
    assert not {"read_xiaohongshu", "browser_automation", "exit_yandere"} & set(exposure.tools)
    assert "weather" in store.load("fixture", "fixture_b")["config"]["tools"]
    assert api.post(TOOLS, json=payload).status_code == 409


def test_missing_invalid_or_stale_target_never_writes(review, sandbox):
    api, file, selected = review
    snapshot = file.read_bytes()
    for target in (None, {}, {"mode": "character"}, {"mode": "global", "char_id": "fixture_a"},
                   {"mode": "running", "char_id": "fixture_b"}, {"mode": "character", "char_id": "../other"},
                   {"mode": "character", "char_id": "nonexistent"}):
        assert api.post(TOOLS + "/preview", json=target).status_code in {422, 409}
    selected[0] = None
    assert api.post(TOOLS + "/preview", json={"mode": "running"}).status_code == 409
    target = {"mode": "character", "char_id": "fixture_b"}
    plan = api.post(TOOLS + "/preview", json=target).json()
    card = sandbox.character_card_write_path("fixture_b")
    card.write_text(json.dumps({"name": "other editor"}), encoding="utf8")
    assert api.post(TOOLS, json={"receipt": plan["receipt"], "target": target}).status_code == 409
    assert json.loads(card.read_bytes()) == {"name": "other editor"}
    assert not store._path("fixture", "fixture_b").exists()
    assert file.read_bytes() == snapshot


def test_explicit_global_never_changes_any_role(review, sandbox):
    api, file, _ = review
    roles = ("fixture_a", "fixture_b")
    original = [sandbox.character_card_write_path(c).read_bytes() for c in roles]
    before = file.read_bytes()
    plan = api.post(TOOLS + "/preview", json={"mode": "global"}).json()
    payload = {"target": plan["target"], "receipt": plan["receipt"]}
    assert api.post(TOOLS, json={**payload, "include_role": True}).status_code == 409
    assert api.post(TOOLS, json={"receipt": plan["receipt"]}).status_code == 422
    assert file.read_bytes() == before
    assert api.post(TOOLS, json=payload).status_code == 200
    assert yaml.safe_load(file.read_bytes())["tool_loop"]["enabled"] is True
    assert not any(store._path("fixture", c).exists() for c in roles)
    assert [sandbox.character_card_write_path(c).read_bytes() for c in roles] == original


def test_onboarding_keeps_legacy_combined_explicit_confirmation_and_partial_failure(review, monkeypatch):
    api, file, _ = review
    proposal = {"enable_all_internal_tools": True}
    plan = api.post(QUESTIONNAIRE + "/preview", json=proposal).json()
    monkeypatch.setattr(store, "replace_config", Mock(return_value=False))
    proposal["confirmation"] = {"receipt": plan["receipt"], "include_role": True}
    failed = api.put(QUESTIONNAIRE, json=proposal)
    assert failed.status_code == 503
    assert failed.headers["X-Presence-Config-Status"] == "saved-reload-failed"
    assert yaml.safe_load(file.read_bytes())["tool_loop"]["enabled"] is True


@pytest.mark.parametrize("suffix", [".txt", ".md"])
def test_non_json_character_never_shadowed_or_written(review, sandbox, suffix):
    from core.asset_registry import reload_registry
    from core.character_loader import load
    api, file, selected = review
    selected[0] = "plain"
    canonical = sandbox.character_card_write_path("plain")
    source = canonical.with_suffix(suffix)
    source.write_text("我从远方来。", encoding="utf8")
    registry = reload_registry()
    original = source.read_bytes(), file.read_bytes(), load("plain")
    assert registry.resolve("plain", "character").path() == source
    for target in ({"mode": "running"}, {"mode": "character", "char_id": "plain"}):
        result = api.post(TOOLS + "/preview", json=target)
        assert result.status_code == 409 and "JSON" in result.text and "receipt" not in result.json()
        assert api.post(TOOLS, json={"target": target, "receipt": "invalid"}).status_code == 409
    assert not canonical.exists() and not store._path("fixture", "plain").exists()
    assert reload_registry().resolve("plain", "character").path() == source
    assert (source.read_bytes(), file.read_bytes(), load("plain")) == original
