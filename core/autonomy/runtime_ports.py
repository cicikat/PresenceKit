"""Explicit composition ports for runtime capabilities consumed by autonomy."""
from __future__ import annotations
from dataclasses import dataclass, replace
from typing import Any, Callable


@dataclass(frozen=True)
class AutonomyRuntimePorts:
    """Adapters supplied by the application composition root, never located by domain code."""
    loaded_role_reader: Callable[[], Any] | None = None
    scheduler_runtime_reader: Callable[[], dict] | None = None
    delivery_channel_reader: Callable[[], int] | None = None
    delivery_operation: Callable[..., Any] | None = None


_ports = AutonomyRuntimePorts()


def configure_runtime_ports(**updates: Callable[..., Any] | None) -> AutonomyRuntimePorts:
    """Replace named adapters during application startup; unknown ports fail loudly."""
    global _ports
    allowed = set(AutonomyRuntimePorts.__dataclass_fields__)
    unknown = set(updates) - allowed
    if unknown:
        raise TypeError(f"unknown autonomy runtime ports: {', '.join(sorted(unknown))}")
    _ports = replace(_ports, **updates)
    return _ports


def runtime_ports() -> AutonomyRuntimePorts:
    """Return the immutable adapter snapshot installed by the composition root."""
    return _ports


def _reset_for_tests() -> None:
    global _ports
    _ports = AutonomyRuntimePorts()
