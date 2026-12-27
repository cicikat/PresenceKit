"""
core/memory/embedding.py
========================
Single boundary for all text→vector encoding. No other module may call embedding
HTTP endpoints directly — import embed() from here instead.
"""
from __future__ import annotations

import asyncio
import logging
import time

logger = logging.getLogger(__name__)

# A turn holds the conversation lock across recall. Bound the entire batch
# sequence, including slow trickle responses that evade socket read timeouts.
_TIMEOUT_S = 3.0
_CLOSE_TIMEOUT_S = 0.5
_COOLDOWN_S = 30.0
_cooldowns: dict[tuple[str, str, int], float] = {}


class EmbeddingUnavailable(Exception):
    """Raised when the provider is unreachable, misconfigured, or unimplemented."""


def connection_configured(cfg: dict) -> bool:
    """Example credentials are unconfigured, never a reason to contact a provider."""
    values = [str(cfg.get(key) or "").strip() for key in ("base_url", "api_key", "model")]
    return all(value and not value.upper().startswith(("YOUR_", "YOUR-")) for value in values)


async def embed(texts: list[str]) -> list[list[float]]:
    """Encode texts into embedding vectors. Raises EmbeddingUnavailable on failure."""
    cfg = _load_config()
    kind = cfg.get("provider_kind", "")
    if kind == "openai_compat":
        return await _embed_openai_compat(texts, cfg)
    if kind == "self_hosted":
        raise EmbeddingUnavailable("self_hosted provider not implemented in stage A")
    raise EmbeddingUnavailable(
        f"embedding.provider_kind={kind!r} not configured or unknown"
    )


def _load_config() -> dict:
    try:
        from core.config_loader import get_config
        cfg = get_config().get("embedding", {})
        if not cfg:
            raise EmbeddingUnavailable("embedding block missing in config.yaml")
        return cfg
    except EmbeddingUnavailable:
        raise
    except Exception as e:
        raise EmbeddingUnavailable(f"cannot load embedding config: {e}") from e


async def _embed_openai_compat(texts: list[str], cfg: dict) -> list[list[float]]:
    if not connection_configured(cfg):
        raise EmbeddingUnavailable("embedding config requires usable base_url, api_key, and model")
    try:
        from openai import AsyncOpenAI
    except ImportError as e:
        raise EmbeddingUnavailable("openai package not installed") from e

    base_url: str = cfg["base_url"].strip()
    api_key: str = cfg["api_key"].strip()
    model: str = cfg["model"].strip()
    key = (base_url, model, hash(api_key))
    now = time.monotonic()
    if _cooldowns.get(key, 0) > now:
        raise EmbeddingUnavailable("embedding provider cooling down")
    _cooldowns.pop(key, None)

    from core.api_call_log import append

    async def encode_batches(client, batch_size: int) -> list[list[float]]:
        results = []
        for i in range(0, len(texts), batch_size):
            batch = texts[i : i + batch_size]
            resp = await client.embeddings.create(model=model, input=batch)
            if len(resp.data) != len(batch):
                raise ValueError("incomplete embedding response")
            results.extend(item.embedding for item in resp.data)
        return results

    started_at = time.perf_counter()
    client = None
    try:
        batch_size = max(1, int(cfg.get("batch_size", 32)))
        client = AsyncOpenAI(base_url=base_url, api_key=api_key, timeout=_TIMEOUT_S, max_retries=0)
        results = await asyncio.wait_for(encode_batches(client, batch_size), _TIMEOUT_S)
    except Exception as exc:
        from openai import APIConnectionError

        # Input errors (e.g. a single oversized document) must not disable recall.
        status = getattr(exc, "status_code", None)
        if isinstance(exc, (asyncio.TimeoutError, OSError, APIConnectionError)) or (
            isinstance(status, int) and (status in (408, 429) or status >= 500)
        ):
            now = time.monotonic()
            for expired, until in list(_cooldowns.items()):
                if until <= now:
                    _cooldowns.pop(expired, None)
            _cooldowns[key] = now + _COOLDOWN_S
        append(caller="embedding", purpose="encode", provider="openai_compat", model=model,
               duration_ms=int((time.perf_counter() - started_at) * 1000), ok=False,
               output_hint=type(exc).__name__)
        raise EmbeddingUnavailable(f"embedding API call failed: {type(exc).__name__}") from exc
    finally:
        if client is not None:
            try:
                await asyncio.wait_for(client.close(), _CLOSE_TIMEOUT_S)
            except Exception as exc:
                logger.warning("embedding client close failed error_type=%s", type(exc).__name__)
    append(caller="embedding", purpose="encode", provider="openai_compat", model=model,
           duration_ms=int((time.perf_counter() - started_at) * 1000), ok=True,
           output_hint=f"{len(texts)}_texts")
    return results
