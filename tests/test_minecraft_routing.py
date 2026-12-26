from core import model_registry as registry


def test_reaction_route_resolution_and_effective_view_share_fallback(monkeypatch):
    config = {"presets": {"main": {"model": "main"}, "small": {"model": "small"}, "fast": {"model": "fast"}},
              "routing_profiles": {"default": {"chat": "main", "sensor_judge": "small"}},
              "active_routing": "default", "default_preset": "main"}
    monkeypatch.setattr(registry, "_get_preset_config", lambda: config)
    monkeypatch.setattr(registry, "_active_char_model_routing", lambda: None)
    monkeypatch.setattr(registry, "_char_model_routing", lambda _: None)
    assert registry._resolve_preset_name("minecraft_reaction") == "small"
    assert registry.resolve_category_info("minecraft_reaction")["source"] == "sensor_fallback"
    config["routing_profiles"]["default"]["minecraft_reaction"] = "fast"
    assert registry._resolve_preset_name("minecraft_reaction") == "fast"
    assert registry.resolve_category_info("minecraft_reaction")["effective_preset"] == "fast"
    captured = []
    monkeypatch.setattr(registry, "_model_clients", {})
    monkeypatch.setattr(registry, "_build_model_client", lambda name, request_policy: captured.append((name,request_policy)) or object())
    registry.get_model_client("minecraft_reaction")
    assert captured == [("fast", {"timeout_s": 3, "max_retries": 0})]


def test_save_minecraft_switch_budget_and_preset_together(monkeypatch):
    """Saving a preset must not drop the checkbox or close the game for invalid input."""
    from copy import deepcopy
    from unittest.mock import AsyncMock
    from types import SimpleNamespace
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from admin import auth
    from admin.routers import minecraft
    from core import config_loader, llm_client
    from core.activity import minecraft_routing

    config = {"minecraft": {"reaction_enabled": False}, "model_presets": {
        "routing_profiles": {"default": {"chat": "main"}}, "presets": {"small": {}}}}
    close = AsyncMock()
    monkeypatch.setattr(minecraft, "get_service", lambda: SimpleNamespace(close=close))
    monkeypatch.setattr(minecraft, "get_config", lambda: config)
    monkeypatch.setattr(minecraft, "read_config_file", lambda path: deepcopy(config))
    monkeypatch.setattr(minecraft, "write_config_file", lambda path, full: config.update(full))
    monkeypatch.setattr(minecraft, "view", lambda: {"configured": config["minecraft"]})
    monkeypatch.setattr(minecraft_routing, "route_view", lambda: {"profile": "default"})
    monkeypatch.setattr(config_loader, "reload_config", lambda: None)
    monkeypatch.setattr(llm_client, "reload_client", AsyncMock())
    monkeypatch.setattr(auth, "resolve_token", lambda raw: auth.TokenInfo("fixture", frozenset({raw}), None))
    app = FastAPI()
    app.include_router(minecraft.control_router)
    url = "/settings/minecraft"
    body = {"allow_survival": True, "reaction_enabled": True, "reaction_calls_per_session": 50, "model_cooldown_seconds": 3, "allow_chest": True,
            "reaction_route": {"profile": "default", "preset": "small"}}
    with TestClient(app, headers={"Authorization": "Bearer admin"}) as client:
        # A string value cannot implicitly grant autonomous terrain changes.
        assert client.put(url, json=dict(body, allow_survival="true")).status_code == 422
        invalid = dict(body, reaction_route={"profile": "default", "preset": "missing"})
        assert client.put(url, json=invalid).status_code == 422
        assert client.put(url, json=dict(body, model_cooldown_seconds=2)).status_code == 422
        assert not config["minecraft"]["reaction_enabled"] and not close.called
        assert client.put(url, json=body).status_code == 200
        saved = client.get(url).json()["configured"]
        assert saved["allow_survival"] and not saved["allow_defend"]
        assert saved["model_cooldown_seconds"] == 3 and saved["allow_chest"] is True
        assert saved["reaction_enabled"] and saved["reaction_calls_per_session"] == 50
        assert "reaction_route" not in saved
        assert config["model_presets"]["routing_profiles"]["default"] == {"chat": "main", "minecraft_reaction": "small"}
        assert close.called
