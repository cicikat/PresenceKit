"""Exercise native loaders and the single-read branch through owner chat."""
import json
import pytest

from core import llm_protocol
from core.owner_chat.compact_discovery import Directory, LOADER
from core.owner_chat.slim_dispatch import ReadPlan
from core.tool_discovery import DISCOVERY_GROUPS
from core.tool_dispatcher import ToolExecutionOutcome
from tests.test_owner_read_dispatch import setup
from tests.test_pk20_orchestration import options, row
from tests.test_tool_discovery import call, harness, turn


def schema(name):
    return {"type": "function", "function": {"name": name, "description": "长"*300,
            "parameters": {"type": "object", "properties": {}}}}


def test_compact_directory_budget_reachability_and_state():
    registry = {f"test_{category}": {"category": "info", "discovery_group": category}
                for category in DISCOVERY_GROUPS}
    only = [schema(name) for name in registry]
    management = {"revision": 34, "capabilities": [{"id": "synthetic-allowed", "current": True,
                   "effective": False, "constraints": {"max": 5}}]}
    plan = ReadPlan("mini", {"search_events": {}}, True)
    surface = Directory(only, registry, notes={}, management=management, plan=plan)
    payload = [*surface.schemas(), plan.control()]
    assert len(json.dumps(payload, ensure_ascii=False)) / 2.5 < 1500
    assert "synthetic-allowed" not in str(payload) + surface.guidance()
    for obj in ({"category": "denied"}, {"category": "self_management", "action": "change"}, {}):
        assert not surface.load(LOADER, obj)[1]
    for group in DISCOVERY_GROUPS:
        receipt, ok = surface.load(LOADER, {"category": group})
        assert ok and not surface.load(LOADER, {"category": group})[1]
        if group == "self_management":
            assert '"revision":34' in receipt and '"max":5' in receipt and '"effective":false' in receipt
        else:
            assert "synthetic-allowed" not in receipt
    assert sorted(surface.schemas(), key=str) == sorted(only, key=str)


def intent(tool="search_events"):
    return call("dispatch_tool_task", {"goal": "查往事", "tool": tool, "parameters": {"query": "纸船"},
                                      "expected": "原始时间和来源"})


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["ok", "timeout", "bad_tool", "write", "unknown", "denied", "no_model"])
async def test_single_read_recovery_and_authority(harness, monkeypatch, case):
    script, requests, executions, run = harness
    cfg, mp = setup(monkeypatch)
    cfg["tool_loop"].update(options("c1"))
    if case == "denied":
        cfg["tool_loop"]["prompt_orchestration"]["simple_reads"] = ["space_add_item"]
    if case == "no_model":
        del mp["routing_profiles"]["a"]["tool_executor"]
    messages = [row("2_char_desc", "角色隐私", "system"), row("9_history", "历史隐私"),
                row("12_user_message", "本轮原话")]

    async def failed():
        raise TimeoutError("private transport")

    if case == "unknown":
        async def uncertain(name, args, *a, **kw):
            executions.append((name, args, kw))
            return ToolExecutionOutcome(status="outcome_unknown", result="unknown")
        monkeypatch.setattr("core.tool_dispatcher.execute_structured", uncertain)
    if case in {"denied", "no_model"}:
        script.append(turn(content="嗯"))
    elif case == "write":
        script.extend([turn(intent("space_add_item")), turn(content="失败")])
    else:
        script.append(turn(intent()))
        if case in {"timeout", "bad_tool"}:
            script.extend([failed if case == "timeout" else turn(call("space_add_item")),
                           turn(call("search_events", {"query": "纸船"})), turn(content="完成")])
        else:
            script.append(turn(call("search_events", {"query": "被替换"})))
    await run.tools.run(messages, uid="u1", char_id="c1", session_state=object(),
                        stable_owner_prompt_prefix=True)
    assert not script
    initial = requests[0]
    assert LOADER in initial["names"]
    if case in {"denied", "no_model"}:
        assert "dispatch_tool_task" not in initial["names"] and not executions and len(requests) == 1
        return
    assert "dispatch_tool_task" in initial["names"] and "space_add_item" not in str(initial["tools"])
    if case == "write":
        assert not executions and "invalid_packet" in str(requests[-1]["messages"])
        return
    worker = requests[1]
    assert worker["names"] == ["search_events"] and "纸船" in str(worker["messages"])
    assert all(s not in str(worker) for s in ("角色隐私", "历史隐私", "本轮原话"))
    assert [item[:2] for item in executions] == [("search_events", {"query": "纸船"})]
    if case in {"bad_tool", "timeout"}:
        retry = requests[2]
        assert "search_events" in retry["names"] and "dispatch_tool_task" not in retry["names"]
        assert "retry_on_main:" in str(retry["messages"]) and "private transport" not in str(retry)
        for wire in (llm_protocol.chat_completions_input(retry["messages"]),
                     llm_protocol.responses_input(retry["messages"]),
                     llm_protocol.anthropic_messages_input(retry["messages"])[1]):
            assert "retry_on_main:" in str(wire)
    else:
        assert len(requests) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("name,args", [("search_events", {"query": "纸船"}),
                                        ("self_read", {"path": "notes.txt"}),
                                        ("list_reminders", {})])
async def test_single_read_versus_native_baseline(harness, monkeypatch, name, args):
    from tests.test_tool_loop import _patch_tools_schema
    from core.tool_dispatcher import _TOOL_REGISTRY
    script, requests, executions, run = harness
    cfg, _ = setup(monkeypatch)
    cfg["tool_loop"]["slim_executor"]["categories"] = ["memory", "self", "schedule"]
    _patch_tools_schema(monkeypatch, [name])
    monkeypatch.setattr("core.tool_dispatcher.get_loop_direct_tool_names", lambda: {name})
    messages = [row("2_char_desc", "原始角色设定", "system"), row("12_user_message", "查一下")]
    script.extend([turn(call(name, args)), turn(content="好了")])
    await run.tools.run(messages, uid="u1", char_id="c1", session_state=object(), stable_owner_prompt_prefix=True)
    cfg["tool_loop"].update(options("c1"))
    packet = {"goal": "查一项", "tool": name, "parameters": args, "expected": "内容"}
    script.extend([turn(call("dispatch_tool_task", packet)), turn(call(name, args))])
    await run.tools.run(messages, uid="u1", char_id="c1", session_state=object(), stable_owner_prompt_prefix=True)
    assert not script and len(requests) == 4
    assert [item[:2] for item in executions] == [(name, args)] * 2
    assert requests[-1]["names"] == [name] and "原始角色设定" not in str(requests[-1])
    assert executions[-1][2]["allowed_tool_names"] == frozenset({name})
    assert _TOOL_REGISTRY[name].get("effect", "read") == "read"


@pytest.mark.asyncio
@pytest.mark.parametrize("case,counts", [("chat", (1, 1)), ("manage", (4, 4)), ("read", (3, 3)), ("direct", (3, 4))])
async def test_total_requests_including_closing_and_worker(harness, monkeypatch, case, counts):
    script, requests, executions, run = harness
    cfg, _ = setup(monkeypatch)
    closings = []

    async def final(*a, **kw):
        closings.append(1)
        return "已收到"

    monkeypatch.setattr("core.llm_client.chat", final)
    if case == "manage":
        monkeypatch.setattr("core.self_management.policy.feature_enabled", lambda: True)
        monkeypatch.setattr("core.self_management.policy.can_agent_manage", lambda *a: (True, ""))
        monkeypatch.setattr("core.self_management.service.view", lambda *a: {
            "revision": 3, "capabilities": [{"capability_id": "allowed-rule", "effective": True}]})
    for enabled, expected in zip((False, True), counts):
        if enabled:
            cfg["tool_loop"].update(options("c1"))
        before, delivered = len(requests) + len(closings), len(executions)
        if case == "manage":
            script.append(turn(call(LOADER, {"category": "self_management"}) if enabled else
                               call("load_tools_self_management")))
            script.append(turn(call("manage_self_capability", {"revision": 3})))
        if case == "read" and enabled:
            script.append(turn(call("dispatch_tool_task", {
                "goal": "查询文件", "tool": "self_list", "parameters": {}, "expected": "列表"})))
        if case == "read":
            script.append(turn(call("self_list")))
        if case == "direct":
            if enabled:
                script.append(turn(call(LOADER, {"category": "self"})))
            script.append(turn(call("space_add_item", {"content": "样本"})))
        if not enabled or case != "read":
            script.append(turn(content="收到"))
        await run.tools.run([row("12_user_message", "测试")], uid="u1", char_id="c1",
                            session_state=object(), stable_owner_prompt_prefix=True)
        assert not script
        assert len(requests) + len(closings) - before == expected
        assert len(executions) - delivered == int(case != "chat")
