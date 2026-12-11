"""End-to-end schema/receipt contracts for live observation and ledger lookup.

The tool loop is real. The assistant replies and business executor are stubs:
these tests cover the contract exposed to a model, not its choice accuracy.
"""
import pytest

from core.tool_dispatcher import _TOOL_REGISTRY
from tests.test_tool_discovery import call, harness, turn
from tests.test_tool_loop import _patch_tool_loop_config


def _offer(monkeypatch, *names, category="info"):
    _patch_tool_loop_config(monkeypatch, categories=[category], exclude_tools=[])
    schemas = [{"type": "function", "function": {
        "name": name, "description": _TOOL_REGISTRY[name]["description"],
        "parameters": _TOOL_REGISTRY[name]["parameters"],
    }} for name in names]
    monkeypatch.setattr("core.tool_dispatcher.get_tools_schema", lambda **kwargs: schemas)


@pytest.mark.asyncio
async def test_cached_image_and_fresh_observation_are_distinct_routes(harness, monkeypatch):
    _offer(monkeypatch, "reread_image", "inspect_image")
    script, requests, calls, run = harness
    fingerprint = "a" * 64
    script.extend([turn(call("load_tools_image_inspection")),
                   turn(call("inspect_image", {"image_sha256": fingerprint})),
                   turn(content="ok")])
    await run("用视觉模型看已有图片，图片指纹是 " + fingerprint)
    entries = {f["function"]["name"]: f["function"]["description"] for f in requests[0]["tools"]}
    assert "reread_image" in entries["load_tools_info"]
    assert "inspect_image" not in entries["load_tools_info"]
    assert "inspect_image" in entries["load_tools_image_inspection"]
    assert "reread_image" not in requests[1]["names"]
    assert [(name, args) for name, args, _ in calls] == [
        ("inspect_image", {"image_sha256": fingerprint})
    ]


@pytest.mark.asyncio
async def test_loading_plan_tools_does_not_mean_empty_goal_ledger(harness, monkeypatch):
    _offer(monkeypatch, "manage_goal", "list_self_wakeups")
    script, requests, calls, run = harness
    script.extend([turn(call("load_tools_character_plans")),
                   turn(call("manage_goal", {"action": "list"})), turn(content="ok")])
    await run("列一下你给自己定的长期目标。")
    assert requests[0]["names"] == ["load_tools_character_plans"]
    receipt = next(message["content"] for message in requests[1]["messages"]
                   if message["role"] == "tool")
    assert "未执行任何业务操作" in receipt and "空列表" in receipt
    assert "manage_goal(action=list)" in receipt
    assert [(name, args) for name, args, _ in calls] == [("manage_goal", {"action": "list"})]



@pytest.mark.asyncio
async def test_wakeup_only_scope_does_not_advertise_goal_reader(harness, monkeypatch):
    _offer(monkeypatch, "list_self_wakeups", "manage_goal")
    script, requests, calls, run = harness
    script.extend([turn(call("load_tools_character_plans")), turn(content="ok")])
    await run("查看唤醒。", allowed_tool_names=frozenset({"list_self_wakeups"}))
    assert requests[1]["names"] == ["list_self_wakeups"]
    assert not any("manage_goal" in str(m.get("content")) for m in requests[1]["messages"])
    assert calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("allowed, expected_hint", [
    ({"device_file_read", "device_file_stat"}, True),
    ({"device_file_stat"}, False),
])
async def test_file_body_hint_is_only_on_authorized_file_load(harness, monkeypatch, allowed, expected_hint):
    _offer(monkeypatch, "device_file_read", "device_file_stat", category="artifacts")
    script, requests, calls, run = harness
    script.extend([turn(call("load_tools_device_files")), turn(content="ok")])
    await run("读取 notes.txt 的第一页。", allowed_tool_names=frozenset(allowed))
    assert set(requests[1]["names"]) == allowed
    receipt = next(m["content"] for m in requests[1]["messages"] if m["role"] == "tool")
    assert ("device_file_read" in receipt) is expected_hint
    assert calls == []
