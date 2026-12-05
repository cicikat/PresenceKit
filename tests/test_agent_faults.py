"""E1-05: agent / sub-agent fault classification."""
import asyncio

from core.errors.faults import classify_agent_error, partial_completion_status


class _Coded(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def test_budget_exhausted_has_stable_code():
    for legacy in ("task_step_budget_exceeded", "task_time_budget_exceeded",
                   "input_reference_budget_exceeded", "invalid_task_budget"):
        info = classify_agent_error(_Coded(legacy))
        assert info.code == "agent.budget_exhausted", legacy
        assert info.category == "resource_exhausted"


def test_planning_and_permission_and_child_failure():
    assert classify_agent_error(_Coded("invalid_worker_plan")).code == "agent.planning_failed"
    assert classify_agent_error(_Coded("worker_operation_denied")).code == "agent.computer_use_permission_denied"
    info = classify_agent_error(RuntimeError("boom"), parent_task_id="task_1")
    assert info.code == "agent.child_failed"
    assert info.task_id == "task_1"


def test_cancellation_keeps_cancelled_semantics():
    info = classify_agent_error(_Coded("cancel_requested"))
    assert info.code == "internal.cancelled"
    assert info.category == "cancelled"
    assert info.retryable is False
    info2 = classify_agent_error(asyncio.CancelledError())
    assert info2.code == "internal.cancelled"


def test_approval_required_is_not_a_failure():
    info = classify_agent_error(_Coded("approval_required"))
    assert info.code == "agent.approval_required"
    assert info.severity == "info"
    assert info.execution_state == "not_started"


def test_partial_completion_is_explicit():
    assert partial_completion_status(["succeeded", "succeeded"]) == "succeeded"
    assert partial_completion_status(["failed", "timeout"]) == "failed"
    assert partial_completion_status(["succeeded", "failed"]) == "partial"
    assert partial_completion_status([]) == "failed"
