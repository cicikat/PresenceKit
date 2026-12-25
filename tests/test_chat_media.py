from core.character_session import CharacterSession
from tests.fixtures.session_grants import issue
"""Canonical chat media identity, live-ref GC, and authenticated download."""

from pathlib import Path

import pytest

from tests.fixtures.public_assets import TEST_CHAR_ID

PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00"
    b"\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _digest(data: bytes) -> str:
    import hashlib
    return hashlib.sha256(data).hexdigest()


def _append_ref(uid: str, digest: str, filename: str = "photo.png"):
    from core.memory.event_store import append_event
    from core.memory.scope import MemoryScope

    append_event(MemoryScope.reality_scope(uid, TEST_CHAR_ID), {
        "event_id": f"{digest[:12]}:user",
        "turn_id": digest[:12],
        "kind": "user_message",
        "actor": "user",
        "visible_text": "hi",
        "memory_text": "hi",
        "media_refs_json": [{
            "kind": "image",
            "filename": filename,
            "sha256": digest,
            "availability": "available",
        }],
    })


def _client(monkeypatch, *, owner="test_owner", char=TEST_CHAR_ID, raise_errors=False):
    monkeypatch.setattr("admin.auth.get_admin_secret", lambda: "media-admin-secret")
    from admin.admin_server import app
    from fastapi.testclient import TestClient
    from tests.fixtures.runtime_capabilities import read_registered_character
    from admin.character_dependencies import require_character_reader
    monkeypatch.setitem(app.dependency_overrides, require_character_reader, lambda: read_registered_character)
    return TestClient(app, raise_server_exceptions=raise_errors, headers={"X-Presence-Session": issue(monkeypatch, owner=owner, char=char, label="t-media").session_id})


def _scoped(sandbox, raw, scopes):
    from admin import token_registry
    import yaml

    token_registry._records = None
    token_registry._mtime = None
    path = sandbox.auth_tokens_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump({
        "tokens": [{
            "label": "t-media",
            "hash": token_registry.hash_token(raw),
            "scopes": scopes,
        }],
    }), encoding="utf-8")


def test_gc_skips_live_event_refs_and_deletes_unreferenced(sandbox, monkeypatch):
    from core import media_processor
    from core.chat_media import invalidate_live_media_cache
    from core.sandbox import get_paths

    live = PNG
    stale = PNG + b"stale"
    live_digest = _digest(live)
    inbox = get_paths().inbox_dir()
    live_path = inbox / "live.png"
    stale_path = inbox / "stale.png"
    live_path.write_bytes(live)
    stale_path.write_bytes(stale)
    cache = get_paths().image_cache_dir()
    (cache / f"{live_digest}.json").write_text(
        '{"description":"x","created_at":0,"source_filename":"live.png","image_path":"%s"}'
        % live_path.as_posix().replace("\\", "\\\\"),
        encoding="utf-8",
    )
    stale_cache = cache / ("b" * 64 + ".json")
    stale_cache.write_text('{"description":"y","created_at":0}', encoding="utf-8")
    monkeypatch.setattr(Path, "stat", Path.stat)
    import os
    old_mtime = 1.0
    os.utime(live_path, (old_mtime, old_mtime))
    os.utime(stale_path, (old_mtime, old_mtime))
    os.utime(cache / f"{live_digest}.json", (old_mtime, old_mtime))
    os.utime(stale_cache, (old_mtime, old_mtime))
    _append_ref("media-owner", live_digest)
    invalidate_live_media_cache()

    assert media_processor.gc_inbox(max_age_days=0) == 1
    assert live_path.exists()
    assert not stale_path.exists()
    assert media_processor.gc_image_cache(max_age_days=0, max_files=500) == 1
    assert (cache / f"{live_digest}.json").exists()
    assert not stale_cache.exists()


def test_gc_protects_retained_library_blob(sandbox, monkeypatch):
    from core import media_processor
    from core.character_document_library import store_upload
    from core.chat_media import invalidate_live_media_cache
    from core.sandbox import get_paths

    monkeypatch.setattr(
        "core.character_document_library._config",
        lambda: {"retain_raw_uploads": True},
    )
    digest = _digest(PNG)
    store_upload(
        uid="media-owner", char_id=TEST_CHAR_ID, filename="kept.png",
        media_type="image/png", sha256=digest, searchable_text="a picture",
        source="upload_image", raw_bytes=PNG,
    )
    inbox = get_paths().inbox_dir() / "kept.png"
    inbox.write_bytes(PNG)
    import os
    os.utime(inbox, (1.0, 1.0))
    invalidate_live_media_cache()
    assert media_processor.gc_inbox(max_age_days=0) == 0
    assert inbox.exists()


def test_original_upload_mime_survives_conversion_cache_and_old_records(sandbox, monkeypatch):
    """Vision consumes JPEG, but the scoped download must serve the original WebP."""
    import asyncio
    import io
    from PIL import Image
    from core import media_processor, llm_client, config_loader, character_document_library as library

    buf = io.BytesIO()
    Image.new("RGB", (8, 8)).save(buf, "WEBP")
    original = buf.getvalue()
    digest = _digest(original)
    async def chat(messages, **kwargs):
        assert messages[0]["content"][0]["image_url"]["url"].startswith("data:image/jpeg;")
        return "test image"

    monkeypatch.setattr(llm_client, "chat", chat)
    monkeypatch.setattr(config_loader, "get_config", lambda: {"image_recognition": {"mode": "vision"}})
    monkeypatch.setattr(library, "_config", lambda: {"retain_raw_uploads": True})
    for _ in range(2):
        result = asyncio.run(media_processor.ingest_image_bytes([(original, "test.webp")],
                             uid="test_owner", char_id=TEST_CHAR_ID))
        assert result == ["test image"]
        assert library.search("test_owner", TEST_CHAR_ID, sha256=digest)[0]["media_type"] == "image/webp"
    library.store_upload(uid="test_owner", char_id=TEST_CHAR_ID, filename="test.webp",
                         media_type="image/jpeg", sha256=digest, searchable_text="old image",
                         source="upload_image", raw_bytes=original)
    _scoped(sandbox, "emt_chat", ["chat"])
    response = _client(monkeypatch).get(f"/chat/media/{digest}", headers={"Authorization": "Bearer emt_chat"})
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/webp"
    assert response.content == original


def test_download_and_observability_scopes(sandbox, monkeypatch):
    from core.config_loader import get_config
    from core.sandbox import get_paths
    import core.pipeline_registry as pipeline_registry

    digest = _digest(PNG)
    path = get_paths().inbox_dir() / "photo.png"
    path.write_bytes(PNG)
    _append_ref("test_owner", digest)
    monkeypatch.setattr("core.config_loader.get_config", lambda: {
        **get_config(),
        "scheduler": {**get_config().get("scheduler", {}), "owner_id": "test_owner"},
    })

    class _Pipe:
        character_state = CharacterSession(None, None, TEST_CHAR_ID)

    monkeypatch.setattr(pipeline_registry, "get", lambda: _Pipe())
    client = _client(monkeypatch)

    assert client.get(f"/chat/media/{digest}").status_code == 401
    assert client.get("/observability/chat-media").status_code == 401

    _scoped(sandbox, "emt_chat", ["chat"])
    chat_headers = {"Authorization": "Bearer emt_chat"}
    download = client.get(f"/chat/media/{digest}", headers=chat_headers)
    assert download.status_code == 200
    assert download.content == PNG
    assert download.headers.get("x-content-type-options") == "nosniff"
    assert "no-store" in download.headers.get("cache-control", "")
    assert client.get(
        "/observability/chat-media",
        headers=chat_headers,
    ).status_code == 403

    missing = client.get("/chat/media/" + ("c" * 64), headers=chat_headers)
    assert missing.status_code == 410
    invalid = client.get("/chat/media/not-a-hash", headers=chat_headers)
    assert invalid.status_code == 422

    _scoped(sandbox, "emt_state", ["state.read"])
    state_headers = {"Authorization": "Bearer emt_state"}
    obs = client.get("/observability/chat-media?uid=test_owner&char_id=" + TEST_CHAR_ID, headers=state_headers)
    assert obs.status_code == 200
    body = obs.json()
    assert body["identity"] == "sha256"
    assert body["retention"]["live_ref_guard"] is True
    assert "photo.png" not in str(body)
    assert str(path) not in str(body)
    assert client.get(f"/chat/media/{digest}", headers=state_headers).status_code == 403


def test_upload_ingest_omits_stored_paths(sandbox, monkeypatch):
    from admin.routers import chat as chat_router

    async def _fake_ingest(items, *, uid="", char_id=""):
        return ["scene"]

    async def _fake_turn(*_args, **kwargs):
        return {"reply": "ok", "turn_id": "t1", "msg_id": "t1"}

    monkeypatch.setattr("core.media_processor.ingest_image_bytes", _fake_ingest)
    monkeypatch.setattr('core.owner_chat.service.run_owner_chat_turn', _fake_turn)
    client = _client(monkeypatch)
    _scoped(sandbox, "emt_chat", ["chat"])
    response = client.post(
        "/upload/ingest",
        headers={"Authorization": "Bearer emt_chat"},
        files=[("files", ("photo.png", PNG, "image/png"))],
        data={"channel": "mobile"},
    )
    assert response.status_code == 200
    body = response.json()
    assert "stored_path" not in body
    assert "stored_paths" not in body
    assert body["media_refs"][0]["sha256"] == _digest(PNG)
    assert "kind" in body["media_refs"][0]


@pytest.mark.parametrize("caption,mode", [
    ("", "single"), ("", "offline"), ("看一下", "offline"),
    ("", "numbered"), ("", "rejected"), ("", "unlabeled"), ("", "partial"), ("", "gap"), ("", "native"),
])
def test_mobile_photo_reaches_chat_and_desktop_history(sandbox, monkeypatch, caption, mode):
    """An empty caption or vision outage must not lose the turn, original or reply."""
    import base64
    import io
    from PIL import Image
    from unittest.mock import AsyncMock
    from uuid import uuid4
    from core import config_loader, llm_client
    from core.character_loader import Character
    from core.pipeline import Pipeline

    vision_ok = mode not in {"offline", "partial"}
    photos = []
    for color in ("blue", "red", "green")[:1 if mode in {"single", "offline"} else 3]:
        buf = io.BytesIO()
        Image.new("RGB", (720, 1600), color).save(buf, "PNG")
        photos.append(buf.getvalue())
    labels = ["blue umbrella", "red book", "green leaf"]
    config = {**config_loader.get_config(), "image_recognition": {"mode": "vision"}}
    monkeypatch.setattr(config_loader, "get_config", lambda: config)
    if mode == "native":
        # A real HTTP upload must pass the actual ordered photos to the chat
        # request without serializing inline data into history or calling VLM.
        from core import model_registry, llm_protocol
        model = model_registry.ModelClient("test", "openai", "gpt-4o", "function_calling", "narrative", {}, None)
        monkeypatch.setattr(model_registry, "resolve_category_info", lambda *a, **kw: {"model": model.model})
        monkeypatch.setattr(llm_client, "_routed_model_client", lambda *a, **kw: model)

        async def request(mc, messages, **kwargs):
            prompts.append(messages)
            return llm_protocol.NormalizedResponse("看见了。", [], "completed", None, [], None)
        monkeypatch.setattr(llm_protocol, "create", request)
    pipeline = Pipeline(Character(name="Fixture"), None, TEST_CHAR_ID)
    monkeypatch.setattr("core.pipeline_registry.get", lambda: pipeline)
    # With tools active an unreadable image must still reach the normal reply
    # model instead of being sent back into the same failing vision route.
    monkeypatch.setattr("core.tool_dispatcher.tool_loop_active", lambda uid: not vision_ok)
    monkeypatch.setattr("core.owner_chat.prepare._probe_and_execute_tools", AsyncMock(return_value=None))
    monkeypatch.setattr(pipeline.context, "fetch", AsyncMock(return_value={
        "history": [], "relation": {}, "profile": {}, "group_context": [],
        "user_identity_text": "", "event_search_result": "", "lore_entries": [],
    }))
    monkeypatch.setattr(pipeline.effects, "run_deferred_effects", AsyncMock(return_value={}))
    prompts = []
    single_reads = []

    async def vision(messages, **kwargs):
        images = [base64.b64decode(b["image_url"]["url"].split(",")[1])
                  for b in messages[0]["content"] if b["type"] == "image_url"]
        if len(images) > 1:
            if mode == "numbered":
                return "图1：blue umbrella\n图2：red book\n图3：green leaf"
            if mode == "gap":
                return "图1:blue umbrella / 图3:green leaf"
            if mode == "unlabeled":
                return "ambiguous combined description"
            raise llm_client.VisionRouteError("chat_upload", "upstream_request_rejected")
        index = photos.index(images[0])
        single_reads.append(index)
        if mode == "offline" or (mode == "partial" and index == 1):
            raise llm_client.VisionRouteError("chat_upload", "private-provider-error")
        return labels[index]

    async def reply(messages, **kwargs):
        prompts.append(messages)
        return "我看见伞了。" if vision_ok else "我没看清，可以再发一次吗？"

    if mode != "native":
        monkeypatch.setattr(llm_client, "chat", vision)
        monkeypatch.setattr(pipeline.generation, "run_llm", reply)
    client = _client(monkeypatch, raise_errors=True)
    _scoped(sandbox, "emt_chat", ["chat", "memory.read"])
    headers = {"Authorization": "Bearer emt_chat"}
    response = client.post(
        "/upload/ingest", headers={**headers, "X-Presence-Tasks": "1"},
        files=[("files", (f"screen-{i}.png", photo, "image/png")) for i, photo in enumerate(photos)],
        data={"channel": "mobile", "message": caption, "request_id": uuid4().hex},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["critical_written"] and body["reply"]
    if mode == "native":
        blocks = prompts[0][-1]["content"]
        assert blocks[0]["text"].strip()
        assert [base64.b64decode(b["image_url"]["url"].split(",")[1]) for b in blocks[1:]] == photos
        assert "base64" not in response.text
    else:
        assert prompts[0][-1]["role"] == "user" and prompts[0][-1]["content"].strip()
    current = "".join(m["content"] for m in prompts[0] if m.get("_layer") == "12_turn_context")
    assert len(prompts) == 1
    if mode == "gap":
        assert single_reads == [1]  # no extra provider charges for readable screenshots
    if mode == "numbered":
        assert not single_reads
    assert "ambiguous combined description" not in current
    for i, photo in enumerate(photos if mode != "native" else []):
        readable = mode != "offline" and not (mode == "partial" and i == 1)
        assert current.count(labels[i]) == int(readable)
        if readable and len(photos) > 1:
            assert f"图{i + 1}[指纹 {_digest(photo)[:8]}]:{labels[i]}" in current
    if not vision_ok:
        assert "未能识别" in current and "private-provider-error" not in str(prompts)
    day = client.get("/chat-log/dates", headers=headers).json()["dates"][0]
    entries = client.get(f"/chat-log/{day}", headers=headers).json()["entries"]
    entry, = [e for e in entries if e.get("turn_id") == body["turn_id"]]
    assert entry["user"] == caption and entry["assistant"] == body["reply"]
    assert "base64" not in str(entry)
    assert entry["media_refs"] == body["media_refs"]
    assert len(entry["media_refs"]) == len(photos)
    for photo, ref in zip(photos, entry["media_refs"]):
        assert ref["availability"] == "available"
        digest = ref["sha256"]
        assert digest == _digest(photo)
        assert client.get(f"/chat/media/{digest}", headers=headers).content == photo


def test_upload_ingest_returns_typed_media_error(sandbox, monkeypatch):
    from admin.routers import chat as chat_router
    from core.media_processor import MediaIngestError

    async def _fail_ingest(items, *, uid="", char_id=""):
        raise MediaIngestError("dependency_unavailable", "缺少运行依赖 pillow，无法处理图片。请按完整依赖清单重新安装。")

    monkeypatch.setattr("core.media_processor.ingest_image_bytes", _fail_ingest)
    monkeypatch.setattr('core.owner_chat.service.run_owner_chat_turn', lambda *_args, **_kwargs: None)
    client = _client(monkeypatch)
    _scoped(sandbox, "emt_chat", ["chat"])
    response = client.post(
        "/upload/ingest",
        headers={"Authorization": "Bearer emt_chat"},
        files=[("files", ("photo.png", PNG, "image/png"))],
        data={"channel": "mobile"},
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "dependency_unavailable"
    assert "pillow" in detail["message"]


def test_upload_ingest_word_parse_failure_is_typed(sandbox, monkeypatch):
    from admin.routers import chat as chat_router
    from core.media_processor import MediaIngestError

    async def _fail_file(data, filename, *, uid="", char_id=""):
        raise MediaIngestError("file_parse_failed", f"Word 文件解析失败: {filename}")

    monkeypatch.setattr("core.media_processor.ingest_file_bytes", _fail_file)
    monkeypatch.setattr('core.owner_chat.service.run_owner_chat_turn', lambda *_args, **_kwargs: None)
    client = _client(monkeypatch)
    _scoped(sandbox, "emt_chat", ["chat"])
    response = client.post(
        "/upload/ingest",
        headers={"Authorization": "Bearer emt_chat"},
        files=[("files", ("note.docx", b"not-a-docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"))],
        data={"channel": "mobile"},
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "file_parse_failed"


def test_tombstone_releases_live_ref_for_gc(sandbox):
    from core import media_processor
    from core.chat_media import invalidate_live_media_cache
    from core.memory.event_store import tombstone_event
    from core.memory.scope import MemoryScope
    from core.sandbox import get_paths

    digest = _digest(PNG)
    inbox = get_paths().inbox_dir() / "live.png"
    inbox.write_bytes(PNG)
    import os
    os.utime(inbox, (1.0, 1.0))
    _append_ref("media-owner", digest)
    invalidate_live_media_cache()
    assert media_processor.gc_inbox(max_age_days=0) == 0
    assert inbox.exists()
    result = tombstone_event(
        MemoryScope.reality_scope("media-owner", TEST_CHAR_ID),
        f"{digest[:12]}:user",
    )
    assert result.ok and result.changed
    assert media_processor.gc_inbox(max_age_days=0) == 1
    assert not inbox.exists()


@pytest.mark.asyncio
async def test_native_index_requires_committed_scope_and_reuses_original(sandbox, monkeypatch):
    """Background captions need a live grant and must not duplicate photos or billing."""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from core import chat_images, config_loader, llm_client, media_processor, model_registry
    from core.character_document_library import search

    cfg = {"image_presets": {"chat_index": True}, "vision": {"model": "caption"}}
    monkeypatch.setattr(config_loader, "get_config", lambda: cfg)
    monkeypatch.setattr(model_registry, "resolve_category_info", lambda *a, **kw: {"model": "gpt-4o"})
    vision = AsyncMock(return_value="blue umbrella")
    monkeypatch.setattr(llm_client, "chat", vision)
    uid = "fixture"
    digest = _digest(PNG)
    refs = [{"kind": "image", "sha256": digest}]
    await chat_images.ingest([(PNG, "photo.png")], refs, uid=uid, char_id=TEST_CHAR_ID)
    batch = refs[0].batch
    batch.observe(SimpleNamespace(model="gpt-4o", provider_kind="openai"))
    _append_ref("other", digest)
    await chat_images.index_after_reply(batch)
    vision.assert_not_awaited()
    _append_ref(uid, digest)
    cfg["image_presets"]["chat_index"] = False
    await chat_images.index_after_reply(batch)
    vision.assert_not_awaited()
    cfg["image_presets"]["chat_index"] = True
    await chat_images.index_after_reply(batch)
    await chat_images.index_after_reply(batch)
    assert vision.await_count == 1
    assert "blue umbrella" in await media_processor.reread_cached_image(digest, mode="cached")
    assert search(uid, TEST_CHAR_ID, sha256=digest)
    assert len(list(sandbox.inbox_dir().glob("*.png"))) == 1


@pytest.mark.asyncio
async def test_native_qq_batch_and_external_caption_are_separate(sandbox, monkeypatch):
    """Consumer tools require prose even when the active chat can receive multiple images."""
    from unittest.mock import AsyncMock
    from core import media_processor as media, model_registry, config_loader, chat_images
    from core.tools.life_media_definitions import _reread_image_wrapper

    monkeypatch.setattr(config_loader, "get_config", lambda: {})
    monkeypatch.setattr(model_registry, "resolve_category_info", lambda *a, **kw: {"model": "gpt-4o"})
    monkeypatch.setattr(media, "download_bytes", AsyncMock(return_value=PNG))
    caption = AsyncMock(return_value=["tool caption"])
    monkeypatch.setattr(media, "ingest_image_bytes", caption)
    args = dict(uid="fixture", char_id=TEST_CHAR_ID)
    assert await media.process_image("https://example.invalid/a.png", **args) == "tool caption"
    refs, context = await chat_images.qq_upload(["https://example.invalid/a.png",
                                                "https://example.invalid/b.png"], **args)
    assert len(refs) == 2 and "图2" in context
    assert len(refs[0].batch.blocks) == 2
    assert caption.await_count == 1
    digest = _digest(PNG)
    _append_ref("fixture", digest)
    from core import llm_client
    vision = AsyncMock(return_value="reread result")
    monkeypatch.setattr(llm_client, "chat", vision)
    assert "找不到" in await _reread_image_wrapper("other", digest, mode="vision", char_id=TEST_CHAR_ID)
    assert "没有" in await _reread_image_wrapper("fixture", digest, mode="cached", char_id=TEST_CHAR_ID)
    vision.assert_not_awaited()
    assert await _reread_image_wrapper("fixture", digest, mode="vision", char_id=TEST_CHAR_ID) == "reread result"
