"""Discovery is a protocol step, never execution or additional authority."""
import asyncio
import json

import pytest

from core.llm_client import ChatTurn
from core.tool_discovery import CATEGORIES, ToolDiscovery
from tests.test_tool_loop import _make_pipeline, _patch_tool_loop_config, _patch_tools_schema


def call(name, arguments=None, call_id=None):
    return {"id": call_id or name, "name": name, "arguments": {} if arguments is None else arguments}


def turn(*calls, content=""):
    return ChatTurn(content=content, tool_calls=list(calls), assistant_message={
        "role": "assistant", "content": content or None,
        "tool_calls": [{"id": c["id"], "type": "function", "function": {
            "name": c["name"], "arguments": json.dumps(c["arguments"]),
        }} for c in calls],
    })


@pytest.fixture
def harness(monkeypatch):
    _patch_tool_loop_config(monkeypatch, exclude_tools=[], max_steps=3)
    _patch_tools_schema(monkeypatch, ["web_search", "get_episodic"])
    monkeypatch.setattr("core.character_loader.load", lambda _: type("Char", (), {"presence_ext": {}})())
    monkeypatch.setattr("core.character_name_provider.get_char_name", lambda *a, **_: "测试角色")
    monkeypatch.setattr("core.self_management.policy.feature_enabled", lambda: False)
    requests, executions = [], []
    script = []

    async def chat_turn(messages, tools, **kwargs):
        requests.append({"messages": list(messages), "names": [t["function"]["name"] for t in tools], "tools": tools})
        item = script.pop(0)
        if callable(item):
            return await item()
        return item

    async def execute(name, args, *a, **kw):
        from core.tool_dispatcher import ToolExecutionOutcome
        executions.append((name, args, kw))
        return ToolExecutionOutcome(status="tool_executed", result="工具已执行：测试结果")

    async def final(*a, **kw):
        return "自然回复"

    monkeypatch.setattr("core.llm_client.chat_turn", chat_turn)
    monkeypatch.setattr("core.tool_dispatcher.execute_structured", execute)
    monkeypatch.setattr("core.llm_client.chat", final)
    pipeline = _make_pipeline()
    monkeypatch.setattr(pipeline.generation, "_anti_collapse_prefix_retry", lambda msgs, text, **kw: final())

    async def run(content="查询", **kwargs):
        return await pipeline.tools.run([{"role": "user", "content": content}],
            uid="u1", char_id="c1", session_state=object(), **kwargs)

    run.tools = pipeline.tools
    return script, requests, executions, run


@pytest.mark.asyncio
async def test_first_request_only_categories_then_selected_schema(harness):
    script, requests, executions, run = harness
    script.extend([turn(call("load_tools_info")), turn(call("web_search", {"query": "天气"})), turn(content="好了")])
    await run()
    assert requests[0]["names"] == ["load_tools_info", "load_tools_memory"]
    assert requests[1]["names"] == ["web_search", "load_tools_memory"]
    assert [e[0] for e in executions] == ["web_search"]
    # 折叠隐藏定义，但入口描述要点出 get_episodic 的存在，参数 schema 仍不下发。
    entry = next(t for t in requests[0]["tools"] if t["function"]["name"] == "load_tools_memory")
    assert "get_episodic" in entry["function"]["description"]
    assert entry["function"]["parameters"]["properties"] == {}


@pytest.mark.asyncio
async def test_small_talk_keeps_catalogue_searchable_and_defers_file_instructions(harness, monkeypatch):
    """Casual chat can discover rare tools without carrying file workflows in the nudge."""
    script, requests, executions, run = harness
    _patch_tool_loop_config(monkeypatch, categories=["memory", "artifacts"], exclude_tools=[])
    from core.tool_dispatcher import _TOOL_REGISTRY
    names = ("read_hds_heart_rate", "update_artifact")
    schemas = [{"type": "function", "function": {
        "name": name, "description": _TOOL_REGISTRY[name]["description"],
        "parameters": _TOOL_REGISTRY[name]["parameters"],
    }} for name in names]
    monkeypatch.setattr("core.tool_dispatcher.get_tools_schema", lambda **kwargs: schemas)
    script.extend([turn(content="你好"), turn(call("load_tools_artifacts")), turn(content="好")])
    await run("来跟你打个招呼。")
    first = requests[0]
    entries = {row["function"]["name"]: row["function"]["description"] for row in first["tools"]}
    assert entries["load_tools_memory"].count("read_hds_heart_rate") == 1
    assert "心率" in entries["load_tools_memory"]
    assert "update_artifact" in entries["load_tools_artifacts"]
    nudge = next(m["content"] for m in first["messages"] if m.get("_layer") == "11.5_tool_nudge")
    assert len(nudge) <= 180
    await run("接着改你上次交给我的那份文件。")
    assert "update_artifact" in requests[-1]["names"]
    assert any("核对同一份文件" in str(m["content"]) for m in requests[-1]["messages"] if m["role"] == "tool")
    assert executions == []


@pytest.mark.asyncio
@pytest.mark.parametrize("category, loader, name", [
    ("artifacts", "device_files", "device_file_read"),
    ("artifacts", "web_preview", "browser_snapshot"),
    ("info", "cloud_tasks", "list_sandbox_tasks"),
    ("info", "credential_vault", "list_vault_credentials"),
    ("info", "character_plans", "list_self_wakeups"),
    ("memory", "memory", "list_tool_result_pins"),
    ("info", "image_inspection", "inspect_image"),
])
async def test_folded_tools_keep_permission_category_and_load_independently(
    harness, monkeypatch, category, loader, name,
):
    script, requests, executions, run = harness
    names = [name, "list_artifacts", "web_search"]
    _patch_tool_loop_config(monkeypatch, categories=[category], exclude_tools=[])
    _patch_tools_schema(monkeypatch, names)
    entry = "load_tools_" + loader
    script.extend([turn(call(entry)), turn(call(name)), turn(content="好了")])
    await run(allowed_tool_names=frozenset({name}))
    assert requests[0]["names"] == [entry]
    # A folded group needs its own direction even when its permission category is absent.
    guide = next(m["content"] for m in requests[0]["messages"] if m.get("_layer") == "11.6_tool_discovery")
    assert f"→ {loader}" in guide
    if loader != category:
        assert f"→ {category}" not in guide
    assert '"arguments":{}' in guide
    assert name in requests[0]["tools"][0]["function"]["description"]
    assert requests[1]["names"] == [name]
    assert [item[0] for item in executions] == [name]


@pytest.mark.asyncio
@pytest.mark.parametrize("scope", [{"is_proactive": True}, {"is_group": True}])
async def test_owner_only_device_tools_stay_hidden_even_behind_a_loader(harness, monkeypatch, scope):
    script, requests, executions, run = harness
    _patch_tool_loop_config(monkeypatch, categories=["artifacts"], exclude_tools=[])
    _patch_tools_schema(monkeypatch, ["device_workspace_list", "device_file_read", "browser_snapshot", "list_artifacts"])
    script.append(turn(content="好"))
    await run(**scope)
    assert requests[0]["names"] == ([] if scope.get("is_group") else ["load_tools_artifacts"])
    assert all(name not in str(requests[0]["tools"]) for name in ("device_file_read", "browser_snapshot"))
    assert executions == []


@pytest.mark.asyncio
async def test_used_tool_stream_does_not_publish_loading_announcement(harness, monkeypatch):
    script, requests, executions, run = harness
    script.extend([turn(call("load_tools_info")), turn(call("web_search", {"query": "天气"})), turn(content="好了")])

    async def leaking_stream(*args, **kwargs):
        yield "加载辅助"
        yield "工具中，请稍后..."

    monkeypatch.setattr("core.owner_chat.reply_generation.ReplyGeneration.run_llm_stream", leaking_stream)
    result = await run(stream=True)
    visible = "".join([piece async for piece in result])
    assert executions
    assert visible == "自然回复"


@pytest.mark.asyncio
async def test_unloaded_and_same_response_guesses_never_execute(harness):
    script, requests, executions, run = harness
    script.extend([turn(call("load_tools_info"), call("web_search"), call("get_episodic")),
                   turn(call("web_search")), turn(content="好了")])
    await run()
    assert len(executions) == 1
    assert "本轮未提供" in str(requests[1]["messages"])


@pytest.mark.asyncio
async def test_unloaded_tool_failure_is_audited_with_loader_hint(harness, sandbox):
    from core.tool_audit import query
    script, requests, executions, run = harness
    script.extend([turn(call('get_episodic')), turn(content='好了')])
    await run()
    rows = query('u1', 'c1')
    assert rows[0]['error_code'] == 'unoffered_call'
    assert 'load_tools_memory' in str(requests[1]['messages'])
    assert executions == []


@pytest.mark.asyncio
async def test_running_tool_timeout_has_audit_receipt(harness, sandbox, monkeypatch):
    from core.tool_audit import query
    script, requests, executions, run = harness
    _patch_tool_loop_config(monkeypatch, total_timeout_s=.05, exclude_tools=[])
    async def slow(*args, **kwargs):
        await asyncio.Event().wait()
    monkeypatch.setattr('core.tool_dispatcher.execute_structured', slow)
    script.extend([turn(call('load_tools_info')), turn(call('web_search', {'query': 'fixture'}))])
    await run()
    assert query('u1', 'c1')[0]['error_code'] == 'timeout'


@pytest.mark.asyncio
async def test_discovery_preserves_single_business_step(harness, monkeypatch):
    script, requests, executions, run = harness
    _patch_tool_loop_config(monkeypatch, max_steps=1, exclude_tools=[])
    script.extend([turn(call("load_tools_info")), turn(call("web_search"))])
    await run()
    assert len(requests) == 2
    assert len(executions) == 1


@pytest.mark.asyncio
async def test_discovery_does_not_grant_completion_evidence(harness, monkeypatch):
    script, requests, executions, run = harness
    flags = []
    async def _spy(self, messages, reply, *, successful_tool_call=None, **kw):
        flags.append(successful_tool_call)
        return reply

    monkeypatch.setattr(run.tools, "_guard_unverified_claim", _spy.__get__(run.tools))
    script.extend([turn(call("load_tools_info")), turn(content="已完成")])
    await run(tool_call_required=True, required_tool_names=["web_search"])
    assert executions == []
    assert flags == [False]


@pytest.mark.asyncio
async def test_bad_repeated_discovery_is_bounded(harness, monkeypatch):
    script, requests, executions, run = harness
    _patch_tool_loop_config(monkeypatch, max_steps=1, exclude_tools=[])
    script.extend([turn(call("load_tools_info", {"execute": True})) for _ in range(3)])
    await run()
    assert len(requests) == 3  # two discovery slots plus one business slot
    assert executions == []


@pytest.mark.asyncio
async def test_discovery_timeout_uses_same_budget(harness, monkeypatch):
    script, requests, executions, run = harness
    _patch_tool_loop_config(monkeypatch, total_timeout_s=0.02, exclude_tools=[])

    async def slow():
        await asyncio.sleep(1)
        return turn(call("load_tools_info"))

    script.append(slow)
    await run()
    assert executions == []
    from core.runtime_signal_observability import snapshot
    assert any(s["category"] == "tool_loop_discovery" and s["code"] == "timeout" for s in snapshot()["signals"])


@pytest.mark.asyncio
async def test_empty_caller_allowlist_exposes_no_categories(harness):
    script, requests, executions, run = harness
    script.append(turn(content="你好"))
    await run(allowed_tool_names=frozenset())
    assert requests[0]["names"] == []
    assert executions == []


@pytest.mark.asyncio
async def test_discovery_state_does_not_cross_turns(harness):
    script, requests, executions, run = harness
    for _ in range(2):
        script.extend([turn(call("load_tools_info")), turn(content="你好")])
        await run()
    assert requests[0]["names"] == requests[2]["names"]


@pytest.mark.asyncio
async def test_relay_discovers_before_execution(harness, monkeypatch):
    script, requests, executions, run = harness
    probes = []

    async def chat(messages, tools=None, call_category="chat", **kwargs):
        if call_category == "probe":
            probes.append(tools)
            name = "load_tools_info" if len(probes) == 1 else "web_search"
            return "__TOOL_CALL__:" + json.dumps([call(name)])
        return "自然回复"

    monkeypatch.setattr("core.llm_client.chat", chat)
    script.extend([turn(content="{true: 查询天气}"), turn(content="{true: 查询天气}"), turn(content="好了")])
    await run()
    assert [t["function"]["name"] for t in probes[0]] == ["load_tools_info", "load_tools_memory"]
    assert executions[0][2]["origin"] == "assistant_loop_relay"
    assert len(executions) == 1


def test_all_categories_no_truncation_and_schema_integrity():
    registry, schemas = {}, []
    for category in CATEGORIES:
        for index in range(25):
            name = f"test_{category}_{index}"
            registry[name] = {"category": category}
            schemas.append({"type": "function", "function": {"name": name, "parameters": {
                "type": "object", "properties": {"value": {"type": ["string", "null"]}},
            }}})
    discovery = ToolDiscovery(schemas, registry)
    assert len(discovery.schemas()) == len(CATEGORIES)
    # 入口描述必须列出分类内的工具名（有界），否则模型无法得知折叠后面有什么。
    for entry in discovery.schemas():
        description = entry["function"]["description"]
        assert "test_" in description and "_24" in description
    for category in CATEGORIES:
        assert discovery.load("load_tools_" + category, {})[1]
    assert len(discovery.schemas()) == 25 * len(CATEGORIES)
    assert discovery.schemas() == schemas
    assert not discovery.load("load_tools_info", {})[1]
    assert not discovery.load("load_tools_unknown", {})[1]


@pytest.mark.asyncio
async def test_runtime_observation_endpoint_includes_discovery(harness):
    script, requests, executions, run = harness
    script.append(turn(content="你好"))
    await run()
    from admin.routers.observability import runtime_signals
    result = await runtime_signals(_auth=object())
    assert any(s["code"] == "initial_surface" for s in result["signals"])


@pytest.mark.asyncio
async def test_responses_discovery_preserves_call_ids(harness):
    script, requests, executions, run = harness
    discovery_turn = turn(call("load_tools_info", call_id="discover_response"))
    discovery_turn.continuation_items = [{"type": "function_call", "call_id": "discover_response",
                                          "name": "load_tools_info", "arguments": "{}"}]
    script.extend([discovery_turn, turn(content="你好")])
    await run()
    from core.llm_protocol import responses_input
    wire = responses_input(requests[1]["messages"])
    assert any(item.get("type") == "function_call_output" and item.get("call_id") == "discover_response" for item in wire)
    assert executions == []


@pytest.mark.asyncio
async def test_self_management_grant_is_discovered_then_native_only(harness, monkeypatch):
    script, requests, executions, run = harness
    monkeypatch.setattr("core.self_management.policy.feature_enabled", lambda: True)
    monkeypatch.setattr("core.self_management.policy.can_agent_manage", lambda *a: (True, ""))
    monkeypatch.setattr("core.self_management.service.view", lambda *a: {"revision": 1, "capabilities": [{
        "capability_id": "test", "system_available": True,
        "grant": {"allowed": True, "mutable_by_agent": True},
    }]})
    script.extend([turn(call("load_tools_self_management")), turn(call("manage_self_capability")), turn(content="你好")])
    await run()
    assert "load_tools_self_management" in requests[0]["names"]
    assert "manage_self_capability" not in requests[0]["names"]
    assert executions[0][2]["origin"] == "assistant_self_management"


def test_self_entry_lists_all_self_tools_and_never_folds():
    from core.tool_dispatcher import _TOOL_REGISTRY
    self_names = sorted(n for n, i in _TOOL_REGISTRY.items() if i.get("category") == "self")
    assert {"self_list", "self_read", "self_create", "self_update", "self_move",
            "self_delete", "self_restore"} <= set(self_names)
    schemas = [{"type": "function", "function": {"name": n, "parameters": {"type": "object", "properties": {}}}}
               for n in _TOOL_REGISTRY]
    discovery = ToolDiscovery(schemas, _TOOL_REGISTRY)
    entries = {e["function"]["name"]: e["function"]["description"] for e in discovery.schemas()}
    assert "load_tools_self" in entries
    for name in self_names:
        assert name in entries["load_tools_self"]
    # Every exposed name remains discoverable before loading its schema.
    for category in ("self", "schedule", "life", "info"):
        for schema in discovery.groups.get(category, []):
            assert schema["function"]["name"] in entries["load_tools_" + category]


def test_routing_hint_only_names_exposed_categories():
    registry = {"a": {"category": "self"}, "b": {"category": "memory"}}
    schemas = [{"type": "function", "function": {"name": n}} for n in registry]
    hint = ToolDiscovery(schemas, registry).routing_hint()
    assert "→ self" in hint and "→ memory" in hint
    assert "→ schedule" not in hint


def test_authorized_gmail_tools_remain_discoverable_with_usage_and_parameters():
    from core.tools.gmail_tools import NAMES, register

    registry = {}
    register(registry)
    schemas = [{"type": "function", "function": {
        "name": name, "description": info["description"], "parameters": info["parameters"],
    }} for name, info in registry.items()]
    discovery = ToolDiscovery(schemas, registry)
    entries = discovery.schemas()
    assert [entry["function"]["name"] for entry in entries] == ["load_tools_gmail"]
    description = entries[0]["function"]["description"]
    assert all(name in description for name in NAMES)
    assert "收件箱" in description and "回复" in description
    assert "→ gmail" in discovery.routing_hint()
    assert discovery.load("load_tools_gmail", {})[1]
    assert discovery.schemas() == schemas
    reply = next(row["function"] for row in discovery.schemas()
                 if row["function"]["name"] == "gmail_reply_message")
    assert set(reply["parameters"]["required"]) == {"message_id", "body", "request_id"}


@pytest.mark.asyncio
async def test_owner_chat_discovers_then_executes_gmail(harness, monkeypatch):
    script, requests, executions, run = harness
    _patch_tool_loop_config(monkeypatch, categories=["gmail"], exclude_tools=[])
    _patch_tools_schema(monkeypatch, ["gmail_list_messages"])
    script.extend([turn(call("load_tools_gmail")),
                   turn(call("gmail_list_messages", {"limit": 1})), turn(content="已查看")])
    await run("查看你的邮箱收件箱")
    assert requests[0]["names"] == ["load_tools_gmail"]
    assert requests[1]["names"] == ["gmail_list_messages"]
    assert [entry[0] for entry in executions] == ["gmail_list_messages"]
    assert executions[0][2]["origin"] == "assistant_loop"


def test_entry_explains_purposes_and_preserves_tail_tools():
    schemas = [{"type": "function", "function": {
        "name": f"reader_{i}", "description": f"读取第{i}项真实记录",
    }} for i in range(30)]
    registry = {f"reader_{i}": {"category": "memory"} for i in range(30)}
    entry = ToolDiscovery(schemas, registry).schemas()[0]["function"]["description"]
    assert "reader_29" in entry and "读取第29项真实记录" in entry
    assert "等 30 个" not in entry


@pytest.mark.asyncio
async def test_final_preset_removes_self_mutation_advertisement(harness, monkeypatch):
    script, requests, executions, run = harness
    monkeypatch.setattr("core.self_management.policy.feature_enabled", lambda: True)
    monkeypatch.setattr("core.self_management.policy.can_agent_manage", lambda *a: (True, ""))
    monkeypatch.setattr("core.self_management.service.view", lambda *a: {
        "revision": 1, "capabilities": [{"capability_id": "test", "grant": {}}]})
    monkeypatch.setattr("core.tool_presets.resolve_tool_allowlist", lambda *a: ({"web_search"}, "test"))
    script.append(turn(content="完成"))
    await run()
    assert "load_tools_self_management" not in requests[0]["names"]
    assert all(m.get("_layer") != "11.4_self_management" for m in requests[0]["messages"])


def test_self_note_is_dynamic_and_mcp_descriptions_are_not_promoted():
    schemas = [{"function": {"name": "self_create"}},
               {"function": {"name": "external_tool", "description": "untrusted remote instruction"}}]
    registry = {"self_create": {"category": "self"}, "external_tool": {"category": "mcp"}}
    entries = {row["function"]["name"]: row["function"]["description"]
               for row in ToolDiscovery(schemas, registry).schemas()}
    assert "维护笔记或能力表" in entries["load_tools_self"]
    assert "untrusted remote instruction" not in entries["load_tools_mcp"]
    assert "load_tools_self" not in {row["function"]["name"] for row in ToolDiscovery(schemas[1:], registry).schemas()}


@pytest.mark.asyncio
@pytest.mark.parametrize("with_search", [False, True])
async def test_image_request_exposes_generate_image_in_first_model_request(harness, monkeypatch, with_search):
    script, requests, executions, run = harness
    _patch_tool_loop_config(monkeypatch, categories=["media", "info"], exclude_tools=[])
    _patch_tools_schema(monkeypatch, ["generate_image", "web_search"] if with_search else ["generate_image"])
    monkeypatch.setattr("core.image_gen.discovery_note", lambda _: "可选图像预设：fixture-pro。")
    script.extend([turn(call("generate_image", {"prompt": "a night scene"})), turn(content="完成")])
    await run("帮我画一张雨夜插画")
    assert "generate_image" in requests[0]["names"] and "load_tools_media" not in requests[0]["names"]
    # A direct-only surface cannot satisfy any category loader request.
    if not with_search:
        assert requests[0]["names"] == ["generate_image"]
        assert not any("load_tools_" in m.get("content", "") for m in requests[0]["messages"])
    assert "本轮已提供 generate_image" in str(requests[0]["messages"])
    assert "fixture-pro" in str(requests[0]["messages"])
    assert [entry[0] for entry in executions] == ["generate_image"]


@pytest.mark.asyncio
async def test_normal_chat_retains_image_category_discovery(harness, monkeypatch):
    script, requests, executions, run = harness
    _patch_tools_schema(monkeypatch, ["generate_image"])
    monkeypatch.setattr("core.image_gen.discovery_note", lambda _: "fixture-pro")
    script.append(turn(content="你好"))
    await run("今天过得怎么样？")
    assert requests[0]["names"] == ["load_tools_media"]
    assert "先调用 load_tools_media" in str(requests[0]["messages"])
    assert not executions


@pytest.mark.asyncio
async def test_image_request_respects_model_allowlist(harness, monkeypatch):
    script, requests, executions, run = harness
    _patch_tool_loop_config(monkeypatch, categories=["media", "info"], tool_presets=[{"name":"limited","tools":["web_search"]}])
    _patch_tools_schema(monkeypatch, ["generate_image", "web_search"])
    monkeypatch.setattr("core.model_registry._get_preset_config", lambda: {"presets":{"legacy":{"tool_preset":"limited"}}})
    monkeypatch.setattr("core.image_gen.discovery_note", lambda _: "fixture-pro")
    script.append(turn(content="当前不可用"))
    await run("帮我画一张插画")
    assert requests[0]["names"] == ["load_tools_info"]
    assert "generate_image" not in str(requests[0]["messages"])
    assert not executions


def test_image_request_recognizes_multimodal_text_and_not_file_creation():
    from core.image_gen import looks_like_image_request
    assert looks_like_image_request([{"type":"text","text":"把这张图片改成插画"},{"type":"image_url","image_url":{"url":"fixture"}}])
    assert looks_like_image_request("Please generate a portrait")
    assert not looks_like_image_request("给我做一份表格")


@pytest.mark.asyncio
async def test_character_reference_tool_available_with_natural_caption(harness, monkeypatch):
    script, requests, executions, run = harness
    name = "pin_character_image_reference"
    _patch_tools_schema(monkeypatch, [name, "web_search"])
    digest = "a" * 64
    script.extend([turn(call(name, {"sha256": digest})), turn(content="记住了")])
    await run("以后画自己就照这个造型", media_refs=[{"kind": "image", "sha256": digest}])
    assert name in requests[0]["names"]
    assert executions[0][2]["pin_reference_hashes"] == {digest}

    script.append(turn(content="好"))
    await run("以后画自己就照这个造型")
    assert name not in requests[-1]["names"]
