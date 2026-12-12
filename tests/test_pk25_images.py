"""PK25: no paid calls, no production credentials, actual HTTPX request serialization."""
import asyncio
import base64
from io import BytesIO
import json
from unittest.mock import AsyncMock

import httpx
from PIL import Image
import pytest

from admin.routers import image_generation_controls as admin, settings_llm_image_gen as settings
from core import image_gen
from core.image_protocol import engine, routes, result
from core.image_protocol.errors import GenerationError
from core.image_protocol.request import Request
from core.tools import chat_artifacts, image_gen as tool


def picture(kind):
    buf = BytesIO()
    Image.new("RGB", (3, 4), (8, 9, 10)).save(buf, kind)
    return buf.getvalue()


PNG = picture("PNG")
B64 = base64.b64encode(PNG).decode()
URI = "data:image/png;base64," + B64
IMAGES = {"data": [{"b64_json": B64}]}
CHAT = {"choices": [{"message": {"content": "明信片\n![图](" + URI + ")"}}]}
GEMINI = {"candidates": [{"content": {"parts": [{"text": "海报"}, {"inlineData": {"data": B64}}]}}]}
REJECT = {"error": {"message": "not supported model for image generation"}}
KEY = "private-fixture-key"
CIRCLE = "gemini-3.1-flash-lite-image"


@pytest.fixture
def preset(monkeypatch, tmp_path):
    p = {"base_url": "https://fixture.invalid/v1", "api_key": KEY, "model": CIRCLE,
         "provider_kind": "auto", "name": "blue"}
    cfg = {"image_gen": {"enabled": True, "presets": {"blue": p}}}
    monkeypatch.setattr(admin.config_loader, "get_config_path", lambda: tmp_path / "config.yaml")
    monkeypatch.setattr(admin.config_loader, "get_config", lambda: cfg)
    monkeypatch.setattr(image_gen, "_char_allowlist", lambda _: None)
    monkeypatch.setattr(settings, "get_config", lambda: cfg)
    monkeypatch.setattr(admin.character_context, "configured_character_id", lambda: "a")
    monkeypatch.setattr(engine.api_call_log, "append", lambda **kw: True)
    return p


@pytest.fixture
def transport(monkeypatch):
    requests = []
    replies = []

    async def reply(request):
        requests.append(request)
        payload = replies.pop(0)
        if isinstance(payload, Exception):
            raise payload
        if callable(payload):
            return await payload()
        status, data = payload if isinstance(payload, tuple) else (200, payload)
        return httpx.Response(status, json=data)

    def client(*args):
        return httpx.AsyncClient(transport=httpx.MockTransport(reply), trust_env=False)

    monkeypatch.setattr(tool, "make_model_http_client", client)
    return requests, replies


@pytest.mark.asyncio
async def test_probe_and_tool_same_protocol_switching_model_and_artifact(preset, transport, sandbox):
    requests, replies = transport
    replies.extend([CHAT, CHAT, IMAGES, IMAGES, CHAT])
    chat_artifacts.begin_turn_collection()
    first = await admin.test_image_preset("blue")
    assert first["ok"] and first["protocol"] == "chat" and not first["cache_hit"]
    assert chat_artifacts.peek_turn_artifacts() == []
    produced = json.loads((await tool.generate_image("蓝色", user_id="owner", char_id="a")).raw_data)
    assert produced["provider_caption"] == "明信片" and produced["protocol"] == "chat"
    preset["model"] = "z-image-turbo"
    assert (await admin.test_image_preset("blue"))["protocol"] == "images"
    await tool.generate_image("蓝色", user_id="owner", char_id="a")
    preset["model"] = CIRCLE
    assert (await admin.test_image_preset("blue"))["cache_hit"]
    assert [req.url.path for req in requests] == ["/v1/chat/completions"] * 2 + [
        "/v1/images/generations"] * 2 + ["/v1/chat/completions"]
    assert json.loads(requests[0].content)["modalities"] == ["text", "image"]
    assert len(chat_artifacts.drain_turn_artifacts()) == 2
    card = chat_artifacts.get_artifact_record(produced["id"], uid="owner", char_id="a")
    assert chat_artifacts.artifact_file_path(card).read_bytes() == PNG
    assert chat_artifacts.get_artifact_record(produced["id"], uid="owner", char_id="b") is None


@pytest.mark.asyncio
@pytest.mark.parametrize("code", [400, 404])
async def test_positive_cache_clear_scope_and_expiry(preset, transport, code, monkeypatch):
    requests, replies = transport
    preset["model"] = "unseen"
    replies.extend([(code, REJECT), CHAT, CHAT, IMAGES, IMAGES])
    probe = await admin.test_image_preset("blue")
    assert probe["fallback"] and probe["protocol"] == "chat" and probe["ok"]
    assert (await admin.test_image_preset("blue"))["cache_hit"]
    assert [r.url.path for r in requests] == ["/v1/images/generations", "/v1/chat/completions", "/v1/chat/completions"]
    assert routes.routes(preset, "a", True)[1] is False
    for change in ({"name": "other"}, {"base_url": "https://b.invalid"}, {"api_key": "other"},):
        assert not routes.capabilities({**preset, **change}, "a")
    assert not routes.routes({**preset, "model": "other"}, "a", False)[1]
    assert not routes.capabilities(preset, "b")
    view = await settings.get_image_gen_presets(auth=None)
    assert KEY not in str(view) and view["presets"]["blue"]["capabilities"][0]["protocol"] == "chat"
    assert (await admin.clear_image_capabilities("blue"))["cleared"] == 1
    monkeypatch.setattr(routes, "TTL", 0)
    assert not (await admin.test_image_preset("blue"))["cache_hit"]
    assert not (await admin.test_image_preset("blue"))["cache_hit"]
    assert requests[-1].url.path == "/v1/images/generations"


@pytest.mark.asyncio
@pytest.mark.parametrize("status,text,category", [
    (401, "unsupported endpoint", "authentication"),
    (403, "forbidden", "authentication"),
    (402, "not supported model for image generation", "insufficient_balance"),
    (400, "incorrect API key", "authentication"),
    (400, "insufficient_quota unsupported endpoint", "insufficient_balance"),
    (404, "unknown model", "model_not_found"),
    (400, "model_not_found", "model_not_found"),
    (400, "content_policy_violation unsupported endpoint", "moderation"),
    (400, "unsupported parameter size", "invalid_parameter"),
    (404, "not found", "upstream"),
    (429, "rate limit", "rate_limit"),
    (500, "unsupported endpoint", "upstream"),
    (200, "unsupported endpoint", "unsupported_protocol"),
])
async def test_no_switch_or_secrets(preset, transport, status, text, category, caplog):
    requests, replies = transport
    replies.append((status, {"error": {"message": text + " Bearer " + KEY + " private-text"}}))
    with caplog.at_level("INFO"):
        probe = await admin.test_image_preset("blue")
    assert not probe["ok"] and probe["error_category"] == category and not probe["fallback"]
    assert len(requests) == 1 and not routes.capabilities(preset, "a")
    assert KEY not in caplog.text + str(probe) and "private-text" not in caplog.text + str(probe)
    assert f"HTTP {status}" in probe["message"]


@pytest.mark.asyncio
async def test_only_one_retry_and_manual_rollback(preset, transport):
    requests, replies = transport
    replies.extend([(400, REJECT)] * 3)
    first = await admin.test_image_preset("blue")
    assert first["fallback"] and not first["ok"] and first["protocol"] == "images"
    assert len(requests) == 2 and not routes.capabilities(preset, "a")
    preset["provider_kind"] = "openai_compatible"
    second = await admin.test_image_preset("blue")
    assert not second["fallback"] and len(requests) == 3
    assert json.loads(requests[-1].content)["response_format"] == "b64_json"


@pytest.mark.asyncio
async def test_timeout_not_resubmitted(preset, transport):
    requests, replies = transport
    replies.append(httpx.ReadTimeout(KEY))
    probe = await admin.test_image_preset("blue")
    assert len(requests) == 1 and probe["error_category"] == "timeout" and KEY not in str(probe)


@pytest.mark.asyncio
async def test_multi_image_sniff_caption_and_parts(preset, transport, sandbox):
    _, replies = transport
    other = base64.b64encode(picture("JPEG")).decode()
    replies.append({"choices": [{"message": {
        "content": [{"type": "text", "text": "分镜"}, {"type": "image_url", "image_url": {"url": URI}}],
        "images": [{"image_url": {"url": "data:image/png;base64," + other}}]}}]})
    chat_artifacts.begin_turn_collection()
    out = json.loads((await tool.generate_image("demo", user_id="owner", char_id="a")).raw_data)
    assert out["provider_caption"] == "分镜"
    cards = chat_artifacts.drain_turn_artifacts()
    assert [card["mime"] for card in cards] == ["image/png", "image/jpeg"]
    assert cards[1]["filename"].endswith(".jpg")
    assert len(set(row["id"] for row in out["images"])) == 2


@pytest.mark.asyncio
async def test_reference_kept_on_fallback_and_native(preset, transport):
    requests, replies = transport
    replies.extend([(400, REJECT), IMAGES, GEMINI])
    ref = (PNG, "image/png", "test")
    await tool.request_image("edit", preset, image_bytes=ref, char_id="a")
    assert json.loads(requests[0].content)["messages"][0]["content"][1]["image_url"]["url"] == URI
    assert requests[1].url.path == "/v1/images/edits" and PNG in requests[1].content
    preset.update(provider_kind="gemini", base_url="https://gen.invalid/v1beta", extra_params={"aspect_ratio": "4:3"})
    batch = await tool.request_image("edit", preset, image_bytes=ref, char_id="a", batch=True)
    body = json.loads(requests[2].content)
    assert requests[2].headers["x-goog-api-key"] == KEY and "Authorization" not in requests[2].headers
    assert body["contents"][0]["parts"][1]["inlineData"]["data"] == B64
    assert body["generationConfig"] == {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": "4:3"}}
    assert batch.caption == "海报" and batch.protocol == "gemini"


@pytest.mark.asyncio
async def test_imagen_rejects_edits(preset, transport):
    requests, replies = transport
    replies.append({"predictions": [{"bytesBase64Encoded": B64}]})
    preset.update(model="imagen-4.0-generate-001", extra_params={"n": 2, "quality": "high"})
    with pytest.raises(GenerationError, match="参考图"):
        await tool.request_image("edit", preset, image_bytes=(PNG, "image/png", "test"))
    assert not requests
    assert (await admin.test_image_preset("blue"))["protocol"] == "imagen"
    assert requests[0].url.path.endswith(":predict")
    assert json.loads(requests[0].content)["parameters"] == {"sampleCount": 2}


@pytest.mark.parametrize("name", ["gpt-image-1", "seedream", "qwen-image", "grok-imagine", "z-image-turbo", "unlisted"])
def test_auto_images_and_precedence(preset, name):
    preset.update(model=name, extra_params={"seed": 12, "n": 2, "quality": "medium", "model": "evil", "prompt": "evil"})
    assert routes.hints(preset) == ["images", "chat"]
    _, request = Request(preset, "safe", None, 1024, 1024).images()
    body = request["json"]
    assert body["prompt"] == "safe" and body["model"] == name and body["n"] == 2
    if name.startswith("gpt"):
        assert "response_format" not in body and "seed" not in body and body["quality"] == "medium"


@pytest.mark.asyncio
async def test_queue_pinned_credential_scope_and_result_download(preset, transport, monkeypatch):
    requests, replies = transport
    preset.update(base_url="https://queue.fal.run", model="fal-ai/flux/schnell")
    replies.extend([{"request_id": "abc", "status_url": "https://ignored.invalid/"},
                    {"status": "IN_PROGRESS"}, {"status": "COMPLETED"}, {"images": [{"url": "https://cdn.invalid/x"}]}])
    monkeypatch.setattr(engine, "_POLL_SECONDS", 0)
    monkeypatch.setattr(result, "download", AsyncMock(return_value=PNG))
    assert (await admin.test_image_preset("blue"))["protocol"] == "async"
    assert [r.method for r in requests] == ["POST", "GET", "GET", "GET"]
    assert all(r.url.host == "queue.fal.run" and r.headers["Authorization"] == "Key " + KEY for r in requests)
    assert requests[-1].url.path == "/fal-ai/flux/requests/abc"
    result.download.assert_awaited_once_with("https://cdn.invalid/x", result.MAX_IMAGE_BYTES)


@pytest.mark.asyncio
@pytest.mark.parametrize("cancel", [True, False])
async def test_poll_budget_or_cancel_not_resubmitted(preset, transport, monkeypatch, cancel):
    requests, replies = transport
    preset.update(provider_kind="async", model="fal-ai/flux/schnell")
    entered = asyncio.Event()

    async def wait():
        entered.set()
        await asyncio.sleep(10)

    replies.extend([{"request_id": "abc"}, wait if cancel else {"status": "IN_QUEUE"}, {}])
    monkeypatch.setattr(engine, "_POLL_SECONDS", 0)
    monkeypatch.setattr(engine, "_MAX_POLLS", 1)
    task = asyncio.create_task(admin.test_image_preset("blue"))
    if cancel:
        await asyncio.wait_for(entered.wait(), 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    else:
        assert (await task)["error_category"] == "timeout"
    assert [r.method for r in requests] == ["POST", "GET", "PUT"]
    assert requests[-1].url.path.endswith("/requests/abc/cancel")


@pytest.mark.asyncio
@pytest.mark.parametrize("data,category", [
    ({"choices": [{"message": {"content": "private-text"}}]}, "no_image"),
    ({"data": [{"b64_json": "!!!!"}]}, "invalid_image"),
    ({"data": [{"b64_json": base64.b64encode(b"<html>fail</html>").decode()}]}, "invalid_image"),
    ({"data": [{"b64_json": B64}] * 5}, "too_large"),
    ({"candidates": [{"finishReason": "SAFETY"}]}, "moderation"),
    ({"data": [{"url": "file:///invalid"}]}, "unsafe_url"),
])
async def test_invalid_response_no_artifacts_or_retry(preset, transport, data, category):
    requests, replies = transport
    replies.append(data)
    probe = await admin.test_image_preset("blue")
    assert not probe["ok"] and probe["error_category"] == category and "private-text" not in str(probe)
    assert len(requests) == 1 and not routes.capabilities(preset, "a")


@pytest.mark.asyncio
@pytest.mark.parametrize("fail,code,status", [
    ((401, {"error": {"message": "invalid api key " + KEY}}), "image_authentication", "tool_failed"),
    (httpx.ReadTimeout(KEY), "image_timeout", "outcome_unknown"),
    ((503, {"error": {"message": KEY}}), "image_upstream", "outcome_unknown"),
])
async def test_chat_dispatcher_receives_safe_typed_failure(preset, transport, fail, code, status):
    from core.tool_dispatcher import execute_structured
    requests, replies = transport
    replies.append(fail)
    outcome = await execute_structured("generate_image", {"prompt": "tree"}, "u1", "u1", False, None,
                                       origin="assistant_loop", char_id="a")
    assert outcome.status == status and outcome.failure_code == code
    assert KEY not in str(outcome) and len(requests) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("char_id", ["a", "b"])
@pytest.mark.parametrize("model,protocol", [(CIRCLE, "chat"), ("z-image-turbo", "images"),
                                           ("gpt-image-1", "images"), ("qwen-image", "images")])
async def test_s7_offline_model_matrix(preset, transport, sandbox, model, protocol, char_id, monkeypatch):
    requests, replies = transport
    preset.update(model=model)
    monkeypatch.setattr(result, "download", AsyncMock(return_value=PNG))
    replies.append(CHAT if protocol == "chat" else {"data": [{"url": "https://cdn.invalid/image.jpg"}]})
    chat_artifacts.begin_turn_collection()
    value = await tool.generate_image("A small circle", user_id="owner", char_id=char_id)
    assert json.loads(value.raw_data)["protocol"] == protocol and len(requests) == 1
    rows = chat_artifacts.drain_turn_artifacts()
    assert len(rows) == 1 and rows[0]["mime"] == "image/png"
    record = chat_artifacts.get_artifact_record(rows[0]["id"], uid="owner", char_id=char_id)
    assert chat_artifacts.artifact_file_path(record).read_bytes() == PNG
    assert routes.capabilities(preset, char_id)[0]["model"] == model
