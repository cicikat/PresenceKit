"""Goal tools bind identity to Invocation; arguments never grant capabilities."""
import hashlib
import json
from core.agent_runtime import goal_loop as goals
from core.tools.tool_result import ToolResult, sanitize_for_prompt


async def manage_goal(action, goal_id="", description="", completion_criteria="",
                      steps=None, reason="", wake_at=0, step_id="", outcome="ok",
                      receipt_id="",
                      deadline_at=0,
                      *, user_id, char_id, origin, space_id="", session_thread_id=""):
    try:
        if action == "list":
            payload = {"goals": goals.list_goals(user_id, char_id)}
        elif action == "create":
            if not completion_criteria.strip():
                raise goals.GoalError("completion_criteria_required")
            key = hashlib.sha256(json.dumps([description, completion_criteria, space_id,
                                            session_thread_id], ensure_ascii=False).encode()).hexdigest()
            payload = goals.create_goal(user_id, char_id, description=description,
                completion_criteria=completion_criteria, steps=steps or [],
                source=origin, auth_scope="existing_tool_permissions",
                idempotency_key=key, space_id=space_id, session_thread_id=session_thread_id,
                deadline_at=deadline_at or None)
        elif action == "read":
            payload = goals.get_goal(user_id, char_id, goal_id)
        elif action == "plan":
            payload = goals.plan_goal(user_id, char_id, goal_id, steps=steps or [])
        elif action == "ready":
            payload = goals.mark_ready(user_id, char_id, goal_id)
        elif action == "wait":
            payload = goals.wait_goal(user_id, char_id, goal_id, next_wake_at=wake_at, reason=reason)
        elif action == "block":
            payload = goals.block_goal(user_id, char_id, goal_id, kind="user", reason=reason)
        elif action == "cancel":
            payload = goals.cancel_goal(user_id, char_id, goal_id, reason=reason)
        elif action == "result":
            from core.tool_audit import query
            receipt = next((r for r in query(user_id, char_id, time_range="7d", limit=100)
                            if r.get("request_id") == receipt_id), None)
            if (not receipt or receipt.get("effect") != "write"
                    or float(receipt.get("timestamp") or 0) < float(goals.get_goal(user_id, char_id, goal_id)["created_at"])
                    or receipt.get("status") != ("success" if outcome == "ok" else "failed")
                    or receipt.get("tool") in {"manage_goal", "talk_owner", "pin_self_wakeup",
                        "start_agent_task", "start_sandbox_task"}):
                raise goals.GoalError("execution_receipt_required")
            payload = goals.record_step_result(user_id, char_id, goal_id, step_id=step_id,
                outcome=outcome, summary=reason, source="tool", receipt_id=receipt_id,
                evidence={"tool_receipt_id": receipt_id, "tool": receipt["tool"]})
            if outcome == "failed":
                payload = goals.execution_failed(user_id, char_id, goal_id,
                    reason=receipt.get("error_code") or "tool_failed")
        elif action == "delegate":
            from core.tool_audit import query
            receipt = next((r for r in query(user_id, char_id, time_range="7d", limit=100)
                            if r.get("request_id") == receipt_id), None)
            if (not receipt or receipt.get("tool") not in {"start_agent_task", "start_sandbox_task"}
                    or float(receipt.get("timestamp") or 0) < float(goals.get_goal(user_id, char_id, goal_id)["created_at"])
                    or not receipt.get("task_id") or receipt.get("status") not in {"success", "pending"}):
                raise goals.GoalError("delegation_receipt_required")
            payload = goals.delegate_goal(user_id, char_id, goal_id, step_id=step_id,
                task_id=receipt["task_id"], source=receipt["tool"])
            goals.consume_task_result(user_id, char_id, receipt["task_id"])
            payload = goals.get_goal(user_id, char_id, goal_id)
        elif action == "complete":
            payload = goals.complete_goal(user_id, char_id, goal_id, summary=reason,
                                         evidence={"tool_receipt_id": receipt_id} if receipt_id else None)
        else:
            raise goals.GoalError("invalid_goal_action")
        if action in {"list", "read"}:
            from core.tool_audit import query
            payload = {"goal_state": payload, "execution_receipts": [
                {"receipt_id": row["request_id"], "tool": row["tool"], "status": row["status"],
                 "task_id": row.get("task_id"), "effect": row.get("effect")}
                for row in query(user_id, char_id, time_range="7d", limit=20)]}
        payload = {"saved": True, "execution_started": False, "record": payload,
                   "note": "计划已保存；Scheduler 按配置与现有工具权限推进。结果回执不代表外部动作已经发生。"}
    except (goals.GoalError, ValueError, TypeError) as exc:
        return ToolResult(raw_data="", safe_summary=json.dumps({"error": str(exc)}),
                          meta={"execution_status": "tool_failed", "failure_code": "goal_rejected"})
    return ToolResult(raw_data="", safe_summary=sanitize_for_prompt(json.dumps(payload, ensure_ascii=False)))


async def invoke(call):
    context = call.session_state
    return await call.func(**call.tool_args, user_id=call.user_id, char_id=call.char_id,
        origin=call.origin, space_id=str(getattr(context, "space_id", "") or ""),
        session_thread_id=str(getattr(context, "session_thread_id", "") or ""))


def register(registry):
    string = {"type": "string", "maxLength": 1000}
    registry["manage_goal"] = {
        "func": manage_goal, "invoke": invoke, "enabled_for_character": goals.goal_loop_enabled,
        "category": "info", "effect": "write", "discovery_group": "character_plans", "dangerous": False,
        "allow_in_group": False,
        "reject_identity_args": frozenset({"uid", "user_id", "char_id", "space_id", "session_thread_id", "auth_scope", "source", "task_id"}),
        "allowed_origins": frozenset({"user_live", "assistant_loop", "assistant_loop_relay", "autonomy_loop", "self_wakeup"}),
        "description": "查询或管理角色自己的长期目标：列清单用 action=list，读详情用 read，也可创建、规划、记录执行、委派、完成或取消。先调用现有派单工具，再用其审计 receipt_id 绑定步骤；task_id 只从真实回执取得。保存、发言和启动委派均不代表完成。",
        "parameters": {"type": "object", "additionalProperties": False, "properties": {
            "action": {"type": "string", "enum": ["list", "create", "read", "plan", "ready", "wait", "block", "cancel", "result", "delegate", "complete"]},
            "goal_id": string, "description": string, "completion_criteria": string,
            "reason": string, "step_id": string, "outcome": {"type": "string", "enum": ["ok", "failed"]},
            "receipt_id": string,
            "deadline_at": {"type": "number"},
            "wake_at": {"type": "number"},
            "steps": {"type": "array", "maxItems": 12, "items": {"type": "object", "additionalProperties": False,
                "properties": {"title": string}, "required": ["title"]}},
        }, "required": ["action"]},
        "examples": ["创建一个多步目标，列明完成条件", "查看目标并记录当前步骤结果"],
        "keywords": ["目标", "计划", "待办", "goal"], "echo_event_log": False,
    }
    descriptions = {
        "action": "Goal lifecycle operation; create saves a plan, result records evidence.",
        "goal_id": "Current scoped goal ID, returned by create/list/read.",
        "description": "Goal description for creation.",
        "completion_criteria": "Observable completion conditions; required for creation.",
        "reason": "Reason or result summary; never include credentials.",
        "step_id": "Step ID from the current goal record.",
        "outcome": "Observed step result: ok or failed.",
        "receipt_id": "Existing scoped tool-audit receipt_id for result/delegate/complete; action read/list returns available receipts. Never supply a task_id.",
        "deadline_at": "Optional finite goal deadline as Unix seconds; 0 means no deadline.",
        "wake_at": "Resume time as Unix seconds for wait.",
        "steps": "Ordered planned steps; saving them does not execute them.",
    }
    for name, schema in registry["manage_goal"]["parameters"]["properties"].items():
        schema["description"] = descriptions[name]
    registry["manage_goal"]["parameters"]["properties"]["steps"]["items"]["properties"]["title"]["description"] = "Observable work for this step."
