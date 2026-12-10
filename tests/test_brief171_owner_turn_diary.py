"""Focused contracts for Brief 171 backend boundaries."""

import asyncio
import hashlib

import pytest


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@pytest.mark.asyncio
async def test_owner_input_preserves_distinct_path_tool_surfaces(monkeypatch):
    """Migrating the C whitelist must not grant split categories to Path A."""
    from core.owner_turn_service import owner_input_context, run_legacy_owner_turn
    from core.tool_dispatcher import get_tools_schema
    from tests.tool_registry import patch_registry
    categories = {"info", "memory", "self", "schedule", "life", "qzone", "desktop", "mcp"}
    patch_registry(monkeypatch, {
        f"fixture_{category}": {"category": category, "description": "Fixture", "parameters": {"type": "object", "properties": {}}}
        for category in categories
    })
    async def executor(message, channel, **kwargs):
        def surface(categories):
            return sorted(s["function"]["name"] for s in get_tools_schema(categories=categories))
        return {"path_a": surface(kwargs["allowed_tool_categories"]),
                "path_c": surface(kwargs["allowed_tool_categories_path_c"])}
    actual = await run_legacy_owner_turn("hello", owner_input_context("fixture-owner"), executor=executor)
    assert actual["path_a"] == ["fixture_info", "fixture_memory"]
    assert set(actual["path_c"]) == {f"fixture_{c}" for c in ("info", "memory", "self", "schedule", "life", "qzone")}


def test_remote_capability_matrix_is_fail_closed(monkeypatch):
    from core import config_loader
    from core.deployment_capabilities import capability_projection, tool_allowed

    monkeypatch.setattr(
        config_loader,
        "get_config",
        lambda: {"deployment": {"mode": "remote_server"}},
    )

    assert tool_allowed("fs_read") == (True, None)
    assert tool_allowed("workspace_read") == (False, "disabled_remote_server_local_capability")
    assert tool_allowed("get_time") == (True, None)
    rows = {row.logical_name: row for row in capability_projection()}
    assert rows["device_shutdown"].status == "disabled"
    assert rows["desktop_open_url"].status == "online_required"


@pytest.mark.asyncio
async def test_owner_turn_receipt_is_serial_and_conflict_safe(sandbox, monkeypatch):
    from core import owner_turn_service as service

    context = service.owner_input_context("owner-input")
    calls = []

    async def executor(*_args, **_kwargs):
        calls.append(True)
        await asyncio.sleep(0.03)
        return {"reply": "ok", "turn_id": "turn-1", "msg_id": "turn-1"}

    monkeypatch.setattr(
        service,
        "_project_canonical_result",
        lambda _turn_id: {"reply": "ok", "turn_id": "turn-1", "msg_id": "turn-1"},
    )

    async def run(message: str):
        return await service.execute_idempotent_owner_turn(
            client_turn_id="client-1",
            message=message,
            reply_to=None,
            upload_ids=[],
            context=context,
            executor=executor,
        )

    first, duplicate = await asyncio.gather(run("hello"), run("hello"))
    assert {first[0], duplicate[0]} == {"completed", "in_flight"}
    assert len(calls) == 1

    replay = await run("hello")
    assert replay[0] == "completed_replay"
    conflict = await run("different")
    assert conflict[0] == "conflict"

