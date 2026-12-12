"""Normalize image bytes, captions and transport-independent media metadata."""
from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass
from io import BytesIO
import re

from core.image_gen import MAX_IMAGE_BYTES
from .download import download
from .errors import GenerationError

MAX_BATCH = 4
MAX_TOTAL = 50 * 1024 * 1024
_FORMATS = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}
_INLINE = re.compile(r"data:image/[\w.+-]+;base64,[A-Za-z0-9+/=]+", re.I)
_MARKDOWN = re.compile(r"!\[[^\]\n]{0,200}\]\(\s*(data:image/[\w.+-]+;base64,[A-Za-z0-9+/=]+|https?://[^\s)]+)\s*\)", re.I)


@dataclass
class Result:
    images: list[tuple[bytes, str]]
    protocol: str
    caption: str = ""
    cache_hit: bool = False
    fallback: bool = False


def inspect_image(data):
    from PIL import Image

    if len(data) > MAX_IMAGE_BYTES:
        raise GenerationError("too_large")
    try:
        with Image.open(BytesIO(data), formats=tuple(_FORMATS)) as source:
            if source.width * source.height > 40_000_000 or getattr(source, "n_frames", 1) != 1:
                raise GenerationError("too_large")
            ext = _FORMATS[source.format]
            source.verify()
        with Image.open(BytesIO(data), formats=tuple(_FORMATS)) as source:
            source.load()
        return data, ext
    except GenerationError:
        raise
    except Exception:
        raise GenerationError("invalid_image") from None


def decode(raw, limit=MAX_IMAGE_BYTES):
    if not isinstance(raw, str):
        raise GenerationError("invalid_image")
    if len(raw) > ((limit + 2) // 3) * 4:
        raise GenerationError("too_large")
    try:
        data = base64.b64decode(raw, validate=True)
    except ValueError:
        raise GenerationError("invalid_image") from None
    if len(data) > limit:
        raise GenerationError("too_large")
    return data


def _dicts(rows):
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def extract(payload):
    images, captions = [], []

    def add(value, encoded=False):
        if isinstance(value, dict):
            value = value.get("url")
        if isinstance(value, str) and value:
            if len(images) >= MAX_BATCH:
                raise GenerationError("too_large")
            images.append((value, encoded))

    def text(value):
        if not isinstance(value, str):
            return
        def markdown(match):
            add(match[1])
            return ""
        def inline(match):
            add(match[0])
            return ""
        value = _INLINE.sub(inline, _MARKDOWN.sub(markdown, value)).strip()
        if value:
            captions.append(value[:2000])

    for item in _dicts(payload.get("data")):
        if item.get("b64_json"):
            add(item["b64_json"], True)
        else:
            add(item.get("url"))
        text(item.get("revised_prompt"))
    for choice in _dicts(payload.get("choices")):
        msg = choice.get("message")
        if not isinstance(msg, dict):
            continue
        text(msg.get("content"))
        for part in _dicts(msg.get("content")):
            add(part.get("image_url"))
            text(part.get("text"))
        array = msg.get("images")
        for item in array if isinstance(array, list) else []:
            add(item.get("image_url", item.get("url")) if isinstance(item, dict) else item)
    for candidate in _dicts(payload.get("candidates")):
        content = candidate.get("content")
        for part in _dicts(content.get("parts") if isinstance(content, dict) else None):
            if part.get("thought") is True:
                continue
            inline = part.get("inlineData") or part.get("inline_data")
            if isinstance(inline, dict):
                add(inline.get("data"), True)
            text(part.get("text"))
    for item in _dicts(payload.get("predictions")):
        add(item.get("bytesBase64Encoded"), True)
    for item in _dicts(payload.get("images")):
        add(item.get("url"))
    if isinstance(payload.get("image"), dict):
        add(payload["image"].get("url"))
    if not images:
        block = payload.get("promptFeedback")
        if (isinstance(block, dict) and block.get("blockReason")
                or any(row.get("finishReason") in ("SAFETY", "IMAGE_SAFETY", "PROHIBITED_CONTENT")
                       for row in _dicts(payload.get("candidates")))
                or any(row.get("finish_reason") == "content_filter" for row in _dicts(payload.get("choices")))
                or any(row.get("raiFilteredReason") for row in _dicts(payload.get("predictions")))):
            raise GenerationError("moderation")
        summary = ", ".join(f"{k}[{len(payload[k])}]" for k in (
            "data", "choices", "candidates", "predictions", "images") if isinstance(payload.get(k), list))
        raise GenerationError("no_image", summary or "未知 JSON 结构")
    return images, "\n".join(captions)[:2000]


async def normalize(payload, protocol, secret):
    sources, caption = extract(payload)
    if secret:
        caption = caption.replace(secret, "[hidden]")
    remaining = MAX_TOTAL
    images = []
    for raw, encoded in sources:
        limit = min(remaining, MAX_IMAGE_BYTES)
        if _INLINE.fullmatch(raw):
            data = decode(raw.partition(",")[2], limit)
        elif encoded:
            data = decode(raw, limit)
        else:
            if secret and len(secret) > 5 and secret in raw:
                raise GenerationError("unsafe_url")
            data = await download(raw, limit)
        images.append(await asyncio.to_thread(inspect_image, data))
        remaining -= len(data)
    return Result(images, protocol, caption)
