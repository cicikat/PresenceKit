"""Resolve the model-visible tool surface for each tool path.

The exposure policy is deliberately independent from the transport channel.
QQ, desktop, and mobile share one Path A surface; Path C has its own surface.
Both surfaces can be narrowed by categories, explicit tool names, and excludes.
"""
from __future__ import annotations

from dataclasses import dataclass


_DEFAULTS = {
    "path_a": {"categories": ["info", "self", "schedule", "life", "desktop", "memory", "artifacts", "system", "fs", "phone_control", "mcp", "qzone"], "tools": None, "exclude_tools": []},
    "path_c": {
        "categories": ["info", "self", "schedule", "life", "desktop", "memory", "artifacts", "media", "system", "fs", "phone_control", "mcp", "qzone", "gmail"],
        "tools": None, "exclude_tools": [],
    },
}


class ToolExposureConfigError(ValueError):
    """Invalid exposure must be fixed before tools can be exposed."""


def _names(value, location: str, *, nullable=False):
    if value is None and nullable:
        return None
    if not isinstance(value, list) or any(not isinstance(v, str) or not v.strip() for v in value):
        raise ToolExposureConfigError(f"{location}: expected a list of non-empty strings")
    return list(dict.fromkeys(v.strip() for v in value))


def validate_config(cfg: dict) -> None:
    loop = cfg.get("tool_loop", {})
    if isinstance(loop, dict):
        for key in ("categories", "exclude_tools"):
            if key in loop:
                raise ToolExposureConfigError(f"tool_loop.{key}: retired; run scripts/migrate_tool_exposure.py")
    root = cfg.get("tool_exposure", {})
    if not isinstance(root, dict) or set(root) - set(_DEFAULTS):
        raise ToolExposureConfigError("tool_exposure: expected path_a/path_c mapping")
    for path, block in root.items():
        if not isinstance(block, dict) or set(block) - {"categories", "tools", "exclude_tools"}:
            raise ToolExposureConfigError(f"tool_exposure.{path}: invalid fields")
        for key, value in block.items():
            _names(value, f"tool_exposure.{path}.{key}", nullable=key == "tools")


def validate_character(ext: dict) -> None:
    if "tool_categories" in ext:
        raise ToolExposureConfigError("presence_ext.tool_categories: retired; run scripts/migrate_tool_exposure.py")
    prefixes = ("tool_categories_path_", "tool_tools_path_", "tool_exclude_path_")
    allowed = {prefix + path for prefix in prefixes for path in ("a", "c")}
    if any(key.startswith(prefixes) and key not in allowed for key in ext):
        raise ToolExposureConfigError("presence_ext: unknown tool exposure path")
    for path in ("a", "c"):
        for prefix in prefixes:
            key = prefix + path
            if key in ext:
                _names(ext[key], f"presence_ext.{key}", nullable=prefix == "tool_tools_path_")


def global_exposure(cfg: dict, path: str) -> dict:
    validate_config(cfg)
    block = {**_DEFAULTS[path], **cfg.get("tool_exposure", {}).get(path, {})}
    return {key: _names(value, f"tool_exposure.{path}.{key}", nullable=key == "tools")
            for key, value in block.items()}


@dataclass(frozen=True)
class ToolExposure:
    path: str
    categories: tuple[str, ...]
    tools: frozenset[str] | None
    exclude_tools: frozenset[str]
    source: str
    # ``resolve`` deliberately keeps ordinary chat fail-soft when an authored
    # card cannot be loaded.  Read-only capability diagnostics can still use
    # this bit to fail closed instead of mistaking global defaults for a
    # successfully loaded character policy.
    character_load_failed: bool = False


def resolve(path: str, *, char_id: str | None = None) -> ToolExposure:
    """Resolve one path's effective exposure without inspecting the channel."""
    if path not in _DEFAULTS:
        raise ValueError(f"unknown tool exposure path: {path}")
    from core.config_loader import get_config

    cfg = get_config() or {}
    block = global_exposure(cfg, path)
    categories = block["categories"]
    tools = block["tools"]
    excludes = list(block["exclude_tools"])
    source = f"config.tool_exposure.{path}" if path in cfg.get("tool_exposure", {}) else "default"
    character_load_failed = False

    if char_id:
        try:
            from core.character_loader import load

            ext = load(char_id).presence_ext or {}
            validate_character(ext)
            path_key = "tool_categories_path_a" if path == "path_a" else "tool_categories_path_c"
            char_categories = ext.get(path_key)
            if isinstance(char_categories, list):
                categories = _names(char_categories, f"presence_ext.{path_key}")
                source = f"presence_ext.{path_key}"
            char_tools = ext.get("tool_tools_path_a" if path == "path_a" else "tool_tools_path_c")
            if isinstance(char_tools, list):
                tools = _names(char_tools, "presence_ext.tool_tools")
                source = f"presence_ext.tool_tools_{path[-1]}"
            char_excludes = ext.get("tool_exclude_path_a" if path == "path_a" else "tool_exclude_path_c")
            if isinstance(char_excludes, list):
                excludes.extend(_names(char_excludes, "presence_ext.tool_exclude"))
        except ToolExposureConfigError:
            raise
        except Exception:
            # Character loading must not make ordinary chat unavailable.
            character_load_failed = True

    return ToolExposure(
        path=path,
        categories=tuple(dict.fromkeys(categories)),
        tools=None if tools is None else frozenset(tools),
        exclude_tools=frozenset(excludes),
        source=source,
        character_load_failed=character_load_failed,
    )


def filter_schemas(schemas: list[dict], exposure: ToolExposure) -> list[dict]:
    """Apply explicit names/excludes after category and security filtering."""
    result = []
    for schema in schemas:
        function = schema.get("function") or schema
        name = str(function.get("name") or "")
        if not name:
            continue
        if exposure.tools is not None and name not in exposure.tools:
            continue
        if name in exposure.exclude_tools:
            continue
        result.append(schema)
    return result
