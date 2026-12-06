"""批次 05（C 层）回归：Goal/Task/SelfWake/Scheduler 闭环。

能抓住的回归：
- Goal 生命周期状态机被绕过（非法迁移、终态复活）→ 目标永远关不掉或乱序执行；
- Goal 必备字段缺失（来源/授权/完成判定/回执）→ 无授权目标被排程执行；
- Pin 脱离 Goal 单独存在、无下一步动作、完成后仍唤醒、无进展反复 Pin、
  权限阻塞还重排 Pin 重试 → Pin 退化成存在感按钮；
- 唤醒回执不回写 Goal、子代理结果缺 task_id/来源被接受 → 恢复时无据可依；
- 用户取消后 Pin/Goal 被执行收尾复活 → 取消形同虚设；
- 预算/尝试次数耗尽不进明确终态 → 无限重试；
- intentions 默认开关被误开 → 未授权角色被默认赋予意图能力。
"""

from __future__ import annotations

import pytest

from core.agent_runtime import goal_loop, intentions, self_wake
from core.agent_runtime.goal_loop import GoalError
from core.agent_runtime.self_wake import SelfWakeError
from core.autonomy import store as autonomy_store

UID = "goal-owner"
CHAR = "fixture_character"
NOW = 1_800_000_000.0


def _goal(**kwargs):
    kwargs.setdefault("description", "把圣诞网页排版改完并验证")
    kwargs.setdefault("source", "user_request")
    kwargs.setdefault("auth_scope", "self_files_and_tools")
    kwargs.setdefault("completion_criteria", "页面构建通过且截图确认")
    kwargs.setdefault("now", NOW)
    return goal_loop.create_goal(UID, CHAR, **kwargs)


def _planned_goal(**kwargs):
    goal = _goal(steps=[{"step_id": "s1", "title": "改 CSS"},
                        {"step_id": "s2", "title": "构建验证"}], **kwargs)
    return goal


# ── 创建与必备字段 ──────────────────────────────────────────────────────

def test_create_goal_requires_source_and_auth_scope(sandbox):
    with pytest.raises(GoalError) as exc:
        goal_loop.create_goal(UID, CHAR, description="x", source="",
                              auth_scope="self", now=NOW)
    assert exc.value.code == "goal_source_required"
    with pytest.raises(GoalError) as exc:
        goal_loop.create_goal(UID, CHAR, description="x", source="user_request",
                              auth_scope="", now=NOW)
    assert exc.value.code == "goal_auth_scope_required"
    with pytest.raises(GoalError) as exc:
        goal_loop.create_goal(UID, CHAR, description=" ", source="user_request",
                              auth_scope="self", now=NOW)
    assert exc.value.code == "goal_description_required"


def test_create_goal_fields_and_initial_status(sandbox):
    goal = _goal(space_id="space-1", session_thread_id="thread-9")
    assert goal["status"] == "GOAL_CREATED"
    for field in ("goal_id", "description", "source", "auth_scope", "char_id",
                  "task_ids", "steps", "next_step", "block_reason", "budget",
                  "next_wake_at", "completion_criteria", "receipts"):
        assert field in goal, field
    assert goal["space_id"] == "space-1"
    assert goal["session_thread_id"] == "thread-9"  # 只做 ID 级关联，不合并 WM 状态
    assert goal["budget"]["max_executions"] >= 1
    planned = _planned_goal()
    assert planned["status"] == "PLANNED"
    assert [s["step_id"] for s in planned["steps"]] == ["s1", "s2"]


def test_create_goal_idempotency_key(sandbox):
    first = _goal(idempotency_key="turn-7-goal")
    second = _goal(idempotency_key="turn-7-goal")
    assert first["goal_id"] == second["goal_id"]
    assert len(goal_loop.list_goals(UID, CHAR)) == 1


# ── 生命周期端到端：拆分 → 执行一步 → 保存结果 → 完成 ──────────────────

def test_goal_end_to_end_lifecycle(sandbox):
    goal = _planned_goal()
    gid = goal["goal_id"]
    goal = goal_loop.mark_ready(UID, CHAR, gid, now=NOW + 1)
    assert goal["status"] == "READY"
    goal = goal_loop.begin_step(UID, CHAR, gid, step_id="s1", now=NOW + 2)
    assert goal["status"] == "RUNNING"
    assert goal["budget"]["executions_used"] == 1
    goal = goal_loop.record_step_result(
        UID, CHAR, gid, step_id="s1", outcome="ok", summary="CSS 已改",
        source="character", receipt_id="r-1", now=NOW + 3)
    assert goal["status"] == "OBSERVING"
    assert goal["steps"][0]["status"] == "done"
    assert goal["receipts"][-1]["summary"] == "CSS 已改"
    goal = goal_loop.begin_step(UID, CHAR, gid, step_id="s2", now=NOW + 4)
    goal = goal_loop.record_step_result(
        UID, CHAR, gid, step_id="s2", outcome="ok", summary="构建通过",
        source="character", receipt_id="r-2", now=NOW + 5)
    goal = goal_loop.complete_goal(UID, CHAR, gid, summary="全部完成", now=NOW + 6)
    assert goal["status"] == "COMPLETED"
    with pytest.raises(GoalError) as exc:
        goal_loop.begin_step(UID, CHAR, gid, now=NOW + 7)
    assert exc.value.code == "goal_terminal"


def test_illegal_transition_rejected(sandbox):
    goal = _goal()
    with pytest.raises(GoalError) as exc:
        goal_loop.begin_step(UID, CHAR, goal["goal_id"], now=NOW + 1)
    assert exc.value.code == "goal_illegal_transition"


def test_complete_requires_recorded_receipt(sandbox):
    goal = _planned_goal()
    gid = goal["goal_id"]
    goal_loop.mark_ready(UID, CHAR, gid, now=NOW + 1)
    with pytest.raises(GoalError) as exc:
        goal_loop.complete_goal(UID, CHAR, gid, summary="我说完了", now=NOW + 2)
    assert exc.value.code == "goal_completion_requires_receipt"


def test_receipt_idempotency_no_double_count(sandbox):
    goal = _planned_goal()
    gid = goal["goal_id"]
    goal_loop.mark_ready(UID, CHAR, gid, now=NOW + 1)
    goal_loop.begin_step(UID, CHAR, gid, step_id="s1", now=NOW + 2)
    first = goal_loop.record_step_result(
        UID, CHAR, gid, step_id="s1", outcome="ok", summary="done",
        source="character", receipt_id="dup-1", now=NOW + 3)
    second = goal_loop.record_step_result(
        UID, CHAR, gid, step_id="s1", outcome="ok", summary="done",
        source="character", receipt_id="dup-1", now=NOW + 4)
    assert first["receipts"][-1]["receipt_id"] == "dup-1"
    assert len(second["receipts"]) == 1
    assert second.get("duplicate_receipt") is True


def test_subagent_receipt_requires_task_id_and_source(sandbox):
    goal = _planned_goal()
    gid = goal["goal_id"]
    goal_loop.mark_ready(UID, CHAR, gid, now=NOW + 1)
    goal_loop.begin_step(UID, CHAR, gid, step_id="s1", now=NOW + 2)
    with pytest.raises(GoalError) as exc:
        goal_loop.record_step_result(
            UID, CHAR, gid, step_id="s1", outcome="ok", summary="子代理说做完了",
            source="subagent", now=NOW + 3)
    assert exc.value.code == "receipt_task_id_required"
    from core.agent_runtime import task_manager
    from core.agent_runtime.models import TaskPrincipal
    principal = TaskPrincipal.reality(UID, CHAR)
    task, _ = task_manager.create_task(principal, capability="test.work", source="tool",
                                      idempotency_key="subagent-result", ttl_seconds=3600)
    lease = task_manager.claim_next(principal, task_id=task["task_id"])
    goal_loop.delegate_goal(UID, CHAR, gid, step_id="s1", task_id=task["task_id"], source="tool")
    task_manager.complete_task(principal, lease)
    goal = goal_loop.record_step_result(
        UID, CHAR, gid, step_id="s1", outcome="ok", summary="子代理做完了",
        source="subagent", task_id=task["task_id"], receipt_id="sub-1", now=NOW + 4)
    receipt = goal["receipts"][-1]
    assert receipt["task_id"] == task["task_id"] and receipt["source"] == "subagent"
    assert task["task_id"] in goal["task_ids"]


def test_delegate_records_task_link(sandbox):
    goal = _planned_goal()
    gid = goal["goal_id"]
    goal_loop.mark_ready(UID, CHAR, gid, now=NOW + 1)
    from core.agent_runtime import task_manager
    from core.agent_runtime.models import TaskPrincipal
    task, _ = task_manager.create_task(TaskPrincipal.reality(UID, CHAR), capability="test.work", source="tool",
                                      idempotency_key="delegation", ttl_seconds=3600)
    goal = goal_loop.delegate_goal(UID, CHAR, gid, step_id="s1", task_id=task["task_id"],
                                   source="sandbox", now=NOW + 2)
    assert goal["status"] == "DELEGATED"
    assert task["task_id"] in goal["task_ids"]


# ── 预算与失败终态 ──────────────────────────────────────────────────────

def test_budget_exhaustion_is_terminal(sandbox):
    goal = _planned_goal(max_executions=1)
    gid = goal["goal_id"]
    goal_loop.mark_ready(UID, CHAR, gid, now=NOW + 1)
    goal_loop.begin_step(UID, CHAR, gid, step_id="s1", now=NOW + 2)
    goal_loop.record_step_result(UID, CHAR, gid, step_id="s1", outcome="ok",
                                 summary="ok", source="character",
                                 receipt_id="b-1", now=NOW + 3)
    with pytest.raises(GoalError) as exc:
        goal_loop.begin_step(UID, CHAR, gid, step_id="s2", now=NOW + 4)
    assert exc.value.code == "goal_budget_exhausted"
    goal = goal_loop.get_goal(UID, CHAR, gid)
    assert goal["status"] == "PERMANENT_FAILURE"
    assert goal["failure_kind"] == "budget_exhausted"


def test_retryable_failure_backoff_then_permanent(sandbox):
    goal = _planned_goal(max_attempts=2)
    gid = goal["goal_id"]
    goal_loop.mark_ready(UID, CHAR, gid, now=NOW + 1)
    goal_loop.begin_step(UID, CHAR, gid, step_id="s1", now=NOW + 2)
    goal = goal_loop.fail_goal(UID, CHAR, gid, retryable=True,
                               reason="network_blip", backoff_base_s=60, now=NOW + 3)
    assert goal["status"] == "RETRYABLE_FAILURE"
    assert goal["attempts"] == 1
    assert goal["next_retry_at"] == NOW + 3 + 60
    # 退避未到：唤醒决策只能等待
    decision = goal_loop.decide_on_wake(UID, CHAR, gid, now=NOW + 10)
    assert decision["action"] == "wait"
    # 退避到期可恢复
    resumed = goal_loop.resume_due_goals(UID, CHAR, now=NOW + 100)
    assert [g["goal_id"] for g in resumed] == [gid]
    goal_loop.begin_step(UID, CHAR, gid, step_id="s1", now=NOW + 101)
    goal = goal_loop.fail_goal(UID, CHAR, gid, retryable=True,
                               reason="network_blip", backoff_base_s=60, now=NOW + 102)
    assert goal["status"] == "PERMANENT_FAILURE"
    assert goal["attempts"] == 2


def test_permission_block_pauses_without_retry(sandbox):
    goal = _planned_goal()
    gid = goal["goal_id"]
    goal_loop.mark_ready(UID, CHAR, gid, now=NOW + 1)
    goal = goal_loop.block_goal(UID, CHAR, gid, kind="permission",
                                reason="permission_denied: self_db write", now=NOW + 2)
    assert goal["status"] == "BLOCKED_PERMISSION"
    decision = goal_loop.decide_on_wake(UID, CHAR, gid, now=NOW + 3)
    assert decision["action"] == "ask_user"
    # 权限阻塞不许排 Pin 重试（§16 禁止权限不足无限重试）
    with pytest.raises(GoalError) as exc:
        goal_loop.schedule_goal_pin(
            UID, CHAR, gid, wake_at=NOW + 3600, reason="重试",
            next_action="再试一次", expires_at=NOW + 7200, now=NOW + 3)
    assert exc.value.code == "pin_blocked_permission"


def test_user_block_decision_asks_user(sandbox):
    goal = _planned_goal()
    gid = goal["goal_id"]
    goal_loop.mark_ready(UID, CHAR, gid, now=NOW + 1)
    goal_loop.block_goal(UID, CHAR, gid, kind="user", reason="需要主人选方案",
                         now=NOW + 2)
    decision = goal_loop.decide_on_wake(UID, CHAR, gid, now=NOW + 3)
    assert decision["action"] == "ask_user"
    assert decision["goal_status"] == "BLOCKED_USER"


# ── Pin 纪律 ────────────────────────────────────────────────────────────

def _waiting_goal(**kwargs):
    goal = _planned_goal(**kwargs)
    gid = goal["goal_id"]
    goal_loop.mark_ready(UID, CHAR, gid, now=NOW + 1)
    goal_loop.wait_goal(UID, CHAR, gid, next_wake_at=NOW + 3600,
                        reason="等外部构建结果", next_step="检查构建", now=NOW + 2)
    return gid


def test_schedule_goal_pin_carries_linkage(sandbox):
    gid = _waiting_goal()
    pin = goal_loop.schedule_goal_pin(
        UID, CHAR, gid, wake_at=NOW + 3600, reason="等外部构建结果",
        next_action="检查构建", expires_at=NOW + 86400, max_attempts=3, now=NOW + 3)
    link = pin["goal_link"]
    assert link["goal_id"] == gid
    assert link["next_action"] == "检查构建"
    assert link["reason"] == "等外部构建结果"
    assert link["expires_at"] == NOW + 86400
    assert link["max_attempts"] == 3
    assert link["cancel_condition"]
    # 交接便签带上目标与上次状态，不是空白唤醒
    assert "检查构建" in pin["handoff"]["note"]


def test_pin_prohibitions(sandbox):
    gid = _waiting_goal()
    # 无下一步动作
    with pytest.raises(GoalError) as exc:
        goal_loop.schedule_goal_pin(
            UID, CHAR, gid, wake_at=NOW + 3600, reason="看看",
            next_action="", expires_at=NOW + 7200, now=NOW + 3)
    assert exc.value.code == "pin_requires_next_action"
    # 无唤醒理由
    with pytest.raises(GoalError) as exc:
        goal_loop.schedule_goal_pin(
            UID, CHAR, gid, wake_at=NOW + 3600, reason="",
            next_action="检查", expires_at=NOW + 7200, now=NOW + 3)
    assert exc.value.code == "pin_requires_reason"
    # 不存在的目标（无目标自唤醒）
    with pytest.raises(GoalError) as exc:
        goal_loop.schedule_goal_pin(
            UID, CHAR, "no-such-goal", wake_at=NOW + 3600, reason="想醒",
            next_action="随便看看", expires_at=NOW + 7200, now=NOW + 3)
    assert exc.value.code == "goal_not_found"
    # 到期时间不晚于唤醒时间
    with pytest.raises(GoalError) as exc:
        goal_loop.schedule_goal_pin(
            UID, CHAR, gid, wake_at=NOW + 3600, reason="等",
            next_action="检查", expires_at=NOW + 1800, now=NOW + 3)
    assert exc.value.code == "pin_expiry_invalid"


def test_pin_for_terminal_goal_rejected(sandbox):
    goal = _planned_goal()
    gid = goal["goal_id"]
    goal_loop.mark_ready(UID, CHAR, gid, now=NOW + 1)
    goal_loop.begin_step(UID, CHAR, gid, step_id="s1", now=NOW + 2)
    goal_loop.record_step_result(UID, CHAR, gid, step_id="s1", outcome="ok",
                                 summary="ok", source="character",
                                 receipt_id="t-1", now=NOW + 3)
    goal_loop.record_step_result(UID, CHAR, gid, step_id="s2", outcome="ok",
                                receipt_id="t-2", now=NOW + 3)
    goal_loop.complete_goal(UID, CHAR, gid, summary="done", now=NOW + 4)
    with pytest.raises(GoalError) as exc:
        goal_loop.schedule_goal_pin(
            UID, CHAR, gid, wake_at=NOW + 3600, reason="还想醒",
            next_action="继续", expires_at=NOW + 7200, now=NOW + 5)
    assert exc.value.code == "pin_for_terminal_goal"


def test_no_progress_wakes_stop_pinning(sandbox):
    gid = _waiting_goal(max_attempts=2)
    goal_loop.schedule_goal_pin(
        UID, CHAR, gid, wake_at=NOW + 3600, reason="等",
        next_action="检查构建", expires_at=NOW + 86400, now=NOW + 3)
    goal_loop.record_wake_outcome(UID, CHAR, gid, pin_id="pin-a",
                                  outcome="failed", summary="还是没好", now=NOW + 3600)
    goal_loop.record_wake_outcome(UID, CHAR, gid, pin_id="pin-b",
                                  outcome="failed", summary="还是没好", now=NOW + 7200)
    with pytest.raises(GoalError) as exc:
        goal_loop.schedule_goal_pin(
            UID, CHAR, gid, wake_at=NOW + 10800, reason="再等",
            next_action="检查构建", expires_at=NOW + 86400, now=NOW + 7201)
    assert exc.value.code == "pin_no_progress"


# ── 唤醒恢复 / 重启 / 取消 ──────────────────────────────────────────────

def test_waiting_goal_resumes_after_restart(sandbox):
    gid = _waiting_goal()
    # 模拟重启：goal_loop 无进程内状态，全部从 store 文件重读
    goal = goal_loop.get_goal(UID, CHAR, gid)
    assert goal["status"] == "WAITING" and goal["next_wake_at"] == NOW + 3600
    decision = goal_loop.decide_on_wake(UID, CHAR, gid, now=NOW + 100)
    assert decision["action"] == "wait"
    resumed = goal_loop.resume_due_goals(UID, CHAR, now=NOW + 3600)
    assert [g["goal_id"] for g in resumed] == [gid]
    assert goal_loop.get_goal(UID, CHAR, gid)["status"] == "READY"
    decision = goal_loop.decide_on_wake(UID, CHAR, gid, now=NOW + 3601)
    assert decision["action"] == "continue"


def test_wake_outcome_receipt_does_not_complete_goal(sandbox):
    gid = _waiting_goal()
    goal = goal_loop.record_wake_outcome(
        UID, CHAR, gid, pin_id="pin-1", outcome="talk_sent",
        summary="给主人发了条消息", now=NOW + 3600)
    # 发过消息不等于任务完成（§16 禁止项）
    assert goal["status"] == "OBSERVING"
    receipt = goal["receipts"][-1]
    assert receipt["source"] == "self_wake" and receipt["task_id"] == "pin-1"


def test_complete_goal_closes_pins(sandbox):
    goal = _planned_goal()
    gid = goal["goal_id"]
    goal_loop.mark_ready(UID, CHAR, gid, now=NOW + 1)
    pin = goal_loop.schedule_goal_pin(
        UID, CHAR, gid, wake_at=NOW + 3600, reason="稍后继续",
        next_action="做 s1", expires_at=NOW + 86400, now=NOW + 2)
    goal_loop.begin_step(UID, CHAR, gid, step_id="s1", now=NOW + 3)
    goal_loop.record_step_result(UID, CHAR, gid, step_id="s1", outcome="ok",
                                 summary="ok", source="character",
                                 receipt_id="c-1", now=NOW + 4)
    goal_loop.record_step_result(UID, CHAR, gid, step_id="s2", outcome="ok",
                                receipt_id="c-2", now=NOW + 4)
    goal_loop.complete_goal(UID, CHAR, gid, summary="done", now=NOW + 5)
    pins = self_wake.list_pins(UID, CHAR, include_completed=True)
    by_id = {p["pin_id"]: p for p in pins}
    assert by_id[pin["pin_id"]]["status"] == "cancelled"


async def test_cancelled_goal_pin_never_executes(sandbox):
    gid = _waiting_goal()
    pin = goal_loop.schedule_goal_pin(
        UID, CHAR, gid, wake_at=NOW + 3600, reason="等",
        next_action="检查", expires_at=NOW + 86400, now=NOW + 3)
    goal_loop.cancel_goal(UID, CHAR, gid, by="user", reason="主人取消", now=NOW + 4)
    assert goal_loop.get_goal(UID, CHAR, gid)["status"] == "CANCELLED"
    pins = self_wake.list_pins(UID, CHAR, include_completed=True)
    assert {p["pin_id"]: p for p in pins}[pin["pin_id"]]["status"] == "cancelled"
    stats = await self_wake.run_due_self_wakeups(scopes=[(UID, CHAR)], now=NOW + 7200)
    assert stats["ran"] == 0
    with pytest.raises(GoalError):
        goal_loop.begin_step(UID, CHAR, gid, now=NOW + 7300)


async def test_goal_pin_wake_writes_receipt_back(sandbox, monkeypatch):
    from core.dream.dream_state import DreamGuardStatus
    monkeypatch.setattr(
        "core.dream.dream_state.get_reality_guard_status",
        lambda uid: DreamGuardStatus.ALLOW)
    gid = _waiting_goal()
    goal_loop.schedule_goal_pin(
        UID, CHAR, gid, wake_at=NOW + 3600, reason="等外部构建结果",
        next_action="检查构建", expires_at=NOW + 86400, now=NOW + 3)

    # _run_wake_turn 的 chat_turn 契约以 override 为准（同 test_self_wake 的 FakeLLM 形态）
    from test_self_wake import _FakeLLM, _turn
    self_wake.set_chat_turn_override(_FakeLLM([_turn(content="看过了，安静收工。")]))
    try:
        stats = await self_wake.run_due_self_wakeups(scopes=[(UID, CHAR)], now=NOW + 3700)
    finally:
        self_wake.set_chat_turn_override(None)
    assert stats["ran"] == 1
    goal = goal_loop.get_goal(UID, CHAR, gid)
    assert goal["status"] == "OBSERVING"
    assert goal["receipts"], "唤醒回执必须回写 Goal"
    receipt = goal["receipts"][-1]
    assert receipt["source"] == "self_wake" and receipt["task_id"]


async def test_pin_cancelled_during_flight_is_not_resurrected(sandbox, monkeypatch):
    from core.dream.dream_state import DreamGuardStatus
    monkeypatch.setattr(
        "core.dream.dream_state.get_reality_guard_status",
        lambda uid: DreamGuardStatus.ALLOW)
    pin = self_wake.create_pin(UID, CHAR, title="飞行中被取消",
                               wake_at=NOW + 3600, now=NOW)
    from test_self_wake import _FakeLLM, _turn

    class CancellingLLM(_FakeLLM):
        async def __call__(self, messages, tools, *, char_id=None):
            current = self_wake.list_pins(UID, CHAR, include_completed=True)
            target = {p["pin_id"]: p for p in current}[pin["pin_id"]]
            self_wake.cancel_pin(UID, CHAR, pin["pin_id"],
                                 expected_revision=target["revision"])
            return _turn(content="ok")

    self_wake.set_chat_turn_override(CancellingLLM([]))
    try:
        await self_wake.run_due_self_wakeups(scopes=[(UID, CHAR)], now=NOW + 3700)
    finally:
        self_wake.set_chat_turn_override(None)
    pins = self_wake.list_pins(UID, CHAR, include_completed=True)
    assert {p["pin_id"]: p for p in pins}[pin["pin_id"]]["status"] == "cancelled"


def test_no_goals_no_pins_no_resume(sandbox):
    assert goal_loop.list_goals(UID, CHAR) == []
    assert goal_loop.resume_due_goals(UID, CHAR, now=NOW) == []
    assert self_wake.list_pins(UID, CHAR) == []


def test_pause_all_goals_keeps_records_and_closes_pins(sandbox):
    gid = _waiting_goal()
    goal_loop.schedule_goal_pin(
        UID, CHAR, gid, wake_at=NOW + 3600, reason="等",
        next_action="检查", expires_at=NOW + 86400, now=NOW + 3)
    paused = goal_loop.pause_all_goals(UID, CHAR, now=NOW + 10)
    assert [g["goal_id"] for g in paused] == [gid]
    goal = goal_loop.get_goal(UID, CHAR, gid)  # 记录保留，不删除
    assert goal["status"] == "WAITING" and goal["next_wake_at"] is None
    assert goal["block_reason"] == "paused_by_operator"
    assert self_wake.list_pins(UID, CHAR) == []  # 活跃 Pin 已关


# ── 开关与现状锁定 ──────────────────────────────────────────────────────

def test_goal_loop_flag_off_blocks_new_goals_but_keeps_reads(sandbox, monkeypatch):
    goal = _goal()
    monkeypatch.setattr(goal_loop, "_cfg", lambda: {"enabled": False})
    with pytest.raises(GoalError) as exc:
        _goal(description="另一个目标")
    assert exc.value.code == "goal_loop_disabled"
    assert goal_loop.get_goal(UID, CHAR, goal["goal_id"])["goal_id"] == goal["goal_id"]


def test_intentions_default_off_is_unchanged(sandbox):
    # 现状锁定：intentions 默认关闭，不得被误报/误改为对所有角色生效
    assert autonomy_store.DEFAULT_CONFIG["character_intents_enabled"] is False
    assert intentions.enabled({"config": {}}) is False
    assert intentions.enabled({"config": {"character_intents_enabled": True}}) is True
    # Goal 状态机与 intentions 状态的映射收口覆盖 intentions 全部状态
    for status in ("proposed", "deferred", "ready", "acting", "blocked",
                   "outcome_unknown", "done", "abandoned"):
        assert status in goal_loop.INTENTION_STATUS_TO_GOAL
