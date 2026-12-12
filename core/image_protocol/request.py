"""Stateless serializers. Only provider-owned fields can replace model, prompt and reference."""
from __future__ import annotations

import base64
from dataclasses import dataclass
import logging
import math
import re
from urllib.parse import urlsplit

from .errors import GenerationError
from .result import MAX_BATCH

log = logging.getLogger(__name__)
_RATIOS = {"1:1", "4:3", "3:4", "16:9", "9:16", "3:2", "2:3", "5:4", "4:5", "21:9"}
_COMMON = {"quality", "size", "aspect_ratio", "seed", "n"}


@dataclass
class Request:
    preset: dict
    prompt: str
    ref: tuple | None
    width: int | None
    height: int | None

    def __post_init__(self):
        self.model = self.preset["model"].strip()
        if self.ref and self.ref[1] not in ("image/jpeg", "image/png", "image/webp"):
            raise GenerationError("unsupported_reference")
        self.root = self.preset["base_url"].rstrip("/")
        self.extra = dict(self.preset.get("extra_params") or {})
        self.n = self.extra.get("n", 1)
        if type(self.n) is not int or not 1 <= self.n <= MAX_BATCH or not self.model:
            raise GenerationError("invalid_parameter")
        if self.ref and self.preset.get("supports_edits") is False:
            raise GenerationError("unsupported_reference")
        self.size = self.extra.get("size")
        if not self.size and (self.width or self.height):
            self.size = f"{self.width or 1024}x{self.height or 1024}"
        self.ratio = self.extra.get("aspect_ratio")
        self.dims = None
        if match := re.fullmatch(r"([1-9]\d{0,4})x([1-9]\d{0,4})", str(self.size)):
            w, h = map(int, match.groups())
            self.dims = {"width": w, "height": h}
            d = math.gcd(w, h)
            self.ratio = self.ratio or f"{w // d}:{h // d}"
        if str(self.ratio) not in _RATIOS:
            self.ratio = None
        self.seed = self.extra.get("seed")
        self.quality = self.extra.get("quality")

    def dropped(self, protocol, used):
        dropped = (_COMMON & self.extra.keys()) - set(used)
        if dropped:
            log.info("image protocol=%s omitted=%s", protocol, ",".join(sorted(dropped)))

    def compatible_url(self, suffix):
        if not urlsplit(self.root).path and self.preset.get("provider_kind") != "openai_compatible":
            return self.root + "/v1" + suffix
        return self.root + suffix

    def headers(self, protocol):
        headers = {"User-Agent": "PresenceKit/1.0", "Accept-Encoding": "identity"}
        key = self.preset.get("api_key")
        if key:
            if protocol in ("gemini", "imagen"):
                headers["x-goog-api-key"] = key
            else:
                headers["Authorization"] = ("Key " if protocol == "async" else "Bearer ") + key
        return headers

    def images(self):
        manual = self.preset.get("provider_kind") == "openai_compatible"
        name = self.model.lower().split("/")[-1]
        gpt = name.startswith("gpt-image")
        grok = name.startswith("grok")
        body = {"model": self.model, "prompt": self.prompt, "n": self.n}
        if manual or not (gpt or grok or name.startswith("seedream")):
            body["response_format"] = "b64_json"
        if manual:
            body.update({k: v for k, v in self.extra.items() if k not in ("model", "prompt", "image")})
        if not manual and grok:
            if self.ratio:
                body["aspect_ratio"] = self.ratio
        else:
            size = self.size or {"1:1": "1024x1024", "3:2": "1536x1024", "2:3": "1024x1536"}.get(self.ratio)
            if gpt and not manual and size not in ("1024x1024", "1536x1024", "1024x1536", "auto"):
                size = None
            if size:
                body["size"] = size
        if not manual and gpt and self.quality in ("low", "medium", "high", "auto"):
            body["quality"] = self.quality
        if not manual and name.startswith(("seedream", "qwen-image", "z-image")) and type(self.seed) is int:
            body["seed"] = self.seed
        self.dropped("images", body)
        if not self.ref:
            return self.compatible_url("/images/generations"), {"json": body}
        raw, mime, _ = self.ref
        ext = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}.get(mime)
        if not ext:
            raise GenerationError("unsupported_reference")
        data = {k: str(v) for k, v in body.items() if type(v) in (str, int, float, bool)}
        return self.compatible_url("/images/edits"), {
            "files": {"image": (f"reference.{ext}", raw, mime)}, "data": data}

    def chat(self):
        content = self.prompt
        if self.ref:
            raw, mime, _ = self.ref
            uri = f"data:{mime};base64," + base64.b64encode(raw).decode()
            content = [{"type": "text", "text": self.prompt}, {"type": "image_url", "image_url": {"url": uri}}]
        body = {"model": self.model, "messages": [{"role": "user", "content": content}],
                "modalities": ["text", "image"]}
        if self.ratio:
            body["image_config"] = {"aspect_ratio": self.ratio}
        if type(self.seed) is int:
            body["seed"] = self.seed
        self.dropped("chat", [*body, *(("aspect_ratio", "size") if self.ratio else ())])
        return self.compatible_url("/chat/completions"), {"json": body}

    def native(self, protocol):
        name = self.model.removeprefix("models/")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,199}", name):
            raise GenerationError("invalid_parameter")
        path = urlsplit(self.root).path
        base = self.root + ("/v1beta" if not path else "")
        url = base + ("/" if base.endswith("/models") else "/models/") + name
        used = {"aspect_ratio", "size"} if self.ratio else set()
        if protocol == "imagen":
            if self.ref:
                raise GenerationError("unsupported_reference")
            params = {"sampleCount": self.n}
            if self.ratio in ("1:1", "4:3", "3:4", "16:9", "9:16"):
                params["aspectRatio"] = self.ratio
            else:
                used.clear()
            self.dropped(protocol, used | {"n"})
            return url + ":predict", {"json": {"instances": [{"prompt": self.prompt}], "parameters": params}}
        parts = [{"text": self.prompt}]
        if self.ref:
            raw, mime, _ = self.ref
            parts.append({"inlineData": {"mimeType": mime, "data": base64.b64encode(raw).decode()}})
        config = {"responseModalities": ["IMAGE"]}
        if self.ratio:
            config["imageConfig"] = {"aspectRatio": self.ratio}
        if type(self.seed) is int:
            used.add("seed")
            config["seed"] = self.seed
        self.dropped(protocol, used)
        return url + ":generateContent", {"json": {
            "contents": [{"role": "user", "parts": parts}], "generationConfig": config}}

    def fal(self):
        if not re.fullmatch(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)+", self.model):
            raise GenerationError("invalid_parameter")
        body = {"prompt": self.prompt}
        used = set()
        if self.ref:
            if self.model not in ("fal-ai/flux/dev/image-to-image", "fal-ai/flux/schnell/redux", "fal-ai/flux/dev/redux"):
                raise GenerationError("unsupported_reference")
            raw, mime, _ = self.ref
            body["image_url"] = f"data:{mime};base64," + base64.b64encode(raw).decode()
        if self.model.startswith("fal-ai/flux/"):
            body["num_images"] = self.n
            used.add("n")
            if self.dims:
                body["image_size"] = self.dims
                used.add("size")
            if type(self.seed) is int:
                body["seed"] = self.seed
                used.add("seed")
        self.dropped("async", used)
        return self.root + "/" + self.model, {"json": body}
