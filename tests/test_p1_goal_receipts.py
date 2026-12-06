"""Goal completion/admission regressions using persisted goals and Task Manager."""
import time
import pytest

from core.agent_runtime import goal_loop as goals, task_manager as tasks
from core.agent_runtime.models import TaskPrincipal

UID, CHAR = "goal-owner", "goal-character"


def running_goal():
    goal = goals.create_goal(UID, CHAR, description="two steps", source="test", auth_scope="existing",
        steps=[{"step_id": "a", "title": "first"}, {"step_id": "b", "title": "second"}])
    goals.mark_ready(UID, CHAR, goal["goal_id"])
    goals.begin_step(UID, CHAR, goal["goal_id"], step_id="a")
    return goal["goal_id"]


def real_task(uid=UID, char_id=CHAR):
    principal = TaskPrincipal.reality(uid, char_id)
    receipt, _ = tasks.create_task(principal, capability="test.work", source="tool",
                                 idempotency_key=str(time.time_ns()), ttl_seconds=3600)
    lease = tasks.claim_next(principal, task_id=receipt["task_id"])
    assert lease
    return principal, lease


def test_partial_completion_keeps_goal_and_pin_state(sandbox):
    gid = running_goal()
    goals.record_step_result(UID, CHAR, gid, step_id="a", outcome="ok", receipt_id="first")
    before = goals.get_goal(UID, CHAR, gid)
    with pytest.raises(goals.GoalError, match="goal_completion_requires_receipt"):
        goals.complete_goal(UID, CHAR, gid)
    assert goals.get_goal(UID, CHAR, gid) == before


@pytest.mark.parametrize("step_id,task_id,source", [
    ("", None, "character"), ("missing", None, "character"),
    ("a", "fiction", "character"), ("a", None, "self_wake"),
])
def test_invalid_result_never_marks_a_step_done(sandbox, step_id, task_id, source):
    gid = running_goal()
    before = goals.get_goal(UID, CHAR, gid)
    with pytest.raises(goals.GoalError):
        goals.record_step_result(UID, CHAR, gid, step_id=step_id, task_id=task_id, source=source, outcome="ok")
    assert goals.get_goal(UID, CHAR, gid) == before


def test_wake_and_delegation_are_not_execution_evidence(sandbox):
    gid = running_goal()
    principal, lease = real_task()
    goals.delegate_goal(UID, CHAR, gid, step_id="a", task_id=lease.task_id, source="start_agent_task")
    goals.record_wake_outcome(UID, CHAR, gid, pin_id="wake", outcome="talk_sent")
    with pytest.raises(goals.GoalError):
        goals.complete_goal(UID, CHAR, gid)
    assert goals.get_goal(UID, CHAR, gid)["steps"][0]["status"] == "pending"
    with pytest.raises(goals.GoalError, match="receipt_task_outcome_mismatch"):
        goals.record_step_result(UID, CHAR, gid, step_id="a", task_id=lease.task_id, source="subagent", outcome="ok")
    tasks.complete_task(principal, lease, result_metadata={"artifact_ids": ["artifact:test"]})
    goals.consume_task_result(UID, CHAR, lease.task_id)
    row = goals.get_goal(UID, CHAR, gid)
    assert row["steps"][0]["status"] == "done" and row["steps"][1]["status"] == "pending"
    assert row["receipts"][-1]["evidence"]["artifact_ids"] == ["artifact:test"]


def test_cross_character_and_cross_goal_task_binding_refused(sandbox):
    gid = running_goal()
    _, foreign = real_task(char_id="other-character")
    with pytest.raises(goals.GoalError, match="receipt_task_unverified"):
        goals.delegate_goal(UID, CHAR, gid, step_id="a", task_id=foreign.task_id, source="tool")
    _, lease = real_task()
    goals.delegate_goal(UID, CHAR, gid, step_id="a", task_id=lease.task_id, source="tool")
    another = running_goal()
    with pytest.raises(goals.GoalError, match="delegation_already_bound"):
        goals.delegate_goal(UID, CHAR, another, step_id="a", task_id=lease.task_id, source="tool")


@pytest.mark.parametrize("code,status", [("network_unavailable", goals.RETRYABLE_FAILURE),
                                        ("workspace_manifest_denied", goals.BLOCKED_PERMISSION)])
def test_real_task_failures_have_distinct_recovery(sandbox, code, status):
    gid = running_goal()
    principal, lease = real_task()
    goals.delegate_goal(UID, CHAR, gid, step_id="a", task_id=lease.task_id, source="tool")
    tasks.fail_task(principal, lease, error_code=code)
    goals.consume_task_result(UID, CHAR, lease.task_id)
    row = goals.get_goal(UID, CHAR, gid)
    assert row["status"] == status and row["steps"][0]["status"] == "pending"
    if status == goals.RETRYABLE_FAILURE:
        assert row["next_retry_at"] > row["updated_at"]
    else:
        assert not row.get("next_retry_at")
    goals.consume_task_result(UID, CHAR, lease.task_id)
    assert goals.get_goal(UID, CHAR, gid) == row


def test_unknown_and_cancelled_goal_cannot_be_revived(sandbox):
    gid = running_goal()
    principal, lease = real_task()
    goals.delegate_goal(UID, CHAR, gid, step_id="a", task_id=lease.task_id, source="tool")
    tasks.unknown_task(principal, lease, error_code="outcome_unknown", recovery_reason="test_restart")
    goals.consume_task_result(UID, CHAR, lease.task_id)
    assert goals.get_goal(UID, CHAR, gid)["status"] == goals.BLOCKED_EXTERNAL
    assert goals.decide_on_wake(UID, CHAR, gid)["action"] == "ask_user"
    assert goals.resume_due_goals(UID, CHAR, now=time.time() + 86400) == []
    with pytest.raises(goals.GoalError, match="goal_outcome_unknown_requires_operator"):
        goals.mark_ready(UID, CHAR, gid)
    goals.cancel_goal(UID, CHAR, gid)
    before = goals.get_goal(UID, CHAR, gid)
    goals.consume_task_result(UID, CHAR, lease.task_id)
    assert goals.get_goal(UID, CHAR, gid) == before


def test_wake_observations_do_not_evict_step_evidence(sandbox):
    gid = running_goal()
    for step_id in ("a", "b"):
        goals.record_step_result(UID, CHAR, gid, step_id=step_id, outcome="ok", receipt_id=step_id)
    for i in range(goals.MAX_RECEIPTS + 1):
        goals.record_wake_outcome(UID, CHAR, gid, pin_id=str(i), outcome="talk_sent")
    assert goals.complete_goal(UID, CHAR, gid)["status"] == goals.COMPLETED


def test_no_steps_need_verifiable_execution_evidence(sandbox):
    from core.tool_audit import record, query
    from core.tool_dispatcher import ToolExecutionOutcome
    goal = goals.create_goal(UID, CHAR, description="one result", source="test", auth_scope="existing")
    with pytest.raises(goals.GoalError):
        goals.complete_goal(UID, CHAR, goal["goal_id"], summary="I said done")
    record(UID, CHAR, tool="workspace_update", args={}, origin="assistant_loop", effect="write",
           outcome=ToolExecutionOutcome(status="tool_executed", result="written"))
    receipt = query(UID, CHAR)[0]
    assert goals.complete_goal(UID, CHAR, goal["goal_id"], evidence={
        "tool_receipt_id": receipt["request_id"]})["status"] == goals.COMPLETED
