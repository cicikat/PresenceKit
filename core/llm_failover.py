"""Bounded primary→fallback executor for text-model calls.

Missing-preset routing stays in ``model_registry._resolve_preset_name``.
This module only switches after a completed primary attempt (including that
preset's existing SDK retries) fails with an allowlisted transport class.

Ledger rows keep every attempt. A later fallback success never overwrites the
primary failure. SDK-internal retries are not separate rows.
"""
from __future__ import annotations

import asyncio
import copy
import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
from openai import APIStatusError

from core.llm_protocol import UpstreamResponseFormatError, error_category_for_exception
from core.model_registry import ModelClient, get_model_client
from core.llm_turn_route import current_route

logger = logging.getLogger(__name__)

# Per-request HTTP timeout (seconds). Matches llm_client._CALL_TIMEOUTS.
CATEGORY_TIMEOUTS: dict[str, float] = {
    "probe": 15.0,
    "intent": 10.0,
    "detect_emotion": 10.0,
    "summary": 30.0,
    "consolidation": 30.0,
    "chat": 90.0,
    "vision": 30.0,
    "perform": 10.0,
    "monologue": 10.0,
    "scenario_reconcile": 8.0,
    "letter_eval": 10.0,
    "invariants_relation": 30.0,
    "event_edge_proposer": 30.0,
    "rpg_kp": 30.0,
    "sensor_judge": 10.0,
    "ime_judge": 10.0,
    "food_extract": 20.0,
    "minecraft_reaction": 3.0,
}
DEFAULT_CALL_TIMEOUT = 90.0

# Total wall includes primary HTTP + SDK waits + one fallback. Not infinite.
TOTAL_WALL: dict[str, float] = {
    "minecraft_reaction": 3.0,
    "sensor_judge": 20.0,
    "ime_judge": 20.0,
    "food_extract": 20.0,
    "monologue": 20.0,
    "detect_emotion": 20.0,
    "perform": 20.0,
    "intent": 20.0,
    "probe": 30.0,
    "summary": 60.0,
    "consolidation": 60.0,
    "chat": 180.0,
    "scenario_reconcile": 16.0,
    "letter_eval": 20.0,
    "invariants_relation": 60.0,
    "event_edge_proposer": 60.0,
    "rpg_kp": 60.0,
}

FAILOVER_ELIGIBLE = frozenset({
    "connection_error",
    "timeout",
    "upstream_rate_limited",
    "upstream_quota_exhausted",
    "upstream_unavailable",
    "geo_blocked",
})

_SHUTTING_DOWN = False

@dataclass
class AttemptOutcome:
    ok: bool
    value: Any = None
    error: BaseException | None = None
    mc: ModelClient | None = None
    role: str = "primary"
    preset: str = ""
    error_category: str = ""
    failover_reason: str = ""
    skip_reason: str = ""
    duration_ms: int = 0
    logical_call_id: str = ""
    attempt_id: str = ""
    switched: bool = False
    logical_ok: bool = False

@dataclass
class PreparedAttempt:
    messages: list[dict[str, Any]]
    tools: list[dict[str, Any]] | None = None
    tool_choice: str | None = None
    gen_kwargs: dict[str, Any] = field(default_factory=dict)
    refuse_reason: str = ""
    decision: Any = None
    has_tool_results: bool = False

PrepareFn = Callable[[ModelClient], PreparedAttempt | Awaitable[PreparedAttempt]]
ValidateFn = Callable[[Any], None]


from core.facade_compat import bind_module_functions
from core import llm_breaker as _breaker_impl, llm_failover_runner as _runner_impl

_Breaker = _breaker_impl._Breaker
_BREAKERS = _breaker_impl._BREAKERS
_GEO_MARKERS = _breaker_impl._GEO_MARKERS
_CONTENT_FILTER_MARKERS = _breaker_impl._CONTENT_FILTER_MARKERS
_BREAKER_THRESHOLD = _breaker_impl._BREAKER_THRESHOLD
_BREAKER_COOLDOWN_S = _breaker_impl._BREAKER_COOLDOWN_S
_BREAKER_TRIP = _breaker_impl._BREAKER_TRIP
UpstreamQuotaExhausted = _breaker_impl.UpstreamQuotaExhausted
FailoverSkip = _breaker_impl.FailoverSkip
StreamAttemptError = _runner_impl.StreamAttemptError
for _compat_type in (_Breaker, UpstreamQuotaExhausted, FailoverSkip, StreamAttemptError):
    _compat_type.__module__ = __name__

bind_module_functions(globals(), _breaker_impl, _runner_impl)
