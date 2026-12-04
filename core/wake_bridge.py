"""Compatibility facade for durable wake bridge operations."""
from __future__ import annotations
from core.wake._shared import *
from core.wake._shared import safe_write_json
from core.wake import routing as _routing
from core.facade_compat import bind_module_functions
from core.wake.execution import ExecutionMixin
from core.wake.storage import StorageMixin

bind_module_functions(globals(), _routing)

class WakeBridge(ExecutionMixin, StorageMixin):
    """Persistent receipt inbox plus a scheduler-tick drain adapter."""
    poll_source = poll_source
    drain_due = drain_due

    async def submit_mapping(self, raw: Mapping[str, Any], *, attempt_immediately: bool = True) -> WakeBridgeResult:
        try:
            stimulus = ExternalStimulus.from_mapping(raw)
        except (TypeError, ValueError) as exc:
            return WakeBridgeResult(status="malformed", reason=str(exc))
        return await self.submit(stimulus, attempt_immediately=attempt_immediately)

    async def submit(self, stimulus: ExternalStimulus, *, attempt_immediately: bool = True) -> WakeBridgeResult:
        """Durably receive exactly one source identity before any execution attempt."""
        try:
            self._validate_scope(stimulus)
        except ValueError as exc:
            return WakeBridgeResult(
                status="malformed", provider=stimulus.provider,
                external_id_hash=stimulus.external_id_hash, reason=str(exc),
            )
        try:
            received = await self._receive(stimulus)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            logger.warning("[wake_bridge] receipt rejected provider=%s reason=%s", stimulus.provider, type(exc).__name__)
            return WakeBridgeResult(
                status="source_error", provider=stimulus.provider,
                external_id_hash=stimulus.external_id_hash, reason="durable receipt unavailable",
            )
        if not received:
            return WakeBridgeResult(
                status="duplicate", provider=stimulus.provider,
                external_id_hash=stimulus.external_id_hash, reason="source identity already received",
            )
        if not attempt_immediately:
            return WakeBridgeResult(
                status="accepted", provider=stimulus.provider,
                external_id_hash=stimulus.external_id_hash, reason="durably pending",
            )
        return await self._drain_scope(
            _Scope(stimulus.uid, stimulus.char_id, stimulus.provider),
            preferred_key=stimulus.stable_event_key,
        )

    async def submit_garden_mapping(self, raw: Mapping[str, Any]) -> WakeBridgeResult:
        """Receive one Galatea Garden level hint without running it inline.

        Garden does not provide a durable notification id.  Its reason is a
        level-triggered state key, so a pending/processing reason coalesces and
        a later wake after consumption creates a fresh pending cycle.
        """
        try:
            hint = GardenWakeHint.from_mapping(raw)
            self._validate_scope_values(hint.uid, hint.char_id)
        except (TypeError, ValueError) as exc:
            return WakeBridgeResult(status="malformed", provider=GARDEN_PROVIDER, reason=str(exc))
        try:
            outcome = await self._receive_garden_hint(hint)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            logger.warning("[wake_bridge] garden receipt failed reason=%s", type(exc).__name__)
            _log_garden_event(hint, event="ingress_received", disposition="failed")
            return WakeBridgeResult(status="source_error", provider=GARDEN_PROVIDER, reason="durable receipt unavailable")
        _log_garden_event(hint, event="ingress_received", disposition=outcome)
        return WakeBridgeResult(
            status=outcome,
            provider=GARDEN_PROVIDER,
            external_id_hash=hint.reason_hash,
            reason="garden hint persisted" if outcome == PENDING else "garden hint coalesced",
        )


import core.wake._shared as _shared
_shared.WakeBridge = WakeBridge
from core.wake.delivery_policy import retry_delay as _retry_delay
