"""
ScenarioCore — isolated kernel for Scenario-mode dreams.

Shared envelope (dream_state): carries status, dream_id, context_snapshot, etc.
Isolated kernel: ScenarioCore carries only script-progression state.

Explicitly NOT connected to:
- user_hidden_state / symbolic_anchors
- dream_depth / dream_stability (Mirror HUD fields)
- impression write-back
- afterglow long-term integration

Stored as dream_state["scenario_core"] (nested dict, cleared by clear_local_state).

Progress signal fields (v0.6 — observation skeleton):
- last_progress_signal: "not_close" | "approaching" | "satisfied" | None
- last_matched_exit_signs: list[str]  — current-stage exit_signs referenced by LLM
- last_blocked_events: list[str]      — not_yet_allowed items attempted by user

Stage transition compatibility field (v0.7 — sequential advance):
- satisfied_streak: int  — consecutive turns where progress_signal == "satisfied"
  Kept so old in-progress state can be loaded. New pipeline decisions do not use it
  as an advance gate.

Decision observation fields (Brief 166):
- last_valid_exit_sign_count / last_unknown_exit_sign_count
- last_unknown_blocked_event_count
- advance_disposition / advance_blocked_reason
- advance_blocked_current_bucket / advance_blocked_target_bucket
- stall_turns / recovery_pending
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

VALID_PROGRESS_SIGNALS: frozenset[str] = frozenset({"not_close", "approaching", "satisfied"})


@dataclass(frozen=True)
class ScenarioCore:
    script_id: str
    current_stage_id: str
    stage_turns: int = 0
    ending_state: str | None = None
    last_progress_signal: str | None = None
    last_matched_exit_signs: list[str] = field(default_factory=list)
    last_blocked_events: list[str] = field(default_factory=list)
    last_matched_exit_ids: list[str] = field(default_factory=list)
    last_blocked_ids: list[str] = field(default_factory=list)
    last_control_status: str | None = None
    last_control_version: int | None = None
    satisfied_streak: int = 0
    last_valid_exit_sign_count: int = 0
    last_unknown_exit_sign_count: int = 0
    last_unknown_blocked_event_count: int = 0
    advance_disposition: str | None = None
    advance_blocked_reason: str | None = None
    advance_blocked_current_bucket: str | None = None
    advance_blocked_target_bucket: str | None = None
    stall_turns: int = 0
    recovery_pending: bool = False
    visited: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            **({"visited": list(self.visited)} if self.visited else {}),
            "script_id": self.script_id,
            "current_stage_id": self.current_stage_id,
            "stage_turns": self.stage_turns,
            "ending_state": self.ending_state,
            "last_progress_signal": self.last_progress_signal,
            "last_matched_exit_signs": list(self.last_matched_exit_signs),
            "last_blocked_events": list(self.last_blocked_events),
            "last_matched_exit_ids": list(self.last_matched_exit_ids),
            "last_blocked_ids": list(self.last_blocked_ids),
            "last_control_status": self.last_control_status,
            "last_control_version": self.last_control_version,
            "satisfied_streak": self.satisfied_streak,
            "last_valid_exit_sign_count": self.last_valid_exit_sign_count,
            "last_unknown_exit_sign_count": self.last_unknown_exit_sign_count,
            "last_unknown_blocked_event_count": self.last_unknown_blocked_event_count,
            "advance_disposition": self.advance_disposition,
            "advance_blocked_reason": self.advance_blocked_reason,
            "advance_blocked_current_bucket": self.advance_blocked_current_bucket,
            "advance_blocked_target_bucket": self.advance_blocked_target_bucket,
            "stall_turns": self.stall_turns,
            "recovery_pending": self.recovery_pending,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ScenarioCore":
        return cls(
            visited=tuple(data.get("visited") or ()),
            script_id=str(data["script_id"]),
            current_stage_id=str(data["current_stage_id"]),
            stage_turns=int(data.get("stage_turns", 0)),
            ending_state=data.get("ending_state"),
            last_progress_signal=data.get("last_progress_signal"),
            last_matched_exit_signs=list(data.get("last_matched_exit_signs") or []),
            last_blocked_events=list(data.get("last_blocked_events") or []),
            last_matched_exit_ids=list(data.get("last_matched_exit_ids") or []),
            last_blocked_ids=list(data.get("last_blocked_ids") or []),
            last_control_status=data.get("last_control_status"),
            last_control_version=(
                int(data["last_control_version"])
                if data.get("last_control_version") is not None
                else None
            ),
            satisfied_streak=int(data.get("satisfied_streak", 0)),
            last_valid_exit_sign_count=int(data.get("last_valid_exit_sign_count", 0)),
            last_unknown_exit_sign_count=int(data.get("last_unknown_exit_sign_count", 0)),
            last_unknown_blocked_event_count=int(data.get("last_unknown_blocked_event_count", 0)),
            advance_disposition=data.get("advance_disposition"),
            advance_blocked_reason=data.get("advance_blocked_reason"),
            advance_blocked_current_bucket=data.get("advance_blocked_current_bucket"),
            advance_blocked_target_bucket=data.get("advance_blocked_target_bucket"),
            stall_turns=int(data.get("stall_turns", 0)),
            recovery_pending=bool(data.get("recovery_pending", False)),
        )

    def increment_stage_turns(self) -> "ScenarioCore":
        """Return a new ScenarioCore with stage_turns incremented by 1 (frozen dataclass)."""
        return replace(self, stage_turns=self.stage_turns + 1)

    def with_progress_signal(
        self,
        signal: str,
        matched_exit_signs: list[str] | None = None,
        blocked_events: list[str] | None = None,
    ) -> "ScenarioCore":
        """Return a new ScenarioCore with progress signal fields updated (frozen dataclass).

        satisfied_streak increments only on "satisfied"; resets to 0 on any other signal.
        """
        new_streak = (self.satisfied_streak + 1) if signal == "satisfied" else 0
        return replace(
            self,
            last_progress_signal=signal,
            last_matched_exit_signs=list(matched_exit_signs or []),
            last_blocked_events=list(blocked_events or []),
            satisfied_streak=new_streak,
        )

    def reset_satisfied_streak(self) -> "ScenarioCore":
        """Return new ScenarioCore with satisfied_streak reset to 0.

        Called when control block is absent or invalid — conservative choice to prevent
        silent stage promotion when the LLM occasionally omits the control block.
        """
        return replace(self, satisfied_streak=0)

    def advance_to_stage(self, next_stage_id: str) -> "ScenarioCore":
        """Advance to next_stage_id, resetting all per-stage progression state.

        ending_state is intentionally preserved (unchanged) — caller sets it separately
        when needed (e.g. mark_completed on last stage).
        """
        return replace(
            self,
            visited=(*self.visited, next_stage_id) if self.visited else (),
            current_stage_id=next_stage_id,
            stage_turns=0,
            last_progress_signal=None,
            last_matched_exit_signs=[],
            last_blocked_events=[],
            last_matched_exit_ids=[],
            last_blocked_ids=[],
            satisfied_streak=0,
            last_valid_exit_sign_count=0,
            last_unknown_exit_sign_count=0,
            last_unknown_blocked_event_count=0,
            advance_blocked_reason=None,
            advance_blocked_current_bucket=None,
            advance_blocked_target_bucket=None,
            stall_turns=0,
            recovery_pending=False,
        )

    def mark_completed(self) -> "ScenarioCore":
        """Mark scenario as completed (final stage satisfied streak reached)."""
        return replace(self, ending_state="completed")

    @classmethod
    def from_script(cls, script: dict[str, Any]) -> "ScenarioCore":
        """Create a fresh ScenarioCore from a loaded script, starting at stage[0]."""
        stages = script.get("stages") or []
        if not stages:
            raise ValueError(f"script {script.get('id')!r} has no stages")
        return cls(
            script_id=str(script["id"]),
            visited=(stages[0]["id"],) if script.get("graph_version") else (),
            current_stage_id=str(stages[0]["id"]),
            stage_turns=0,
            ending_state=None,
        )
