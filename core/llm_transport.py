"""LLM HTTP, proxy, vision client construction and lifecycle."""
from __future__ import annotations


def _get_proxy_url() -> str | None:
    """读取代理配置，未启用时返回 None（vision client 专用；preset clients 在 model_registry 中建）"""
    from core.model_network import model_proxy_settings
    return model_proxy_settings()[1]


def _make_http_client(proxy_url: str | None) -> httpx.AsyncClient:
    from core.model_network import make_model_http_client
    base_timeout = httpx.Timeout(timeout=_DEFAULT_CALL_TIMEOUT, connect=10.0)
    return make_model_http_client(proxy_url, base_timeout)


def _get_client() -> AsyncOpenAI:
    """薄封装：返回 chat preset 的 AsyncOpenAI 实例。
    保留此函数使外部少数直接调用者（和旧测试）不需要改动。
    """
    return get_model_client("chat").client


class VisionRouteError(RuntimeError):
    """A vision purpose has no usable connection; callers must not fall back silently.

    Falling back to the text preset would send image blocks to the main chat
    model, which looks like a working local route while never reaching it.
    """

    def __init__(self, purpose: str | None, reason: str):
        self.purpose = purpose or ""
        self.reason = reason
        super().__init__(f"vision route unavailable purpose={self.purpose!r} reason={reason}")


def _is_loopback_base_url(base_url: object) -> bool:
    from core.model_network import is_loopback_url
    return is_loopback_url(base_url)


def _resolve_vision_config(vision_purpose: str | None = None) -> dict:
    """Resolve a vision connection; ``vision_purpose`` uses image_presets routes."""
    if vision_purpose:
        from core.image_presets import resolve_purpose
        try:
            route = resolve_purpose(vision_purpose)
        except KeyError:
            return {}
        if route.get("kind") != "vision":
            return {}
        cfg = dict(route.get("config") or {})
        from core.image_presets import CAMERA_PURPOSES, video_call_ready
        if vision_purpose in CAMERA_PURPOSES:
            if not video_call_ready(cfg)[0]:
                return {}
            cfg["_local_only"] = True
        # Any loopback vision connection must bypass the proxy and skip retries,
        # not just video_call: a global proxy set to follow_global/auto otherwise
        # swallows 127.0.0.1 requests, so a local image model is never reached.
        if _is_loopback_base_url(cfg.get("base_url")):
            cfg["_local_only"] = True
        return cfg
    return dict(get_config().get("vision") or {})


def _get_vision_client(cfg: dict | None = None) -> AsyncOpenAI | None:
    """获取视觉模型客户端，未配置时返回None"""
    global _vision_client
    cfg = dict(get_config().get("vision") or {}) if cfg is None else dict(cfg)
    if not cfg.get("enabled", False):
        return None
    base_url = str(cfg.get("base_url") or "")
    if not base_url or not cfg.get("model"):
        return None
    key = (base_url, str(cfg.get("api_key") or ""), bool(cfg.get("_local_only")))
    cached = _vision_clients.get(key)
    if cached is not None:
        return cached
    if _vision_client is not None:
        # Tests (and reload) inject a single shared client; reuse it when the
        # cache is empty so existing monkeypatches keep working.
        if not _vision_clients and not cfg.get("_local_only"):
            return _vision_client
    proxy_url = None if cfg.get("_local_only") else _get_proxy_url()
    http_client = _make_http_client(proxy_url)
    client = AsyncOpenAI(
        api_key=cfg.get("api_key") or "none",
        base_url=base_url,
        http_client=http_client,
        max_retries=0 if cfg.get("_local_only") else 2,
    )
    _vision_clients[key] = client
    if _vision_client is None:
        _vision_client = client
        logger.info(f"[llm_client] Vision客户端已初始化: {cfg.get('model')}")
    return client


async def reload_client() -> None:
    """
    重置所有 LLM 客户端（代理/API Key 配置变更后调用）。
    下次调用时将按最新 config 重建。
    """
    global _vision_client
    retired_vision = [_vision_client] if _vision_client is not None else []
    retired_vision.extend(_vision_clients.values())
    _vision_client = None
    _vision_clients.clear()
    retired_models = reload_registry()

    retired_clients = [mc.client for mc in retired_models]
    retired_clients.extend(retired_vision)
    seen: set[int] = set()
    closed = 0
    for client in retired_clients:
        identity = id(client)
        if identity in seen:
            continue
        seen.add(identity)
        from core.llm_turn_route import defer_client_close
        if defer_client_close(client):
            continue
        try:
            close = getattr(client, "close", None) or getattr(client, "aclose", None)
            if not callable(close):
                raise TypeError(f"client {type(client).__name__} has no async close method")
            await close()
            closed += 1
        except Exception as exc:
            logger.warning("[llm_client] 关闭旧客户端失败: %s", exc)
    logger.info(
        "[llm_client] 客户端已重置并关闭 %d 个旧连接池，下次请求按最新配置重建",
        closed,
    )
