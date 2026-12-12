"""Uncredentialed, direct public downloads. Preserve Host/TLS and pin DNS per hop."""
from __future__ import annotations

import asyncio
import ipaddress
import re
import socket

import aiohttp
from aiohttp.abc import AbstractResolver
from yarl import URL

from core.no_outbound import assert_outbound_allowed
from .errors import GenerationError


def _checked_ip(value):
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        raise GenerationError("unsafe_url") from None
    if (not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_link_local
            or ip.is_loopback or ip.is_unspecified or "%" in value
            or (ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo))
            or (ip.version == 4 and ip in ipaddress.ip_network("192.0.0.0/24"))):
        raise GenerationError("unsafe_url")
    return str(ip)


class PublicResolver(AbstractResolver):
    async def resolve(self, host, port=0, family=socket.AF_UNSPEC):
        records = await asyncio.get_running_loop().getaddrinfo(
            host, port, family=family, type=socket.SOCK_STREAM)
        return [dict(hostname=host, host=_checked_ip(addr[0]), port=port,
                     family=af, proto=proto, flags=socket.AI_NUMERICHOST)
                for af, _, proto, _, addr in records]

    async def close(self):
        pass


def target(raw, previous=None):
    if not isinstance(raw, str) or len(raw) > 8192 or re.search(r"[\x00-\x20\x7f\\]", raw):
        raise GenerationError("unsafe_url")
    try:
        url = URL(raw, encoded=True)
        if previous is not None:
            url = previous.join(url)
        host = url.raw_host or ""
        if (url.scheme not in ("http", "https") or url.user is not None or url.password is not None
                or url.port != (443 if url.scheme == "https" else 80)
                or (previous and previous.scheme == "https" and url.scheme == "http")
                or not host or len(host) > 253):
            raise GenerationError("unsafe_url")
        if ":" in host or re.fullmatch(r"[0-9.]+", host):
            _checked_ip(host)
        elif (not re.fullmatch(r"[a-z0-9.-]+\.[a-z][a-z0-9-]*", host, re.I)
              or host.lower().endswith((".internal", ".local", ".localhost", ".onion", ".home"))):
            raise GenerationError("unsafe_url")
        return url.with_fragment(None)
    except (ValueError, UnicodeError):
        raise GenerationError("unsafe_url") from None


async def _fetch(session, url, limit):
    for hop in range(4):
        assert_outbound_allowed("generated_image_download")
        async with session.get(url, allow_redirects=False) as response:
            if response.status in (301, 302, 303, 307, 308):
                if hop == 3 or not response.headers.get("Location"):
                    raise GenerationError("unsafe_url")
                url = target(response.headers["Location"], url)
                continue
            if response.status != 200:
                raise GenerationError("upstream", f"图片下载 HTTP {response.status}")
            if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                raise GenerationError("invalid_image")
            if (response.content_length or 0) > limit:
                raise GenerationError("too_large")
            data = bytearray()
            async for piece in response.content.iter_chunked(65536):
                if len(data) + len(piece) > limit:
                    raise GenerationError("too_large")
                data.extend(piece)
            return bytes(data)


async def download(raw, limit):
    url = target(raw)
    connector = aiohttp.TCPConnector(resolver=PublicResolver(), use_dns_cache=False, force_close=True)
    try:
        async with aiohttp.ClientSession(
            connector=connector, trust_env=False, auto_decompress=False, cookie_jar=aiohttp.DummyCookieJar(),
            headers={"Accept-Encoding": "identity"}, timeout=aiohttp.ClientTimeout(total=25, connect=8)
        ) as session:
            return await _fetch(session, url, limit)
    except aiohttp.ClientError:
        raise GenerationError("network") from None
