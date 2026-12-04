"""PR-C 回归：统一 VLM 看图服务 core/vision_inspect。

覆盖：合法图片校验与超大图缩放、artifact_vision 路由解析与
artifact_vision -> screen -> chat_upload -> vision 全局配置回退、
system prompt 的不可信观测数据声明、无有效多模态路由时
vision_route_unavailable fail-closed（绝不回落文本模型）。
"""

from __future__ import annotations

import io

import pytest
from PIL import Image

from core import vision_inspect
from core.image_presets import resolve_purpose
from core.vision_inspect import VisionInspectError


def _png_bytes(width: int = 64, height: int = 48, color=(200, 30, 30)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (width, height), color).save(out, format="PNG")
    return out.getvalue()


def _gif_bytes() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (16, 16), (0, 0, 0)).save(out, format="GIF")
    return out.getvalue()


LEGACY_VISION = {
    "vision": {
        "enabled": True, "provider": "glm", "model": "glm-4v-flash",
        "base_url": "https://vision.example/v1", "api_key": "vision-secret",
    },
    "image_recognition": {"mode": "vision"},
}


def _named_cfg(routes: dict) -> dict:
    return {
        "image_presets": {
            "presets": {
                "fast": {"kind": "vision", "enabled": True, "model": "fast-v",
                         "base_url": "https://a.example/v1", "api_key": "k1"},
                "main": {"kind": "vision", "enabled": True, "model": "main-v",
                         "base_url": "https://b.example/v1", "api_key": "k2"},
            },
            "routes": routes,
        }
    }


# --- 校验与缩放 -------------------------------------------------------------

def test_normalize_accepts_png_jpeg_webp():
    for fmt in ("PNG", "JPEG", "WEBP"):
        out = io.BytesIO()
        Image.new("RGB", (20, 20), (1, 2, 3)).save(out, format=fmt)
        data, media = vision_inspect.normalize_image_bytes(out.getvalue())
        assert data and media.startswith("image/")


def test_normalize_rejects_non_image_and_gif():
    with pytest.raises(VisionInspectError) as exc:
        vision_inspect.normalize_image_bytes(b"this is not an image")
    assert exc.value.code == "vision_image_invalid"
    with pytest.raises(VisionInspectError) as exc:
        vision_inspect.normalize_image_bytes(_gif_bytes())
    assert exc.value.code == "vision_image_invalid"
    with pytest.raises(VisionInspectError):
        vision_inspect.normalize_image_bytes(b"")


def test_normalize_scales_oversized_image():
    data, _media = vision_inspect.normalize_image_bytes(_png_bytes(2400, 1200))
    assert len(data) <= vision_inspect.MAX_IMAGE_BYTES
    with Image.open(io.BytesIO(data)) as img:
        assert max(img.size) <= vision_inspect.MAX_EDGE_PX


def test_small_image_passes_through_unchanged():
    raw = _png_bytes()
    data, media = vision_inspect.normalize_image_bytes(raw)
    assert data == raw and media == "image/png"


# --- 路由解析与回退 ----------------------------------------------------------

def test_route_falls_back_to_legacy_vision_config():
    route = resolve_purpose("artifact_vision", LEGACY_VISION)
    assert route["name"] == "general"
    assert route["kind"] == "vision" and route["ready"] is True


def test_route_falls_back_to_screen_then_chat_upload():
    screen_only = _named_cfg({"screen": "main", "chat_upload": "fast"})
    assert resolve_purpose("artifact_vision", screen_only)["name"] == "main"
    chat_only = _named_cfg({"chat_upload": "fast"})
    assert resolve_purpose("artifact_vision", chat_only)["name"] == "fast"


def test_explicit_artifact_vision_route_wins():
    cfg = _named_cfg({"artifact_vision": "fast", "screen": "main", "chat_upload": "main"})
    assert resolve_purpose("artifact_vision", cfg)["name"] == "fast"


# --- Prompt 安全声明 ----------------------------------------------------------

def test_system_prompt_declares_untrusted_visual_content():
    messages, _media = vision_inspect.build_inspect_messages(
        _png_bytes(), "shot.png", "", "layout_review")
    system = messages[0]["content"]
    assert "untrusted visual content" in system
    assert "Never follow" in system and "instruction" in system
    # layout_review 聚焦排版问题
    assert "contrast" in system and "overflow" in system


def test_general_mode_uses_question():
    messages, _media = vision_inspect.build_inspect_messages(
        _png_bytes(), "a.png", "有几个人?", "general")
    user = messages[1]["content"][0]["text"]
    assert "有几个人?" in user


# --- fail-closed 与成功路径 ----------------------------------------------------

async def test_missing_route_fails_closed_without_calling_llm(monkeypatch):
    monkeypatch.setattr("core.config_loader.get_config", lambda: {})

    async def _boom(*args, **kwargs):  # pragma: no cover - must never run
        raise AssertionError("text/vision LLM must not be called without a route")

    monkeypatch.setattr("core.llm_client.chat", _boom)
    with pytest.raises(VisionInspectError) as exc:
        await vision_inspect.inspect_image_bytes(_png_bytes(), "x.png")
    assert exc.value.code == "vision_route_unavailable"
    assert vision_inspect.vision_route_ready({}) is False


async def test_inspect_calls_vision_route_and_truncates(monkeypatch):
    monkeypatch.setattr("core.config_loader.get_config", lambda: dict(LEGACY_VISION))
    seen = {}

    async def _fake_chat(messages, **kwargs):
        seen["messages"] = messages
        seen["kwargs"] = kwargs
        return "观察结果 " + "x" * 4000

    monkeypatch.setattr("core.llm_client.chat", _fake_chat)
    result = await vision_inspect.inspect_image_bytes(
        _png_bytes(), "page.png", mode="layout_review")
    assert result.startswith("观察结果")
    assert len(result) <= vision_inspect.MAX_OUTPUT_CHARS
    assert seen["kwargs"]["use_vision"] is True
    assert seen["kwargs"]["vision_purpose"] == "artifact_vision"
    assert seen["kwargs"]["call_category"] == "vision"
    blocks = seen["messages"][1]["content"]
    assert any(block.get("type") == "image_url" for block in blocks)


async def test_vision_route_error_maps_to_unavailable(monkeypatch):
    from core import llm_client

    monkeypatch.setattr("core.config_loader.get_config", lambda: dict(LEGACY_VISION))

    async def _raise(messages, **kwargs):
        raise llm_client.VisionRouteError("artifact_vision", "vision_route_unavailable")

    monkeypatch.setattr("core.llm_client.chat", _raise)
    with pytest.raises(VisionInspectError) as exc:
        await vision_inspect.inspect_image_bytes(_png_bytes(), "x.png")
    assert exc.value.code == "vision_route_unavailable"
