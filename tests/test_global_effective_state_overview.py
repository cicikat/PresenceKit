from core.character_session import CharacterSession
from admin_static_assets import assert_versioned_admin_asset
from pathlib import Path
from types import SimpleNamespace


def test_embedding_effective_state_requires_usable_key():
    from core.control_center.effective_state import _embedding_row
    cfg = {"embedding": {"provider_kind": "openai_compat", "base_url": "https://example.invalid", "model": "fixture", "dim": 2}}
    for key in (None, "YOUR_EMBEDDING_KEY", ""):
        cfg["embedding"]["api_key"] = key
        assert _embedding_row(cfg)["effective_value"] is False
    cfg["embedding"]["api_key"] = "fixture-key"
    assert _embedding_row(cfg)["effective_value"] is True
    cfg["embedding"]["provider_kind"] = "self_hosted"
    assert _embedding_row(cfg)["effective_value"] is False


def test_character_can_enable_tool_loop_when_global_default_is_off(monkeypatch):
    from core.control_center.effective_state import _tool_loop_row
    from core import tool_dispatcher
    from core.tool_runtime import runtime_ports

    monkeypatch.setattr(tool_dispatcher, "tool_loop_active", lambda uid: True)
    monkeypatch.setattr(
        runtime_ports,
        "_ports",
        runtime_ports.ToolRuntimePorts(loaded_tool_loop_override_reader=lambda: "on"),
    )
    row = _tool_loop_row({"tool_loop": {"enabled": False}}, "owner")
    assert row["configured_value"] is False
    assert row["effective_value"] is True
    assert row["override_source"] == "character_card"


def test_tool_loop_overview_does_not_infer_loaded_override_without_runtime(monkeypatch):
    from core.control_center.effective_state import _tool_loop_row
    from core import tool_dispatcher
    from core.tool_runtime import runtime_ports

    monkeypatch.setattr(tool_dispatcher, "tool_loop_active", lambda uid: False)
    monkeypatch.setattr(runtime_ports, "_ports", runtime_ports.ToolRuntimePorts())
    row = _tool_loop_row({"tool_loop": {"enabled": False}}, "owner")
    assert row["effective_value"] is False
    assert row["override_source"] == "config"
    assert row["blocking_reason"] == "tool_loop_disabled"


def test_routing_summary_is_safe_and_follows_global_after_reset(monkeypatch):
    from core import model_registry as registry

    monkeypatch.setattr(registry, "_get_preset_config", lambda: {
        "active_routing": "main", "routing_profiles": {"main": {"chat": "primary"}},
        "presets": {"primary": {"model": "example-model", "base_url": "https://example.invalid",
                                "api_key": "test-private-value"}},
    })
    monkeypatch.setattr(registry, "_char_model_routing", lambda char_id: None)
    monkeypatch.setattr(registry, "_resolve_preset_name", lambda *args, **kwargs: "primary")
    result = registry.resolve_routing_info("example")
    assert result["model_routing"] is None
    assert result["binding_source"] == "global"
    assert result["resolved_chat_model"] == "example-model"
    assert result["chat_configured"] is True
    assert "test-private-value" not in str(result)
    assert "example.invalid" not in str(result)


def test_routing_summary_allows_keyless_compatible_server_but_not_native_anthropic(monkeypatch):
    from core import model_registry as registry

    preset = {"model": "example", "base_url": "http://localhost:11434/v1"}
    monkeypatch.setattr(registry, "_get_preset_config", lambda: {"presets": {"local": preset}})
    monkeypatch.setattr(registry, "_char_model_routing", lambda _: None)
    monkeypatch.setattr(registry, "_resolve_preset_name", lambda *a, **kw: "local")
    assert registry.resolve_routing_info("example")["chat_configured"] is True
    preset["api_protocol"] = "anthropic_messages"
    assert registry.resolve_routing_info("example")["chat_configured"] is False
    preset["api_key"] = "test-key"
    assert registry.resolve_routing_info("example")["chat_configured"] is True
    preset["model"] = "YOUR_MODEL"
    assert registry.resolve_routing_info("example")["chat_configured"] is False


def test_global_effective_state_contract_covers_required_features(sandbox):
    from core.control_center.effective_state import build_global_effective_state

    payload = build_global_effective_state("owner", "char")
    assert payload["contract_version"] == "global-effective-state.v1"
    rows = {row["id"]: row for row in payload["features"]}
    assert {
        "tool_loop", "mcp", "self_capability", "autonomy", "scheduler",
        "channels", "model_routing", "embedding", "tts", "hardware_intiface",
    } <= set(rows)
    required = {
        "default_value", "configured_value", "effective_value", "override_source",
        "runtime_status", "blocking_reason", "restart_required", "edit_path",
    }
    assert all(required <= set(row) for row in rows.values())
    assert all(row["override_source"] in {
        "default", "config", "character_card", "user_grant", "agent_override", "runtime_gate",
    } for row in rows.values())
    assert rows["hardware_intiface"]["runtime_status"] == "dormant"
    assert rows["hardware_intiface"]["details"]["mcp"] is False
    assert rows["tool_loop"]["edit_page"] == "conversation-settings"
    assert rows["embedding"]["edit_page"] == "embedding-config"
    assert rows["tts"]["edit_page"] == "tts-config"
    assert rows["autonomy"]["edit_page"] == "autonomy-settings"


def test_control_center_endpoint_and_overview_use_the_contract():
    from admin.admin_server import app
    from admin_static_assets import read_admin_client_source, read_admin_page

    paths = {route.path for route in app.routes}
    assert "/admin/control-center/effective-state" in paths
    assert "/admin/effective-state" in paths
    source = read_admin_client_source()
    overview = read_admin_page("status")
    assert "loadOverview" in source
    assert "/admin/control-center/effective-state" in source
    assert 'id="overview-effective-state"' in overview


def test_overview_static_asset_version_is_explicit():
    index = (Path(__file__).parents[1] / "admin" / "static" / "index.html").read_text(encoding="utf-8")
    assert_versioned_admin_asset('js/overview.js', index)
