"""Slim executor + dispatch packet + tool grading (tool-loop slimming order).

Each test names the regression it catches: scope expansion past the packet
allowlist, executor authoring B-grade content, fail-open guessing on packet
gaps, and the slim prompt quietly regrowing a full-chat context.
"""
import json

import pytest

from core.llm_client import ChatTurn
from core.owner_chat.dispatch_packet import DispatchPacket
from core.owner_chat.slim_executor import SlimExecutor, build_executor_messages
from core.tool_grading import grade_tool
from core.tool_runtime.contracts import ToolExecutionOutcome

REGISTRY = {
    "get_time": {"category": "info", "effect": "read", "description": "现在几点",
                 "parameters": {"type": "object", "properties": {}, "required": []}},
    "search_events": {"category": "memory", "description": "搜过去的事",
                      "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
    "add_reminder": {"category": "schedule", "effect": "write", "description": "加提醒",
                     "parameters": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}},
    "gmail_send_message": {"category": "gmail", "effect": "write", "description": "发邮件",
                           "parameters": {"type": "object", "properties": {
                               "to": {"type": "string"}, "body": {"type": "string"}},
                               "required": ["to", "body"]}},
    "process_run": {"category": "fs", "description": "跑命令",
                    "parameters": {"type": "object", "properties": {}, "required": []}},
    "desktop_open_url": {"category": "desktop", "effect": "actuate", "description": "开网页",
                         "parameters": {"type": "object", "properties": {}, "required": []}},
    "revise_memory": {"category": "memory", "description": "改记忆",
                      "parameters": {"type": "object", "properties": {}, "required": []}},
}


def _turn(*calls, content=""):
    return ChatTurn(
        content=content,
        tool_calls=[{"id": f"c{i}", "name": name, "arguments": args}
                    for i, (name, args) in enumerate(calls)],
        assistant_message={"role": "assistant", "content": content or None},
    )


def _executor(script, executed):
    async def llm_turn(messages, tools):
        return script.pop(0)

    async def execute_tool(name, args):
        executed.append((name, args))
        return ToolExecutionOutcome(status="tool_executed", result=f"{name} done")

    return SlimExecutor(llm_turn=llm_turn, execute_tool=execute_tool)


# ── grading ──────────────────────────────────────────────────────────────

def test_grading_tiers():
    """Catches: an open-ended or voice tool silently graded mechanical."""
    assert grade_tool("get_time", REGISTRY["get_time"]) == "A"
    assert grade_tool("search_events", REGISTRY["search_events"]) == "A"
    assert grade_tool("add_reminder", REGISTRY["add_reminder"]) == "A"
    assert grade_tool("gmail_send_message", REGISTRY["gmail_send_message"]) == "B"
    assert grade_tool("revise_memory", REGISTRY["revise_memory"]) == "B"
    assert grade_tool("process_run", REGISTRY["process_run"]) == "C"
    assert grade_tool("desktop_open_url", REGISTRY["desktop_open_url"]) == "C"
    assert grade_tool("unknown_tool", {}) == "B"  # never silently A


# ── packet validation (fail-closed on the packet only) ──────────────────

def test_packet_missing_command_and_allowlist_are_gaps():
    packet = DispatchPacket(command="", tool_allowlist=[])
    gaps = packet.validate(REGISTRY)
    assert any("command" in g for g in gaps)
    assert any("allowlist" in g for g in gaps)


def test_packet_unknown_and_open_tools_are_gaps():
    packet = DispatchPacket(command="跑一下", tool_allowlist=["nope", "process_run"])
    gaps = packet.validate(REGISTRY)
    assert any("不在注册表" in g for g in gaps)
    assert any("开放类" in g for g in gaps)


def test_packet_b_tool_without_supplied_content_is_a_gap():
    """Catches: executor being asked to author a B-grade product itself."""
    packet = DispatchPacket(
        command="发封邮件", tool_allowlist=["gmail_send_message"],
        params_draft={"gmail_send_message": {"to": "a@b.c"}},
    )
    gaps = packet.validate(REGISTRY)
    assert any("gmail_send_message" in g and "body" in g for g in gaps)


def test_packet_b_tool_with_main_supplied_content_passes():
    packet = DispatchPacket(
        command="发封邮件", tool_allowlist=["gmail_send_message"],
        params_draft={"gmail_send_message": {"to": "a@b.c", "body": "正文由主模型写好"}},
        content_supplied=True,
    )
    assert packet.validate(REGISTRY) == []


def test_packet_memory_constraints_are_the_main_models_version():
    """The packet renders constraints verbatim as dispatched — the executor
    contract is 'follow the packet', so paraphrase by the main model is a
    feature, and nothing here re-derives constraints from memory."""
    packet = DispatchPacket(
        command="记一下", tool_allowlist=["get_time"],
        memory_constraints=["主模型改写后的约束版本"],
    )
    brief = packet.render_brief()
    assert "主模型改写后的约束版本" in brief
    assert "binding exactly as written" in brief


# ── executor runtime ─────────────────────────────────────────────────────

async def test_executor_success_and_draft_params_win():
    """Catches: executor overriding the main model's decided params."""
    executed = []
    script = [
        _turn(("get_time", {"tz": "executor-guess"})),
        _turn(content="done"),
    ]
    executor = _executor(script, executed)
    packet = DispatchPacket(
        command="看时间", tool_allowlist=["get_time"],
        params_draft={"get_time": {"tz": "main-decided"}},
    )
    outcome = await executor.run(packet, registry=REGISTRY)
    assert outcome.status == "success"
    assert executed == [("get_time", {"tz": "main-decided"})]
    assert outcome.results[0]["result"] == "get_time done"
    # Hand-back is structured data, never user-facing prose.
    payload = json.loads(outcome.render_for_main())
    assert payload["status"] == "success" and payload["results"]


async def test_executor_refuses_out_of_allowlist_call():
    """Catches: scope expansion — the executor asking for a tool the main
    model did not dispatch."""
    executed = []
    script = [_turn(("gmail_send_message", {"to": "x", "body": "y"}))]
    executor = _executor(script, executed)
    packet = DispatchPacket(command="看时间", tool_allowlist=["get_time"])
    outcome = await executor.run(packet, registry=REGISTRY)
    assert outcome.status == "escalate"
    assert executed == []
    assert any("allowlist" in g for g in outcome.gaps)


async def test_executor_fails_closed_on_packet_gap_without_calling_llm():
    """Catches: the executor guessing its way past an underspecified packet."""
    executed = []
    script = []  # any LLM call would raise IndexError and fail this test
    executor = _executor(script, executed)
    packet = DispatchPacket(
        command="发邮件", tool_allowlist=["gmail_send_message"], params_draft={},
    )
    outcome = await executor.run(packet, registry=REGISTRY)
    assert outcome.status == "insufficient_constraint"
    assert executed == []


async def test_executor_missing_parameters_stop_the_run():
    async def llm_turn(messages, tools):
        return _turn(("search_events", {}))

    async def execute_tool(name, args):
        return ToolExecutionOutcome(
            status="tool_failed", result="缺参数",
            missing_parameters=("query",),
        )

    executor = SlimExecutor(llm_turn=llm_turn, execute_tool=execute_tool)
    packet = DispatchPacket(command="搜事", tool_allowlist=["search_events"])
    outcome = await executor.run(packet, registry=REGISTRY)
    assert outcome.status == "insufficient_constraint"
    assert any("query" in g for g in outcome.gaps)


def test_executor_prompt_is_slim_and_self_contained():
    """Catches: persona/history/registry creeping back into the executor
    prompt — the entire point of the slimming order."""
    packet = DispatchPacket(
        command="查天气", tool_allowlist=["get_time"],
        memory_constraints=["只报当前值"],
    )
    messages = build_executor_messages(packet)
    total = sum(len(m["content"]) for m in messages)
    assert total < 3000
    assert len(messages) == 2
    assert "查天气" in messages[1]["content"]


async def test_tool_turn_runner_slim_path_end_to_end(monkeypatch):
    """One combined decision, independent compact worker, original owner closing."""
    from tests.test_tool_discovery import call, turn
    from tests.test_tool_loop import _make_pipeline, _patch_tool_loop_config, _patch_tools_schema
    from core.llm_turn_route import call_labels

    _patch_tool_loop_config(monkeypatch, exclude_tools=[], slim_executor={"enabled": True, "categories": ["memory"]})
    _patch_tools_schema(monkeypatch, ["search_events", "web_search"])
    _worker(monkeypatch)
    monkeypatch.setattr("core.character_loader.load", lambda _: type("Char", (), {"presence_ext": {}})())
    monkeypatch.setattr("core.character_name_provider.get_char_name", lambda *a, **_: "测试角色")
    monkeypatch.setattr("core.self_management.policy.feature_enabled", lambda: False)
    seen, executions, closures = [], [], []
    script = [
        turn(call("dispatch_tool_task", {"command": "查两个事件", "tool_allowlist": ["search_events"]})),
        turn(call("search_events", {"query": "rain"})),
        turn(call("search_events", {"query": "clouds"})),
        turn(content="worker text must not be shown"),
    ]

    async def chat_turn(messages, tools, **kwargs):
        seen.append((list(messages), [t["function"]["name"] for t in tools], kwargs, call_labels()))
        return script.pop(0)

    async def execute(name, args, *a, **kw):
        executions.append((name, args, kw))
        return ToolExecutionOutcome(status="tool_executed", result="receipt-" + args["query"])

    async def final(messages, **kw):
        closures.append((list(messages), call_labels()))
        return "现在是中午啦"

    monkeypatch.setattr("core.llm_client.chat_turn", chat_turn)
    monkeypatch.setattr("core.tool_dispatcher.execute_structured", execute)
    monkeypatch.setattr("core.llm_client.chat", final)
    result = await _make_pipeline().tools.run(
        [{"role": "user", "content": "PRIVATE OWNER CONTEXT"}],
        uid="u1", char_id="c1", session_state=object(),
    )
    assert result == "现在是中午啦"
    assert [e[0] for e in executions] == ["search_events"] * 2
    assert all(e[2]["allowed_tool_names"] == frozenset({"search_events"}) for e in executions)
    assert seen[0][1] == ["load_tools_info", "load_tools_memory", "dispatch_tool_task"]
    assert seen[0][3] == {"entry": "owner", "phase": "decision", "delegation": "offered"}
    assert len(seen) == 4 and len(closures) == 1
    for messages, names, kw, labels in seen[1:]:
        assert names == ["search_events"]
        assert kw == {"call_category": "tool_executor", "char_id": "c1", "executor_preset": "mini"}
        assert labels["phase"] == "executor" and "PRIVATE OWNER CONTEXT" not in str(messages)
    assert closures[0][1]["phase"] == "closing" and closures[0][1]["delegation"] == "success"
    assert "receipt-rain" in str(closures) and "receipt-clouds" in str(closures)
    assert "worker text" not in str(closures)
    assert call_labels() == {}


def _worker(monkeypatch):
    from core.config_loader import get_config
    get_config()["scheduler"] = {"owner_id": "u1"}
    mp = {"active_routing": "a", "routing_profiles": {"a": {"tool_executor": "mini", "chat": "legacy"}},
          "presets": {"mini": {"model": "small"}, "legacy": {"model": "big"}}}
    monkeypatch.setattr("core.model_registry._get_preset_config", lambda: mp)
    monkeypatch.setattr("core.model_registry._char_model_routing", lambda _: "a")
    return mp


async def test_tool_turn_runner_falls_back_when_model_does_not_dispatch(monkeypatch):
    """Gray safety: slim on, but the main model answers the dispatch step
    with a plain tool call instead of a packet → the legacy Path C loop must
    run exactly as before. Catches: the gray path swallowing turns."""
    from core.llm_client import ChatTurn as _ChatTurn
    from core.tool_dispatcher import ToolExecutionOutcome as _Outcome
    from tests.test_tool_loop import _make_pipeline, _patch_tool_loop_config, _patch_tools_schema

    _patch_tool_loop_config(monkeypatch, exclude_tools=[], max_steps=3,
                            slim_executor={"enabled": True, "categories": []})
    _patch_tools_schema(monkeypatch, ["web_search", "get_episodic"])
    monkeypatch.setattr("core.character_loader.load", lambda _: type("Char", (), {"presence_ext": {}})())
    monkeypatch.setattr("core.character_name_provider.get_char_name", lambda *a, **_: "测试角色")
    monkeypatch.setattr("core.self_management.policy.feature_enabled", lambda: False)

    executions = []
    legacy_surfaces = []

    async def chat_turn(messages, tools, **kwargs):
        names = [t["function"]["name"] for t in tools]
        if names == ["dispatch_tool_task"]:
            return _ChatTurn(content="我直接查", tool_calls=[],
                             assistant_message={"role": "assistant", "content": "我直接查"})
        legacy_surfaces.append(names)
        entries = [n for n in names if n.startswith("load_tools_")]
        if entries:
            tc = [{"id": n, "name": n, "arguments": {}} for n in entries]
            return _ChatTurn(content="", tool_calls=tc, assistant_message={
                "role": "assistant", "content": None,
                "tool_calls": [{"id": c["id"], "type": "function",
                                "function": {"name": c["name"], "arguments": "{}"}} for c in tc]})
        if "web_search" in names and not executions:
            return _ChatTurn(content="", tool_calls=[{"id": "w1", "name": "web_search", "arguments": {"query": "天气"}}],
                             assistant_message={"role": "assistant", "content": None})
        return _ChatTurn(content="好了", tool_calls=[],
                         assistant_message={"role": "assistant", "content": "好了"})

    async def execute(name, args, *a, **kw):
        executions.append(name)
        return _Outcome(status="tool_executed", result="晴天")

    async def final(*a, **kw):
        return "自然回复"

    monkeypatch.setattr("core.llm_client.chat_turn", chat_turn)
    monkeypatch.setattr("core.tool_dispatcher.execute_structured", execute)
    monkeypatch.setattr("core.llm_client.chat", final)
    pipeline = _make_pipeline()
    monkeypatch.setattr(pipeline.generation, "_anti_collapse_prefix_retry",
                        lambda msgs, text, **kw: final())

    result = await pipeline.tools.run(
        [{"role": "user", "content": "查天气"}],
        uid="u1", char_id="c1", session_state=object(),
    )
    assert result == "自然回复"
    assert executions == ["web_search"]
    assert legacy_surfaces, "legacy loop never ran"


async def test_executor_schemas_cover_only_the_allowlist():
    seen = {}

    async def llm_turn(messages, tools):
        seen["names"] = [t["function"]["name"] for t in tools]
        return _turn(content="insufficient_constraint: 没有可查的城市")

    async def execute_tool(name, args):  # pragma: no cover - must not run
        raise AssertionError("no tool should execute")

    executor = SlimExecutor(llm_turn=llm_turn, execute_tool=execute_tool)
    packet = DispatchPacket(command="查天气", tool_allowlist=["get_time"])
    outcome = await executor.run(packet, registry=REGISTRY)
    assert seen["names"] == ["get_time"]
    assert outcome.status == "insufficient_constraint"
    assert [t["function"]["name"] for t in outcome.tool_schemas] == ["get_time"]
