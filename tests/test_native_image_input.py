"""Catch lost images, flattened prompts and accidental opt-in of text endpoints."""
from types import SimpleNamespace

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
