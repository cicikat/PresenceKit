"""Goal lifecycle loop (batch 05, work order C1-C3).

This module closes the loop over capabilities that already exist in the
runtime; it is *not* a second agent or scheduler:

- Storage reuses the existing self-wake store file (``agent_runtime_self_wakeups``):
  goals live in a ``goals`` partition next to ``pins`` / ``idempotency`` and are
  mutated under the *same* per-path lock ``self_wake`` uses, so a goal and its
  pins can never be torn apart by concurrent writers.  No new database, file
  or store is created.
- Scheduling reuses ``core.agent_runtime.self_wake`` pins: a goal that needs
  to wake later gets a pin carrying a ``goal_link``; the scheduler loop keeps
  calling ``run_due_self_wakeups`` exactly as before.
- Intentions (``core.agent_runtime.intentions``) stay the narrow
  intent -> tool-receipt binding they already are.  Their statuses are mapped
  into goal statuses via ``INTENTION_STATUS_TO_GOAL`` instead of growing a
  parallel meaning, and their default-off switch is untouched.

State machine (work order section 15)::

    GOAL_CREATED -> PLANNED -> READY -> RUNNING -> OBSERVING
    OBSERVING -> READY / RUNNING / WAITING(+next_wake_at) / BLOCKED_USER /
                 BLOCKED_PERMISSION / BLOCKED_EXTERNAL / DELEGATED /
                 COMPLETED / RETRYABLE_FAILURE / PERMANENT_FAILURE / CANCELLED

Failure kinds are distinct states: RETRYABLE_FAILURE (bounded attempts with
exponential backoff), PERMANENT_FAILURE, BLOCKED_PERMISSION (pause and wait
for a human; never retried, never pinned), BLOCKED_EXTERNAL, CANCELLED.

Pin discipline (section 16) is enforced in :func:`schedule_goal_pin`: a pin
must reference an existing, authorized, non-terminal goal, must carry a wake
reason and a concrete next action, must expire, and is refused when the goal
has already burned its wake attempts without progress.  Sending a message to
the owner never completes a goal: completion requires recorded step receipts
via :func:`complete_goal`.

Wake observation (section 17): :func:`decide_on_wake` reads the persisted
goal and its last receipt and returns a deterministic decision
(continue / wait / delegate / ask_user / close).  Wake outcomes from the
self-wake executor are written back as receipts with ``source="self_wake"``
and ``task_id=<pin_id>``; subagent results must carry ``task_id`` and
``source`` or they are rejected.
"""

from __future__ import annotations

import secrets
import math
import time
from typing import Any

from core.agent_runtime import self_wake

# ── States ────────────────────────────────────────────────────────────────

GOAL_CREATED = "GOAL_CREATED"
PLANNED = "PLANNED"
READY = "READY"
RUNNING = "RUNNING"
OBSERVING = "OBSERVING"
WAITING = "WAITING"
BLOCKED_USER = "BLOCKED_USER"
BLOCKED_PERMISSION = "BLOCKED_PERMISSION"
BLOCKED_EXTERNAL = "BLOCKED_EXTERNAL"
DELEGATED = "DELEGATED"
COMPLETED = "COMPLETED"
RETRYABLE_FAILURE = "RETRYABLE_FAILURE"
PERMANENT_FAILURE = "PERMANENT_FAILURE"
CANCELLED = "CANCELLED"

TERMINAL_STATUSES = frozenset({COMPLETED, PERMANENT_FAILURE, CANCELLED})
ACTIVE_STATUSES = frozenset({
    GOAL_CREATED, PLANNED, READY, RUNNING, OBSERVING, WAITING,
    BLOCKED_USER, BLOCKED_PERMISSION, BLOCKED_EXTERNAL, DELEGATED,
    RETRYABLE_FAILURE,
})

_TRANSITIONS: dict[str, frozenset[str]] = {
    GOAL_CREATED: frozenset({PLANNED, CANCELLED}),
    PLANNED: frozenset({READY, CANCELLED}),
    READY: frozenset({
        RUNNING, WAITING, BLOCKED_USER, BLOCKED_PERMISSION, BLOCKED_EXTERNAL,
        DELEGATED, CANCELLED, PERMANENT_FAILURE,
    }),
    RUNNING: frozenset({
        OBSERVING, WAITING, BLOCKED_USER, BLOCKED_PERMISSION, BLOCKED_EXTERNAL,
        DELEGATED, RETRYABLE_FAILURE, PERMANENT_FAILURE, COMPLETED, CANCELLED,
    }),
    OBSERVING: frozenset({
        READY, RUNNING, WAITING, BLOCKED_USER, BLOCKED_PERMISSION,
        BLOCKED_EXTERNAL, DELEGATED, RETRYABLE_FAILURE, PERMANENT_FAILURE,
        COMPLETED, CANCELLED,
    }),
    WAITING: frozenset({
        READY, OBSERVING, BLOCKED_USER, BLOCKED_PERMISSION, BLOCKED_EXTERNAL,
        CANCELLED, PERMANENT_FAILURE,
    }),
    BLOCKED_USER: frozenset({READY, CANCELLED}),
    BLOCKED_PERMISSION: frozenset({READY, CANCELLED}),
    BLOCKED_EXTERNAL: frozenset({READY, WAITING, RETRYABLE_FAILURE, CANCELLED}),
    DELEGATED: frozenset({
        OBSERVING, RUNNING, BLOCKED_USER, BLOCKED_PERMISSION, BLOCKED_EXTERNAL,
        COMPLETED, CANCELLED, RETRYABLE_FAILURE, PERMANENT_FAILURE,
    }),
    RETRYABLE_FAILURE: frozenset({READY, WAITING, PERMANENT_FAILURE, CANCELLED}),
    COMPLETED: frozenset(),
    PERMANENT_FAILURE: frozenset(),
    CANCELLED: frozenset(),
}
for _state in ACTIVE_STATUSES:
    _TRANSITIONS[_state] = _TRANSITIONS[_state] | {PERMANENT_FAILURE}

# Mapping closure over the pre-existing status vocabularies (no parallel
# meanings): intentions rows and self-wake pins keep their own statuses;
# these tables say what each of them means in goal terms.
INTENTION_STATUS_TO_GOAL = {
    "proposed": GOAL_CREATED,
    "deferred": WAITING,
    "ready": READY,
    "acting": RUNNING,
    "blocked": BLOCKED_USER,
    "outcome_unknown": OBSERVING,
    "done": COMPLETED,
    "abandoned": CANCELLED,
}

PIN_STATUS_TO_GOAL = {
    "scheduled": WAITING,
    "in_flight": RUNNING,
    "completed": OBSERVING,
    "cancelled": CANCELLED,
}

MAX_DESCRIPTION_CHARS = 500
MAX_TEXT_CHARS = 1000
MAX_STEPS = 32
MAX_RECEIPTS = 100
DEFAULT_MAX_EXECUTIONS = 8
DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_BACKOFF_BASE_S = 300


class GoalError(RuntimeError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# ── Config (feature flag: goal_loop.enabled, admin hot-updated) ───────────

def _cfg() -> dict[str, Any]:
    try:
        from core.config_loader import get_config

        cfg = get_config() or {}
        section = cfg.get("goal_loop") if isinstance(cfg, dict) else None
        return section if isinstance(section, dict) else {}
    except Exception:
        return {}


def goal_loop_enabled(char_id: str | None = None) -> bool:
    from core.config_loader import get_config
    from core.feature_flag_scope import flag_enabled_for_character
    default = bool(_cfg().get("enabled", True))
    if not char_id:
        return default
    return flag_enabled_for_character(get_config(), "goal_loop", global_enabled=default, char_id=char_id)


# ── Store plumbing (shared with self_wake: same file, same lock) ─────────

def _mutate(uid: str, char_id: str, change):
    path = self_wake._store_path(uid, char_id)
    with self_wake._lock_for(path):
        store = self_wake._load_store(uid, char_id)
        store.setdefault("goals", [])
        value, changed = change(store)
        if changed:
            self_wake._save_store(uid, char_id, store)
        return value


def _find_goal(store: dict[str, Any], goal_id: str) -> dict[str, Any] | None:
    for goal in store.get("goals") or []:
        if goal.get("goal_id") == goal_id:
            return goal
    return None


def _require_goal(store: dict[str, Any], goal_id: str) -> dict[str, Any]:
    goal = _find_goal(store, str(goal_id or ""))
    if goal is None:
        raise GoalError("goal_not_found")
    return goal


def _public_goal(goal: dict[str, Any]) -> dict[str, Any]:
    out = dict(goal)
    out["steps"] = [dict(step) for step in goal.get("steps") or []]
    out["receipts"] = [dict(r) for r in goal.get("receipts") or []]
    out["task_ids"] = list(goal.get("task_ids") or [])
    out["delegations"] = [dict(link) for link in goal.get("delegations") or []]
    out["budget"] = dict(goal.get("budget") or {})
    return out


def _transition(goal: dict[str, Any], target: str) -> None:
    current = str(goal.get("status") or "")
    if current in TERMINAL_STATUSES:
        raise GoalError("goal_terminal")
    if target not in _TRANSITIONS.get(current, frozenset()):
        raise GoalError("goal_illegal_transition")
    goal["status"] = target


def _touch(goal: dict[str, Any], now: float) -> None:
    goal["revision"] = int(goal.get("revision") or 0) + 1
    goal["updated_at"] = now


def _text(value: Any, *, limit: int) -> str:
    return self_wake._redact(value, limit=limit).strip()


def _clean_steps(steps: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for index, raw in enumerate(steps or []):
        if not isinstance(raw, dict):
            continue
        title = _text(raw.get("title"), limit=200)
        if not title:
            continue
        out.append({
            "step_id": str(raw.get("step_id") or f"step-{index + 1}")[:64],
            "title": title,
            "status": "pending",
        })
        if len(out) >= MAX_STEPS:
            break
    if len({step["step_id"] for step in out}) != len(out):
        raise GoalError("duplicate_step_id")
    return out


def _required_step(goal, step_id):
    step = next((s for s in goal.get("steps") or [] if s["step_id"] == step_id), None)
    if step is None:
        raise GoalError("receipt_step_id_invalid")
    return step


def _task_receipt(uid, char_id, task_id):
    from core.agent_runtime import task_manager
    from core.agent_runtime.models import TaskPrincipal
    try:
        return task_manager.get_task(TaskPrincipal.reality(uid, char_id), task_id)
    except task_manager.TaskManagerError as exc:
        raise GoalError("receipt_task_unverified") from exc


def _completion_ready(goal):
    steps = goal.get("steps") or []
    receipts = goal.get("receipts") or []
    if not steps:
        return any(r.get("kind") in {"user_confirmation", "verified_completion"}
                   and r.get("outcome") == "ok" for r in receipts)
    return all(step.get("status") == "done" and any(
        r.get("kind") == "step_execution" and r.get("outcome") == "ok"
        and r.get("step_id") == step["step_id"]
        and r.get("source") in {"character", "tool", "subagent"}
        for r in receipts) for step in steps)


def _append_receipt(goal: dict[str, Any], receipt: dict[str, Any]) -> bool:
    """Append a receipt; returns False when the receipt_id is a duplicate."""
    receipt_id = str(receipt.get("receipt_id") or "")
    receipts = goal.setdefault("receipts", [])
    if receipt_id and any(r.get("receipt_id") == receipt_id for r in receipts):
        return False
    receipts.append(receipt)
    while len(receipts) > MAX_RECEIPTS:
        removable = next((i for i, row in enumerate(receipts)
                          if row.get("kind") != "step_execution" or row.get("outcome") != "ok"), 0)
        receipts.pop(removable)
    return True


# ── CRUD / lifecycle ──────────────────────────────────────────────────────

def create_goal(
    uid: str,
    char_id: str,
    *,
    description: str,
    source: str,
    auth_scope: str,
    completion_criteria: str = "",
    steps: list[dict[str, Any]] | None = None,
    space_id: str = "",
    session_thread_id: str = "",
    max_executions: int = DEFAULT_MAX_EXECUTIONS,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    deadline_at: float | None = None,
    idempotency_key: str = "",
    now: float | None = None,
) -> dict[str, Any]:
    if not goal_loop_enabled(char_id):
        raise GoalError("goal_loop_disabled")
    now_ts = time.time() if now is None else float(now)
    description = _text(description, limit=MAX_DESCRIPTION_CHARS)
    if not description:
        raise GoalError("goal_description_required")
    source = _text(source, limit=128)
    if not source:
        raise GoalError("goal_source_required")
    auth_scope = _text(auth_scope, limit=200)
    if not auth_scope:
        raise GoalError("goal_auth_scope_required")
    cleaned_steps = _clean_steps(steps)
    if deadline_at is not None and (not math.isfinite(float(deadline_at)) or float(deadline_at) <= now_ts):
        raise GoalError("goal_deadline_invalid")

    def change(store):
        key = str(idempotency_key or "").strip()
        if key:
            for goal in store.get("goals") or []:
                if goal.get("idempotency_key") == key:
                    return _public_goal(goal), False
        goal = {
            "goal_id": secrets.token_hex(16),
            "uid": str(uid),
            "char_id": str(char_id),
            "space_id": str(space_id or "")[:128],
            # ID-level link to a batch-01 session working-memory thread.
            # The two layers stay separate; only the ID crosses.
            "session_thread_id": str(session_thread_id or "")[:128],
            "description": description,
            "source": source,
            "auth_scope": auth_scope,
            "deadline_at": float(deadline_at) if deadline_at else None,
            "completion_criteria": _text(completion_criteria, limit=MAX_TEXT_CHARS),
            "status": PLANNED if cleaned_steps else GOAL_CREATED,
            "steps": cleaned_steps,
            "next_step": cleaned_steps[0]["title"] if cleaned_steps else "",
            "task_ids": [],
            "block_reason": "",
            "failure_kind": "",
            "budget": {
                "max_executions": max(1, int(max_executions)),
                "executions_used": 0,
            },
            "max_attempts": max(1, int(max_attempts)),
            "attempts": 0,
            "no_progress_wakes": 0,
            "next_wake_at": None,
            "next_retry_at": None,
            "receipts": [],
            "idempotency_key": key,
            "revision": 1,
            "created_at": now_ts,
            "updated_at": now_ts,
        }
        store["goals"].append(goal)
        return _public_goal(goal), True

    return _mutate(uid, char_id, change)


def get_goal(uid: str, char_id: str, goal_id: str) -> dict[str, Any]:
    store = self_wake._load_store(uid, char_id)
    return _public_goal(_require_goal(store, goal_id))


def get_goal_status(uid: str, char_id: str, goal_id: str) -> str:
    store = self_wake._load_store(uid, char_id)
    goal = _find_goal(store, str(goal_id or ""))
    return str(goal.get("status") or "") if goal else ""


def list_goals(
    uid: str, char_id: str, *, include_terminal: bool = False
) -> list[dict[str, Any]]:
    store = self_wake._load_store(uid, char_id)
    goals = list(store.get("goals") or [])
    if not include_terminal:
        goals = [g for g in goals if g.get("status") not in TERMINAL_STATUSES]
    goals.sort(key=lambda g: float(g.get("updated_at") or 0), reverse=True)
    return [_public_goal(g) for g in goals]


def plan_goal(
    uid: str, char_id: str, goal_id: str, *,
    steps: list[dict[str, Any]], next_step: str = "", now: float | None = None,
) -> dict[str, Any]:
    now_ts = time.time() if now is None else float(now)
    cleaned = _clean_steps(steps)
    if not cleaned:
        raise GoalError("goal_steps_required")

    def change(store):
        goal = _require_goal(store, goal_id)
        _transition(goal, PLANNED)
        goal["steps"] = cleaned
        goal["next_step"] = _text(next_step, limit=200) or cleaned[0]["title"]
        _touch(goal, now_ts)
        return _public_goal(goal), True

    return _mutate(uid, char_id, change)


def mark_ready(
    uid: str, char_id: str, goal_id: str, *, now: float | None = None
) -> dict[str, Any]:
    now_ts = time.time() if now is None else float(now)

    def change(store):
        goal = _require_goal(store, goal_id)
        if goal.get("block_reason") == "outcome_unknown":
            raise GoalError("goal_outcome_unknown_requires_operator")
        if goal.get("status") == RETRYABLE_FAILURE and float(goal.get("next_retry_at") or 0) > now_ts:
            raise GoalError("goal_retry_not_due")
        _transition(goal, READY)
        goal["block_reason"] = ""
        goal["next_wake_at"] = None
        _touch(goal, now_ts)
        return _public_goal(goal), True

    return _mutate(uid, char_id, change)


def begin_step(
    uid: str, char_id: str, goal_id: str, *,
    step_id: str = "", now: float | None = None,
) -> dict[str, Any]:
    now_ts = time.time() if now is None else float(now)

    def change(store):
        goal = _require_goal(store, goal_id)
        budget = goal.setdefault("budget", {"max_executions": DEFAULT_MAX_EXECUTIONS,
                                            "executions_used": 0})
        if int(budget.get("executions_used") or 0) >= int(budget.get("max_executions") or 1):
            # Budget exhaustion is an explicit terminal state, never a
            # silent stop or an unbounded retry (batch-04 budget contract).
            if str(goal.get("status")) not in TERMINAL_STATUSES:
                goal["status"] = PERMANENT_FAILURE
                goal["failure_kind"] = "budget_exhausted"
                goal["block_reason"] = "budget_exhausted"
                _touch(goal, now_ts)
                return _public_goal(goal), True
            raise GoalError("goal_terminal")
        _transition(goal, RUNNING)
        budget["executions_used"] = int(budget.get("executions_used") or 0) + 1
        if step_id:
            for step in goal.get("steps") or []:
                if step.get("step_id") == step_id:
                    goal["next_step"] = step.get("title") or goal.get("next_step")
                    break
        _touch(goal, now_ts)
        return _public_goal(goal), True

    result = _mutate(uid, char_id, change)
    if result.get("failure_kind") == "budget_exhausted":
        raise GoalError("goal_budget_exhausted")
    return result


def record_step_result(
    uid: str, char_id: str, goal_id: str, *,
    outcome: str,
    summary: str = "",
    step_id: str = "",
    source: str = "character",
    task_id: str | None = None,
    evidence: dict[str, Any] | None = None,
    receipt_id: str = "",
    progress: bool | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    now_ts = time.time() if now is None else float(now)
    source = _text(source, limit=64) or "character"
    if source == "subagent" and not str(task_id or "").strip():
        # Subagent results are only admissible with task_id + source, so a
        # wake after restart can tell exactly who produced what (C3).
        raise GoalError("receipt_task_id_required")
    outcome = str(outcome or "").strip()
    if outcome not in {"ok", "failed"}:
        raise GoalError("receipt_outcome_invalid")

    def change(store):
        goal = _require_goal(store, goal_id)
        if receipt_id and any(r.get("receipt_id") == receipt_id for r in goal.get("receipts") or []):
            return {**_public_goal(goal), "duplicate_receipt": True}, False
        if goal["status"] in TERMINAL_STATUSES or goal["status"] in {BLOCKED_USER, BLOCKED_PERMISSION, BLOCKED_EXTERNAL}:
            raise GoalError("goal_not_accepting_results")
        step = _required_step(goal, step_id)
        if step.get("status") == "done":
            raise GoalError("receipt_step_already_done")
        if source not in {"character", "tool", "subagent"}:
            raise GoalError("receipt_source_not_execution")
        link = next((d for d in reversed(goal.get("delegations") or []) if d["step_id"] == step_id), None)
        if task_id or source == "subagent" or link:
            if not link or link["task_id"] != task_id or source != "subagent":
                raise GoalError("receipt_task_not_linked")
            task = _task_receipt(uid, char_id, task_id)
            if task["status"] != ("succeeded" if outcome == "ok" else "failed"):
                raise GoalError("receipt_task_outcome_mismatch")
        receipt = {
            "kind": "step_execution",
            "receipt_id": str(receipt_id or "")[:128] or secrets.token_hex(8),
            "at": now_ts,
            "source": source,
            "task_id": str(task_id or "")[:128],
            "step_id": str(step_id or "")[:64],
            "outcome": outcome,
            "summary": _text(summary, limit=MAX_TEXT_CHARS),
            "evidence": evidence if isinstance(evidence, dict) else {},
        }
        if not _append_receipt(goal, receipt):
            out = _public_goal(goal)
            out["duplicate_receipt"] = True
            return out, False
        if outcome == "ok" and step_id:
            for step in goal.get("steps") or []:
                if step.get("step_id") == step_id:
                    step["status"] = "done"
                    break
            remaining = [s for s in goal.get("steps") or [] if s.get("status") != "done"]
            goal["next_step"] = remaining[0]["title"] if remaining else ""
        if progress is None:
            progress_flag = outcome == "ok"
        else:
            progress_flag = bool(progress)
        if progress_flag:
            goal["no_progress_wakes"] = 0
        if str(goal.get("status")) in {RUNNING, DELEGATED}:
            _transition(goal, OBSERVING)
        _touch(goal, now_ts)
        return _public_goal(goal), True

    return _mutate(uid, char_id, change)


def delegate_goal(
    uid: str, char_id: str, goal_id: str, *,
    task_id: str, source: str, step_id: str = "", now: float | None = None,
) -> dict[str, Any]:
    now_ts = time.time() if now is None else float(now)
    if not str(task_id or "").strip() or not _text(source, limit=64):
        raise GoalError("receipt_task_id_required")
    _task_receipt(uid, char_id, task_id)

    def change(store):
        goal = _require_goal(store, goal_id)
        step = _required_step(goal, step_id)
        if step.get("status") == "done":
            raise GoalError("receipt_step_already_done")
        for other in store.get("goals") or []:
            for link in other.get("delegations") or []:
                if link["task_id"] == task_id:
                    if other["goal_id"] == goal_id and link["task_id"] == task_id and link["step_id"] == step_id:
                        return _public_goal(goal), False
                    raise GoalError("delegation_already_bound")
        previous = next((d for d in reversed(goal.get("delegations") or []) if d["step_id"] == step_id), None)
        if previous and _task_receipt(uid, char_id, previous["task_id"])["status"] not in {"failed", "expired"}:
            raise GoalError("delegation_already_bound")
        _transition(goal, DELEGATED)
        goal.setdefault("delegations", []).append({"task_id": str(task_id), "step_id": step_id})
        if str(task_id) not in goal.setdefault("task_ids", []):
            goal["task_ids"].append(str(task_id))
        _append_receipt(goal, {
            "receipt_id": secrets.token_hex(8), "at": now_ts,
            "source": _text(source, limit=64), "task_id": str(task_id)[:128],
            "step_id": step_id, "outcome": "delegation_started", "kind": "delegation",
            "summary": "delegated", "evidence": {},
        })
        _touch(goal, now_ts)
        return _public_goal(goal), True

    return _mutate(uid, char_id, change)


def wait_goal(
    uid: str, char_id: str, goal_id: str, *,
    next_wake_at: float, reason: str = "", next_step: str = "",
    now: float | None = None,
) -> dict[str, Any]:
    now_ts = time.time() if now is None else float(now)

    def change(store):
        goal = _require_goal(store, goal_id)
        _transition(goal, WAITING)
        goal["next_wake_at"] = float(next_wake_at)
        goal["block_reason"] = _text(reason, limit=MAX_TEXT_CHARS)
        if next_step:
            goal["next_step"] = _text(next_step, limit=200)
        _touch(goal, now_ts)
        return _public_goal(goal), True

    return _mutate(uid, char_id, change)


_BLOCK_KINDS = {
    "user": BLOCKED_USER,
    "permission": BLOCKED_PERMISSION,
    "external": BLOCKED_EXTERNAL,
}


def block_goal(
    uid: str, char_id: str, goal_id: str, *,
    kind: str, reason: str, now: float | None = None,
) -> dict[str, Any]:
    now_ts = time.time() if now is None else float(now)
    target = _BLOCK_KINDS.get(str(kind or "").strip())
    if target is None:
        raise GoalError("goal_block_kind_invalid")

    def change(store):
        goal = _require_goal(store, goal_id)
        _transition(goal, target)
        goal["block_reason"] = _text(reason, limit=MAX_TEXT_CHARS)
        # Blocked goals hold no wake: permission/user blocks wait for a
        # human decision, they are never retried on a timer (section 15/16).
        goal["next_wake_at"] = None
        _touch(goal, now_ts)
        return _public_goal(goal), True

    result = _mutate(uid, char_id, change)
    _cancel_goal_pins(uid, char_id, goal_id)
    return result


def fail_goal(
    uid: str, char_id: str, goal_id: str, *,
    retryable: bool, reason: str,
    backoff_base_s: float = DEFAULT_BACKOFF_BASE_S,
    now: float | None = None,
) -> dict[str, Any]:
    now_ts = time.time() if now is None else float(now)

    def change(store):
        goal = _require_goal(store, goal_id)
        goal["attempts"] = int(goal.get("attempts") or 0) + 1
        _append_receipt(goal, {
            "receipt_id": secrets.token_hex(8), "at": now_ts,
            "source": "goal_loop", "task_id": "", "step_id": "",
            "outcome": "failed", "summary": _text(reason, limit=MAX_TEXT_CHARS),
            "evidence": {},
        })
        exhausted = goal["attempts"] >= int(goal.get("max_attempts") or DEFAULT_MAX_ATTEMPTS)
        if not retryable or exhausted:
            _transition(goal, PERMANENT_FAILURE)
            goal["failure_kind"] = "attempts_exhausted" if retryable else "permanent_failure"
            goal["next_retry_at"] = None
        else:
            _transition(goal, RETRYABLE_FAILURE)
            goal["failure_kind"] = "retryable_failure"
            backoff = float(backoff_base_s) * (2 ** (goal["attempts"] - 1))
            goal["next_retry_at"] = now_ts + backoff
        goal["block_reason"] = _text(reason, limit=MAX_TEXT_CHARS)
        _touch(goal, now_ts)
        return _public_goal(goal), True

    result = _mutate(uid, char_id, change)
    _cancel_goal_pins(uid, char_id, goal_id)
    return result


def execution_failed(uid, char_id, goal_id, *, reason, outcome="failed", now=None):
    """Translate a real executor failure; unknown effects are never replayed."""
    goal = get_goal(uid, char_id, goal_id)
    if goal["status"] in TERMINAL_STATUSES | {BLOCKED_USER, BLOCKED_PERMISSION, BLOCKED_EXTERNAL}:
        return goal
    if outcome == "outcome_unknown":
        return block_goal(uid, char_id, goal_id, kind="external", reason="outcome_unknown", now=now)
    if any(code in str(reason).lower() for code in ("permission", "denied", "grant", "unauthor", "disabled", "revoked", "not_allowed", "not_enabled")):
        return block_goal(uid, char_id, goal_id, kind="permission", reason=reason, now=now)
    if outcome in {"waiting_confirm", "paused"}:
        return block_goal(uid, char_id, goal_id, kind="user", reason=reason, now=now)
    return fail_goal(uid, char_id, goal_id, retryable=True, reason=reason, now=now)


def consume_task_result(uid, char_id, task_id, *, now=None):
    """Consumers supply scope + ID; re-read Task Manager authority."""
    if not goal_loop_enabled(char_id):
        return
    task = _task_receipt(uid, char_id, task_id)
    for goal in list_goals(uid, char_id, include_terminal=False):
        link = next((d for d in goal.get("delegations") or [] if d["task_id"] == task_id), None)
        if not link or goal["status"] in {BLOCKED_USER, BLOCKED_PERMISSION, BLOCKED_EXTERNAL}:
            continue
        current = next(d for d in reversed(goal["delegations"]) if d["step_id"] == link["step_id"])
        if current["task_id"] != task_id:
            continue
        receipt_id = f"task:{task_id}:{task['status']}"
        if any(r.get("receipt_id") == receipt_id for r in goal.get("receipts") or []):
            continue
        if task["status"] in {"succeeded", "failed"}:
            record_step_result(uid, char_id, goal["goal_id"], source="subagent", task_id=task_id,
                step_id=link["step_id"], outcome="ok" if task["status"] == "succeeded" else "failed",
                evidence=task.get("result_metadata") or {}, receipt_id=receipt_id, now=now)
            if task["status"] == "failed":
                execution_failed(uid, char_id, goal["goal_id"], reason=task.get("error_code") or "task_failed", now=now)
        elif task["status"] == "canceled":
            cancel_goal(uid, char_id, goal["goal_id"], by="subagent", reason="task_canceled", now=now)
        elif task["status"] in {"outcome_unknown", "waiting_confirm", "paused", "expired"}:
            if task["status"] == "expired" and goal.get("failure_kind") == "retryable_failure":
                continue
            execution_failed(uid, char_id, goal["goal_id"], reason=task.get("error_code") or task["status"],
                             outcome=task["status"], now=now)


def _cancel_goal_pins(uid: str, char_id: str, goal_id: str) -> None:
    """Cancel every still-active pin linked to the goal (best effort)."""
    try:
        for pin in self_wake.list_pins(uid, char_id):
            link = pin.get("goal_link") or {}
            if link.get("goal_id") == goal_id:
                try:
                    self_wake.cancel_pin(
                        uid, char_id, pin["pin_id"],
                        expected_revision=int(pin.get("revision") or 0),
                    )
                except self_wake.SelfWakeError:
                    continue
    except Exception:
        pass


def complete_goal(
    uid: str, char_id: str, goal_id: str, *,
    summary: str = "", evidence: dict[str, Any] | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    now_ts = time.time() if now is None else float(now)

    def change(store):
        goal = _require_goal(store, goal_id)
        if not goal.get("steps") and (evidence or {}).get("tool_receipt_id"):
            from core.tool_audit import query
            proof = next((r for r in query(uid, char_id, time_range="7d", limit=100)
                          if r.get("request_id") == evidence["tool_receipt_id"]), None)
            if (not proof or proof.get("status") != "success" or proof.get("effect") != "write"
                    or float(proof.get("timestamp") or 0) < float(goal.get("created_at") or 0)
                    or proof.get("tool") in {"manage_goal", "talk_owner", "pin_self_wakeup",
                        "start_agent_task", "start_sandbox_task"}):
                raise GoalError("execution_receipt_required")
            if goal["status"] in TERMINAL_STATUSES | {BLOCKED_USER, BLOCKED_PERMISSION, BLOCKED_EXTERNAL}:
                raise GoalError("goal_not_accepting_results")
            _append_receipt(goal, {"receipt_id": proof["request_id"], "kind": "verified_completion",
                "source": "tool", "outcome": "ok", "evidence": {"tool_receipt_id": proof["request_id"]}})
        if not _completion_ready(goal):
            # Completion must rest on recorded work, never on a message
            # having been sent or a bare claim (section 16).
            raise GoalError("goal_completion_requires_receipt")
        if goal.get("steps"):
            _transition(goal, COMPLETED)
        else:
            goal["status"] = COMPLETED
        _append_receipt(goal, {
            "kind": "completion",
            "receipt_id": secrets.token_hex(8), "at": now_ts,
            "source": "goal_loop", "task_id": "", "step_id": "",
            "outcome": "ok", "summary": _text(summary, limit=MAX_TEXT_CHARS),
            "evidence": evidence if isinstance(evidence, dict) else {},
        })
        goal["next_wake_at"] = None
        _touch(goal, now_ts)
        return _public_goal(goal), True

    result = _mutate(uid, char_id, change)
    _cancel_goal_pins(uid, char_id, goal_id)  # completed goals never wake again
    return result


def cancel_goal(
    uid: str, char_id: str, goal_id: str, *,
    by: str = "user", reason: str = "", now: float | None = None,
) -> dict[str, Any]:
    now_ts = time.time() if now is None else float(now)

    def change(store):
        goal = _require_goal(store, goal_id)
        _transition(goal, CANCELLED)
        goal["block_reason"] = _text(reason, limit=MAX_TEXT_CHARS) or f"cancelled_by_{by}"
        goal["next_wake_at"] = None
        _append_receipt(goal, {
            "receipt_id": secrets.token_hex(8), "at": now_ts,
            "source": str(by or "user")[:64], "task_id": "", "step_id": "",
            "outcome": "failed", "summary": "cancelled", "evidence": {},
        })
        _touch(goal, now_ts)
        return _public_goal(goal), True

    result = _mutate(uid, char_id, change)
    _cancel_goal_pins(uid, char_id, goal_id)
    return result


def pause_all_goals(
    uid: str, char_id: str, *, now: float | None = None
) -> list[dict[str, Any]]:
    """Rollback helper (section 24): pause every active goal in place.

    Records are kept, pins are closed, and no goal can resume on its own
    (``next_wake_at`` cleared); nothing is deleted.
    """
    now_ts = time.time() if now is None else float(now)

    def change(store):
        paused = []
        for goal in store.get("goals") or []:
            if goal.get("status") in TERMINAL_STATUSES:
                continue
            if goal.get("status") != WAITING:
                goal["status"] = WAITING
            goal["next_wake_at"] = None
            goal["block_reason"] = "paused_by_operator"
            _touch(goal, now_ts)
            paused.append(_public_goal(goal))
        return paused, bool(paused)

    paused = _mutate(uid, char_id, change)
    for goal in paused:
        _cancel_goal_pins(uid, char_id, goal["goal_id"])
    return paused


# ── Pin discipline (section 16) ───────────────────────────────────────────

def schedule_goal_pin(
    uid: str, char_id: str, goal_id: str, *,
    wake_at: float,
    reason: str,
    next_action: str,
    expires_at: float,
    max_attempts: int | None = None,
    repeat_seconds: int | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    """Create a self-wake pin bound to a goal, enforcing section 16.

    Refusals: unknown/terminal goal, permission-blocked goal (no retry
    pins), missing reason or next action, expiry not after the wake time,
    and no-progress wake attempts already exhausted.
    """
    if not goal_loop_enabled(char_id):
        raise GoalError("goal_loop_disabled")
    if not self_wake.self_wakeup_enabled(char_id):
        raise GoalError("self_wakeup_disabled")
    now_ts = time.time() if now is None else float(now)
    goal = get_goal(uid, char_id, goal_id)  # raises goal_not_found
    if goal["status"] in TERMINAL_STATUSES:
        raise GoalError("pin_for_terminal_goal")
    if goal["status"] in {BLOCKED_PERMISSION, BLOCKED_USER, BLOCKED_EXTERNAL}:
        raise GoalError("pin_blocked_permission")
    reason = _text(reason, limit=MAX_TEXT_CHARS)
    if not reason:
        raise GoalError("pin_requires_reason")
    next_action = _text(next_action, limit=200)
    if not next_action:
        raise GoalError("pin_requires_next_action")
    if float(expires_at) <= float(wake_at):
        raise GoalError("pin_expiry_invalid")
    attempts_cap = int(max_attempts or goal.get("max_attempts") or DEFAULT_MAX_ATTEMPTS)
    if int(goal.get("no_progress_wakes") or 0) >= attempts_cap:
        raise GoalError("pin_no_progress")
    last_receipt = (goal.get("receipts") or [{}])[-1]
    note_lines = [
        f"目标：{goal.get('description') or ''}",
        f"下一步：{next_action}",
    ]
    if last_receipt.get("summary"):
        note_lines.append(f"上次回执（{last_receipt.get('source') or ''}）：{last_receipt['summary']}")
    note_lines.append("醒来后先读目标状态与回执再决定继续/等待/委派/询问/关闭。")
    pin = self_wake.create_pin(
        uid,
        char_id,
        title=_text(goal.get("description"), limit=self_wake.MAX_TITLE_CHARS),
        wake_at=float(wake_at),
        repeat_seconds=repeat_seconds,
        idempotency_key=f"goal:{goal_id}:{goal['revision']}:{goal.get('next_step', '')}",
        handoff={"note": "\n".join(note_lines)},
        goal_link={
            "goal_id": goal["goal_id"],
            "task_id": "",
            "reason": reason,
            "next_action": next_action,
            "expires_at": float(expires_at),
            "max_attempts": attempts_cap,
            "cancel_condition": "goal_terminal_or_user_cancel",
        },
        now=now_ts,
    )
    # Reflect the scheduled wake on the goal itself.
    def change(store):
        row = _require_goal(store, goal["goal_id"])
        if row["status"] in TERMINAL_STATUSES | {BLOCKED_USER, BLOCKED_PERMISSION, BLOCKED_EXTERNAL}:
            raise GoalError("pin_for_inactive_goal")
        row["next_wake_at"] = float(wake_at)
        _touch(row, now_ts)
        return None, True

    try:
        _mutate(uid, char_id, change)
    except GoalError:
        self_wake.cancel_pin(uid, char_id, pin["pin_id"], expected_revision=pin["revision"])
        raise
    return pin


def drive_due_goals(uid: str, char_id: str, *, now: float | None = None, limit: int = 8) -> dict:
    """Bounded scheduler adapter over the existing goal and self-wake store."""
    from core.scoped_file_lock import file_lock
    stats = {"scheduled": 0, "resumed": 0, "failed": 0}
    if not goal_loop_enabled(char_id) or not self_wake.self_wakeup_enabled(char_id):
        return stats
    now = time.time() if now is None else float(now)
    with file_lock(self_wake._store_path(uid, char_id).with_suffix(".driver.lock")):
        for goal in list_goals(uid, char_id, include_terminal=False):
            for link in goal.get("delegations") or []:
                try:
                    consume_task_result(uid, char_id, link["task_id"], now=now)
                except GoalError:
                    stats["failed"] += 1
        stats["resumed"] = len(resume_due_goals(uid, char_id, now=now))
        pins = self_wake.list_pins(uid, char_id)
        linked = {(pin.get("goal_link") or {}).get("goal_id") for pin in pins}
        # Already linked or blocked goals cannot consume every tick's budget.
        remaining = limit
        for goal in list_goals(uid, char_id):
            if remaining <= 0:
                break
            if goal.get("deadline_at") and float(goal["deadline_at"]) <= now:
                remaining -= 1
                try:
                    fail_goal(uid, char_id, goal["goal_id"], retryable=False, reason="deadline_expired", now=now)
                except GoalError:
                    stats["failed"] += 1
                continue
            if goal["goal_id"] in linked or goal["status"] not in {PLANNED, OBSERVING, READY}:
                continue
            remaining -= 1
            try:
                status = goal["status"]
                if status == PLANNED:
                    goal = mark_ready(uid, char_id, goal["goal_id"], now=now)
                elif status == OBSERVING:
                    decision = decide_on_wake(uid, char_id, goal["goal_id"], now=now)
                    if decision["action"] == "close":
                        complete_goal(uid, char_id, goal["goal_id"], summary="All recorded steps complete", now=now)
                        continue
                    goal = mark_ready(uid, char_id, goal["goal_id"], now=now)
                if goal["status"] != READY or not goal.get("next_step"):
                    continue
                if int(goal.get("no_progress_wakes") or 0) >= int(goal["max_attempts"]):
                    block_goal(uid, char_id, goal["goal_id"], kind="user", reason="no_progress_budget", now=now)
                    continue
                wake = now + self_wake.MIN_WAKE_LEAD_SECONDS + 1
                schedule_goal_pin(uid, char_id, goal["goal_id"], wake_at=wake,
                    expires_at=wake + 86400, reason="goal_driver", next_action=goal["next_step"], now=now)
                stats["scheduled"] += 1
            except (GoalError, self_wake.SelfWakeError):
                stats["failed"] += 1
    return stats


# ── Wake observation & recovery (section 17) ──────────────────────────────

def record_wake_outcome(
    uid: str, char_id: str, goal_id: str, *,
    pin_id: str, outcome: str, summary: str = "", now: float | None = None,
) -> dict[str, Any]:
    """Write a self-wake execution back into the goal as a receipt.

    Any outcome - including ``talk_sent`` - is only an observation; it never
    completes the goal by itself.
    """
    now_ts = time.time() if now is None else float(now)

    def change(store):
        goal = _find_goal(store, str(goal_id or ""))
        if goal is None or goal.get("status") in TERMINAL_STATUSES:
            return (None, False) if goal is None else (_public_goal(goal), False)
        _append_receipt(goal, {
            "receipt_id": f"wake:{pin_id}:{now_ts}",
            "kind": "wake_observation",
            "at": now_ts, "source": "self_wake", "task_id": str(pin_id or "")[:128],
            "step_id": "", "outcome": str(outcome or "")[:64],
            "summary": _text(summary, limit=MAX_TEXT_CHARS), "evidence": {},
        })
        if outcome == "failed":
            goal["no_progress_wakes"] = int(goal.get("no_progress_wakes") or 0) + 1
        if goal.get("status") in {WAITING, RUNNING}:
            goal["status"] = OBSERVING
        _touch(goal, now_ts)
        return _public_goal(goal), True

    result = _mutate(uid, char_id, change)
    return result if result is not None else get_goal(uid, char_id, goal_id)


def decide_on_wake(
    uid: str, char_id: str, goal_id: str, *, now: float | None = None
) -> dict[str, Any]:
    """Deterministic wake decision from persisted state + last receipt.

    Never consults prompt text; the inputs are the goal record, its budget
    counters and its receipts only.
    """
    now_ts = time.time() if now is None else float(now)
    goal = get_goal(uid, char_id, goal_id)
    status = goal["status"]
    last = (goal.get("receipts") or [{}])[-1]
    base = {"goal_id": goal_id, "goal_status": status,
            "last_receipt": last or None}
    if status in TERMINAL_STATUSES:
        return {**base, "action": "close", "reason": f"goal_{status.lower()}"}
    if status in {BLOCKED_PERMISSION, BLOCKED_USER, BLOCKED_EXTERNAL}:
        return {**base, "action": "ask_user", "reason": status.lower()}
    if status == RETRYABLE_FAILURE:
        if int(goal.get("attempts") or 0) >= int(goal.get("max_attempts") or DEFAULT_MAX_ATTEMPTS):
            return {**base, "action": "close", "reason": "attempts_exhausted"}
        if goal.get("next_retry_at") and float(goal["next_retry_at"]) > now_ts:
            return {**base, "action": "wait", "reason": "retry_backoff"}
        return {**base, "action": "continue", "reason": "retry_due"}
    if status == WAITING:
        if goal.get("next_wake_at") and float(goal["next_wake_at"]) > now_ts:
            return {**base, "action": "wait", "reason": "not_due"}
        if not goal.get("next_wake_at"):
            return {**base, "action": "ask_user", "reason": "waiting_without_wake"}
        return {**base, "action": "continue", "reason": "wake_due"}
    if status == DELEGATED:
        return {**base, "action": "delegate", "reason": "awaiting_task_result"}
    remaining = [s for s in goal.get("steps") or [] if s.get("status") != "done"]
    if not remaining and _completion_ready(goal):
        return {**base, "action": "close", "reason": "all_steps_done"}
    return {**base, "action": "continue", "reason": "steps_remaining"}


def resume_due_goals(
    uid: str, char_id: str, *, now: float | None = None
) -> list[dict[str, Any]]:
    """After a restart, re-arm goals whose wait/retry deadline has passed.

    Pure state recovery over the persisted store: WAITING goals with a due
    ``next_wake_at`` and RETRYABLE_FAILURE goals past their backoff become
    READY again.  Goals without a wake time (blocked / paused) never resume
    on their own.
    """
    now_ts = time.time() if now is None else float(now)

    def change(store):
        resumed = []
        for goal in store.get("goals") or []:
            status = goal.get("status")
            due = False
            if status == WAITING and goal.get("next_wake_at"):
                due = float(goal["next_wake_at"]) <= now_ts
            elif status == RETRYABLE_FAILURE and goal.get("next_retry_at"):
                due = (float(goal["next_retry_at"]) <= now_ts
                       and int(goal.get("attempts") or 0)
                       < int(goal.get("max_attempts") or DEFAULT_MAX_ATTEMPTS))
            if due:
                goal["status"] = READY
                goal["next_wake_at"] = None
                _touch(goal, now_ts)
                resumed.append(_public_goal(goal))
        return resumed, bool(resumed)

    return _mutate(uid, char_id, change)


def observability_snapshot(uid: str, char_id: str) -> dict[str, Any]:
    """Goal/receipt metadata only; no descriptions, summaries or evidence bodies."""
    store = self_wake._load_store(uid, char_id)
    counts: dict[str, int] = {}
    for goal in store.get("goals") or []:
        counts[str(goal.get("status") or "")] = counts.get(str(goal.get("status") or ""), 0) + 1
    return {"enabled": goal_loop_enabled(char_id), "total": sum(counts.values()),
            "by_status": counts, "records": [{
                "goal_id": goal["goal_id"], "status": goal["status"],
                "failure_kind": goal.get("failure_kind"), "attempts": goal.get("attempts"),
                "next_retry_at": goal.get("next_retry_at"), "deadline_at": goal.get("deadline_at"),
                "delegations": goal.get("delegations") or [],
                "steps": [{"step_id": s["step_id"], "status": s["status"]} for s in goal.get("steps") or []],
                "receipts": [{key: receipt.get(key) for key in
                              ("receipt_id", "kind", "source", "outcome", "step_id", "task_id")}
                             for receipt in goal.get("receipts") or []],
            } for goal in (store.get("goals") or [])[-100:]]}
