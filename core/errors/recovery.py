"""Safe-recovery policy (E2-03).

One decision function for "may this failure be retried automatically?"
so no module invents its own answer.  The rules are the workorder §6
table, made executable:

- Only a *known not-started*, idempotent, transient failure may be
  auto-retried, and only inside the owner's bounded budget.
- outcome_unknown is NEVER auto-replayed — it needs a human check.
- 401/403 need credential/permission fixes by a human, not retries.
- Validation failures are permanent for that input.
- Cancellation propagates; it is not a failure to recover from.
- Unknown errors are not guessed retryable.
"""
from __future__ import annotations

from dataclasses import dataclass

from .model import ErrorInfo

_AUTO_RETRYABLE_CATEGORIES = frozenset({
    "network", "timeout", "rate_limit", "dependency", "storage",
})


@dataclass(frozen=True)
class RecoveryDecision:
    action: str  # auto_retry | failover | human_action | stop
    reason: str
    max_attempts: int = 0


def decide_recovery(info: ErrorInfo, *, idempotent: bool,
                    attempts_so_far: int = 0, max_attempts: int = 3) -> RecoveryDecision:
    if info.category == "cancelled":
        return RecoveryDecision("stop", "cancellation propagates; not a failure")
    if info.execution_state == "outcome_unknown":
        return RecoveryDecision(
            "human_action",
            "result unknown: a human must verify before any replay",
        )
    if info.category in ("authentication", "authorization"):
        return RecoveryDecision(
            "human_action", "credentials/permissions must be fixed by a human")
    if info.category == "validation":
        return RecoveryDecision("stop", "permanent for this input")
    if not info.retryable:
        return RecoveryDecision("stop", "error is not marked retryable")
    if info.execution_state != "not_started":
        return RecoveryDecision(
            "human_action",
            f"execution_state={info.execution_state}: side effects may exist",
        )
    if not idempotent:
        return RecoveryDecision(
            "human_action", "non-idempotent operation: no automatic replay")
    if info.category not in _AUTO_RETRYABLE_CATEGORIES:
        return RecoveryDecision("stop", f"category {info.category} has no auto-retry policy")
    if attempts_so_far >= max_attempts:
        return RecoveryDecision("stop", "retry budget exhausted")
    return RecoveryDecision(
        "auto_retry", "not-started idempotent transient failure within budget",
        max_attempts=max_attempts,
    )
