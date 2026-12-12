"""Read existing task authorities; no new Goal, reminder or capability grants."""
from __future__ import annotations

import re

from core.agent_runtime import goal_loop
from core.tools import reminder


def associate(state, item, ev, clause):
    if item["kind"] == "work":
        work = re.sub(r"^我(?:答应你[，,：: ]*|一定会|保证|会)(?:帮你|给你|为你)?", "", clause)
        action = re.sub(r"(?:然后|并|再|后)?(?:发给你|给你发过去|分享给你|交给你|发你|给你看)$", "", work)
        candidates = [goal for goal in state.get("goals", [])
                      if goal["uid"] == ev["uid"] and goal["char_id"] == ev["char_id"]
                      and not goal.get("space_id") and goal["description"] in {action, work}
                      and goal["status"] not in goal_loop.TERMINAL_STATUSES]
        if len(candidates) == 1:
            item.update(goal_id=candidates[0]["goal_id"], share_required=action != work,
                        last_reason="existing_goal", status="pending")
    elif item["kind"] == "reminder":
        result = reminder.list_reminders(ev["uid"], char_id=ev["char_id"])
        content = clause.split("提醒我", 1)[1].strip()
        candidates = [r for r in result.get("items", [])
                      if r["target"] == "user" and r["content"] == content]
        if not result.get("ok") or len(candidates) != 1:
            return False
        row = candidates[0]
        item.update(schedule_id=row["schedule_id"], schedule_revision=row["revision"],
                    content_digest=_fingerprint(content), next_check=row["due_at"],
                    last_reason="existing_reminder", status="pending")
    return True


def _fingerprint(text):
    from core.agent_runtime.commitments import digest
    return digest(text)


def task_proof(uid, char_id, item):
    """A character assertion is not a task receipt."""
    try:
        goal = goal_loop.get_goal(uid, char_id, item["goal_id"])
        if goal["uid"] != uid or goal["char_id"] != char_id or goal.get("space_id"):
            return False, set()
        if goal["status"] != goal_loop.COMPLETED or not goal_loop._completion_ready(goal):
            return False, set()
        verified_steps, artifacts = set(), set()
        for row in goal["receipts"]:
            if row["outcome"] != "ok":
                continue
            if row["kind"] == "verified_completion" and row["source"] == "tool":
                return True, set()
            if row["kind"] == "step_execution" and row["source"] == "subagent" and row.get("task_id"):
                task = goal_loop._task_receipt(uid, char_id, row["task_id"])
                if task["status"] == "succeeded":
                    verified_steps.add(row["step_id"])
                    artifacts.update((row.get("evidence") or {}).get("artifact_ids", []))
        ok = bool(verified_steps) and all(s["step_id"] in verified_steps for s in goal["steps"])
        return ok, artifacts
    except (goal_loop.GoalError, KeyError, TypeError):
        return False, set()


def projection(uid, char_id, item):
    if item["status"] in {"withdrawn", "cancelled", "done"}:
        return item
    if item.get("goal_id"):
        ok, _ = task_proof(uid, char_id, item)
        if ok:
            if item.get("share_required"):
                return dict(item, status="awaiting_share", last_reason="share_not_verified", task_receipt=True)
            return dict(item, status="done", last_reason="task_verified", task_receipt=True)
        if goal_loop.get_goal_status(uid, char_id, item["goal_id"]) not in goal_loop.ACTIVE_STATUSES:
            return dict(item, status="needs_confirmation", last_reason="goal_evidence_unavailable")
    if item.get("schedule_id"):
        row = reminder.get_reminder(uid, item["schedule_id"], char_id=char_id)
        if (not row.get("ok") or row["target"] != "user"
                or _fingerprint(row["content"]) != item["content_digest"]):
            return dict(item, status="needs_confirmation", last_reason="reminder_changed", next_check=None)
        if row["status"] == "completed" and row["delivered_count"]:
            return dict(item, status="done", last_reason="reminder_delivered", receipt=True, next_check=None)
        if row["status"] == "cancelled":
            return dict(item, status="cancelled", last_reason="reminder_cancelled", next_check=None)
        return dict(item, next_check=row["due_at"])
    return item


def confirm_share(uid, char_id, turn_id):
    from core.agent_runtime import commitments as c
    from core.agent_runtime.commitment_dialogue import transition
    from core.tools.chat_artifacts import artifacts_for_turns, get_artifact_record
    links = artifacts_for_turns([turn_id], uid=uid, char_id=char_id).get(turn_id, [])
    if not links or not c.source_event(uid, char_id, f"{turn_id}:assistant"):
        return
    with c.transaction(uid, char_id) as state:
        if not c.eligible(uid, char_id):
            return
        for item in state.get("commitments", {}).values():
            if (item["status"] in c.TERMINAL or not item.get("share_required")
                    or not c.read_clause(uid, char_id, item)):
                continue
            ok, artifacts = task_proof(uid, char_id, item)
            if ok and artifacts and artifacts.issubset({link.get("id") for link in links}) and all(
                    get_artifact_record(key, uid=uid, char_id=char_id) for key in artifacts):
                transition(state, item, "done", "share_verified", receipt=True, task_receipt=True)
