"""One explicitly requested public image in the originating owner chat."""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from io import BytesIO
import ipaddress
import json
import re
import socket
from urllib.parse import urlsplit

import aiohttp
from aiohttp.abc import AbstractResolver
from yarl import URL

from core.no_outbound import assert_outbound_allowed
from core.tools.tool_result import ToolResult

_TOOL = "attach_web_image"
_MAX_BYTES = 5 * 1024 * 1024
_MAX_PIXELS = 8_000_000
_CANDIDATES = 3
_FORMATS = {
    "image/png": ("PNG", ".png"),
    "image/jpeg": ("JPEG", ".jpg"),
    "image/webp": ("WEBP", ".webp"),
}
_QUERY = r"([\w\- ]{1,100}?)"
_COMMANDS = (
    re.compile(r"/搜图 +" + _QUERY),
    re.compile(r"(?:请|帮我|请帮我) *(?:上网|在网上|从网上|去网上) *(?:搜索|搜|找) *(?:一张)?" +
               _QUERY + r"(?:的)?(?:图片|图|照片)[，, ]*(?:并)?发(?:给我|到这里|到这儿)[。！!]?"),
)


@dataclass
class _Grant:
    uid: str
    char_id: str
    query: str
    session: str
    used: bool = field(default=False, init=False)


_active: ContextVar[_Grant | None] = ContextVar("private_web_image", default=None)
_session: ContextVar[str] = ContextVar("web_image_session_digest", default="")


def session_digest(credential):
    # Scope is also checked against owner and character by the artifact index.
    # A refreshed grant for the original authenticated client stays usable.
    from core.conversation_control import credential_id
    return credential_id(credential) if credential else ""


@contextmanager
def bind_session(credential):
    token = _session.set(session_digest(credential))
    try:
        yield
    finally:
        _session.reset(token)


def active_session_digest():
    return _session.get()


@contextmanager
def owner_turn(*, raw_text, scope, provenance, live_channel, event_context, enabled):
    grant = None
    session = _session.get()
    if (enabled and session and provenance in {"desktop", "mobile"} and live_channel == provenance
            and getattr(event_context, "actor", None) == "user"
            and getattr(event_context, "kind", None) == "user_message"
            and getattr(scope, "domain", None) == "reality"):
        for pattern in _COMMANDS:
            match = pattern.fullmatch(raw_text.strip())
            if match:
                query = match[1].strip()
                if query:
                    grant = _Grant(scope.uid, scope.character_id, query, session)
                break
    token = _active.set(grant)
    try:
        yield
    finally:
        if grant is not None:
            grant.used = True
        _active.reset(token)


def _allowed(uid, char_id, autonomy=False):
    grant = _active.get()
    return bool(not autonomy and grant and not grant.used and
                (uid, char_id, _session.get()) == (grant.uid, grant.char_id, grant.session))


class UnsafeImage(ValueError):
    pass


def _public_ip(raw):
    try:
        ip = ipaddress.IPv4Address(raw)
    except ValueError as exc:
        raise UnsafeImage("not public IPv4") from exc
    if not ip.is_global or ip.is_multicast or ip.is_reserved:
        raise UnsafeImage("not public IPv4")
    return str(ip)


class _PublicResolver(AbstractResolver):
    async def resolve(self, host, port=0, family=socket.AF_INET):
        candidates = await asyncio.get_running_loop().getaddrinfo(
            host, port, family=socket.AF_INET, type=socket.SOCK_STREAM)
        return [
            {"hostname": host, "host": _public_ip(addr[0]), "port": port,
             "family": af, "proto": proto, "flags": socket.AI_NUMERICHOST}
            for af, _, proto, _, addr in candidates
        ]

    async def close(self):
        pass


def _url(raw):
    if not isinstance(raw, str) or len(raw) > 3072 or re.search(r"[\x00-\x20\x7f\\]", raw):
        raise UnsafeImage("invalid URL")
    try:
        parts = urlsplit(raw)
        url = URL(raw).with_fragment(None)
        host = url.raw_host or ""
        if (parts.scheme != "https" or url.scheme != "https" or parts.username is not None
                or url.port != 443 or len(host) > 253
                or not re.fullmatch(r"[a-z0-9.-]+", host, re.I)
                or not re.search(r"\.[a-z][a-z0-9-]*$", host, re.I)):
            raise UnsafeImage("not a public HTTPS hostname")
        if host.endswith((".local", ".localhost", ".internal", ".home", ".onion", ".test")):
            raise UnsafeImage("not a public HTTPS hostname")
        return url
    except ValueError as exc:
        raise UnsafeImage("invalid HTTPS URL") from exc


async def _download(session, url):
    assert_outbound_allowed("web_image_download")
    async with session.get(url, allow_redirects=False) as response:
        mime = response.content_type
        if (response.status != 200 or mime not in _FORMATS
                or response.headers.get("Content-Encoding", "identity").lower() != "identity"
                or (response.content_length is not None and response.content_length > _MAX_BYTES)):
            raise UnsafeImage("invalid response")
        data = bytearray()
        async for chunk in response.content.iter_chunked(65536):
            data.extend(chunk)
            if len(data) > _MAX_BYTES:
                raise UnsafeImage("image too large")
        return bytes(data), mime


def _clean_image(data, mime):
    from PIL import Image, ImageOps

    fmt, ext = _FORMATS[mime]
    try:
        image = Image.open(BytesIO(data), formats=(fmt,))
    except Image.DecompressionBombError as exc:
        raise UnsafeImage("image dimensions rejected") from exc
    with image:
        if (image.format != fmt or image.width * image.height > _MAX_PIXELS
                or image.width > 4096 or image.height > 4096
                or getattr(image, "n_frames", 1) != 1):
            raise UnsafeImage("image format, size or frame rejected")
        oriented = ImageOps.exif_transpose(image)
        normalized = oriented.convert("RGB" if fmt == "JPEG" else "RGBA")
        normalized.info.clear()
        output = BytesIO()
        normalized.save(output, format=fmt)
    cleaned = output.getvalue()
    if not cleaned or len(cleaned) > _MAX_BYTES:
        raise UnsafeImage("encoded image too large")
    return cleaned, ext


def _search_images(query):
    from ddgs import DDGS
    from core.proxy_config import get_aiohttp_proxy

    return DDGS(proxy=get_aiohttp_proxy(), timeout=5).images(query, max_results=_CANDIDATES)


def _outcome(status, **fields):
    content = json.dumps({"status": status, **fields}, ensure_ascii=False)
    return ToolResult(raw_data=content, safe_summary=content,
                      meta={"validity": "current_turn" if status == "attached" else "execution_failed"})


async def _fetch_and_attach(grant):
    assert_outbound_allowed("web_image_search")
    try:
        candidates = await asyncio.wait_for(asyncio.to_thread(_search_images, grant.query), timeout=6)
    except Exception:
        return _outcome("search_failed")
    if not isinstance(candidates, list):
        return _outcome("search_failed")
    from core.tools.chat_artifacts import store_web_image
    connector = aiohttp.TCPConnector(
        resolver=_PublicResolver(), use_dns_cache=False, family=socket.AF_INET,
    )
    async with aiohttp.ClientSession(
        connector=connector, trust_env=False, auto_decompress=False,
        cookie_jar=aiohttp.DummyCookieJar(), timeout=aiohttp.ClientTimeout(total=4),
        headers={"Accept": ", ".join(_FORMATS), "Accept-Encoding": "identity"},
    ) as session:
        for item in candidates[:_CANDIDATES]:
            if not isinstance(item, dict):
                continue
            try:
                url = _url(item.get("image"))
                raw, mime = await _download(session, url)
                data, ext = await asyncio.to_thread(_clean_image, raw, mime)
            except ImportError:
                return _outcome("image_decoder_unavailable")
            except (aiohttp.ClientError, ValueError, OSError, SyntaxError, TimeoutError):
                continue
            card = store_web_image(data, ext=ext, source_host=url.raw_host, source_session=grant.session,
                                   user_id=grant.uid, char_id=grant.char_id)
            return _outcome("attached", artifact_id=card["id"], source_host=card["source_host"])
    return _outcome("no_safe_image")


async def _invoke(call):
    if call.is_group or not _allowed(call.user_id, call.char_id) or call.tool_args:
        raise PermissionError("当前私聊没有本轮搜图授权")
    grant = _active.get()
    grant.used = True
    return await _fetch_and_attach(grant)


def register_tools(registry):
    registry[_TOOL] = {
        "func": _invoke, "invoke": _invoke,
        "category": "info", "config_group": "web_search",
        "description": "按用户本轮明确授权的原文关键词搜公开图片，安全下载一张并附到本次私聊回复。无需传参数。",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        "effect": "write", "allow_in_group": False, "loop_owner_only": True,
        "allowed_origins": {"assistant_loop", "assistant_loop_relay"},
        "principal_allowed": _allowed, "trace_args": [], "trace_result": False,
        "echo_event_log": False, "receipt_validity_mode": "tool_result",
    }
