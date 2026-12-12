"""One provider attempt, at most one explicitly justified protocol switch."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time

import httpx

from core import api_call_log
from core.errors.faults import classify_media_error
from core.no_outbound import assert_outbound_allowed
from .errors import GenerationError, provider_error
from .result import MAX_TOTAL, Result, inspect_image, normalize
from .routes import remember, routes

log = logging.getLogger(__name__)
_MAX_RESPONSE = MAX_TOTAL * 4 // 3 + 1024 * 1024
_POLL_SECONDS = 2
_MAX_POLLS = 55


async def _json(client, method, url, headers, secret, **kwargs):
    assert_outbound_allowed("image_generation")
    if hasattr(client, "stream"):
        async with client.stream(method, url, headers=headers, follow_redirects=False, **kwargs) as reply:
            status = reply.status_code
            limit = _MAX_RESPONSE if status < 400 else 16384
            if reply.headers.get("content-encoding", "identity").lower() != "identity":
                raise GenerationError("invalid_response")
            content = bytearray()
            async for chunk in reply.aiter_bytes(65536):
                if len(content) + len(chunk) > limit:
                    if status >= 400:
                        raise provider_error({}, status, secret=secret)
                    raise GenerationError("too_large")
                content.extend(chunk)
        try:
            payload = json.loads(content)
        except (ValueError, UnicodeError, RecursionError):
            if status >= 400:
                raise provider_error(content[:2048].decode(errors="replace"), status, secret=secret) from None
            raise GenerationError("invalid_response") from None
    else:
        response = await getattr(client, method.lower())(url, headers=headers, **kwargs)
        status = getattr(response, "status_code", 200)
        payload = response.json()
    if status < 200 or status >= 300:
        raise provider_error(payload, status, secret=secret)
    if not isinstance(payload, dict):
        raise GenerationError("invalid_response")
    if payload.get("error"):
        raise provider_error(payload, status, secret=secret)
    return payload


async def _queue(client, req, headers, secret):
    url, params = req.fal()
    submitted = await _json(client, "POST", url, headers, secret, **params)
    job = submitted.get("request_id")
    if not isinstance(job, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,160}", job):
        raise GenerationError("invalid_response")
    # fal status/cancel URLs use owner/app, never a nested endpoint path.
    # Do not forward credentials to any server-supplied callback URL.
    root = req.root + "/" + "/".join(req.model.split("/")[:2]) + "/requests/" + job
    done = False
    try:
        for _ in range(_MAX_POLLS):
            await asyncio.sleep(_POLL_SECONDS)
            state = await _json(client, "GET", root + "/status", headers, secret)
            status = state.get("status")
            if status == "COMPLETED":
                done = True
                return await _json(client, "GET", root, headers, secret)
            if status not in ("IN_QUEUE", "IN_PROGRESS"):
                done = True
                raise GenerationError("async_failed")
        raise asyncio.TimeoutError
    finally:
        if not done:
            try:
                await asyncio.wait_for(client.put(root + "/cancel", headers=headers, follow_redirects=False), 2)
            except Exception:
                log.info("image queue cancellation unconfirmed")


async def _attempt(req, protocol, factory):
    if protocol in ("venice", "runware"):
        if protocol == "venice":
            from core.venice_images import request_image
        else:
            from core.runware_images import request_image
        raw = await request_image(req.prompt, req.preset, image_bytes=req.ref, width=req.width, height=req.height)
        return Result([await asyncio.to_thread(inspect_image, raw)], protocol)
    client = factory(None, httpx.Timeout(120, connect=10))
    secret = req.preset.get("api_key", "")
    headers = req.headers(protocol)
    try:
        if protocol == "async":
            payload = await _queue(client, req, headers, secret)
        else:
            if protocol == "images":
                url, kw = req.images()
            elif protocol == "chat":
                url, kw = req.chat()
            else:
                url, kw = req.native(protocol)
            payload = await _json(client, "POST", url, headers, secret, **kw)
    finally:
        await client.aclose()
    return await normalize(payload, protocol, secret)


def _classify(exc, preset):
    if isinstance(exc, GenerationError):
        err = exc
    elif isinstance(exc, (asyncio.TimeoutError, TimeoutError, httpx.TimeoutException)):
        err = GenerationError("timeout")
    elif isinstance(exc, httpx.HTTPStatusError):
        err = provider_error({}, exc.response.status_code)
    elif isinstance(exc, httpx.RequestError):
        err = GenerationError("network")
    else:
        name = getattr(exc, "error_category", "")
        err = GenerationError({"insufficient_balance": "insufficient_balance", "auth": "authentication",
                               "timeout": "timeout", "rate_limit": "rate_limit"}.get(name, "upstream"))
    err.error_info = classify_media_error(
        exc if not isinstance(exc, GenerationError) else err,
        operation="image.generate", provider=preset.get("provider_kind", "auto"),
        model=preset["model"], task_submitted=True)
    return err


async def generate(req, char_id, factory, timeout):
    preset = req.preset
    choices, cached, ticket = routes(preset, char_id, bool(req.ref))
    deadline = time.monotonic() + timeout
    for index, protocol in enumerate(choices):
        started = time.monotonic()
        failure = None
        try:
            result = await asyncio.wait_for(_attempt(req, protocol, factory), max(0, deadline - started))
        except Exception as exc:
            failure = _classify(exc, preset)
            failure.protocol = protocol
            failure.cache_hit = cached and index == 0
            failure.fallback = bool(index)
        else:
            result.cache_hit = cached and index == 0
            result.fallback = bool(index)
            remember(ticket, protocol)
        origin = "fallback" if index else "cache" if cached else "primary"
        hint = failure.summary if failure else f"{len(result.images)} images"
        if protocol not in ("venice", "runware"):
            api_call_log.append(
                caller="image_gen", purpose="generate_image", provider=preset.get("provider_kind", "auto"),
                model=preset["model"], protocol=protocol, duration_ms=int((time.monotonic() - started) * 1000),
                ok=not failure, output_hint=origin + " " + hint, error_category=failure.error_category if failure else "")
        log.info("image protocol=%s route=%s status=%s %s", protocol, origin,
                 failure.error_category if failure else "ok", hint)
        if not failure:
            return result
        if not (failure.incompatible and index == 0 and len(choices) > 1):
            if index:
                failure.args = ("已自动切换协议，" + str(failure),)
            raise failure from None
