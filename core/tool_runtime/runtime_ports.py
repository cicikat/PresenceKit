"""Explicit live-card capabilities consumed by tool runtime policy."""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Callable


@dataclass(frozen=True)
class ToolRuntimePorts:
    """Narrow capabilities bound by the application composition root."""
    loaded_tool_loop_override_reader: Callable[[], Any] | None = None


_ports = ToolRuntimePorts()


def configure_runtime_ports(**updates: Callable[[], Any] | None) -> ToolRuntimePorts:
    """Install named tool-runtime capabilities during application startup."""
    global _ports
    allowed = set(ToolRuntimePorts.__dataclass_fields__)
    unknown = set(updates) - allowed
    if unknown:
        raise TypeError(f"unknown tool runtime ports: {', '.join(sorted(unknown))}")
    _ports = replace(_ports, **updates)
    return _ports


def runtime_ports() -> ToolRuntimePorts:
    return _ports


def loaded_tool_loop_override() -> str | None:
    """Read only the currently loaded card's explicit Path C override."""
    reader = _ports.loaded_tool_loop_override_reader
    if not callable(reader):
        return None
    try:
        override = reader()
    except Exception:
        return None
    return override if override in {"on", "off"} else None


def _reset_for_tests() -> None:
    global _ports
    _ports = ToolRuntimePorts()
