import pytest


@pytest.mark.parametrize("tool_name", [
    "desktop_minimize", "desktop_open_url", "desktop_play_pause", "desktop_notify",
    "play_song", "toy_vibrate", "toy_stop", "toy_pattern", "write_toy_file",
    "add_reminder", "update_reminder", "cancel_reminder", "restore_reminder",
    "water_garden", "self_create", "self_update", "self_move", "self_delete",
    "self_restore", "write_track_note", "choose_next_track", "exit_yandere",
    "forget_episodic", "clear_midterm", "device_shutdown", "device_sleep",
])
def test_registered_actions_cannot_become_read_only_fast_paths(tool_name, monkeypatch):
    """Domain metadata must retain action classification even on a remote host."""
    from core import config_loader, tool_dispatcher
    monkeypatch.setattr(config_loader, "get_config", lambda: {"deployment": {"mode": "remote_server"}})
    assert tool_dispatcher.get_tool_effect(tool_name) in {"write", "actuate", "emergency"}
    assert tool_dispatcher.is_side_effect_tool(tool_name) is True
    assert tool_dispatcher.tool_fast_path_risk(tool_name) == "high"


def test_mcp_admission_snapshot_is_narrow_and_fails_offline(monkeypatch):
    """A missing/broken adapter cannot advertise a connected MCP capability."""
    from core import mcp_contract
    monkeypatch.setattr(mcp_contract, "_runtime_reader", None)
    assert mcp_contract.server_runtime("fixture") == {"connected": False, "registered_tools": []}
    snapshot = {"connected": True, "registered_tools": ["fixture_tool"], "secret": "private"}
    mcp_contract.configure_runtime_reader(lambda _: snapshot)
    result = mcp_contract.server_runtime("fixture")
    assert result == {"connected": True, "registered_tools": ["fixture_tool"]}
    result["registered_tools"].clear()
    assert snapshot["registered_tools"] == ["fixture_tool"]
    mcp_contract.configure_runtime_reader(lambda _: 1 / 0)
    assert mcp_contract.server_runtime("fixture") == {"connected": False, "registered_tools": []}


class _SessionState:
    WAITING_CONFIRM = "waiting_confirm"
    status = "idle"


@pytest.mark.asyncio
@pytest.mark.parametrize("tool_name", ["device_shutdown", "device_sleep"])
async def test_device_control_preserves_agent_control_permission(tool_name, monkeypatch, sandbox):
    from core import config_loader, user_relation
    from core.tool_dispatcher import _TOOL_REGISTRY, execute_structured
    from core.self_management import policy as self_policy

    config = {
        "scheduler": {"owner_id": "owner"},
        "deployment": {"mode": "local"},
        "tools": {"device_control": {"enabled": True}},
    }
    monkeypatch.setattr(config_loader, "get_config", lambda: config)
    monkeypatch.setattr(
        user_relation,
        "has_permission",
        lambda user_id, permission: user_id == "authorized-member" and permission == "agent_control",
    )
    monkeypatch.setattr(self_policy, "tool_allowed", lambda *args: True)
    calls = []

    async def mock_device_operation(**_kwargs):
        calls.append(tool_name)
        return "mock device operation"

    monkeypatch.setitem(_TOOL_REGISTRY[tool_name], "func", mock_device_operation)

    denied = await execute_structured(
        tool_name, {}, "owner", "owner", False, _SessionState(),
        origin="user_live", char_id="fixture_char",
    )
    assert denied.status == "tool_failed"
    assert denied.result == "你没有执行此操作的权限哦"
    assert calls == []

    allowed = await execute_structured(
        tool_name, {}, "authorized-member", "authorized-member", False, _SessionState(),
        origin="user_live", char_id="fixture_char",
    )
    assert allowed.status == "tool_executed"
    assert calls == [tool_name]
