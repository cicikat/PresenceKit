"""Catch lost images, flattened prompts and accidental opt-in of text endpoints."""
from types import SimpleNamespace

import pytest

from core import image_input, llm_protocol, llm_gemini_protocol


def test_probe_goes_over_all_protocols():
    code, messages = image_input.probe()
    blocks = messages[0]["content"]
    assert code not in blocks[0]["text"]
    url = blocks[1]["image_url"]["url"]
    data = url.split(",")[1]
    assert llm_protocol.responses_input(messages)[0]["content"][1] == {"type": "input_image", "image_url": url}
    source = llm_protocol.anthropic_messages_input(messages)[1][0]["content"][1]["source"]
    assert source == {"type": "base64", "media_type": "image/png", "data": data}
    client = SimpleNamespace(model="gemini-2.5-flash", base_url="https://example.invalid/v1beta", api_key="fake")
    payload = llm_gemini_protocol.request(client, messages, None, None, {})[2]
    assert payload["contents"][0]["parts"][1]["inlineData"] == {"mimeType": "image/png", "data": data}
    assert image_input.enabled(client)
    client.image_input = "disabled"
    assert not image_input.enabled(client)
    assert not image_input.enabled(SimpleNamespace(model="unknown"))


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["rejected", "tools", "partial", "text"])
async def test_request_rejection_does_not_replay_actions_or_stream(sandbox, monkeypatch, mode):
    """Only a pre-output rejection may resend the request with a caption."""
    import base64
    from core import chat_images, llm_failover, media_processor, model_registry

    url = image_input.probe()[1][0]["content"][1]["image_url"]["url"]
    photo = base64.b64decode(url.split(",")[1])
    batch = chat_images.Batch([(photo, "fixture.png")], "fixture", "fixture")
    model = model_registry.ModelClient("fixture", "openai", "gpt-4o", "function_calling", "narrative", {}, None)
    if mode == "text":
        model.image_input = "disabled"
    prepared = llm_failover.PreparedAttempt(
        messages=[{"role": "user", "content": "question"}], images=batch, has_tool_results=mode == "tools",
    )
    calls = []

    async def caption(items, **kwargs):
        assert items == [(photo, "fixture.png")]
        return ["six digits"]

    class Rejection(Exception):
        status_code = 400

    async def send(mc, messages, **kw):
        content = messages[-1]["content"]
        calls.append(content)
        if isinstance(content, list):
            raise Rejection("unsupported image input")
        return llm_protocol.NormalizedResponse("answer", [], "completed", None, [], None)

    async def stream(mc, messages, **kw):
        calls.append(messages[-1]["content"])
        yield "first"
        raise Rejection("unsupported image input")

    monkeypatch.setattr(media_processor, "ingest_image_bytes", caption)
    monkeypatch.setattr(llm_protocol, "create", send)
    monkeypatch.setattr(llm_protocol, "stream_text", stream)
    kwargs = dict(primary_mc=model, caller="test", call_category="chat", prepare=lambda mc: prepared,
                  explicit_preset=True)
    if mode == "partial":
        output = []
        with pytest.raises(Rejection):
            async for piece in llm_failover.execute_stream(**kwargs):
                output.append(piece)
        assert output == ["first"] and len(calls) == 1
        return
    outcome = await llm_failover.execute_create(**kwargs)
    if mode == "tools":
        assert not outcome.ok and len(calls) == 1
    else:
        assert outcome.ok and "six digits" in calls[-1]
        assert len(calls) == (1 if mode == "text" else 2)


def test_private_routes_keep_pictures_off_cloud(monkeypatch):
    """OCR and private uploads must stay on the selected channel even with GPT."""
    from core import config_loader, chat_images, model_registry, image_presets
    cfg = {"image_presets": {"presets": {
        "cloud": {"kind": "vision", "base_url": "https://example.invalid"},
        "local": {"kind": "vision", "base_url": "http://127.0.0.1:1234"},
        "ocr": {"kind": "ocr"},
    }, "routes": {"chat_upload": "local"}, "fallbacks": {"chat_upload": "cloud"}}}
    monkeypatch.setattr(config_loader, "get_config", lambda: cfg)
    monkeypatch.setattr(model_registry, "resolve_category_info", lambda *a, **kw: {"model": "gpt-4o"})
    assert not chat_images.native_allowed("fixture")
    assert len(image_presets.resolve_purpose_chain("chat_upload")) == 1
    cfg["image_presets"]["routes"]["chat_upload"] = "ocr"
    assert not chat_images.native_allowed("fixture")
    cfg["image_presets"]["routes"]["chat_upload"] = "cloud"
    cfg["image_presets"]["fallbacks"]["chat_upload"] = "local"
    assert chat_images.native_allowed("fixture")
    assert [r["name"] for r in image_presets.resolve_purpose_chain("chat_upload")] == ["cloud", "local"]
