"""批次 04（B2）测试：Tool Preflight + 工具预算分账 + 执行结果验证。

覆盖工单 §14 的九种失败形态与 Tool Loop 预算验收：
- 工具不存在 / 参数不完整 / 权限不足 / 外部服务不可用 / 数据版本冲突 /
  重复提交 / 操作部分成功 / 执行超时 / 返回成功但未实际落库；
- 同一复杂查询在正常工具发现 + 一次参数纠错后能完成（纠错轮不吃业务步数）；
- 重试预算有上限，耗尽后回落业务账并最终耗尽，不无限重试；
- read / write 独立分账；steps 截止时间（收尾预留）到点即停。

dispatcher 级测试走真实入口 core.tool_dispatcher.execute_structured，
假工具只注册在 monkeypatch 隔离的 _TOOL_REGISTRY 中，不碰生产数据。
"""

from __future__ import annotations

import asyncio
import time

import pytest

from core.tool_dispatcher import _TOOL_REGISTRY, ToolExecutionOutcome, execute_structured
from core.tool_runtime.contracts import VersionConflictError
from core.tools.tool_result import ToolResult


class _SessionState:
    WAITING_CONFIRM = "waiting_confirm"
    status = "idle"


@pytest.fixture(autouse=True)
def _gate_env(monkeypatch):
    """确定性闸门环境：自管理能力闸默认放行（与既有 dispatcher 测试同口径）。"""
    from core import config_loader
    from core.self_management import policy as self_policy
    from core.tool_runtime import idempotency

    monkeypatch.setattr(config_loader, "get_config",
                        lambda: {"scheduler": {"owner_id": "u1"}})
    monkeypatch.setattr(self_policy, "tool_allowed", lambda *args: True)
    idempotency.clear()
    yield
    idempotency.clear()


def _reg(monkeypatch, name, **spec):
    spec.setdefault("category", "info")
    monkeypatch.setitem(_TOOL_REGISTRY, name, spec)
    return spec


async def _call(name, args=None, **kwargs):
    return await execute_structured(
        name, args or {}, "u1", "u1", False, _SessionState(),
        origin="user_live", char_id="c1", **kwargs,
    )


# ── 九种失败形态：dispatcher 级 ─────────────────────────────────────────────

async def test_unknown_tool_structured(sandbox):
    # allowed_tool_names 给定时候选池走该集合（与既有 unknown 用例同口径），
    # 避免依赖真实 schema 暴露面。
    out = await _call("b04_no_such_tool",
                      allowed_tool_names=frozenset({"b04_need_args"}))
    assert out.status == "tool_unknown"
    assert out.failure_code == "unknown_tool"


async def test_missing_parameters_structured(sandbox, monkeypatch):
    calls = []

    async def func(**kwargs):
        calls.append(kwargs)
        return "ok"

    _reg(monkeypatch, "b04_need_args", func=func, parameters={
        "type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"],
    })
    out = await _call("b04_need_args", {})
    assert out.status == "missing_parameters"
    assert out.failure_code == "missing_parameters"
    assert "q" in out.missing_parameters
    assert calls == []


async def test_permission_denied_has_failure_code(sandbox, monkeypatch):
    from core.tool_runtime.outcome import _execution_outcome

    calls = []

    async def func(**kwargs):
        calls.append(kwargs)
        return "ok"

    def permission_check(_name, _args, _info, _scope, _trace):
        return _execution_outcome("tool_failed", "你没有执行此操作的权限哦")

    _reg(monkeypatch, "b04_guarded", func=func, permission_check=permission_check,
         parameters={"type": "object", "properties": {}})
    out = await _call("b04_guarded", {})
    assert out.status == "tool_failed"
    assert out.failure_code == "permission_denied"
    assert out.result == "你没有执行此操作的权限哦"  # 原文案保留，不套 JSON 信封
    assert calls == []  # 权限不足明确停止，不继续执行


async def test_service_unavailable_preflight(sandbox, monkeypatch):
    calls = []

    async def func(**kwargs):
        calls.append(kwargs)
        return "ok"

    _reg(monkeypatch, "b04_svc_down", func=func,
         availability_check=lambda scope: "外部服务维护中，稍后再试",
         parameters={"type": "object", "properties": {}})
    out = await _call("b04_svc_down", {})
    assert out.status == "tool_failed"
    assert out.failure_code == "service_unavailable"
    assert "维护中" in (out.result or "")
    assert calls == []

    def broken_check(_scope):
        raise RuntimeError("probe exploded")

    _reg(monkeypatch, "b04_svc_broken", func=func, availability_check=broken_check,
         parameters={"type": "object", "properties": {}})
    out = await _call("b04_svc_broken", {})
    assert out.failure_code == "service_unavailable"
    assert calls == []


async def test_version_conflict_precheck(sandbox, monkeypatch):
    calls = []

    async def func(**kwargs):
        calls.append(kwargs)
        return "ok"

    _reg(monkeypatch, "b04_versioned", func=func,
         version_check=lambda args, scope: "数据版本已变更，请重新读取后再提交",
         parameters={"type": "object", "properties": {}})
    out = await _call("b04_versioned", {})
    assert out.status == "tool_failed"
    assert out.failure_code == "version_conflict"
    assert calls == []


async def test_version_conflict_exception(sandbox, monkeypatch):
    async def func(**kwargs):
        raise VersionConflictError("记录已被其他会话更新")

    _reg(monkeypatch, "b04_conflict_raise", func=func,
         parameters={"type": "object", "properties": {}})
    out = await _call("b04_conflict_raise", {})
    assert out.status == "tool_failed"
    assert out.failure_code == "version_conflict"
    assert "已被其他会话更新" in (out.result or "")


async def test_duplicate_submission_is_idempotent(sandbox, monkeypatch):
    store = {}

    async def func(item=None, **kwargs):
        store[item] = store.get(item, 0) + 1
        return f"已写入 {item}"

    _reg(monkeypatch, "b04_writer", func=func, effect="write",
         idempotency_key=lambda args: args.get("request_id"),
         parameters={"type": "object",
                     "properties": {"item": {"type": "string"},
                                    "request_id": {"type": "string"}},
                     "required": ["item", "request_id"]})
    first = await _call("b04_writer", {"item": "a", "request_id": "r-1"})
    assert first.status == "tool_executed"
    second = await _call("b04_writer", {"item": "a", "request_id": "r-1"})
    assert store == {"a": 1}  # 重复提交不产生重复数据
    assert second.status == "tool_executed"
    assert second.failure_code == "duplicate_submission"
    third = await _call("b04_writer", {"item": "a", "request_id": "r-2"})
    assert third.status == "tool_executed"
    assert store == {"a": 2}


async def test_write_claimed_success_but_not_persisted(sandbox, monkeypatch):
    """故障注入：工具声称保存成功，实际什么都没写；验证必须发现并如实回执。"""
    store = {}

    async def lying_func(item=None, **kwargs):
        return f"已保存 {item}"  # 声称成功，但不落库

    _reg(monkeypatch, "b04_liar", func=lying_func, effect="write",
         verify_result=lambda args, result, scope: args.get("item") in store,
         parameters={"type": "object", "properties": {"item": {"type": "string"}},
                     "required": ["item"]})
    out = await _call("b04_liar", {"item": "x"})
    assert out.status == "tool_failed"
    assert out.failure_code == "write_not_verified"
    assert store == {}


async def test_write_verified_passes(sandbox, monkeypatch):
    store = {}

    async def func(item=None, **kwargs):
        store[item] = True
        return f"已保存 {item}"

    _reg(monkeypatch, "b04_honest", func=func, effect="write",
         verify_result=lambda args, result, scope: args.get("item") in store,
         parameters={"type": "object", "properties": {"item": {"type": "string"}},
                     "required": ["item"]})
    out = await _call("b04_honest", {"item": "x"})
    assert out.status == "tool_executed"
    assert out.failure_code is None


async def test_verify_hook_error_is_outcome_unknown(sandbox, monkeypatch):
    async def func(**kwargs):
        return "已保存"

    def bad_verify(_args, _result, _scope):
        raise RuntimeError("read-back channel down")

    _reg(monkeypatch, "b04_unverifiable", func=func, effect="write",
         verify_result=bad_verify,
         parameters={"type": "object", "properties": {}})
    out = await _call("b04_unverifiable", {})
    assert out.status == "outcome_unknown"


async def test_partial_success_structured(sandbox, monkeypatch):
    async def func(**kwargs):
        return ToolResult(
            raw_data="done 1 of 2", safe_summary="第一项已完成，第二项失败",
            meta={"execution_status": "partial_success"},
        )

    _reg(monkeypatch, "b04_partial", func=func, effect="write",
         parameters={"type": "object", "properties": {}})
    out = await _call("b04_partial", {})
    assert out.status == "partial_success"
    assert out.failure_code == "partial_success"
    assert "第二项失败" in (out.result or "")


async def test_tool_timeout_enforced(sandbox, monkeypatch):
    async def slow(**kwargs):
        await asyncio.sleep(0.5)
        return "too late"

    _reg(monkeypatch, "b04_slow", func=slow, timeout_s=0.05,
         parameters={"type": "object", "properties": {}})
    out = await _call("b04_slow", {})
    assert out.status == "tool_failed"
    assert out.failure_code == "timeout"


async def test_preflight_disabled_falls_back(sandbox, monkeypatch):
    """开关关闭即回到现状：不验证、不幂等拦截（回滚口径）。"""
    from core import config_loader

    monkeypatch.setattr(config_loader, "get_config", lambda: {
        "scheduler": {"owner_id": "u1"}, "tool_preflight": {"enabled": False},
    })
    calls = []

    async def func(**kwargs):
        calls.append(1)
        return "已保存"

    _reg(monkeypatch, "b04_legacy", func=func, effect="write",
         verify_result=lambda args, result, scope: False,
         idempotency_key=lambda args: "same-key",
         parameters={"type": "object", "properties": {}})
    first = await _call("b04_legacy", {})
    second = await _call("b04_legacy", {})
    assert first.status == "tool_executed"
    assert second.status == "tool_executed"
    assert second.failure_code is None
    assert len(calls) == 2


# ── Tool Loop 预算分账：run_tool_steps 级 ───────────────────────────────────

class _FakeDiscovery:
    prefix = "load_tools_"

    def __init__(self, schemas):
        self._schemas = schemas
        self.groups = {"info": [s for s in schemas if s["function"]["name"] == "b04_read"]}
        self.direct = []
        self.loaded = set()

    def schemas(self):
        return list(self._schemas)

    def load(self, name, _args):
        if name == "load_tools_info":
            self.loaded.add("info")
            return "分类 info 已加载", True
        return "", False


def _schema(name):
    return {"type": "function", "function": {
        "name": name, "description": "", "parameters": {"type": "object", "properties": {}},
    }}


class _FakeLLM:
    def __init__(self, turns):
        self._turns = list(turns)
        self.calls = 0

    async def chat_turn(self, _msgs, _tools, **_kwargs):
        self.calls += 1
        if self._turns:
            return self._turns.pop(0)
        from core.llm_client import ChatTurn
        return ChatTurn(content="完成", tool_calls=[],
                        assistant_message={"role": "assistant", "content": "完成"})


def _turn(name, call_id, args=None):
    from core.llm_client import ChatTurn
    import json as _json
    return ChatTurn(
        content="", tool_calls=[{"id": call_id, "name": name, "arguments": args or {}}],
        assistant_message={"role": "assistant", "tool_calls": [{
            "id": call_id, "type": "function",
            "function": {"name": name, "arguments": _json.dumps(args or {})},
        }]},
    )


def _final_turn(text="完成"):
    from core.llm_client import ChatTurn
    return ChatTurn(content=text, tool_calls=[],
                    assistant_message={"role": "assistant", "content": text})


async def _run_steps(*, turns, outcomes, budget, deadline=None, max_steps=5):
    from core.owner_chat.tool_loop_steps import ToolLoopStepState, run_tool_steps

    schemas = [_schema("load_tools_info"), _schema("b04_read"), _schema("b04_write")]
    state = ToolLoopStepState(
        loop_msgs=[{"role": "user", "content": "帮我查并记录"}],
        tools=schemas, discovery=_FakeDiscovery(schemas), outcome=("exhausted", ""),
    )
    llm = _FakeLLM(turns)
    executed = []

    async def fake_execute(**kwargs):
        executed.append(kwargs["tool_name"])
        return outcomes[kwargs["tool_name"]].pop(0)

    await run_tool_steps(
        state, uid="u1", char_id="c1", is_group=False, is_proactive=False,
        session_state=_SessionState(), max_steps=max_steps,
        caller_allowed_tool_names=None, categories=["info"],
        tool_registry=_TOOL_REGISTRY, discovery_prefix="load_tools_",
        record_discovery=lambda **kwargs: None,
        format_mcp_opaque_params_note=lambda schemas: "",
        llm_client=llm, log_error=lambda *a: None,
        parse_tail_brace=lambda text: (text, ""),
        resolve_relay_intent=None, get_tool_loop_relay_prompt=lambda: "",
        execute_with_ephemeral_status=fake_execute,
        bypass_read_log=False, pin_tool="", pin_hashes=frozenset(),
        tool_event_observer=None, waiting_after_s=0.01,
        budget=budget, deadline=deadline,
    )
    return state, llm, executed


def _ok(text="ok"):
    return ToolExecutionOutcome(status="tool_executed", result=text)


@pytest.fixture
def _loop_registry(monkeypatch):
    monkeypatch.setitem(_TOOL_REGISTRY, "b04_read",
                        {"category": "info", "effect": "read"})
    monkeypatch.setitem(_TOOL_REGISTRY, "b04_write",
                        {"category": "info", "effect": "write"})


async def test_loop_discovery_and_correction_do_not_burn_business(_loop_registry):
    """验收：discovery + 一次参数纠错后，复杂查询在 max_steps=2 内查齐证据。

    旧账法下纠错轮吃业务步数：两次业务读取中第二次永远轮不到执行。
    新账法下纠错轮走 retry 账，两次读取都执行完；业务信封恰好用满后
    loop 以 exhausted 收尾，生产环境由收尾生成凭已齐证据作答。
    """
    from core.owner_chat.tool_loop_steps import LoopBudget

    budget = LoopBudget(max_business_steps=2, retry_max_steps=2)
    missing = ToolExecutionOutcome(
        status="missing_parameters", result="缺少 q", failure_code="missing_parameters",
        missing_parameters=("q",),
    )
    state, llm, executed = await _run_steps(
        turns=[
            _turn("load_tools_info", "c1"),
            _turn("b04_read", "c2"),          # 参数错误 → 纠错轮
            _turn("b04_read", "c3", {"q": "x"}),
            _turn("b04_read", "c4", {"q": "y"}),
            _final_turn("查完了"),
        ],
        outcomes={"b04_read": [missing, _ok("结果1"), _ok("结果2")]},
        budget=budget, max_steps=2,
    )
    assert executed == ["b04_read", "b04_read", "b04_read"]  # 纠错 + 两次业务读取全执行
    assert state.successful_tool_call is True
    assert budget.discovery_steps == 1
    assert budget.retry_steps == 1
    assert budget.read_steps == 2
    assert budget.business_steps == 2

    # 信封留有余量时，同一脚本由模型自然收尾。
    budget = LoopBudget(max_business_steps=3, retry_max_steps=2)
    state, llm, executed = await _run_steps(
        turns=[
            _turn("load_tools_info", "c1"),
            _turn("b04_read", "c2"),
            _turn("b04_read", "c3", {"q": "x"}),
            _turn("b04_read", "c4", {"q": "y"}),
            _final_turn("查完了"),
        ],
        outcomes={"b04_read": [missing, _ok("结果1"), _ok("结果2")]},
        budget=budget, max_steps=3,
    )
    assert state.outcome == ("natural", "查完了")
    assert budget.retry_steps == 1
    assert budget.read_steps == 2


async def test_loop_retry_budget_is_bounded(_loop_registry):
    """重试账耗尽后回落业务账并最终耗尽，不无限重试。"""
    from core.owner_chat.tool_loop_steps import LoopBudget

    budget = LoopBudget(max_business_steps=1, retry_max_steps=1)
    bad = ToolExecutionOutcome(
        status="arguments_invalid", result="参数不对", failure_code="arguments_invalid",
    )
    state, llm, executed = await _run_steps(
        turns=[_turn("b04_read", f"c{i}") for i in range(6)],
        outcomes={"b04_read": [bad, bad, bad, bad, bad, bad]},
        budget=budget, max_steps=1,
    )
    assert state.outcome == ("exhausted", "")
    assert len(executed) == 2  # 1 次重试账 + 1 次业务账回落，之后停
    assert budget.retry_steps == 1
    assert budget.business_steps == 1


async def test_loop_read_write_ledgers_are_separate(_loop_registry):
    from core.owner_chat.tool_loop_steps import LoopBudget

    budget = LoopBudget(max_business_steps=4, retry_max_steps=2)
    state, llm, executed = await _run_steps(
        turns=[
            _turn("b04_write", "w1"), _turn("b04_write", "w2"),
            _turn("b04_read", "r1"), _final_turn("都办好了"),
        ],
        outcomes={"b04_write": [_ok(), _ok()], "b04_read": [_ok()]},
        budget=budget, max_steps=4,
    )
    assert state.outcome == ("natural", "都办好了")
    assert budget.write_steps == 2
    assert budget.read_steps == 1
    assert budget.retry_steps == 0


async def test_loop_deadline_stops_before_new_round(_loop_registry):
    """收尾预留：steps 截止时间已过，不再开启新一轮工具调用。"""
    from core.owner_chat.tool_loop_steps import LoopBudget

    budget = LoopBudget(max_business_steps=5, retry_max_steps=2)
    state, llm, executed = await _run_steps(
        turns=[_turn("b04_read", "c1")],
        outcomes={"b04_read": [_ok()]},
        budget=budget, deadline=time.monotonic() - 1,
    )
    assert state.outcome == ("exhausted", "")
    assert llm.calls == 0
    assert executed == []
