from __future__ import annotations

import asyncio
import io
import json
import zipfile

import pytest


def _live2d_package() -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("model.model3.json", json.dumps({"FileReferences": {}}))
    return output.getvalue()


def test_authored_voice_upload_uses_logical_id_without_exposing_path(sandbox):
    from core import userdata_assets

    row = userdata_assets.store_upload(
        category="reference_audio",
        logical_id="voice_sample",
        filename="arbitrary-name.wav",
        content=b"wav",
        char_id="role_one",
        replace=True,
    )

    assert row["logical_id"] == "voice_sample"
    assert row["name"] == "voice_sample.wav"
    assert all("path" not in key for key in row)
    resolved = userdata_assets.resolve_asset_path(
        category="reference_audio", logical_id="voice_sample", char_id="role_one"
    )
    assert resolved is not None and resolved.name == "voice_sample.wav"
    with pytest.raises(ValueError):
        userdata_assets.list_assets(category="not-a-category")


def test_live2d_upload_is_backend_only_partial(sandbox):
    from core import userdata_assets

    row = userdata_assets.store_upload(
        category="live2d",
        logical_id="model_package",
        filename="source.zip",
        content=_live2d_package(),
        char_id="role_one",
        replace=True,
    )

    assert row["availability"] == "partial"
    assert row["desktop_available"] is False


def test_listing_sticker_packs_does_not_require_a_pack_filter(sandbox):
    from core import userdata_assets

    userdata_assets.store_upload(
        category="sticker_pack",
        logical_id="wave",
        filename="wave.png",
        content=b"png",
        pack="warm_pack",
        emotion="happy",
        replace=True,
    )

    row = next(
        item for item in userdata_assets.list_assets()
        if item["category"] == "sticker_pack" and item["logical_id"] == "wave"
    )
    assert row["scope"] == {"pack": "warm_pack", "emotion": "happy"}


def test_category_contract_groups_upload_fields_and_never_exposes_paths():
    from core import userdata_assets

    contract = {item["id"]: item for item in userdata_assets.category_contract()}

    assert set(contract) == {
        "sticker", "sticker_pack", "reference_audio", "gpt_model", "sovits_model", "live2d", "model3d",
    }
    assert contract["sticker"]["group"] == "stickers"
    choices = contract["sticker"]["emotions"]
    assert choices["neutral"] == "通用" and choices["happy"] == "开心"
    assert contract["sticker_pack"]["emotions"] == choices
    assert contract["sticker"]["upload_fields"] == ["logical_id", "file", "emotion"]
    assert contract["sticker_pack"]["upload_fields"] == ["char_id", "pack", "emotion", "logical_id", "file"]
    assert contract["reference_audio"]["group"] == "voice"
    assert contract["live2d"]["group"] == "models"
    assert contract["live2d"]["desktop_available"] is False
    assert ".zip" in contract["live2d"]["extensions"]
    assert all("path" not in key for item in contract.values() for key in item)




def test_tts_preview_passes_selected_character_to_real_synthesis(monkeypatch):
    from admin.routers.settings_misc import TtsTestRequest, test_tts_config
    from core.output import voice_adapter

    captured = {}

    from tests.fixtures.public_assets import TEST_PEER_CHAR_ID
    # Exercise real role validation and preset resolution with a non-default public card.
    monkeypatch.setattr("admin.routers.settings_misc.get_config", lambda: {"tts": {"enabled": True}})
    monkeypatch.setattr(voice_adapter, "get_provider_status", lambda _cfg: {"ready": True, "provider": "gsv", "transport": "gsv"})

    async def _synthesize(_text, _emotion, *, char_id=None):
        captured["char_id"] = char_id
        return b"audio"

    monkeypatch.setattr(voice_adapter, "synthesize", _synthesize)
    result = asyncio.run(test_tts_config(TtsTestRequest(text="test", char_id=TEST_PEER_CHAR_ID), auth="test"))

    assert captured["char_id"] == TEST_PEER_CHAR_ID
    assert result["provider"] == "gsv"
