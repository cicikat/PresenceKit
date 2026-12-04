"""Devices tool definitions and invocation adapters.

Domain implementations and trusted invocation bindings have one owner.
"""

from core.agent_runtime.models import TaskPrincipal as _TaskPrincipal
from core.agent_runtime import agent_sessions as _agent_sessions
from core.agent_runtime import computer_use as _computer_use
import json as _json
from core import character_name_provider
from core import config_loader
import json
from core.error_handler import log_error
import logging
logger = logging.getLogger("core.tool_dispatcher")
import platform
import subprocess
from types import SimpleNamespace

from core.tools import devices_desktop_hardware_definitions as _desktop_hardware_definitions
from core.tools import devices_remote_session_screen_definitions as _remote_session_screen_definitions

_ACTION_TARGETS: dict[str, str] = {
    "avatar_directive": "desktop",
    "dream_invite": "desktop",
    "media_play_pause": "desktop",
    "minimize_window": "desktop",
    "open_url": "desktop",
    "play_netease": "desktop",
    "show_notify": "desktop",
    "toy_invite": "desktop",
    "show_heart": "device",
}

_agent_session_id = {"type": "string", "maxLength": 32, "description": "持续桌面会话 ID，省略时使用最近的会话。"}


def _computer_use_loop_context(context):
    names = set(context.get("tool_names") or ()) & _computer_use.OWNER_TOOL_NAMES
    if not names:
        return None
    uid, char_id = context.get("uid"), context.get("char_id")
    actor = _TaskPrincipal.reality(uid, char_id) if uid and char_id else None
    return _computer_use.role_prompt(names, actor=actor)


def _computer_use_exposed(uid, char_id, autonomy):
    """Expose desktop task tools only to the live owner on the active reality role."""
    return bool(not autonomy and _computer_use.enabled() and _computer_use.owner_scope(uid, char_id))


def _computer_use_enabled() -> bool:
    return bool(_computer_use.enabled())


def _computer_use_principal_allowed(uid, char_id, autonomy=False):
    return bool(not autonomy and _computer_use.owner_scope(uid, char_id))


async def _device_shutdown(delay_seconds: int = 60) -> str:
    from core.deployment_capabilities import is_remote_server
    if is_remote_server():
        return "disabled_remote_server_local_capability"
    try:
        system = platform.system()
        if system == "Windows":
            subprocess.Popen(["shutdown", "/s", "/t", str(delay_seconds)])
        elif system in ("Linux", "Darwin"):
            subprocess.Popen(["shutdown", "-h", f"+{delay_seconds // 60}"])
        else:
            return f"不支持的系统平台：{system}"
        return f"已设置 {delay_seconds} 秒后关机"
    except Exception as e:
        log_error("tool.device_shutdown", e)
        return "关机命令执行失败"


async def _device_sleep() -> str:
    from core.deployment_capabilities import is_remote_server
    if is_remote_server():
        return "disabled_remote_server_local_capability"
    try:
        system = platform.system()
        if system == "Windows":
            subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
        elif system == "Darwin":
            subprocess.Popen(["pmset", "sleepnow"])
        elif system == "Linux":
            subprocess.Popen(["systemctl", "suspend"])
        else:
            return f"不支持的系统平台：{system}"
        return "设备即将进入睡眠状态"
    except Exception as e:
        log_error("tool.device_sleep", e)
        return "睡眠命令执行失败"


def resolve_action_target(action_type: str) -> str | None:
    """Return the sole transport owner for a registered action, else None."""
    return _ACTION_TARGETS.get(action_type)


def _is_desktop_active() -> bool:
    """优先看 WS 连接，没连接才看文件 mtime fallback（5分钟内）。"""
    from channels import desktop_ws
    if desktop_ws.is_connected():
        return True
    import time
    from core.sandbox import get_paths
    f = get_paths().channel_queue()
    if not f.exists():
        return False
    return (time.time() - f.stat().st_mtime) < 300


async def _push_desktop_action(action: dict) -> str:
    """Deliver an action to its registered owner; retained name is compatibility only.

    Desktop actions retain their existing file fallback. Device actions are
    WS-only: offline, NACK, and timeout are explicit failures and never enter
    the desktop-consumed action queue.
    """
    action_type = action.get("type") if isinstance(action, dict) else None
    target = resolve_action_target(action_type) if isinstance(action_type, str) else None
    if target is None:
        logger.warning("[_push_desktop_action] 未注册 action: type=%r", action_type)
        return "未注册动作，未执行"

    from channels import desktop_ws, device_ws
    transport = desktop_ws if target == "desktop" else device_ws
    if transport.is_connected():
        ok, err = await transport.push_action_and_wait(action, timeout=5.0)
        if ok:
            logger.info("[_push_desktop_action] action=%s target=%s ack=ok", action_type, target)
            return "ok"
        logger.warning("[_push_desktop_action] action=%s target=%s ack_failed=%s", action_type, target, err)
        if target == "device":
            return f"设备动作未执行: {err or 'NACK'}"
    elif target == "device":
        logger.info("[_push_desktop_action] action=%s target=device offline", action_type)
        return "设备端离线，动作未执行"

    from core.deployment_capabilities import is_remote_server
    if is_remote_server():
        return "client_offline" if not transport.is_connected() else "ack_failed"

    # Only desktop-owned actions may use the legacy desktop file queue.
    if not _is_desktop_active():
        return "桌宠端离线，动作未执行"
    try:
        from core.sandbox import get_paths
        _actions_file = get_paths().agent_actions()
        _actions_file.parent.mkdir(parents=True, exist_ok=True)
        queue = []
        if _actions_file.exists():
            queue = _json.loads(_actions_file.read_text(encoding="utf-8"))
        queue.append(action)
        _actions_file.write_text(
            _json.dumps(queue, ensure_ascii=False), encoding="utf-8"
        )
        return "ok"
    except Exception as e:
        return f"写入失败: {e}"


async def _desktop_minimize_wrapper(window: str = "") -> str:
    result = await _push_desktop_action({"type": "minimize_window", "window": window})
    return f"已请求最小化窗口「{window}」" if result == "ok" else result


async def _desktop_open_url_wrapper(url: str = "") -> str:
    result = await _push_desktop_action({"type": "open_url", "url": url})
    return f"已请求打开网址：{url}" if result == "ok" else result


async def _desktop_play_pause_wrapper() -> str:
    result = await _push_desktop_action({"type": "media_play_pause"})
    return "已请求播放/暂停媒体" if result == "ok" else result


async def _desktop_notify_wrapper(title: str = "", message: str = "", *, char_id: str) -> str:
    if not title:
        title = character_name_provider.get_char_name(char_id)
    result = await _push_desktop_action({"type": "show_notify", "title": title, "message": message})
    return f"已发送通知：{message}" if result == "ok" else result


async def _toy_invite_wrapper() -> str:
    """以 desktop 工具正路推送 ToyWindow 邀请。"""
    result = await _push_desktop_action({"type": "toy_invite"})
    return "已邀请进入玩耍模式" if result == "ok" else result


async def _dream_invite_wrapper() -> str:
    """以 desktop 工具正路推送 DreamWindow 邀请。"""
    result = await _push_desktop_action({"type": "dream_invite"})
    return "已邀请进入梦境" if result == "ok" else result


async def _phone_control_start_wrapper(task: str = "", *, user_id: str, char_id: str) -> str:
    """发起一次手机自动化任务：只负责把任务派给手机（写 mobile_queue + behavior），

    真正的截屏/点击循环在设备本地跑，见 admin/routers/phone_control.py 和
    docs/protocols/phone-control-protocol.md（Emerald-mobile 仓库）。dangerous=True，
    执行许可由全局工具开关和当前角色权限决定。
    """
    task = (task or "").strip()
    if not task:
        return "没听清楚要在手机上做什么，没法开始。"

    from channels import registry
    mobile_ch = registry.get("mobile")
    if mobile_ch is None:
        return "手机通道当前不可用，没法操作手机。"

    from uuid import uuid4
    from core.phone_control import task_state

    task_id = uuid4().hex
    task_state.start_task(task_id, user_id, task)
    behavior = {"behavior_id": "phone_control_task", "task_id": task_id, "task": task}
    await mobile_ch.send_with_behavior(
        f"我去帮你操作一下手机：{task}", user_id, behavior, char_id=char_id,
    )
    return f"已经把任务派给手机了：{task}。手机上确认之后就会开始，过程随时能取消，遇到密码/支付页会自动停下来。"


async def _toy_vibrate_wrapper(
    intensity: float = 0.5,
    duration_ms: int = 1000,
    device_index: int | None = None,
) -> str:
    from core.tools.hardware_tools import toy_vibrate
    return await toy_vibrate(
        intensity=intensity,
        duration_ms=duration_ms,
        device_index=device_index,
    )


async def _toy_stop_wrapper(
    device_index: int | None = None,
    job_id: str | None = None,
) -> str:
    from core.tools.hardware_tools import toy_stop
    kwargs = {"device_index": device_index}
    if job_id is not None:
        kwargs["job_id"] = job_id
    return await toy_stop(**kwargs)


async def _toy_pattern_wrapper(
    pattern_name: str = "gentle",
    device_index: int | None = None,
) -> str:
    from core.tools.hardware_tools import toy_pattern
    return await toy_pattern(pattern_name=pattern_name, device_index=device_index)


async def _toy_job_status_wrapper(job_id: str | None = None) -> str:
    from core.tools.hardware_tools import toy_job_status
    return await toy_job_status(job_id=job_id)


async def _peek_screen_content_wrapper() -> str:
    from core.tools.screen_peek import peek_screen_content
    return await peek_screen_content()


async def _computer_use_start(goal: str, *, user_id: str, char_id: str) -> str:
    from core.tool_activity import current_call

    context = current_call() or {}
    request = context.get("request_id") or context.get("event_id") or ""
    result = _computer_use.start(user_id, char_id, goal, request_id=request)
    return _computer_use.role_receipt(result)


async def _computer_use_status(task_id: str = "", *, user_id: str, char_id: str) -> str:
    return _computer_use.role_receipt(_computer_use.task_status(user_id, char_id, task_id))


async def _computer_use_cancel(task_id: str = "", *, user_id: str, char_id: str) -> str:
    return _computer_use.role_receipt(_computer_use.task_status(user_id, char_id, task_id, cancel=True))


async def _agent_session_start(goal: str, *, user_id: str, char_id: str) -> str:
    from core.tool_activity import current_call

    call = current_call() or {}
    request_id = call.get("request_id") or call.get("event_id") or ""
    result = _agent_sessions.start(_TaskPrincipal.reality(user_id, char_id), goal, request_id=request_id)
    return json.dumps(result, ensure_ascii=False)


async def _agent_session_status(session_id: str = "", *, user_id: str, char_id: str) -> str:
    return json.dumps(_agent_sessions.status(_TaskPrincipal.reality(user_id, char_id), session_id))


async def _agent_session_control(action: str, session_id: str = "", instruction: str = "",
                                 *, user_id: str, char_id: str) -> str:
    from core.tool_activity import current_call

    call = current_call() or {}
    result = _agent_sessions.control(
        _TaskPrincipal.reality(user_id, char_id), session_id, action, instruction=instruction,
        request_id=call.get("request_id") or call.get("event_id") or "",
    )
    return json.dumps(result, ensure_ascii=False)


async def _observe_user_screen_wrapper(user_id: str, char_id: str) -> str:
    from core.perception.screen_observation import observe
    return await observe(user_id, char_id)


async def _observe_video_call_camera_wrapper(user_id: str, char_id: str) -> str:
    import json
    from core.video_call import observe_fresh_camera

    return json.dumps(await observe_fresh_camera(user_id, char_id), ensure_ascii=False)


async def _invite_video_call_wrapper(user_id: str, char_id: str) -> str:
    import json
    from core.video_call_invite import invite

    settings = config_loader.get_config().get("tools", {}).get("invite_video_call") or {}
    allowed = settings.get("allowed_char_ids") or [] if isinstance(settings, dict) else []
    if char_id not in allowed:
        return json.dumps({"status": "not_allowed_for_character"})
    return json.dumps(await invite(user_id, char_id), ensure_ascii=False)


async def _invoke_observe_user_screen(call):
    func = call.func
    user_id = call.user_id
    char_id = call.char_id
    is_group = call.is_group
    if is_group:
        raise ValueError("device observation is owner-only")
    result = await func(user_id=user_id, char_id=char_id)

    return result


def _video_call_camera_enabled() -> bool:
    from core.video_call import TOOL_PURPOSE, connection_state
    return bool(connection_state(config_loader.get_config(), TOOL_PURPOSE)["effective"])


def _screen_observation_enabled() -> bool:
    from core.perception.screen_observation import enabled
    return bool(enabled())


def _invite_video_call_exposed(uid, char_id, autonomy) -> bool:
    if char_id is None:
        return True
    settings = (config_loader.get_config() or {}).get("tools", {}).get("invite_video_call") or {}
    allowed = settings.get("allowed_char_ids") or [] if isinstance(settings, dict) else []
    return char_id in allowed


def _owner_hardware_permission(tool_name, tool_args, tool_info, scope, trace):
    from core.tool_runtime.contracts import ToolExecutionOutcome
    owner_id = str((config_loader.get_config() or {}).get("scheduler", {}).get("owner_id") or "")
    if scope.is_group or not owner_id or str(scope.user_id) != owner_id:
        logger.warning(
            "[tool_dispatcher.execute] 拒绝硬件控制: 非 owner 私聊, user_id=%s is_group=%s tool=%s",
            scope.user_id, scope.is_group, tool_name,
        )
        message = "硬件控制只允许 owner 私聊触发"
        trace("failed", message)
        return ToolExecutionOutcome("tool_failed", message)
    return None


def _agent_control_permission(tool_name, tool_args, tool_info, scope, trace):
    from core import user_relation
    from core.tool_runtime.contracts import ToolExecutionOutcome
    if not user_relation.has_permission(scope.user_id, "agent_control"):
        message = "你没有执行此操作的权限哦"
        trace("failed", message)
        return ToolExecutionOutcome("tool_failed", message)
    return None


def _phone_control_pre_invoke(tool_args, scope, allowed_tool_names):
    task = tool_args.get("task") if isinstance(tool_args, dict) else None
    if not isinstance(task, str):
        return None
    is_video_request = (
        any(word in task for word in ("视频通话", "视频电话", "视频聊天", "打视频"))
        and any(word in task for word in ("邀请", "发起", "拨打", "打给", "来电", "打开视频通话"))
    )
    if not is_video_request:
        return None
    from core.tool_runtime.contracts import ToolExecutionOutcome
    if scope.is_group or (allowed_tool_names is not None and "invite_video_call" not in allowed_tool_names):
        return ToolExecutionOutcome("tool_failed", "视频电话只能在已授权的桌面私聊中发起。")
    logger.info("[tool_dispatcher] 将误选的手机自动化视频邀请转到桌面来电工具")
    return {"tool_name": "invite_video_call", "tool_args": {}}


async def _invoke_agent_session_start(call):
    func = call.func
    tool_args = call.tool_args
    user_id = call.user_id
    char_id = call.char_id
    result = await func(user_id=user_id, char_id=char_id, **tool_args)

    return result


_TOOL_REGISTRATION_ORDER = (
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


def register_tools(registry):
    """Register split tool specs in the original compatibility order."""
    api = SimpleNamespace(
        _device_shutdown=_device_shutdown,
        _agent_control_permission=_agent_control_permission,
        _device_sleep=_device_sleep,
        _desktop_minimize_wrapper=_desktop_minimize_wrapper,
        _desktop_open_url_wrapper=_desktop_open_url_wrapper,
        _desktop_play_pause_wrapper=_desktop_play_pause_wrapper,
        _desktop_notify_wrapper=_desktop_notify_wrapper,
        _toy_invite_wrapper=_toy_invite_wrapper,
        _dream_invite_wrapper=_dream_invite_wrapper,
        _phone_control_start_wrapper=_phone_control_start_wrapper,
        _phone_control_pre_invoke=_phone_control_pre_invoke,
        _toy_vibrate_wrapper=_toy_vibrate_wrapper,
        _owner_hardware_permission=_owner_hardware_permission,
        _toy_stop_wrapper=_toy_stop_wrapper,
        _toy_pattern_wrapper=_toy_pattern_wrapper,
        _toy_job_status_wrapper=_toy_job_status_wrapper,
        _agent_session_id=_agent_session_id,
        _agent_session_start=_agent_session_start,
        _agent_session_status=_agent_session_status,
        _agent_session_control=_agent_session_control,
        _computer_use_start=_computer_use_start,
        _computer_use_status=_computer_use_status,
        _computer_use_cancel=_computer_use_cancel,
        _computer_use_enabled=_computer_use_enabled,
        _computer_use_principal_allowed=_computer_use_principal_allowed,
        _computer_use_exposed=_computer_use_exposed,
        _computer_use_loop_context=_computer_use_loop_context,
        _observe_user_screen_wrapper=_observe_user_screen_wrapper,
        _screen_observation_enabled=_screen_observation_enabled,
        _observe_video_call_camera_wrapper=_observe_video_call_camera_wrapper,
        _video_call_camera_enabled=_video_call_camera_enabled,
        _invite_video_call_wrapper=_invite_video_call_wrapper,
        _invite_video_call_exposed=_invite_video_call_exposed,
        _peek_screen_content_wrapper=_peek_screen_content_wrapper,
    )
    definitions = _desktop_hardware_definitions.build_tool_definitions(api)
    definitions.update(_remote_session_screen_definitions.build_tool_definitions(api))
    for name in _TOOL_REGISTRATION_ORDER:
        registry[name] = definitions[name]



async def _invoke_desktop_notify(call):
    return await call.func(char_id=call.char_id, **call.tool_args)


INVOCATION_ADAPTERS = {
    "desktop_notify": _invoke_desktop_notify,
    **dict.fromkeys(('observe_user_screen', 'observe_video_call_camera', 'invite_video_call'), _invoke_observe_user_screen),
    **dict.fromkeys(('agent_session_start', 'agent_session_status', 'agent_session_control', 'computer_use_start', 'computer_use_status', 'computer_use_cancel'), _invoke_agent_session_start),
}


def register_invokers(registry):
    for name, adapter in INVOCATION_ADAPTERS.items():
        registry[name]["invoke"] = adapter
