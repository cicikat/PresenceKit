"""Desktop and hardware tool schemas, separated from the compatibility facade."""


def build_tool_definitions(api):
    """Build tool specs using callbacks from the compatibility facade."""
    registry = {}
    _device_shutdown = api._device_shutdown
    _agent_control_permission = api._agent_control_permission
    _device_sleep = api._device_sleep
    _desktop_minimize_wrapper = api._desktop_minimize_wrapper
    _desktop_open_url_wrapper = api._desktop_open_url_wrapper
    _desktop_play_pause_wrapper = api._desktop_play_pause_wrapper
    _desktop_notify_wrapper = api._desktop_notify_wrapper
    _toy_invite_wrapper = api._toy_invite_wrapper
    _dream_invite_wrapper = api._dream_invite_wrapper
    _phone_control_start_wrapper = api._phone_control_start_wrapper
    _phone_control_pre_invoke = api._phone_control_pre_invoke
    _toy_vibrate_wrapper = api._toy_vibrate_wrapper
    _owner_hardware_permission = api._owner_hardware_permission
    _toy_stop_wrapper = api._toy_stop_wrapper
    _toy_pattern_wrapper = api._toy_pattern_wrapper
    _toy_job_status_wrapper = api._toy_job_status_wrapper

    registry["device_shutdown"] = {
        "func": _device_shutdown,
        "config_group": "device_control",
        "description": "请求关闭用户的电脑。仅在用户明确要求关机时调用；执行前仍会要求确认。",
        "dangerous": True,
        "permission_check": _agent_control_permission,
        "category": "system",
        "parameters": {
            "type": "object",
            "properties": {
                "delay_seconds": {
                    "type": "integer",
                    "description": "确认后等待多少秒再关机；省略时使用系统默认延迟。",
                },
            },
            "required": [],
        },
    }

    registry["device_sleep"] = {
        "func": _device_sleep,
        "config_group": "device_control",
        "description": "请求让用户电脑进入睡眠或休眠。仅在用户明确要求时调用；执行前仍会要求确认。",
        "dangerous": True,
        "permission_check": _agent_control_permission,
        "category": "system",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    }

    registry["desktop_minimize"] = {
        "func": _desktop_minimize_wrapper,
        "description": "最小化用户指定的桌面窗口。仅在用户明确要求最小化该窗口时调用；不要因主观判断自行操作。",
        "dangerous": False,
        "category": "desktop",
        "parameters": {
            "type": "object",
            "properties": {
                "window": {
                    "type": "string",
                    "description": "用于匹配目标窗口标题的关键词，例如“Steam”“游戏”或“视频”。",
                },
            },
            "required": ["window"],
        },
        "examples": ["最小化微信", "关掉这个窗口"],
        "keywords": ["最小化", "关掉窗口"],
        "trace_args": ["window"],
    }

    registry["desktop_open_url"] = {
        "func": _desktop_open_url_wrapper,
        "description": "在用户电脑上打开一个已知网址。用户明确要求打开链接或确认要访问某个页面时调用。",
        "dangerous": False,
        "category": "desktop",
        "parameters": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "要打开的完整 http 或 https URL，例如 https://example.com。",
                },
            },
            "required": ["url"],
        },
        "examples": ["打开bilibili", "帮我开一下知乎"],
        "keywords": ["打开", "开一下"],
        "trace_args": ["url"],
    }

    registry["desktop_play_pause"] = {
        "func": _desktop_play_pause_wrapper,
        "description": "切换用户电脑当前媒体的播放或暂停状态。仅在用户明确要求播放、继续或暂停时调用。",
        "dangerous": False,
        "category": "desktop",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
        },
        "examples": ["暂停音乐", "继续播放", "暂停一下"],
        "keywords": ["暂停音乐", "继续播放", "暂停一下"],
    }

    registry["desktop_notify"] = {
        "func": _desktop_notify_wrapper,
        "description": "向用户设备发送一条系统通知。用户要求弹出通知，或已有明确且必要的提醒内容时调用。",
        "dangerous": False,
        "category": "desktop",
        "parameters": {
            "type": "object",
            "properties": {
                "title": {
                    "type": "string",
                    "description": "通知的简短标题；省略时由客户端使用默认标题。",
                },
                "message": {
                    "type": "string",
                    "description": "要显示给用户的通知正文。",
                },
            },
            "required": ["message"],
        },
        "examples": ["发个通知", "弹个提醒"],
        "keywords": ["发通知", "弹提醒"],
    }

    registry["toy_invite"] = {
        "func": _toy_invite_wrapper,
        "description": "邀请用户进入玩耍模式，向桌面客户端推送 UI 动作打开 ToyWindow。用户明确请求"
                       "一起玩/开玩耍模式，或{char}在对话中明确表达「想和你玩玩具/一起玩/给你点小奖励」"
                       "等当下、第一人称、主动邀请语义时调用；不要因只是提到玩具/奖励话题就自行触发。",
        "dangerous": False,
        "category": "desktop",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
        },
        "examples": ["想和你一起玩玩具", "给你点小奖励，打开玩耍模式"],
        "keywords": ["一起玩", "玩耍模式", "给你奖励"],
    }

    registry["dream_invite"] = {
        "func": _dream_invite_wrapper,
        "description": "邀请用户进入梦境，向桌面客户端推送邀请动作。用户明确请求一起入梦，或{char}"
                       "在对话中明确表达「一起去梦里/想和你做梦/来梦里找我」等直接邀请语义时调用；"
                       "不要因只是聊到梦境话题就自行触发。",
        "dangerous": False,
        "category": "desktop",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
        },
        "examples": ["一起去梦里吧", "今晚来梦里找我"],
        "keywords": ["一起做梦", "梦里找你", "入梦邀请"],
    }

    registry["phone_control_start"] = {
        "func": _phone_control_start_wrapper,
        "pre_invoke": _phone_control_pre_invoke,
        "description": (
            "在用户手机上发起一次多步自动化操作任务，比如帮忙导航外卖/购物 App 到支付确认页、"
            "或操作某个没有开放 API 的第三方 App（比如玩具官方 App）。仅在用户明确要求时调用。"
            "使用当前角色的工具权限；用户可在权限设置中手动关闭。设备连接和实际任务参数必须可用。"
        ),
        "dangerous": True,
        "category": "phone_control",
        "parameters": {
            "type": "object",
            "properties": {
                "task": {
                    "type": "string",
                    "description": "要在手机上完成的具体任务，例如「打开美团把购物车里的奶茶下单到支付确认页」。",
                },
            },
            "required": ["task"],
        },
        "examples": ["帮我在美团上点杯奶茶", "帮我操作一下那个玩具App", "帮我把购物车结算到支付页就行"],
        "keywords": ["帮我点", "帮我操作手机", "自动下单", "帮我买", "帮我点外卖"],
        "trace_args": ["task"],
    }

    registry["toy_vibrate"] = {
        "func": _toy_vibrate_wrapper,
        "requires_intiface_opt_in": True,
        "owner_only_hardware": True,
        "permission_check": _owner_hardware_permission,
        "disabled_message": "Intiface 硬件能力当前处于冻结状态，需要显式 opt-in",
        "description": "登记并异步启动 Intiface 振动任务。仅在用户明确同意振动并给出或接受强度、时长时调用；返回受理状态，不代表动作已完成。",
        "dangerous": False,
        "category": "desktop",
        "parameters": {
            "type": "object",
            "properties": {
                "intensity": {"type": "number", "description": "振动强度，范围为 0.0 到 1.0。"},
                "duration_ms": {"type": "integer", "description": "振动持续毫秒数，最大为 900000（15 分钟）。"},
                "device_index": {"type": "integer", "description": "可选的已连接设备索引。"},
            },
            "required": [],
        },
        "examples": ["让玩具轻轻振动一下", "让连接的设备振动一秒"],
        "keywords": ["玩具振动", "设备振动"],
    }

    registry["toy_stop"] = {
        "func": _toy_stop_wrapper,
        "requires_intiface_opt_in": True,
        "owner_only_hardware": True,
        "permission_check": _owner_hardware_permission,
        "disabled_message": "Intiface 硬件能力当前处于冻结状态，需要显式 opt-in",
        "description": "立即停止已连接的 Intiface 振动设备。用户要求停止时优先调用。",
        "dangerous": False,
        "category": "desktop",
        "parameters": {
            "type": "object",
            "properties": {
                "device_index": {"type": "integer", "description": "可选的已连接设备索引；省略时停止默认设备。"},
                "job_id": {"type": "string", "description": "可选的硬件任务 ID；提供时只停止该任务。"},
            },
            "required": [],
        },
        "examples": ["停止玩具", "让设备停下"],
        "keywords": ["停止玩具", "设备停下"],
    }

    registry["toy_pattern"] = {
        "func": _toy_pattern_wrapper,
        "requires_intiface_opt_in": True,
        "owner_only_hardware": True,
        "permission_check": _owner_hardware_permission,
        "disabled_message": "Intiface 硬件能力当前处于冻结状态，需要显式 opt-in",
        "description": "登记并异步启动 Intiface 预设振动模式。仅在用户明确同意并指定或接受模式时调用；返回受理状态，不代表模式已完成。",
        "dangerous": False,
        "category": "desktop",
        "parameters": {
            "type": "object",
            "properties": {
                "pattern_name": {
                    "type": "string",
                    "enum": ["gentle", "pulse", "wave", "long"],
                    "description": "预设模式：gentle（轻柔）、pulse（脉冲）、wave（波浪）或 long（长振）。",
                },
                "device_index": {"type": "integer", "description": "可选的已连接设备索引。"},
            },
            "required": [],
        },
        "examples": ["让玩具用波浪模式振动", "让设备执行轻柔模式"],
        "keywords": ["玩具模式", "波浪振动"],
        "trace_args": ["pattern_name"],
    }

    registry["toy_job_status"] = {
        "func": _toy_job_status_wrapper,
        "requires_intiface_opt_in": True,
        "owner_only_hardware": True,
        "permission_check": _owner_hardware_permission,
        "disabled_message": "Intiface 硬件能力当前处于冻结状态，需要显式 opt-in",
        "description": "查询当前硬件动作任务的系统状态和剩余时间。只读，不会启动、重放或停止设备动作。",
        "dangerous": False,
        "category": "info",
        "effect": "read",
        "parameters": {
            "type": "object",
            "properties": {
                "job_id": {"type": "string", "description": "可选的硬件任务 ID；省略时查询所有进行中的任务。"},
            },
            "required": [],
        },
        "examples": ["刚才的硬件动作还剩多久", "查询玩具任务状态"],
        "keywords": ["硬件任务状态", "还剩多久", "玩具状态"],
        "trace_args": ["job_id"],
    }
    return registry
