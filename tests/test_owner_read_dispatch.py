"""Private owner decision regressions. No network, live data or real tools."""
import json
from types import SimpleNamespace

import pytest

from core.llm_turn_route import background_call, call_labels
from core.tool_dispatcher import ToolExecutionOutcome
from tests.test_slim_executor import _worker
from tests.test_tool_discovery import call, harness, turn
from tests.test_tool_loop import _patch_tool_loop_config, _patch_tools_schema


def setup(monkeypatch, *, steps=4):
    config = _patch_tool_loop_config(
        monkeypatch, exclude_tools=[], max_steps=steps,
        categories=["info", "memory", "self", "schedule"],
        slim_executor={"enabled": True, "categories": ["memory", "self"]},
    )
    _patch_tools_schema(monkeypatch, ["search_events", "self_list", "space_add_item", "list_self_wakeups"])
    monkeypatch.setattr("core.tool_dispatcher.get_loop_direct_tool_names", lambda: {"self_list", "space_add_item"})
    return config, _worker(monkeypatch)


def dispatch(name="search_events"):
    return call("dispatch_tool_task", {"command": "two reads", "tool_allowlist": [name]})


async def test_natural_direct_and_written_once(harness, monkeypatch):
    script, requests, executions, run = harness
    config, _ = setup(monkeypatch)
    closings = []

    async def close(*args, **kwargs):
        closings.append(call_labels())
        return "close"
    monkeypatch.setattr("core.llm_client.chat", close)
    script.append(turn(content="hello"))
    await run()
    assert len(requests) == 1 and not closings and not executions
    schema = requests[0]["tools"][-1]["function"]
    assert schema["name"] == "dispatch_tool_task"
    assert schema["parameters"]["properties"]["tool_allowlist"]["items"]["enum"] == ["search_events", "self_list"]
    config["tool_loop"]["max_steps"] = 1
    script.append(turn(call("self_list")))
    await run()
    assert len(requests) == 2 and len(closings) == 1
    config["tool_loop"]["max_steps"] = 3
    script.extend([turn(call("space_add_item", {"content": "owner draft"})), turn(content="done")])
    await run()
    assert len(requests) == 4 and len(closings) == 2
    assert "dispatch_tool_task" not in requests[-1]["names"]
    assert [(name, args) for name, args, _ in executions] == [
        ("self_list", {}), ("space_add_item", {"content": "owner draft"})]


async def test_stable_prefix_is_identical_with_enabled_delegation(harness, monkeypatch):
    from tests.test_owner_prompt_cache_layout import build, by_layer, wire
    from core.input_provenance import InputProvenance, bind
    script, requests, _, run = harness
    config, _ = setup(monkeypatch)
    with bind(InputProvenance("owner_channel", "synthetic", "desktop")):
        messages = build("A")
        for enabled in (False, True):
            config["tool_loop"]["slim_executor"]["enabled"] = enabled
            script.append(turn(content="hello"))
            await run.tools.run(messages, uid="u1", char_id="c1", session_state=object(),
                                stable_owner_prompt_prefix=True)
    assert len(requests) == 2
    assert wire(requests[0]["messages"]) == wire(requests[1]["messages"])
    assert len(by_layer(requests[1]["messages"], "1.5_fact_boundary")) == 2
    assert requests[0]["names"] + ["dispatch_tool_task"] == requests[1]["names"]


async def test_visibility_intersection_and_no_route_no_probe(harness, monkeypatch):
    script, requests, _, run = harness
    cfg, mp = setup(monkeypatch)
    async def check(**kw):
        script.append(turn(content="hello"))
        await run(**kw)
        assert "dispatch_tool_task" not in requests[-1]["names"]
    cfg["scheduler"]["owner_id"] = "someone-else"
    await check()
    cfg["scheduler"]["owner_id"] = "u1"
    await check(is_proactive=True)
    await check(owner_trigger=True)
    await check(is_group=True)
    await check(tool_call_required=True)
    await check(required_tool_names=["self_list"])
    await check(allowed_tool_names=frozenset())
    await check(exclude_tools={"search_events", "self_list"})
    await check(allowed_tool_names=frozenset({"list_self_wakeups", "space_add_item"}))
    monkeypatch.setattr("core.character_loader.load", lambda _: SimpleNamespace(
        presence_ext={"tool_exclude_path_c": ["search_events", "self_list"]}))
    await check()
    monkeypatch.setattr("core.character_loader.load", lambda _: SimpleNamespace(presence_ext={}))
    for name in ("mini", "legacy"):
        mp["presets"][name]["tool_preset"] = "denied"
        await check()
        del mp["presets"][name]["tool_preset"]
    mp["presets"]["mini"]["tool_call_mode"] = "xml_fallback"
    await check()
    mp["routing_profiles"]["a"].pop("tool_executor")
    await check()
    assert len(requests) == 14


@pytest.mark.parametrize("case", ["invalid", "mixed", "worker_write", "failure", "partial", "unknown", "write_error"])
async def test_no_write_replay_on_failure(harness, monkeypatch, case):
    script, requests, executions, run = harness
    setup(monkeypatch)
    async def offline():
        raise TimeoutError("private model failure")
    if case == "invalid":
        script.append(turn(dispatch("space_add_item")))
    elif case == "mixed":
        script.append(turn(dispatch(), call("space_add_item")))
    elif case == "worker_write":
        script.extend([turn(dispatch()), turn(call("space_add_item"))])
    elif case == "failure":
        script.extend([turn(dispatch()), offline])
    elif case == "partial":
        script.extend([turn(dispatch()), turn(call("search_events")), offline])
    else:
        async def unknown(name, *a, **k):
            executions.append((name, None, None))
            if case == "write_error":
                raise TimeoutError("write receipt lost")
            return ToolExecutionOutcome(status="outcome_unknown")
        monkeypatch.setattr("core.tool_dispatcher.execute_structured", unknown)
        script.append(turn(call("space_add_item")))
    script.append(turn(content="stop"))
    await run()
    assert [x[0] for x in executions] == (["search_events"] if case == "partial"
                                          else ["space_add_item"] if case in {"unknown", "write_error"} else [])
    if case in {"partial", "unknown", "write_error"}:
        assert len(script) == 1
    assert all("dispatch_tool_task" not in r["names"] for r in requests[1:])
    assert "private model failure" not in str(requests)


async def test_ledger_has_real_usage_and_no_worker_fallback(monkeypatch, sandbox):
    from core import llm_client, llm_failover, model_registry, api_call_log
    from tests.test_llm_failover import _mc, _ok
    mp = _worker(monkeypatch)
    mp["fallback_routes"] = {"a": {"tool_executor": "legacy"}}
    mc = _mc("mini")
    monkeypatch.setattr(llm_client, "_routed_model_client", lambda *a, **k: mc)
    monkeypatch.setattr("core.thinking.build_reasoning_kwargs", lambda *a, **k: {})
    sent, rows, debug = [], [], []
    async def create(target, *a, **kw):
        sent.append(target.name)
        if len(sent) > 1:
            raise TimeoutError("private")
        result = _ok("ok")
        result.usage = {"prompt_tokens": 47, "prompt_tokens_details": {"cached_tokens": 23}}
        return result
    monkeypatch.setattr("core.llm_protocol.create", create)
    monkeypatch.setattr(api_call_log, "safe_append_jsonl", lambda path, row: rows.append(row) or True)
    monkeypatch.setattr("core.llm_debug_requests.append", lambda **kwargs: debug.append(kwargs))
    args = ([{"role": "user", "content": "PRIVATE_DATA"}], [])
    kw = {"call_category": "tool_executor", "executor_preset": "mini", "char_id": "c1"}
    await llm_client.chat_turn(*args, **kw)
    assert rows[-1]["prompt_cache"]["input_tokens"] == 47
    assert rows[-1]["prompt_cache"]["cached_input_tokens"] == 23
    assert rows[-1]["purpose"] == "tool_executor" and rows[-1]["effective_preset"] == "mini"
    with pytest.raises(RuntimeError, match="tool_executor_request_failed"):
        await llm_client.chat_turn(*args, **kw)
    with pytest.raises(ValueError, match="route_changed"):
        await llm_client.chat_turn(*args, **{**kw, "executor_preset": "old"})
    assert not debug and sent == ["mini", "mini"] and "PRIVATE_DATA" not in json.dumps(rows)
    assert not model_registry.resolve_fallback_route("tool_executor", char_id="c1")["preset"]
    del mp["routing_profiles"]["a"]["tool_executor"]
    assert model_registry.resolve_category_info("tool_executor", char_id="c1")["source"] == "off"
    with pytest.raises(ValueError, match="unconfigured"):
        model_registry._resolve_preset_name("tool_executor", char_id="c1")
    assert model_registry._resolve_preset_name("chat", char_id="c1") == "legacy"
    llm_failover.clear_breakers()


async def test_night_labels_are_scoped_and_do_not_change_routing():
    async def labels():
        return call_labels()
    for entry in ("autonomy", "self_wakeup"):
        assert await background_call(entry, labels()) == {"entry": entry, "phase": "decision"}
        assert call_labels() == {}


@pytest.mark.parametrize("continuation", [False, True])
async def test_private_packet_never_reaches_request_capture(monkeypatch, sandbox, continuation):
    from core import llm_client
    from tests.test_llm_failover import _mc, _ok
    debug, sent = [], []
    monkeypatch.setattr(llm_client, "_routed_model_client", lambda *a, **k: _mc("legacy"))
    monkeypatch.setattr("core.thinking.build_reasoning_kwargs", lambda *a, **k: {})
    monkeypatch.setattr("core.llm_debug_requests.append", lambda **kwargs: debug.append(kwargs))
    monkeypatch.setattr("core.llm_failover.resolve_fallback_client", lambda *a, **k: (None, "off"))
    async def create(target, messages, **kw):
        sent.append(messages)
        return _ok("answer")
    monkeypatch.setattr("core.llm_protocol.create", create)
    packet = turn(dispatch())
    messages = [{"role": "user", "content": "question"},
                {**packet.assistant_message, "_private_executor": True},
                {"role": "tool", "tool_call_id": "dispatch_tool_task",
                 "content": "PRIVATE_EVIDENCE", "_private_executor": True}]
    if continuation:
        await llm_client.chat_turn(messages, [], char_id="c1")
    else:
        await llm_client.chat(messages, char_id="c1")
    assert len(sent) == 1 and "PRIVATE_EVIDENCE" in str(sent)
    assert not debug
