"""G2/10: mounted admin + temporary YAML and cards. No audio/network."""
from unittest.mock import AsyncMock

import pytest
import yaml

from tests.test_admin_p0_04_editor import A, B, editor  # noqa: F401

CONFIG = "/tts-config"
PLAY = "/tts/synthesize"
ASSET = f"/character/{A}/asset-bindings"
AUTO = "/settings/tts-auto-play"
BAR = "/settings/tts-desktop"


@pytest.fixture
def voice(editor, monkeypatch):
    from core import config_loader
    from core.output import voice_adapter as adapter

    cfg = editor.read()
    cfg["tts"] = {
        "enabled": True, "desktop_enabled": True, "auto_play": {"desktop_pet": False},
        "ref_audio": "global.wav", "api_url": "https://test.invalid",
        "presets": {"card": {"enabled": True, "ref_audio": "card.wav", "speed": 1.25},
                    "quiet": {"enabled": False, "ref_audio": "quiet.wav"}},
    }
    config_loader.get_config_path().write_text(yaml.safe_dump(cfg), encoding="utf-8")
    config_loader.reload_config()
    editor.mock = AsyncMock(return_value=b"fixture")
    monkeypatch.setattr(adapter, "synthesize", editor.mock)
    editor.resolved = lambda char: adapter.get_provider_config(adapter.resolve_tts_config(char))[1]
    assert editor.client.patch(ASSET, json={"tts_preset": "card"}).status_code == 200
    assert editor.resolved(A)["ref_audio"] == "card.wav"
    return editor


def test_total_off_beats_card_preview_and_queue(voice):
    from core.output.voice_adapter import resolve_tts_config
    client = voice.client
    assert client.put(CONFIG, json={"enabled": False}).is_success
    assert resolve_tts_config(A)["enabled"] is False
    assert client.post(CONFIG + "/test", json={"char_id": A}).status_code == 409
    assert client.post(PLAY, json={"text": "fixture"}).status_code == 409
    result = client.get(CONFIG, params={"char_id": A}).json()
    decision = result["voice_decision"]
    assert decision["configured_enabled"] and not decision["available"]
    assert decision["blocked_by"] == "global_off"
    voice.mock.assert_not_awaited()


@pytest.mark.parametrize("scene", ["mobile", "chat"])
def test_bound_session_wins_and_cannot_be_overridden(voice, scene):
    from core.session_scope import create_session
    session = create_session(token_label="fixture", char_id=A)
    headers = {"X-Presence-Session": session.session_id}
    voice.activate(B)
    body = {"text": "fixture", "scene": scene}
    assert voice.client.post(PLAY, headers=headers, json=body).is_success
    assert voice.mock.await_args.kwargs["char_id"] == A
    assert voice.client.post(PLAY, headers=headers, json=dict(body, char_id=B)).is_client_error
    assert voice.client.post(PLAY, headers={"X-Presence-Session": "invalid"}, json=body).is_client_error
    assert voice.mock.await_count == 1


def test_unbound_active_no_role_and_switch_during_synthesis(voice, monkeypatch):
    from core import character_context
    body = {"text": "fixture", "scene": "mobile"}
    assert voice.client.post(PLAY, json=body).is_success
    assert voice.mock.await_args.kwargs["char_id"] == A

    async def switch(*args, **kwargs):
        voice.activate(B)
        return b"stale"

    voice.mock.side_effect = switch
    response = voice.client.post(PLAY, json=body)
    assert response.status_code == 409 and "audio_b64" not in response.json()
    voice.mock.side_effect = None
    assert voice.client.post(PLAY, json=body).is_success
    assert voice.mock.await_args.kwargs["char_id"] == B
    monkeypatch.setattr(character_context, "configured_character_id", lambda: "")
    assert voice.client.post(PLAY, json=body).is_success
    assert not voice.mock.await_args.kwargs["char_id"]


async def test_role_off_reaches_real_queue_and_client(voice):
    from channels.mobile import MobileChannel
    assert voice.client.put(CONFIG, json={"char_id": A, "enabled": False}).is_success
    channel = MobileChannel()
    for char in (A, B):
        await channel._write_to_queue("fixture", "test", char_id=char)
    assert [item["voice_available"] for item in channel._load_queue()] == [False, True]
    assert voice.client.post(PLAY, json={"text": "fixture"}).status_code == 409
    assert voice.client.post(CONFIG + "/test", json={"char_id": A}).status_code == 409
    voice.mock.assert_not_awaited()


def test_patch_preview_rebind_restore_clear_and_missing(voice):
    client = voice.client
    assert client.put(CONFIG, json={"char_id": A, "speed": 1.5}).is_success
    assert voice.resolved(A)["ref_audio"] == "card.wav"
    assert voice.resolved(B)["ref_audio"] == "global.wav"
    before = voice.read()
    preview = client.get(CONFIG, params={"char_id": A, "preview_card": "quiet"}).json()
    assert preview["voice_decision"]["source"] == "role"
    assert preview["inheritance"]["source"] == "card"
    assert not preview["inheritance"]["available"]
    assert voice.read() == before
    assert client.patch(ASSET, json={"tts_preset": "quiet"}).is_success
    assert voice.resolved(A)["ref_audio"] == "card.wav"
    assert client.put(CONFIG, json={"char_id": A, "inherit": True}).is_success
    assert voice.resolved(A)["ref_audio"] == "quiet.wav"
    assert client.patch(ASSET, json={"tts_preset": None}).is_success
    assert voice.resolved(A)["ref_audio"] == "global.wav"
    assert client.put(CONFIG, json={"char_id": A, "speed": 0.75}).is_success
    assert voice.resolved(A)["ref_audio"] == "global.wav"
    assert client.put(CONFIG, json={"char_id": A, "inherit": True}).is_success
    assert client.patch(ASSET, json={"tts_preset": "missing"}).is_success
    state = client.get(CONFIG, params={"char_id": A}).json()["voice_decision"]
    assert state["source"] == "global" and state["missing_preset"] == "missing"
    assert voice.resolved(A)["ref_audio"] == "global.wav"


def test_different_device_preferences_do_not_clobber(voice):
    client = voice.client
    assert client.post(AUTO, json={"desktop_pet": False}).is_success
    assert client.get(BAR).json()["enabled"] is True
    assert client.post(BAR, json={"enabled": True}).is_success
    assert client.get(AUTO).json()["desktop_pet"] is False
    assert client.put(CONFIG, json={"desktop_enabled": False}).is_success
    assert not client.get(BAR).json()["enabled"]
    assert client.post(AUTO, json={"desktop_pet": True}).is_success
    assert not client.get(CONFIG).json()["desktop_enabled"]


def test_invalid_or_ambiguous_update_has_no_side_effect(voice):
    before = voice.read()
    for body in ({"inherit": True}, {"char_id": A, "inherit": True, "enabled": False},
                 {"char_id": "", "enabled": False}, {"char_id": A, "desktop_enabled": False}):
        assert voice.client.put(CONFIG, json=body).is_client_error
        assert voice.read() == before


async def test_disabled_never_reaches_provider(monkeypatch):
    from core.output import voice_adapter
    provider = AsyncMock()
    monkeypatch.setitem(voice_adapter._PROVIDERS, "gsv", provider)
    monkeypatch.setattr(voice_adapter, "get_config", lambda: {"tts": {"enabled": False}})
    assert await voice_adapter.synthesize("fixture") is None
    provider.synthesize.assert_not_awaited()


def test_provider_fields_follow_card_and_do_not_cross_roles(voice):
    client = voice.client
    assert client.put(CONFIG, json={"provider_params": {
        "ref_audio": "block.wav", "api_key": "example-only", "top_k": 22,
    }}).is_success
    assert voice.resolved(A)["ref_audio"] == "card.wav"
    assert voice.resolved(B)["ref_audio"] == "block.wav"
    assert client.put(CONFIG, json={"char_id": A, "provider_params": {
        "node_url": "http://127.0.0.1:8050", "top_p": 0,
    }}).is_success
    assert voice.resolved(A)["top_k"] == 22
    assert voice.resolved(A)["top_p"] == 0
    assert "api_key" not in voice.resolved(A)
    assert "example-only" not in client.get(CONFIG, params={"char_id": B}).text


def test_unknown_role_or_other_bearer_never_downgrades_to_global(voice, monkeypatch):
    from core import character_context
    from core.session_scope import create_session
    session = create_session(token_label="somebody_else", char_id=B)
    body = {"text": "fixture", "scene": "mobile"}
    assert voice.client.post(PLAY, headers={"X-Presence-Session": session.session_id}, json=body).is_client_error
    for bad in ("unregistered", ""):
        assert voice.client.post(PLAY, json=dict(body, char_id=bad)).is_client_error
    monkeypatch.setattr(character_context, "configured_character_id", lambda: "unregistered")
    assert voice.client.post(PLAY, json=body).is_client_error
    voice.mock.assert_not_awaited()


def test_valid_session_pins_disabled_role_when_active_is_enabled(voice):
    from core.session_scope import create_session
    session = create_session(token_label="fixture", char_id=A)
    assert voice.client.put(CONFIG, json={"char_id": A, "enabled": False}).is_success
    voice.activate(B)
    for scene in ("chat", "mobile"):
        response = voice.client.post(PLAY, headers={"X-Presence-Session": session.session_id},
                                     json={"text": "fixture", "scene": scene})
        assert response.status_code == 409
    voice.mock.assert_not_awaited()


def test_retuned_during_generation_does_not_return_old_audio(voice):
    from core import config_loader

    async def change_voice(*args, **kwargs):
        cfg = voice.read()
        cfg["tts"]["presets"]["card"]["ref_audio"] = "new.wav"
        config_loader.get_config_path().write_text(yaml.safe_dump(cfg), encoding="utf-8")
        config_loader.reload_config()
        return b"stale"

    voice.mock.side_effect = change_voice
    response = voice.client.post(PLAY, json={"text": "fixture", "scene": "chat"})
    assert response.status_code == 409 and "audio_b64" not in response.json()
