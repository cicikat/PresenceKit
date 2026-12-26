"""Named image connections and purpose routes.

``image_presets.presets`` holds named connections (``kind: vision|ocr``).
``image_presets.routes`` maps purposes to those names.

When the named block is absent or has no presets, connections and routes are
synthesized from ``vision:``, ``image_recognition:`` and
``phone_control_vision:`` so runtime semantics stay unchanged.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import re
from copy import deepcopy
from urllib.parse import urlsplit

from core import config_loader


def get_config() -> dict:
    """Look the loader up at call time.

    Binding ``config_loader.get_config`` into this module at import time made the
    repo-wide ``monkeypatch.setattr("core.config_loader.get_config", ...)`` a
    no-op here: routes resolved against the real sandbox config while the test
    believed it had supplied one.
    """
    return config_loader.get_config()

PURPOSES = (
    "chat_upload",
    "life_diet",
    "life_cart",
    "life_bill",
    "phone_automation",
    "video_call",
    "video_call_tool",
    "screen",
    "computer_use",
    "artifact_vision",
)
CAMERA_PURPOSES = ("video_call", "video_call_tool")
# Every screenshot chain — the on-demand tool (desktop and phone), the shadow
# ingress, and phone automation — shares one route, and may name one fallback.
SCREEN_PURPOSES = ("screen",)
FALLBACK_PURPOSES = frozenset((*SCREEN_PURPOSES, "chat_upload"))
VISION_KINDS = frozenset({"vision"})
OCR_KINDS = frozenset({"ocr"})
KINDS = VISION_KINDS | OCR_KINDS
ALIASES = ("general", "ocr", "phone")
NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")

_VISION_FIELDS = (
    "kind", "enabled", "provider", "api_protocol", "model", "base_url", "api_key",
)
_OCR_FIELDS = (
    "kind", "provider", "api_protocol", "model", "base_url", "endpoint_url", "api_key",
)
_VISION_PROTOCOLS = frozenset({"chat_completions", "responses", "anthropic_messages"})
_OCR_PROTOCOLS = frozenset({"chat_completions", "glm_layout_parsing"})


def catalog(config: dict | None = None) -> dict:
    """Return ``{presets, routes, synthesized}`` without mutating config."""
    config = get_config() if config is None else config
    block = config.get("image_presets")
    stored_presets = block.get("presets") if isinstance(block, dict) else None
    if isinstance(stored_presets, dict) and stored_presets:
        presets = {
            name: _normalize_preset(payload)
            for name, payload in stored_presets.items()
            if isinstance(name, str) and isinstance(payload, dict)
        }
        routes = _default_routes(config, presets)
        stored_routes = block.get("routes") if isinstance(block.get("routes"), dict) else {}
        for purpose, name in stored_routes.items():
            if purpose in PURPOSES and isinstance(name, str) and name in presets:
                routes[purpose] = name
        _inherit_routes(routes, stored_routes)
        fallbacks = _read_fallbacks(block, presets, routes)
        return {"presets": presets, "routes": routes, "fallbacks": fallbacks,
                "synthesized": False}
    synthesized = _synthesize(config)
    _inherit_routes(synthesized["routes"], {})
    return {**synthesized, "fallbacks": {}, "synthesized": True}


def _inherit_routes(routes: dict, stored_routes: dict) -> None:
    """An unset derived route follows its parent; an explicit empty stays off."""
    if "video_call_tool" not in stored_routes and not routes.get("video_call_tool"):
        routes["video_call_tool"] = routes.get("video_call", "")
    # phone_automation predates the unified screen route; until the owner saves
    # the new row once, keep their phone-automation model answering screenshots.
    if "screen" not in stored_routes and not routes.get("screen"):
        routes["screen"] = routes.get("phone_automation", "")
    # Artifact / sandbox-screenshot inspection follows the same derivation
    # pattern: artifact_vision -> screen -> chat_upload -> the synthesized
    # legacy ``vision:`` connection behind chat_upload. An explicit route
    # (including an explicit empty handled by the caller) always wins.
    if "artifact_vision" not in stored_routes and not routes.get("artifact_vision"):
        routes["artifact_vision"] = _artifact_parent(routes)


def _artifact_parent(routes: dict) -> str:
    return routes.get("screen") or routes.get("chat_upload", "")


def _read_fallbacks(block: dict, presets: dict, routes: dict) -> dict:
    """Second connection per purpose; never the primary, never a non-vision kind."""
    stored = block.get("fallbacks") if isinstance(block.get("fallbacks"), dict) else {}
    chosen = {}
    for purpose, name in stored.items():
        if purpose not in FALLBACK_PURPOSES or not isinstance(name, str):
            continue
        if name not in presets or name == routes.get(purpose):
            continue
        if presets[name].get("kind") != "vision":
            continue
        if purpose == "chat_upload":
            primary = presets.get(routes.get(purpose), {})
            if primary.get("kind") != "vision" or not local_only(presets[name]):
                continue
        chosen[purpose] = name
    return chosen


def snapshot(config: dict | None = None) -> dict:
    """Admin/observation view: masked keys, purpose table, ready flags."""
    config = get_config() if config is None else config
    cat = catalog(config)
    presets = {
        name: _mask_preset(preset, _configured_vision_protocol(config, name))
        for name, preset in cat["presets"].items()
    }
    purposes = []
    for purpose in PURPOSES:
        name = cat["routes"].get(purpose, "")
        preset = cat["presets"].get(name, {})
        diagnostics = {}
        if purpose in CAMERA_PURPOSES:
            ready = video_call_ready(preset)[0]
        elif purpose == "chat_upload":
            ready = connection_ready(preset) if preset else False
            diagnostics["native_policy"] = chat_upload_plan("preview", config=config)["skip"]
        elif purpose == "artifact_vision":
            raw = (config.get("image_presets") or {}).get("routes") or {}
            ready = preset.get("kind") == "vision" and connection_ready(preset)
            diagnostics = {
                "inherited": cat["synthesized"] or "artifact_vision" not in raw,
                "inherit_connection": _artifact_parent(cat["routes"]),
            }
        elif purpose == "computer_use":
            mode, reason = computer_use_transport(preset, _configured_vision_protocol(config, name))
            ready = mode != "unavailable"
            diagnostics = {"transport_mode": mode, "blocking_reason": reason}
        else:
            ready = connection_ready(preset) if preset else False
        fallback = cat["fallbacks"].get(purpose, "")
        purposes.append({
            "purpose": purpose,
            "connection": name,
            "kind": preset.get("kind", ""),
            "ready": ready,
            "fallback": fallback,
            "fallback_ready": connection_ready(cat["presets"].get(fallback)) if fallback else False,
            "supports_fallback": purpose in FALLBACK_PURPOSES,
            "group": ("camera" if purpose in CAMERA_PURPOSES
                      else "screen" if purpose in SCREEN_PURPOSES else "other"),
            "is_local": bool(preset.get("is_local")) if preset else False,
            "fallback_is_local": bool(cat["presets"].get(fallback, {}).get("is_local")) if fallback else False,
            "source": "image_presets" if not cat["synthesized"] else "legacy",
            **diagnostics,
        })
    return {
        "synthesized": cat["synthesized"],
        "chat_native": (config.get("image_presets") or {}).get("chat_native", True) is True,
        "chat_index": (config.get("image_presets") or {}).get("chat_index") is True,
        "presets": presets,
        "routes": dict(cat["routes"]),
        "fallbacks": dict(cat["fallbacks"]),
        "purposes": purposes,
    }


def resolve_purpose(purpose: str, config: dict | None = None) -> dict:
    if purpose not in PURPOSES:
        raise KeyError(purpose)
    config = get_config() if config is None else config
    cat = catalog(config)
    name = cat["routes"].get(purpose)
    if not name or name not in cat["presets"]:
        raise KeyError(purpose)
    preset = deepcopy(cat["presets"][name])
    return {
        "purpose": purpose,
        "name": name,
        "kind": preset.get("kind", "vision"),
        "config": preset,
        "ready": connection_ready(preset),
        "synthesized": cat["synthesized"],
    }


def resolve_purpose_chain(purpose: str, config: dict | None = None) -> list[dict]:
    """Ordered connections to try: the primary first, then its fallback if any.

    Screenshot chains walk this instead of calling :func:`resolve_purpose` once,
    so a local model that is down hands off to a remote one. An empty list means
    nothing is routed — callers must fail loudly rather than reach for a default.
    """
    if purpose not in PURPOSES:
        raise KeyError(purpose)
    config = get_config() if config is None else config
    cat = catalog(config)
    chain: list[dict] = []
    try:
        chain.append({**resolve_purpose(purpose, config), "route_role": "primary"})
    except KeyError:
        pass
    name = cat["fallbacks"].get(purpose)
    if name and name in cat["presets"]:
        preset = deepcopy(cat["presets"][name])
        chain.append({"purpose": purpose, "name": name, "route_role": "fallback",
                      "kind": preset.get("kind", "vision"), "config": preset,
                      "ready": connection_ready(preset),
                      "synthesized": cat["synthesized"]})
    return chain


def local_only(config):
    from core.model_network import is_loopback_url, private_node_url
    url = config.get("base_url") or ""
    return bool(config.get("is_local") or is_loopback_url(url) or private_node_url(url))


def chat_upload_plan(operation, *, char_id=None, target=None, config=None):
    """One policy for direct attachment and text-producing chat image operations."""
    from types import SimpleNamespace
    from core import config_loader, image_input, model_registry
    cfg = config_loader.get_config() if config is None else config
    chain = resolve_purpose_chain("chat_upload", cfg)
    if operation not in {"turn", "caption", "index", "reread", "preview"}:
        raise ValueError(operation)
    if not chain:
        return {"routes": [], "skip": "unconfigured"}
    primary = chain[0]
    if operation not in {"turn", "preview"}:
        reason = "description_required"
    elif (cfg.get("image_presets") or {}).get("chat_native", True) is not True:
        reason = "disabled"
    elif primary["kind"] != "vision":
        reason = "ocr"
    elif local_only(primary["config"]):
        reason = "local_only"
    elif operation == "preview":
        reason = "conditional"
    else:
        if target is None:
            try:
                target = SimpleNamespace(**model_registry.resolve_category_info("chat", char_id=char_id))
            except (ValueError, KeyError, RuntimeError, TypeError):
                target = None
        if target is not None and image_input.enabled(target):
            chain.insert(0, {"purpose": "chat_upload", "name": "chat", "kind": "native",
                             "route_role": "inline", "ready": True})
            reason = ""
        else:
            reason = "text_only"
    return {"routes": chain, "skip": reason}


def screen_vision_chain(config: dict | None = None) -> list[dict]:
    """The screen route's vision connections, primary first; ``[]`` when unrouted.

    Shared by every screenshot chain (shadow ingress, on-demand tool, phone
    automation) so none of them keeps its own copy of the route lookup. Gates
    such as ``visual_perception.enabled`` stay with the caller.
    """
    try:
        chain = resolve_purpose_chain("screen", config)
    except KeyError:
        return []
    return [row for row in chain if row.get("kind") == "vision"]


def aiohttp_error_category(exc: BaseException) -> str:
    """Classify a raw-aiohttp vision failure the way llm_client classifies its own.

    The screenshot chains talk to their models over plain aiohttp rather than the
    OpenAI SDK, so they cannot reuse ``error_category_for_exception``; without a
    shared vocabulary the fallback decision would differ per chain.
    """
    import asyncio

    import aiohttp
    from core.inference_resources import GpuResourceBusy
    from core.llm_protocol import _http_error_category

    if isinstance(exc, GpuResourceBusy):
        return str(exc)
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return "timeout"
    status = getattr(exc, "status", None)
    if isinstance(status, int):
        return _http_error_category(status)
    if isinstance(exc, aiohttp.ClientConnectionError):
        return "connection_error"
    if isinstance(exc, aiohttp.ClientError):
        return "protocol_incompatible"
    return "error"


def should_try_fallback(error_category: str) -> bool:
    """Reuse the text-model failover rules so one policy covers both.

    A reply the model did produce but we rejected (bad JSON, schema mismatch) is
    not a reason to pay a second provider for the same image.
    """
    from core.llm_failover import FAILOVER_ELIGIBLE
    return error_category in FAILOVER_ELIGIBLE


def resolve_connection(name: str, config: dict | None = None) -> dict:
    """Resolve a saved connection name or a general/ocr/phone alias."""
    if not isinstance(name, str) or not name:
        raise KeyError(name)
    config = get_config() if config is None else config
    cat = catalog(config)
    presets = cat["presets"]
    if name in presets:
        preset = deepcopy(presets[name])
        return {"name": name, **preset}
    if name == "phone":
        routed = cat["routes"].get("phone_automation")
        if routed in presets:
            preset = deepcopy(presets[routed])
            return {"name": routed, **preset}
        merged = _phone_merge(config)
        return {"name": "phone", **merged}
    if name in ("general", "ocr"):
        kind = "ocr" if name == "ocr" else "vision"
        for preset_name, preset in presets.items():
            if preset.get("kind") == kind:
                return {"name": preset_name, **deepcopy(preset)}
        if name == "general":
            return {"name": "general", **_general_from_vision(config)}
        return {"name": "ocr", **_ocr_from_recognition(config)}
    raise KeyError(name)


def connection_ready(preset: dict | None) -> bool:
    if not isinstance(preset, dict):
        return False
    kind = preset.get("kind") or "vision"
    if kind == "ocr":
        try:
            _ocr_request_url(preset)
        except ValueError:
            return False
        if not preset.get("model"):
            return False
        if preset.get("api_protocol", "glm_layout_parsing") == "glm_layout_parsing":
            return bool(preset.get("api_key"))
        return True
    if preset.get("enabled") is False:
        return False
    return bool(preset.get("base_url") and preset.get("model"))


def _configured_vision_protocol(config: dict, name: str) -> str | None:
    block = config.get("image_presets")
    presets = block.get("presets") if isinstance(block, dict) else None
    raw = presets.get(name) if isinstance(presets, dict) else None
    return raw.get("api_protocol") if isinstance(raw, dict) else None


def computer_use_transport(preset: dict | None, configured_protocol: str | None = None) -> tuple[str, str]:
    """Classify the selected preset. Cloud consent is checked by the task service."""
    from core.model_network import private_node_url

    if not preset:
        return "unavailable", "vision_not_configured"
    if (preset.get("kind") != "vision"
            or (configured_protocol or preset.get("api_protocol")) != "chat_completions"):
        return "unavailable", "chat_completions_required"
    if not connection_ready(preset) or not preset["model"].strip():
        return "unavailable", "connection_not_ready"
    url = preset["base_url"]
    if preset.get("is_local") is True:
        if camera_endpoint_type(preset) == "loopback" or private_node_url(url):
            return "local_private", ""
        return "unavailable", "private_endpoint_required"
    if _public_https_url(url):
        return "cloud_proxy", ""
    return "unavailable", "public_https_required"


def _public_https_url(url: str) -> bool:
    if any(ord(c) <= 32 or c in "\\%?#@" for c in url):
        return False
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").rstrip(".")
        if parsed.scheme != "https" or parsed.port == 0 or not host:
            return False
    except ValueError:
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        labels = host.split(".")
        return (len(labels) > 1 and all(labels) and not labels[-1].isdigit()
                and not host.endswith((".localhost", ".local", ".internal", ".ts.net")))
    return address.is_global and not address.is_multicast


def computer_use_ready(preset: dict | None) -> bool:
    return computer_use_transport(preset)[0] != "unavailable"


def computer_use_route(config: dict | None = None) -> dict:
    """Server-only resolved route. Contains the selected credential."""
    config = get_config() if config is None else config
    try:
        route = resolve_purpose("computer_use", config)
    except KeyError:
        return {}
    # The generic legacy resolver normalizes unknown protocols to Chat Completions.
    # Preserve the explicit value here so a misconfigured screenshot route fails closed.
    protocol = _configured_vision_protocol(config, route["name"])
    if protocol:
        route["config"]["api_protocol"] = protocol
    return route


def computer_use_connection(config: dict | None = None) -> dict | None:
    """Legacy desktop wire projection. Only direct private nodes get credentials."""
    preset = computer_use_route(config).get("config")
    if computer_use_transport(preset)[0] != "local_private":
        return None
    return {key: preset[key] for key in ("base_url", "model", "api_key")}


def video_call_ready(preset: dict | None) -> tuple[bool, str]:
    """Require an enabled Chat Completions connection with camera permission."""
    if not preset or preset.get("kind") != "vision":
        return False, "vision_connection_required"
    if not connection_ready(preset):
        return False, "connection_not_ready"
    if preset.get("api_protocol") != "chat_completions":
        return False, "chat_completions_required"
    if camera_endpoint_type(preset) == "unauthorized_remote":
        return False, "loopback_http_required"
    return True, ""


def camera_endpoint_type(preset: dict | None) -> str:
    if not preset or not preset.get("base_url"):
        return "unconfigured"
    url = str(preset["base_url"])
    from core.model_network import private_node_url
    if (url.rstrip("/") == preset.get("camera_private_endpoint") and private_node_url(url)):
        return "trusted_private"
    try:
        parsed = urlsplit(url)
        if (parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
                and parsed.port != 0 and not any(ord(c) <= 32 or c in "\\%?#@" for c in url)):
            return "loopback"
    except ValueError:
        pass
    return "unauthorized_remote"


def referencing_purposes(name: str, config: dict | None = None) -> list[str]:
    """Purposes that would break if ``name`` were deleted, fallbacks included."""
    cat = catalog(config)
    refs = [purpose for purpose, conn in cat["routes"].items() if conn == name]
    refs += [f"{purpose}:fallback" for purpose, conn in cat["fallbacks"].items()
             if conn == name and purpose not in refs]
    return refs


def _ocr_settings(config: dict | None) -> dict:
    from core.image_recognition import settings as ocr_settings
    try:
        return ocr_settings(config)
    except TypeError:
        return ocr_settings()


def cache_signature(purpose: str = "chat_upload", config: dict | None = None) -> str:
    config = get_config() if config is None else config
    cat = catalog(config)
    if cat["synthesized"] and purpose == "chat_upload":
        cfg = _ocr_settings(config)
        connection = cfg if cfg.get("mode") == "ocr" else config.get("vision", {})
        fields = {key: connection.get(key) for key in (
            "enabled", "provider", "api_protocol", "model", "base_url", "endpoint_url",
        )}
        fields["mode"] = cfg.get("mode", "vision")
        return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()
    try:
        route = resolve_purpose(purpose, config)
        connection = route["config"]
        kind = route["kind"]
        name = route["name"]
    except KeyError:
        connection, kind, name = {}, "vision", ""
    fields = {key: connection.get(key) for key in (
        "enabled", "provider", "api_protocol", "model", "base_url", "endpoint_url",
    )}
    fields.update(purpose=purpose, kind=kind, name=name)
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def validate_name(name: str) -> str:
    name = (name or "").strip()
    if not NAME_RE.fullmatch(name):
        raise ValueError("连接名须以字母开头，仅含字母、数字、下划线和短横线")
    return name


def validate_preset(payload: dict) -> dict:
    kind = payload.get("kind") or "vision"
    if kind not in KINDS:
        raise ValueError("kind 必须是 vision 或 ocr")
    protocol = payload.get("api_protocol")
    if kind == "vision" and protocol and protocol not in _VISION_PROTOCOLS:
        raise ValueError("Unsupported vision API protocol")
    preset = _normalize_preset({"kind": kind, **payload})
    if kind == "ocr":
        if preset.get("api_protocol") not in _OCR_PROTOCOLS:
            raise ValueError("Unsupported OCR API protocol")
        if preset.get("endpoint_url") or preset.get("base_url"):
            _ocr_request_url(preset)
    elif preset.get("api_protocol") not in _VISION_PROTOCOLS:
        raise ValueError("Unsupported vision API protocol")
    if preset.get("camera_private_endpoint"):
        if (camera_endpoint_type(preset) != "trusted_private"
                or preset["api_protocol"] != "chat_completions"):
            raise ValueError("摄像头私网授权须匹配 Chat Completions 的私网 IP Base URL")
    return preset


def bootstrap_from_legacy(config: dict) -> dict:
    """Return a persistable ``image_presets`` block copied from legacy slots."""
    synthesized = _synthesize(config)
    # A legacy snapshot has no explicit inspection route. Preserve inheritance.
    synthesized["routes"].pop("artifact_vision", None)
    return {
        "presets": deepcopy(synthesized["presets"]),
        "routes": dict(synthesized["routes"]),
    }


def _synthesize(config: dict) -> dict:
    presets: dict[str, dict] = {
        "general": _general_from_vision(config),
        "ocr": _ocr_from_recognition(config),
    }
    overlay = config.get("phone_control_vision")
    if isinstance(overlay, dict) and overlay:
        presets["phone"] = _phone_merge(config)
    routes = _default_routes(config, presets)
    return {"presets": presets, "routes": routes}


def _default_routes(config: dict, presets: dict) -> dict:
    vision_name = "general" if "general" in presets else _first_kind(presets, "vision")
    ocr_name = "ocr" if "ocr" in presets else _first_kind(presets, "ocr")
    phone_name = "phone" if "phone" in presets else vision_name
    chat = ocr_name if _legacy_upload_mode(config) == "ocr" and ocr_name else vision_name
    return {
        "chat_upload": chat or vision_name or ocr_name or next(iter(presets), ""),
        "life_diet": vision_name or next(iter(presets), ""),
        "life_cart": vision_name or next(iter(presets), ""),
        "life_bill": ocr_name or next(iter(presets), ""),
        "phone_automation": phone_name or vision_name or next(iter(presets), ""),
        "video_call": "",
        "video_call_tool": "",
        "screen": "",
        "computer_use": "",
        "artifact_vision": "",
    }


def _legacy_upload_mode(config: dict) -> str:
    block = config.get("image_recognition") if isinstance(config.get("image_recognition"), dict) else {}
    mode = block.get("mode") or "vision"
    return "ocr" if mode == "ocr" else "vision"


def _general_from_vision(config: dict) -> dict:
    vision = dict(config.get("vision") or {})
    return _normalize_preset({
        "kind": "vision",
        "enabled": vision.get("enabled", False),
        "provider": vision.get("provider", ""),
        "api_protocol": vision.get("api_protocol", "chat_completions"),
        "model": vision.get("model", ""),
        "base_url": vision.get("base_url", ""),
        "api_key": vision.get("api_key", ""),
    })


def _ocr_from_recognition(config: dict) -> dict:
    cfg = _ocr_settings(config)
    return _normalize_preset({
        "kind": "ocr",
        "provider": cfg.get("provider", ""),
        "api_protocol": cfg.get("api_protocol", "glm_layout_parsing"),
        "model": cfg.get("model", ""),
        "base_url": cfg.get("base_url", ""),
        "endpoint_url": cfg.get("endpoint_url", ""),
        "api_key": cfg.get("api_key", ""),
    })


def _phone_merge(config: dict) -> dict:
    general = _general_from_vision(config)
    dedicated = dict(config.get("phone_control_vision") or {})
    merged = dict(general)
    merged.update({k: v for k, v in dedicated.items() if v is not None and v != ""})
    merged["kind"] = "vision"
    return _normalize_preset(merged)


def _first_kind(presets: dict, kind: str) -> str:
    for name, preset in presets.items():
        if preset.get("kind") == kind:
            return name
    return ""


def _normalize_preset(payload: dict) -> dict:
    kind = payload.get("kind") or "vision"
    if kind == "ocr":
        protocol = payload.get("api_protocol") or "glm_layout_parsing"
        if protocol not in _OCR_PROTOCOLS:
            protocol = "glm_layout_parsing"
        return {
            "kind": "ocr",
            "provider": str(payload.get("provider") or ""),
            "api_protocol": protocol,
            "model": str(payload.get("model") or ""),
            "base_url": str(payload.get("base_url") or ""),
            "endpoint_url": str(payload.get("endpoint_url") or ""),
            "api_key": str(payload.get("api_key") or ""),
            "is_local": _as_is_local(payload.get("is_local")),
        }
    protocol = payload.get("api_protocol") or "chat_completions"
    if protocol not in _VISION_PROTOCOLS:
        protocol = "chat_completions"
    enabled = payload.get("enabled")
    return {
        "kind": "vision",
        "enabled": True if enabled is None else bool(enabled),
        "provider": str(payload.get("provider") or ""),
        "api_protocol": protocol,
        "model": str(payload.get("model") or ""),
        "base_url": str(payload.get("base_url") or ""),
        "api_key": str(payload.get("api_key") or ""),
        "is_local": _as_is_local(payload.get("is_local")),
        "camera_private_endpoint": str(payload.get("camera_private_endpoint") or "").strip().rstrip("/"),
    }


def _as_is_local(value) -> bool:
    """Explicit, hand-ticked privacy attribution: only a real True counts (fail-closed).

    Never inferred from base_url; loopback inference is only an admin-UI default hint.
    """
    return value is True


def _ocr_request_url(cfg: dict) -> str:
    protocol = cfg.get("api_protocol")
    if protocol not in _OCR_PROTOCOLS:
        raise ValueError("Unsupported OCR API protocol")
    address = (cfg.get("endpoint_url") if protocol == "glm_layout_parsing" else cfg.get("base_url")) or ""
    parsed = urlsplit(address)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
        raise ValueError("OCR address must be an HTTP(S) URL without credentials or fragment")
    if protocol == "chat_completions":
        if parsed.query:
            raise ValueError("Chat Base URL must not contain a query")
        return address.rstrip("/") + "/chat/completions"
    return address


def _mask_preset(preset: dict, configured_protocol: str | None = None) -> dict:
    view = dict(preset)
    mode, _ = computer_use_transport(preset, configured_protocol)
    view["computer_use_ready"] = mode != "unavailable"
    view["computer_use_transport_mode"] = mode
    view["camera_ready"] = video_call_ready(preset)[0]
    view["camera_endpoint_type"] = camera_endpoint_type(preset)
    key = view.get("api_key") or ""
    view["has_api_key"] = bool(key)
    if not key:
        view["api_key"] = ""
    elif len(key) <= 8:
        view["api_key"] = "***"
    else:
        view["api_key"] = key[:4] + "***" + key[-4:]
    view["ready"] = connection_ready(preset)
    return view
