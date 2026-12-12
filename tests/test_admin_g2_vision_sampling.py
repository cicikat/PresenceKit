"""G2-08: mounted real settings endpoints, synthetic named image and chat presets."""
from types import SimpleNamespace

import pytest
import yaml

from core import config_loader, image_presets, llm_client, model_registry, vision_inspect
from tests.test_admin_mcp_and_routing_receipts import panel  # noqa: F401

IMAGE = "/image-presets/routes"
PARAMS = "/llm-params"


def _disk():
    return yaml.safe_load(config_loader.get_config_path().read_bytes())


def _replace(cfg):
    config_loader.get_config_path().write_text(yaml.safe_dump(cfg), encoding="utf-8")
    config_loader.reload_config()


@pytest.fixture
def editor(panel):
    cfg = _disk()
    cfg["image_presets"] = {
        "presets": {name: {"kind": "ocr" if name == "text" else "vision", "enabled": True,
                           "model": name, "provider": "openai", "api_protocol": "chat_completions",
                           "base_url": "https://fixture.invalid/v1"} for name in ("screen-a", "fast", "text")},
        "routes": {"screen": "screen-a", "chat_upload": "fast"},
    }
    cfg["model_presets"]["presets"]["alpha"]["params"] = {"temperature": 0, "top_p": 0, "max_tokens": 113}
    _replace(cfg)
    return panel


def test_artifact_override_then_return_to_inheritance(editor):
    assert image_presets.resolve_purpose("artifact_vision")["name"] == "screen-a"
    for value, expected in (("fast", "fast"), ("", "screen-a")):
        result = editor.put(IMAGE, json={"artifact_vision": value})
        assert result.status_code == 200
        stored = _disk()["image_presets"]["routes"]
        assert stored.get("artifact_vision") == (value or None)
        assert stored["screen"] == "screen-a" and stored["chat_upload"] == "fast"
        assert image_presets.resolve_purpose("artifact_vision")["name"] == expected
        assert vision_inspect.vision_route_ready()
        for snapshot in (result.json(), editor.get("/image-presets").json()):
            assert snapshot["routes"]["artifact_vision"] == expected
            view = next(row for row in snapshot["purposes"] if row["purpose"] == "artifact_vision")
            assert view["inherited"] == (not value)
    assert editor.put(IMAGE, json={"screen": "fast"}).status_code == 200
    assert image_presets.resolve_purpose("artifact_vision")["name"] == "fast"


@pytest.mark.parametrize("bad", [{"artifact_vision": "absent"}, {"artifact_vision": "text"},
                                 {"typo_vision": "fast"}, {"fallbacks": {"artifact_vision": "fast"}}])
def test_bad_vision_mapping_leaves_other_edits_uncommitted(editor, bad):
    before = _disk()
    result = editor.put(IMAGE, json={"screen": "fast", **bad})
    assert result.status_code == 422
    assert before == _disk()
    llm_client.reload_client.assert_not_awaited()


def test_screen_does_not_pin_inherited_inspection(editor):
    assert editor.put(IMAGE, json={"screen": "fast"}).status_code == 200
    assert "artifact_vision" not in _disk()["image_presets"]["routes"]
    assert image_presets.resolve_purpose("artifact_vision")["name"] == "fast"


def test_params_existing_zero_and_omitted_values_are_distinct(editor):
    seen = editor.get(PARAMS).json()
    assert seen["temperature"] == seen["top_p"] == 0
    assert seen["max_tokens"] == 113
    response = editor.put(PARAMS, json={"max_tokens": 100})
    assert response.status_code == 200
    assert response.json()["params"] == {"max_tokens": 100}
    target = _disk()["model_presets"]["presets"]["alpha"]
    assert target["params"] == {"temperature": 0, "top_p": 0, "max_tokens": 100}
    assert model_registry.resolve_params({}, target["params"], target["provider_kind"]) == target["params"]


def test_sampling_shows_actual_chat_separately_and_refuses_moved_target(editor, monkeypatch):
    char = SimpleNamespace(name="fixture", presence_ext={"model_routing": "default"})
    state = SimpleNamespace(character=char, current_character_id=lambda: "fixture")
    monkeypatch.setattr("core.pipeline_registry.get", lambda: SimpleNamespace(character_state=state))
    view = editor.get(PARAMS).json()
    assert (view["target_profile"], view["target_preset"]) == ("main", "alpha")
    assert (view["effective_profile"], view["effective_preset"]) == ("default", "beta")
    cfg = _disk()
    cfg["model_presets"]["active_routing"] = "default"
    _replace(cfg)
    result = editor.put(PARAMS, json={"target_profile": "main", "target_preset": "alpha", "top_p": 0.33})
    assert result.status_code == 409
    assert _disk() == cfg
    llm_client.reload_client.assert_not_awaited()


@pytest.mark.parametrize("field, value", [("temperature", 2.1), ("top_p", -0.01),
                                         ("max_tokens", 99), ("frequency_penalty", 2.01)])
def test_bad_sampling_value_rejected_before_write(editor, field, value):
    before = _disk()
    assert editor.put(PARAMS, json={field: value}).status_code == 422
    assert before == _disk()
    llm_client.reload_client.assert_not_awaited()


@pytest.mark.parametrize("url, body", [(IMAGE, {"screen": "fast"}), (PARAMS, {"temperature": 0.2})])
def test_reload_failure_keeps_precise_save_receipt(editor, url, body):
    llm_client.reload_client.side_effect = RuntimeError("offline")
    response = editor.put(url, json=body)
    assert response.status_code == 503
    assert response.headers.get("X-Presence-Config-Status") == "saved-reload-failed"
    if url == IMAGE:
        assert _disk()["image_presets"]["routes"]["screen"] == "fast"
    else:
        assert _disk()["model_presets"]["presets"]["alpha"]["params"]["temperature"] == 0.2
