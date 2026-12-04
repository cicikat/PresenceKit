import pytest

from core.tools import devices_definitions


_EXPECTED_TOOL_ORDER = (
    "device_shutdown",
    "device_sleep",
    "desktop_minimize",
    "desktop_open_url",
    "desktop_play_pause",
    "desktop_notify",
    "toy_invite",
    "dream_invite",
    "agent_session_start",
    "agent_session_status",
    "agent_session_control",
    "computer_use_start",
    "computer_use_status",
    "computer_use_cancel",
    "phone_control_start",
    "observe_user_screen",
    "observe_video_call_camera",
    "invite_video_call",
    "peek_screen_content",
    "toy_vibrate",
    "toy_stop",
    "toy_pattern",
    "toy_job_status",
)


def test_register_tools_keeps_existing_tool_order():
    registry = {}

    devices_definitions.register_tools(registry)

    assert tuple(registry) == _EXPECTED_TOOL_ORDER


@pytest.mark.asyncio
async def test_registered_desktop_wrapper_uses_facade_monkeypatch(monkeypatch):
    registry = {}
    devices_definitions.register_tools(registry)
    calls = []

    async def fake_push(action):
        calls.append(action)
        return "ok"

    monkeypatch.setattr(devices_definitions, "_push_desktop_action", fake_push)

    result = await registry["desktop_open_url"]["func"](url="https://example.com")

    assert result == "已请求打开网址：https://example.com"
    assert calls == [{"type": "open_url", "url": "https://example.com"}]
