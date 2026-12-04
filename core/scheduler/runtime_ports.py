"""Explicit runtime capabilities consumed by scheduler trigger composition."""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Callable


@dataclass(frozen=True)
class SchedulerRuntimePorts:
    loaded_role_reader: Callable[[], str | None] | None = None


_ports = SchedulerRuntimePorts()


def configure_runtime_ports(**updates: Callable[[], str | None] | None) -> SchedulerRuntimePorts:
    """Bind scheduler capabilities at process startup; unknown ports fail loudly."""
    global _ports
    allowed = set(SchedulerRuntimePorts.__dataclass_fields__)
    unknown = set(updates) - allowed
    if unknown:
        raise TypeError(f"unknown scheduler runtime ports: {', '.join(sorted(unknown))}")
    _ports = replace(_ports, **updates)
    return _ports


def runtime_ports() -> SchedulerRuntimePorts:
    return _ports


def _reset_for_tests() -> None:
    global _ports
    _ports = SchedulerRuntimePorts()
