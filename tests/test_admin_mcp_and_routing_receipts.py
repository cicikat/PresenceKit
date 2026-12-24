"""P0-07: in-process admin requests, synthetic config and an offline two-tool server."""
import json
import secrets
from unittest.mock import AsyncMock

import pytest
import yaml
from fastapi.testclient import TestClient

from admin import auth, config_control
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


@pytest.fixture
def cards(panel, sandbox, monkeypatch):
    from core import asset_registry, pipeline_registry
    from core.asset_registry import AssetEntry, AssetRegistry

    registry = AssetRegistry.__new__(AssetRegistry)
    registry._by_id_kind = {}
    files = {}
    for name, profile in (("iris", "main"), ("fern", "main"), ("sage", "default")):
        path = sandbox.character_card_write_path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "name": name,
            "description": "fixture",
            "presence_ext": {"model_routing": profile, "fixture": name},
        }), encoding="utf-8")
        files[name] = path
        registry._by_id_kind[(name, "character")] = AssetEntry(
            id=name, label=name, filename=path.name, kind="character", hidden=False, source_path=path,
        )
    monkeypatch.setattr(asset_registry, "get_registry", lambda: registry)
    monkeypatch.setattr(asset_registry, "reload_registry", lambda: registry)
    monkeypatch.setattr(pipeline_registry, "get", lambda: None)
    return files


def _snapshot(cards):
    return (_disk()["model_presets"],
            {name: json.loads(path.read_bytes()) for name, path in cards.items()})


def _apply(panel, operation):
    if operation == "rename":
        return panel.post(PROFILES + "main/rename", json={"new_name": "later"})
    return panel.delete(PROFILES + "main")


@pytest.mark.parametrize("operation", ["rename", "delete"])
def test_routing_commit_preserves_unrelated_bindings(panel, cards, operation):
    from core.model_registry import resolve_routing_info

    original = _snapshot(cards)
    response = _apply(panel, operation)
    assert response.status_code == 200
    assert set(response.json()["rewritten_character_cards"]) == {"iris", "fern"}
    cfg, current = _snapshot(cards)
    assert "main" not in cfg["routing_profiles"] and "main" not in cfg.get("fallback_routes", {})
    assert current["sage"] == original[1]["sage"]
    next_profile = "later" if operation == "rename" else "default"
    assert cfg["active_routing"] == next_profile
    assert config_loader.get_config()["model_presets"] == cfg
    if operation == "rename":
        assert cfg["fallback_routes"]["later"] == {"chat": "beta"}
    for name in ("iris", "fern"):
        assert current[name]["presence_ext"].get("model_routing") == ("later" if operation == "rename" else None)
        assert current[name]["presence_ext"]["fixture"] == name
        view = resolve_routing_info(name)
        assert view["effective_profile"] == next_profile
        assert view["resolved_chat_preset"] == ("alpha" if operation == "rename" else "beta")


@pytest.mark.parametrize("operation", ["rename", "delete"])
@pytest.mark.parametrize("fault", ["second_card", "config"])
def test_routing_failed_commit_leaves_original_consistent(panel, cards, operation, fault, monkeypatch):
    from core import llm_client

    before = _snapshot(cards)
    failures = []

    def config_rejected(*_args, **_kwargs):
        failures.append("config")
        return False

    from admin import routing_changes
    writer = routing_changes.safe_write_bytes

    def reject_second(path, *args, **kwargs):
        if path == cards["fern"] and not failures:
            failures.append("second_card")
            raise OSError("synthetic write failure")
        return writer(path, *args, **kwargs)

    if fault == "config":
        monkeypatch.setattr(config_control, "safe_write_text", config_rejected)
    else:
        monkeypatch.setattr(routing_changes, "safe_write_bytes", reject_second)
    response = _apply(panel, operation)
    assert failures == [fault], "the intended fault point was not reached"
    after = _snapshot(cards)
    changed = [name for name in cards if before[1][name] != after[1][name]]
    assert (response.status_code >= 400, before[0] == after[0], changed) == (True, True, [])
    assert config_loader.get_config()["model_presets"] == before[0]
    llm_client.reload_client.assert_not_awaited()


def test_routing_invalid_update_by_itself_preserves_old_state(panel, cards):
    before = _snapshot(cards)
    response = panel.put(PROFILES + "main", json={"chat": "missing"})
    assert response.status_code == 422
    assert _snapshot(cards) == before


@pytest.mark.parametrize("action", ["apply_mcp", "rename"])
def test_persisted_runtime_failure_is_not_an_unconfirmed_write(panel, cards, monkeypatch, action):
    from core import llm_client, mcp_client

    failure = AsyncMock(side_effect=RuntimeError("synthetic consumer unavailable"))
    if action == "apply_mcp":
        monkeypatch.setattr(mcp_client, "reload_server_from_config", failure)
        response = panel.patch(SERVER, json={"active_tool_preset": "second"})
        saved = _disk()["mcp_servers"]["servers"][0]
        assert saved["active_tool_preset"] == "second" and saved["tool_policy"]["lookup"] == GUARD
    else:
        monkeypatch.setattr(llm_client, "reload_client", failure)
        response = _apply(panel, "rename")
        cfg, current = _snapshot(cards)
        assert cfg["active_routing"] == "later"
        assert all(current[n]["presence_ext"]["model_routing"] == "later" for n in ("iris", "fern"))
    failure.assert_awaited_once()
    assert response.status_code == 503
    assert response.headers.get("X-Presence-Config-Status") == "saved-reload-failed"
    assert "synthetic consumer" not in response.text


def test_routing_reload_reports_unavailable_active_character(panel, cards, monkeypatch):
    """A broken live pipeline must not look like a successful standalone save."""
    from core import pipeline_registry

    def unavailable():
        raise RuntimeError("synthetic unavailable character")

    monkeypatch.setattr(pipeline_registry, "get", unavailable)
    response = _apply(panel, "rename")
    assert response.status_code == 503
    assert response.headers["X-Presence-Config-Status"] == "saved-reload-failed"
    assert "synthetic unavailable" not in response.text
    assert _snapshot(cards)[0]["active_routing"] == "later"


def test_mcp_edit_does_not_complete_a_pending_grant(panel):
    settings = _disk()
    cfg = settings["mcp_servers"]["servers"][0]
    cfg["tool_policy"] = {}
    config_loader.get_config_path().write_text(yaml.safe_dump(settings), encoding="utf-8")
    config_loader.reload_config()
    current = panel.get(MCP).json()["servers"][0]
    assert not current["active_tool_preset"] and not any(t["authorized"] for t in current["tool_states"])
    for change in ({"tool_presets": PRESETS[:1]}, {"active_tool_preset": ""}):
        response = panel.patch(SERVER, json=change)
        assert response.status_code == 200
        assert not any(t["authorized"] for t in response.json()["server"]["tool_states"])
        assert not _disk()["mcp_servers"]["servers"][0].get("tool_policy")


def test_mcp_switching_temporary_subset_does_not_remove_user_confirmation(panel):
    change = {
        "tool_presets": PRESETS + [{"name": "other", "tools": ["notes"]}],
        "active_tool_preset": "other",
    }
    response = panel.patch(SERVER, json=change)
    assert response.status_code == 200
    view = response.json()["server"]
    assert {t["name"] for t in view["tool_states"] if t["authorized"]} == {"notes"}
    response = panel.patch(SERVER, json={"active_tool_preset": "first"})
    assert response.status_code == 200
    assert response.json()["server"]["tool_policy"]["lookup"] == GUARD


def test_mcp_legacy_empty_list_is_not_an_empty_grant(panel):
    settings = _disk()
    settings["mcp_servers"]["require_local_policy"] = False
    settings["mcp_servers"]["servers"][0]["tool_presets"].append({"name": "none", "tools": []})
    path = config_loader.get_config_path()
    path.write_text(yaml.safe_dump(settings), encoding="utf-8")
    config_loader.reload_config()
    before = path.read_bytes()
    assert panel.patch(SERVER, json={"active_tool_preset": "none"}).status_code == 422
    assert path.read_bytes() == before


def test_mcp_stale_preview_does_not_overwrite_a_more_recent_choice(panel):
    before = panel.get(MCP).json()["servers"][0]
    assert panel.patch(SERVER, json={
        "active_tool_preset": "second", "preset_revision": before["preset_revision"],
    }).status_code == 200
    selected = config_loader.get_config_path().read_bytes()
    stale = panel.patch(SERVER, json={
        "tool_presets": PRESETS[:1], "preset_revision": before["preset_revision"],
    })
    assert stale.status_code == 409
    assert config_loader.get_config_path().read_bytes() == selected


@pytest.mark.parametrize("changes", [
    {"chat": "alpha", "fallback": {"chat": "alpha"}},
    {"chat": "missing"},
    {"fallback": {"tool_executor": "beta"}},
])
def test_combined_route_edit_validates_before_commit(panel, cards, changes):
    from core import llm_client

    before = _snapshot(cards)
    response = panel.post(PROFILES + "main/rename", json={"new_name": "later", "changes": changes})
    assert response.status_code == 422
    assert _snapshot(cards) == before
    llm_client.reload_client.assert_not_awaited()


def test_combined_route_edit_uses_one_commit_and_one_reload(panel, cards, monkeypatch):
    from core import llm_client, model_registry

    original = config_control.safe_write_text
    targets = []

    def count_write(path, text):
        targets.append(path)
        return original(path, text)

    monkeypatch.setattr(config_control, "safe_write_text", count_write)
    response = panel.post(PROFILES + "main/rename", json={
        "new_name": "later", "changes": {"chat": "beta", "fallback": {"chat": "alpha"}},
    })
    assert response.status_code == 200
    assert targets == [config_loader.get_config_path()]
    llm_client.reload_client.assert_awaited_once()
    mp, current = _snapshot(cards)
    assert mp["fallback_routes"] == {"later": {"chat": "alpha"}}
    assert mp["active_routing"] == "later" and "main" not in mp["routing_profiles"]
    for name in ("iris", "fern"):
        assert current[name]["presence_ext"]["model_routing"] == "later"
        assert model_registry.resolve_routing_info(name)["resolved_chat_preset"] == "beta"


def test_delete_impact_tracks_destination_and_rejects_changed_bindings(panel, cards):
    before = _snapshot(cards)
    preview = panel.get(PROFILES + "main/impact")
    assert preview.status_code == 200
    view = preview.json()
    assert view["next_active"] == "default" and view["characters"] == ["fern", "iris"]
    assert _snapshot(cards) == before
    changed = before[1]["fern"]
    changed["presence_ext"]["model_routing"] = "default"
    cards["fern"].write_text(json.dumps(changed), encoding="utf-8")
    current = _snapshot(cards)
    response = panel.delete(PROFILES + "main", params={"revision": view["revision"]})
    assert response.status_code == 409
    assert _snapshot(cards) == current


@pytest.mark.parametrize("case", ["invalid", "write_failure", "reload_failure", "ok"])
def test_model_preset_form_changes_and_references_have_one_receipt(panel, monkeypatch, case):
    from core import llm_client

    path = config_loader.get_config_path()
    cfg = _disk()
    mp = cfg["model_presets"]
    mp["default_preset"] = "beta"
    token = secrets.token_hex(16)
    mp["presets"]["beta"]["api_key"] = token
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    config_loader.reload_config()
    before = path.read_bytes()
    original = config_control.safe_write_text
    writes = []

    def save(dest, text):
        writes.append(dest)
        return case != "write_failure" and original(dest, text)

    monkeypatch.setattr(config_control, "safe_write_text", save)
    if case == "reload_failure":
        llm_client.reload_client.side_effect = RuntimeError("synthetic consumer unavailable")
    changes = {"model": "next-model"}
    if case == "invalid":
        changes.update(api_protocol="responses", force_stream=True)
    response = panel.post("/model-presets/presets/beta/rename", json={
        "new_name": "next", "changes": changes,
    })
    assert token not in response.text
    assert writes == ([] if case == "invalid" else [path])
    if case in {"invalid", "write_failure"}:
        assert response.status_code == (422 if case == "invalid" else 500)
        assert "X-Presence-Config-Status" not in response.headers
        assert path.read_bytes() == before
        llm_client.reload_client.assert_not_awaited()
        return
    llm_client.reload_client.assert_awaited_once()
    if case == "reload_failure":
        assert response.status_code == 503
        assert response.headers.get("X-Presence-Config-Status") == "saved-reload-failed"
    else:
        assert response.status_code == 200
        assert response.json()["preset"]["model"] == "next-model"
    for model_block in (_disk()["model_presets"], config_loader.get_config()["model_presets"]):
        assert model_block["default_preset"] == "next"
        assert "beta" not in model_block["presets"]
        assert model_block["presets"]["next"]["model"] == "next-model"
        assert model_block["presets"]["next"]["api_key"] == token
        assert model_block["routing_profiles"]["default"]["chat"] == "next"
        assert model_block["fallback_routes"]["main"]["chat"] == "next"


@pytest.mark.parametrize("unverified", [False, True])
def test_route_post_replace_readback_error_does_not_undo_only_the_cards(panel, cards, monkeypatch, unverified):
    from core import llm_client

    real_write = config_control.safe_write_text
    real_read = config_control._load_mapping
    calls = []

    def write(path, text):
        result = real_write(path, text)
        calls.append("wrote")
        return result

    def read(path):
        if calls == ["wrote"]:
            calls.append("interrupted-verification")
            raise OSError("synthetic readback problem")
        if unverified and calls:
            raise OSError("synthetic readback still unavailable")
        return real_read(path)

    monkeypatch.setattr(config_control, "safe_write_text", write)
    monkeypatch.setattr(config_control, "_load_mapping", read)
    response = _apply(panel, "rename")
    assert calls == ["wrote", "interrupted-verification"]
    mp, changed = _snapshot(cards)
    assert mp["active_routing"] == "later"
    assert {changed[k]["presence_ext"]["model_routing"] for k in ("fern", "iris")} == {"later"}
    assert response.status_code == 503
    if unverified:
        assert "X-Presence-Config-Status" not in response.headers
        assert "无法确认" in response.json()["detail"]
    else:
        assert response.headers.get("X-Presence-Config-Status") == "saved-reload-failed"
    llm_client.reload_client.assert_not_awaited()
