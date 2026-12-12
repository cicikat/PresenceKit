"""G2-09: real admin projection and real failover; only the provider is synthetic."""
from types import SimpleNamespace

import pytest
import yaml

from core import config_loader, llm_failover, model_registry
from tests.test_admin_mcp_and_routing_receipts import panel  # noqa: F401
from tests.test_llm_failover import _mc, _ok, _timeout


@pytest.fixture
def routes(panel, monkeypatch):
    path = config_loader.get_config_path()
    cfg = yaml.safe_load(path.read_bytes())
    cfg["model_presets"] = {
        "presets": {name: {"model": name, "provider_kind": "openai"} for name in
                    ("shared", "global-worker", "global-backup", "role-worker", "role-backup", "personal")},
        "active_routing": "common", "default_preset": "shared",
        "routing_profiles": {
            "common": {"chat": "shared", "sandbox_worker": "global-worker"},
            "custom": {"chat": "personal", "sandbox_worker": "role-worker"},
        },
        "fallback_routes": {
            "common": {"sandbox_worker": "global-backup"},
            "custom": {"sandbox_worker": "role-backup", "chat": "role-backup"},
        },
    }
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    config_loader.reload_config()
    fake = SimpleNamespace(name="fixture", presence_ext={"model_routing": "custom"})
    state = SimpleNamespace(character=fake, current_character_id=lambda: "fixture")
    monkeypatch.setattr("core.pipeline_registry.get", lambda: SimpleNamespace(character_state=state))
    monkeypatch.setattr("core.character_loader.load", lambda *args, **kwargs: fake)
    monkeypatch.setattr(model_registry, "_model_clients", {})
    monkeypatch.setattr(model_registry, "_build_model_client", lambda name, **kwargs: _mc(name))
    monkeypatch.setattr("core.api_call_log.append", lambda **row: None)
    llm_failover.clear_breakers()
    llm_failover.reset_shutdown()
    try:
        yield panel
    finally:
        llm_failover.clear_breakers()


@pytest.mark.asyncio
@pytest.mark.parametrize("char_id", [None, "fixture"])
@pytest.mark.parametrize("category, primary, backup, profile", [
    ("sandbox_worker", "global-worker", "global-backup", "common"),
    ("chat", "personal", "role-backup", "custom"),
])
async def test_primary_and_failed_over_paths_follow_the_same_scope(
        routes, monkeypatch, char_id, category, primary, backup, profile):
    attempts = []

    async def invoke(client, messages, **kwargs):
        attempts.append(client.name)
        if len(attempts) == 1:
            raise _timeout()
        return _ok("fixture")

    monkeypatch.setattr("core.llm_protocol.create", invoke)
    outcome = await llm_failover.execute_create(
        call_category=category, char_id=char_id, caller="g2-09",
        prepare=lambda mc: llm_failover.PreparedAttempt(messages=[{"role": "user", "content": "fixture"}]),
    )
    assert outcome.ok
    assert attempts == [primary, backup]
    info = model_registry.resolve_category_info(category, char_id=char_id)
    assert (info["effective_profile"], info["effective_preset"], info["fallback_preset"]) == (
        profile, primary, backup,
    )


@pytest.mark.parametrize("endpoint", ["/model-presets", "/model-presets/routing-profiles"])
def test_sandbox_profile_preview_is_global_even_under_character_override(routes, endpoint):
    response = routes.get(endpoint)
    assert response.status_code == 200
    data = response.json()
    table = data["routing_effective"] if endpoint == "/model-presets" else {
        row["name"]: row["effective"] for row in data["profiles"]
    }
    for name in ("common", "custom"):
        seen = table[name]["sandbox_worker"]
        assert (seen["effective_profile"], seen["effective_preset"], seen["fallback_preset"]) == (
            "common", "global-worker", "global-backup",
        )


@pytest.mark.parametrize("choice, source, expected", [
    ({}, "default_preset", "shared"),
    ({"summary": "personal"}, "summary_fallback", "personal"),
    ({"summary": "personal", "invariants_relation": "role-worker"}, "category", "role-worker"),
])
def test_missing_relation_and_summary_preview_matches_actual_model(routes, choice, source, expected):
    if choice:
        response = routes.put("/model-presets/routing-profiles/custom", json=choice)
        assert response.status_code == 200
    current = model_registry.get_model_client("invariants_relation", char_id="fixture")
    info = routes.get("/model-presets").json()["routing_effective"]["custom"]["invariants_relation"]
    assert current.name == expected
    assert (info["effective_preset"], info["source"]) == (current.name, source)


def test_explicit_model_and_disabled_private_workers_remain_bounded(routes):
    explicit = model_registry.get_model_client("sandbox_worker", preset_name="personal")
    assert explicit.name == "personal"
    assert llm_failover.resolve_fallback_client(
        "sandbox_worker", char_id="fixture", primary=explicit, explicit_preset=True,
    ) == (None, "explicit_preset")
    for category in ("role_helper", "tool_executor"):
        with pytest.raises(ValueError, match="route_unconfigured"):
            model_registry.get_model_client(category, char_id="fixture")
        info = model_registry.resolve_category_info(category, char_id="fixture")
        assert info["source"] == "off" and not info["effective_preset"] and not info["fallback_preset"]


@pytest.mark.asyncio
async def test_missing_global_backup_does_not_try_any_character_model(routes, monkeypatch):
    path = config_loader.get_config_path()
    cfg = yaml.safe_load(path.read_bytes())
    del cfg["model_presets"]["fallback_routes"]["common"]
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    config_loader.reload_config()
    attempts = []

    async def invoke(client, messages, **kwargs):
        attempts.append(client.name)
        raise _timeout()

    monkeypatch.setattr("core.llm_protocol.create", invoke)
    outcome = await llm_failover.execute_create(
        call_category="sandbox_worker", char_id="fixture", caller="g2-09",
        prepare=lambda mc: llm_failover.PreparedAttempt(messages=[{"role": "user", "content": "fixture"}]),
    )
    assert not outcome.ok and attempts == ["global-worker"]
    preview = model_registry.resolve_category_info("sandbox_worker", profile_name="custom")
    assert preview["fallback_source"] == "off" and not preview["fallback_preset"]


@pytest.mark.parametrize("with_chat", [True, False])
def test_relation_without_default_uses_chat_then_first(routes, with_chat):
    path = config_loader.get_config_path()
    cfg = yaml.safe_load(path.read_bytes())
    mp = cfg["model_presets"]
    del mp["default_preset"]
    if not with_chat:
        del mp["routing_profiles"]["custom"]["chat"]
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    config_loader.reload_config()
    expected = "personal" if with_chat else next(iter(mp["presets"]))
    info = model_registry.resolve_category_info("invariants_relation", char_id="fixture")
    actual = model_registry.get_model_client("invariants_relation", char_id="fixture")
    assert info["effective_preset"] == actual.name == expected
    assert info["source"] == ("chat_fallback" if with_chat else "first_preset")
