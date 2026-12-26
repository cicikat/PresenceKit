"""Regression checks for chat upload routing, history and scoped image tools."""
from unittest.mock import AsyncMock

import pytest

from tests.test_chat_media import PNG, _append_ref, _digest, TEST_CHAR_ID


@pytest.mark.asyncio
async def test_uncaptioned_image_short_ref_and_inspect(sandbox, monkeypatch):
    """An image-only turn must stay locatable across turns without a caption job."""
    from core import media_processor, llm_client
    from core.tools.life_media_definitions import _reread_image_wrapper, _inspect_image_wrapper
    uid = "owner"
    digest = _digest(PNG)
    assert media_processor.retain_unrecognized_image(PNG, "photo.png")
    _append_ref(uid, digest)
    send = AsyncMock(return_value="blue")
    monkeypatch.setattr(llm_client, "chat", send)
    assert await _reread_image_wrapper(uid, digest[:8], mode="vision", char_id=TEST_CHAR_ID) == "blue"
    assert "blue" in await _inspect_image_wrapper(image_sha256=digest, user_id=uid, char_id=TEST_CHAR_ID)
    assert all(c.kwargs["vision_purpose"] == "chat_upload" for c in send.await_args_list)
    assert "找不到" in await _reread_image_wrapper("other", digest[:8], mode="vision", char_id=TEST_CHAR_ID)
    assert send.await_count == 2


@pytest.mark.asyncio
async def test_replay_is_private_and_scoped_to_one_generation(sandbox, monkeypatch):
    from types import SimpleNamespace
    from core import chat_images, media_processor, config_loader, model_registry
    from core.chat_image_history import annotate, locate
    from core.memory.scope import MemoryScope
    from core.prompt_history_projection import history_messages
    from core.tools.life_media_definitions import _reread_image_wrapper
    from core.prompt_layer import sanitize_messages
    from core.reality_clock import chat_time
    uid = "owner"
    digest = _digest(PNG)
    assert media_processor.retain_unrecognized_image(PNG, "photo.png")
    _append_ref(uid, digest)
    history = [{"role":"user", "_turn_id":digest[:12], "content":""}]
    projected = list(history_messages(annotate(history, uid, TEST_CHAR_ID)))
    assert digest[:8] in projected[0]["content"] and history[0]["content"] == ""
    assert locate(uid, TEST_CHAR_ID, f"{chat_time().date()}#1") == digest
    monkeypatch.setattr(config_loader, "get_config", lambda: {})
    monkeypatch.setattr(model_registry, "resolve_category_info", lambda *a, **kw: {"model":"gpt-4o"})
    turn = SimpleNamespace(turn_source="user_chat", provenance_source="", _loop_active=True, user_id=uid,
                           frozen_scope=MemoryScope.reality_scope(uid, TEST_CHAR_ID))
    with chat_images.replay_scope(turn):
        messages = [{"role":"user", "content":"再看看上一张图"}]
        chat_images.attach(messages, [])
        assert chat_images.current(messages, "chat") is None
        result = await _reread_image_wrapper(uid, "latest#1", mode="vision", char_id=TEST_CHAR_ID)
        assert digest[:8] in result
        assert not chat_images.current(messages, "vision")
        assert not chat_images.current([{"role":"user","content":"other"}], "chat")
        wire = sanitize_messages(messages)
        rendered = await chat_images.current(messages,"chat").render(wire, SimpleNamespace(model="gpt-4o"))
        assert rendered[0]["content"][-1]["type"] == "image_url"
        assert digest[:8] in rendered[0]["content"][-2]["text"]
        assert "base64" not in str(messages)
    assert chat_images.current(messages, "chat") is None


def test_colliding_codes_and_failed_slots(sandbox):
    from core.chat_image_history import locate
    from core.memory.event_store import append_event
    from core.memory.scope import MemoryScope
    digests = ["abcdef00" + c * 56 for c in "ab"]
    append_event(MemoryScope.reality_scope("owner", TEST_CHAR_ID), {
        "event_id":"pics:user","turn_id":"pics","kind":"user_message","actor":"user",
        "media_refs_json":[{"kind":"image","sha256":digests[0]},
                           {"kind":"image","availability":"unavailable"},
                           {"kind":"image","sha256":digests[1]}]})
    assert locate("owner", TEST_CHAR_ID,"latest#2") == ""
    assert locate("owner", TEST_CHAR_ID,"latest#3") == digests[1]
    with pytest.raises(ValueError,match="不唯一"):
        locate("owner", TEST_CHAR_ID,digests[0][:8])


@pytest.mark.asyncio
async def test_backfill_real_pin_and_deleted_image(sandbox, monkeypatch):
    """Dry runs cost nothing. Deleted descriptions cannot return through pins or reindex."""
    from core import media_processor, llm_client, config_loader, character_document_library as library
    from core import tool_result_pins as pins, tool_dispatcher
    from scripts.chat_image_backfill import run
    uid = "owner"
    digest = _digest(PNG)
    assert media_processor.retain_unrecognized_image(PNG, "photo.png")
    _append_ref(uid, digest)
    cfg = {"image_presets":{"chat_index":True}, "scheduler":{"owner_id":uid}}
    monkeypatch.setattr(config_loader, "get_config", lambda:cfg)
    send = AsyncMock(return_value="甲店双人128元，乙店单人98元")
    monkeypatch.setattr(llm_client, "chat", send)
    assert (await run(uid, TEST_CHAR_ID))["recoverable"] == 1
    assert not send.called
    assert (await run(uid, TEST_CHAR_ID, apply=True, interval=0.25))["created"] == 1
    assert (await run(uid, TEST_CHAR_ID, apply=True))["indexed"] == 1
    monkeypatch.setattr(pins, "_owner", lambda user: user == uid)
    monkeypatch.setattr(pins, "allowed", lambda *args: True)
    monkeypatch.setattr("core.tool_runtime.policy._is_tool_enabled", lambda name: True)
    outcome = await tool_dispatcher.execute_structured(
        "reread_image", {"sha256":digest[:8], "mode":"cached"}, uid, uid, False, object(),
        origin="assistant_loop", char_id=TEST_CHAR_ID)
    assert "result_id=" in outcome.result and "乙店" in outcome.result
    identifier = outcome.result.split("result_id=")[1][:32]
    pins.pin(uid, TEST_CHAR_ID, identifier, 2)
    assert "甲店" in pins.view(uid, TEST_CHAR_ID)[0]["content"]
    row = library.search(uid, TEST_CHAR_ID, sha256=digest)[0]
    library.delete(uid, TEST_CHAR_ID, row["document_id"])
    assert not pins.view(uid, TEST_CHAR_ID) and not pins.candidates(uid, TEST_CHAR_ID)
    assert (await run(uid, TEST_CHAR_ID, apply=True))["unavailable"] == 1
    assert send.await_count == 1
