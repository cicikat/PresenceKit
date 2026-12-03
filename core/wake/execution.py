from __future__ import annotations
from typing import Any, Mapping
from core.wake._shared import *

class ExecutionMixin:
    async def _drain_scope(self, scope: _Scope, *, preferred_key: str = "") -> WakeBridgeResult:
        try:
            claim = await self._claim(scope, preferred_key=preferred_key)
        except Exception:
            logger.exception("[wake_bridge] unable to claim inbox event provider=%s", scope.provider)
            return WakeBridgeResult(status="source_error", provider=scope.provider, reason="durable claim unavailable")
        if claim is None:
            return WakeBridgeResult(status="gated", provider=scope.provider, reason="no eligible pending event")
        record_key, record, claim_token = claim
        if record.get("kind") == "garden_hint":
            return await self._drain_garden_hint(scope, record_key, record, claim_token)
        try:
            stimulus = _stimulus_from_record(record, scope)
        except ValueError:
            await self._settle(
                scope, record_key, claim_token,
                status=REJECTED, disposition="permanent_invalid_record",
            )
            return WakeBridgeResult(
                status="rejected", provider=scope.provider,
                external_id_hash=_record_external_id_hash(record), reason="invalid durable record",
            )
        try:
            from core.scheduler.execution import is_live_mode
            from core.scheduler.gating import decide_and_execute_event

            outcome: dict[str, Any] = {}
            proposal = self._proposal(stimulus, outcome)
            picked, reason, execution_result = await decide_and_execute_event(
                stimulus.uid, [proposal], dry_run=not is_live_mode(),
            )
        except Exception:
            logger.exception("[wake_bridge] temporary execution failure provider=%s external_id_hash=%s", scope.provider, stimulus.external_id_hash)
            await self._settle_pending(scope, record_key, claim_token, "temporary_execution_error")
            return WakeBridgeResult(status="source_error", provider=scope.provider, external_id_hash=stimulus.external_id_hash, reason="temporary execution failure")

        if picked is None:
            if reason in _TERMINAL_TALK_DISPOSITIONS:
                await self._settle(
                    scope, record_key, claim_token, status=CONSUMED, disposition=reason,
                )
                return WakeBridgeResult(status="gated", provider=scope.provider, external_id_hash=stimulus.external_id_hash, reason=reason)
            await self._settle_pending(scope, record_key, claim_token, reason)
            return WakeBridgeResult(status="gated", provider=scope.provider, external_id_hash=stimulus.external_id_hash, reason=reason)
        perceive_status = str(outcome.get("perceive_status") or "")
        if perceive_status == "blocked_dream":
            await self._settle_pending(scope, record_key, claim_token, "blocked_dream")
            return WakeBridgeResult(status="blocked_dream", provider=scope.provider, external_id_hash=stimulus.external_id_hash, reason="dream guard rejected reality stimulus")
        if perceive_status == "duplicate":
            # In-process perceive TTL is not a durable execution acknowledgement.
            await self._settle_pending(scope, record_key, claim_token, "perceive_duplicate")
            return WakeBridgeResult(status="gated", provider=scope.provider, external_id_hash=stimulus.external_id_hash, reason="perceive-event retry window")
        sent = bool(getattr(execution_result, "sent", False) or outcome.get("sent"))
        if sent:
            await self._settle(scope, record_key, claim_token, status=CONSUMED, disposition="sent")
            return WakeBridgeResult(status="accepted", provider=scope.provider, external_id_hash=stimulus.external_id_hash, reason="consumed", sent=True)
        terminal = str(outcome.get("terminal_disposition") or "")
        if terminal in _TERMINAL_TALK_DISPOSITIONS:
            await self._settle(scope, record_key, claim_token, status=CONSUMED, disposition=terminal)
            return WakeBridgeResult(status="gated", provider=scope.provider, external_id_hash=stimulus.external_id_hash, reason=terminal)
        await self._settle_pending(scope, record_key, claim_token, "no_reply_or_execution_blocked")
        return WakeBridgeResult(status="gated", provider=scope.provider, external_id_hash=stimulus.external_id_hash, reason="no successful assistant turn")

    async def _drain_garden_hint(
        self,
        scope: _Scope,
        record_key: str,
        record: Mapping[str, Any],
        claim_token: str,
    ) -> WakeBridgeResult:
        try:
            hint = _garden_hint_from_record(record, scope)
        except ValueError:
            # Garden ingress rejects malformed payloads before persistence.  This
            # only handles corrupted local state and remains observable.
            await self._settle(scope, record_key, claim_token, status=EXPIRED, disposition="invalid_garden_record")
            return WakeBridgeResult(status="expired", provider=GARDEN_PROVIDER, reason="invalid durable garden hint")
        _log_garden_event(hint, event="drain_started", disposition="processing")
        try:
            from core.scheduler.execution import is_live_mode
            from core.scheduler.gating import decide_and_execute_event

            outcome: dict[str, Any] = {}
            proposal = self._garden_proposal(hint, outcome)
            picked, reason, execution_result = await decide_and_execute_event(
                hint.uid, [proposal], dry_run=not is_live_mode(),
            )
        except Exception:
            logger.exception("[wake_bridge] temporary garden execution failure reason_hash=%s", hint.reason_hash)
            await self._settle_pending(scope, record_key, claim_token, "temporary_execution_error")
            _log_garden_event(hint, event="drain_finished", disposition="failed")
            return WakeBridgeResult(status="source_error", provider=GARDEN_PROVIDER, external_id_hash=hint.reason_hash, reason="temporary execution failure")

        if picked is None:
            if reason in _TERMINAL_TALK_DISPOSITIONS:
                await self._settle(scope, record_key, claim_token, status=CONSUMED, disposition=reason)
                _log_garden_event(hint, event="drain_finished", disposition=reason)
                return WakeBridgeResult(status="gated", provider=GARDEN_PROVIDER, external_id_hash=hint.reason_hash, reason=reason)
            await self._settle_pending(scope, record_key, claim_token, reason)
            _log_garden_event(hint, event="gate", disposition=reason)
            _log_garden_event(hint, event="drain_finished", disposition="deferred")
            return WakeBridgeResult(status="gated", provider=GARDEN_PROVIDER, external_id_hash=hint.reason_hash, reason=reason)
        _log_garden_event(hint, event="gate", disposition=reason)
        perceive_status = str(outcome.get("perceive_status") or "")
        if perceive_status == "blocked_dream":
            await self._settle_pending(scope, record_key, claim_token, "blocked_dream")
            _log_garden_event(hint, event="gate", disposition="blocked_dream")
            _log_garden_event(hint, event="drain_finished", disposition="deferred")
            return WakeBridgeResult(status="blocked_dream", provider=GARDEN_PROVIDER, external_id_hash=hint.reason_hash, reason="dream guard rejected reality stimulus")
        if perceive_status == "duplicate":
            await self._settle_pending(scope, record_key, claim_token, "perceive_duplicate")
            _log_garden_event(hint, event="gate", disposition="perceive_duplicate")
            _log_garden_event(hint, event="drain_finished", disposition="deferred")
            return WakeBridgeResult(status="gated", provider=GARDEN_PROVIDER, external_id_hash=hint.reason_hash, reason="perceive-event retry window")
        sent = bool(getattr(execution_result, "sent", False) or outcome.get("sent"))
        if sent:
            await self._settle(scope, record_key, claim_token, status=CONSUMED, disposition="sent")
            _log_garden_event(hint, event="drain_finished", disposition="consumed")
            return WakeBridgeResult(status="accepted", provider=GARDEN_PROVIDER, external_id_hash=hint.reason_hash, reason="consumed", sent=True)
        terminal = str(outcome.get("terminal_disposition") or "")
        if terminal in _TERMINAL_TALK_DISPOSITIONS:
            await self._settle(scope, record_key, claim_token, status=CONSUMED, disposition=terminal)
            _log_garden_event(hint, event="drain_finished", disposition=terminal)
            return WakeBridgeResult(status="gated", provider=GARDEN_PROVIDER, external_id_hash=hint.reason_hash, reason=terminal)
        await self._settle_pending(scope, record_key, claim_token, "no_reply_or_execution_blocked")
        _log_garden_event(hint, event="drain_finished", disposition="deferred")
        return WakeBridgeResult(status="gated", provider=GARDEN_PROVIDER, external_id_hash=hint.reason_hash, reason="no successful assistant turn")

    def _proposal(self, stimulus: ExternalStimulus, outcome: dict[str, Any]):
        from core.perceive_event import PerceiveEvent
        from core.scheduler.gating import TriggerProposal
        from core.scheduler.state_machine import TriggerState

        async def execute(*, dry_run: bool):
            from core.scheduler.execution import execute_prompt
            return await execute_prompt(
                trigger_name="external_forum_message",
                prompt_factory=lambda: _prompt_for(stimulus),
                dry_run=dry_run,
                char_id=stimulus.char_id,
                recall_policy="none",
                perceive_event=PerceiveEvent(
                    source=stimulus.source_name,
                    uid=stimulus.uid,
                    channel="system",
                    kind="trigger",
                    char_id=stimulus.char_id,
                    event_id=stimulus.perceive_event_id,
                    created_at=stimulus.occurred_at,
                    trust="low_trust",
                    payload={
                        "trigger_name": "external_forum_message",
                        "wake_bridge_audit": {
                            "provider": stimulus.provider,
                            "external_id_hash": stimulus.external_id_hash,
                            "raw_hash": stimulus.raw_hash[:16],
                        },
                    },
                ),
                pipeline_outcome=outcome,
                write_trigger_stub=False,
            )

        return TriggerProposal(
            trigger_name="external_forum_message",
            urgency=0.5,
            topic_source="external_forum",
            requires_state=[TriggerState.QUIET],
            execute=execute,
            char_id=stimulus.char_id,
        )

    def _garden_proposal(self, hint: GardenWakeHint, outcome: dict[str, Any]):
        from core.perceive_event import PerceiveEvent
        from core.scheduler.gating import TriggerProposal
        from core.scheduler.state_machine import TriggerState

        async def execute(*, dry_run: bool):
            from core.scheduler.execution import execute_prompt
            _log_garden_event(hint, event="pipeline_entered", disposition="accepted")
            return await execute_prompt(
                trigger_name="garden_wake_hint",
                prompt_factory=lambda: _garden_prompt_for(hint),
                dry_run=dry_run,
                char_id=hint.char_id,
                recall_policy="none",
                perceive_event=PerceiveEvent(
                    source="garden:galatea_garden",
                    uid=hint.uid,
                    channel="system",
                    kind="trigger",
                    char_id=hint.char_id,
                    event_id=hint.perceive_event_id,
                    created_at=hint.received_at,
                    trust="low_trust",
                    payload={
                        "trigger_name": "garden_wake_hint",
                        "wake_bridge_audit": {
                            "provider": GARDEN_PROVIDER,
                            "reason_hash": hint.reason_hash,
                        },
                    },
                ),
                pipeline_outcome=outcome,
                write_trigger_stub=False,
            )

        return TriggerProposal(
            trigger_name="garden_wake_hint",
            urgency=0.55,
            topic_source="galatea_garden",
            requires_state=[TriggerState.QUIET],
            time_sensitive_external_turn=hint.time_sensitive_external_turn,
            execute=execute,
            char_id=hint.char_id,
        )
