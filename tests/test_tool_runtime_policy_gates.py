import pytest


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
