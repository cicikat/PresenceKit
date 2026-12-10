"""工单 B：上传图片 fail-open 静默丢弃 + 串图回归。

- 识别失败时 process_image_with_evidence 必须带 core/errors 登记码，
  不再让上层拿到一个无原因的 None 后静默跳过。
- 带图轮次的 prompt 快照必须能查到 12_turn_context 层及其内容。
"""
from __future__ import annotations

import pytest

from core import media_processor, prompt_builder
from core.character_loader import Character
from core.errors.registry import get_spec
from tests.fixtures.public_assets import TEST_CHAR_ID


@pytest.mark.asyncio
async def test_vision_failure_maps_to_registered_error_code(monkeypatch):
    async def fake_download(url):
        return b"\xff\xd8\xff\xe0fake-jpeg"

    async def fake_ingest(items, **kwargs):
        raise media_processor.MediaIngestError("vision_failed", "图片识别服务未返回结果")

    monkeypatch.setattr(media_processor, "download_bytes", fake_download)
    monkeypatch.setattr(media_processor, "ingest_image_bytes", fake_ingest)
    description, ref = await media_processor.process_image_with_evidence(
        "https://example.invalid/a.jpg", uid="owner", char_id=TEST_CHAR_ID)
    assert description is None
    assert ref["availability"] == "unavailable"
    assert ref["error"] == "media.provider_unavailable"
    assert get_spec(ref["error"]) is not None


@pytest.mark.asyncio
async def test_download_failure_still_carries_registered_error_code(monkeypatch):
    async def fake_download(url):
        return None

    monkeypatch.setattr(media_processor, "download_bytes", fake_download)
    description, ref = await media_processor.process_image_with_evidence(
        "https://example.invalid/a.jpg", uid="owner", char_id=TEST_CHAR_ID)
    assert description is None
    assert ref["error"] == "media.provider_unavailable"
    assert get_spec(ref["error"]) is not None


def test_prompt_snapshot_records_image_turn_context_layer(sandbox):
    context_text = (
        "（你发来了一张图片[本轮新图·指纹 abcd1234]，图片内容：测试文字 ABC 123，"
        "回应必须细腻且有分量；历史对话中对其他图片的描述属于过去轮次，"
        "不要当作这张图的内容）"
    )
    messages, debug = prompt_builder.build(
        character=Character(name="Test Companion"),
        user_id="owner-one",
        char_id=TEST_CHAR_ID,
        user_message="看看这张图",
        history=[],
        relation={},
        profile={},
        group_context=[],
        turn_context_texts=[context_text],
    )
    assert "12_turn_context" in debug["layers_activated"]
    layer = next(m for m in messages if m.get("_layer") == "12_turn_context")
    assert "abcd1234" in layer["content"]
    assert len(layer["content"]) > 0
