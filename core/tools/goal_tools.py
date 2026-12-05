"""Goal tools bind identity to Invocation; arguments never grant capabilities."""
import hashlib
import json
from core.agent_runtime import goal_loop as goals
from core.tools.tool_result import ToolResult, sanitize_for_prompt


async def manage_goal(action, goal_id="", description="", completion_criteria="",
                      steps=None, reason="", wake_at=0, step_id="", outcome="ok",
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
                idempotency_key=key, space_id=space_id, session_thread_id=session_thread_id)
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
            payload = goals.record_step_result(user_id, char_id, goal_id, step_id=step_id,
                                               outcome=outcome, summary=reason, source=origin)
        elif action == "complete":
            payload = goals.complete_goal(user_id, char_id, goal_id, summary=reason)
        else:
            raise goals.GoalError("invalid_goal_action")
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
        "func": manage_goal, "invoke": invoke, "is_enabled": goals.goal_loop_enabled,
        "category": "info", "effect": "write", "loop_direct": True, "dangerous": False,
        "allow_in_group": False,
        "reject_identity_args": frozenset({"uid", "user_id", "char_id", "space_id", "session_thread_id", "auth_scope", "source"}),
        "allowed_origins": frozenset({"user_live", "assistant_loop", "assistant_loop_relay", "autonomy_loop", "self_wakeup"}),
        "description": "管理当前角色的持久目标：创建、读取、规划、等待、恢复、记录步骤结果、完成或取消。保存不等于已执行，外部动作仍须调用已授权工具。",
        "parameters": {"type": "object", "additionalProperties": False, "properties": {
            "action": {"type": "string", "enum": ["list", "create", "read", "plan", "ready", "wait", "block", "cancel", "result", "complete"]},
            "goal_id": string, "description": string, "completion_criteria": string,
            "reason": string, "step_id": string, "outcome": {"type": "string", "enum": ["ok", "failed"]},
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
        "wake_at": "Resume time as Unix seconds for wait.",
        "steps": "Ordered planned steps; saving them does not execute them.",
    }
    for name, schema in registry["manage_goal"]["parameters"]["properties"].items():
        schema["description"] = descriptions[name]
    registry["manage_goal"]["parameters"]["properties"]["steps"]["items"]["properties"]["title"]["description"] = "Observable work for this step."
