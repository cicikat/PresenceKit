"""Feature-flag scope registry and the global-default -> character-override
effective resolver (work order 20261207-02).

Scope contract (cross-repo authority: docs/contracts/three-repo/settings-scope-matrix.md):

- ``global`` flags are deployment-wide: channels, credentials-adjacent
  switches, device/system capabilities and the self-management master
  overlay. They are stored once in config.yaml and are *not* overridable
  per character; a character-context save for a global flag is rejected so
  a global save can never masquerade as a character save.
- ``character`` flags are capability/behaviour choices consumed in a
  character context. A character may carry an explicit override stored at
  ``feature_flag_overrides.<char_id>.<flag>`` in config.yaml. An explicit
  ``False`` override is distinct from "not set": deleting the override
  restores inheritance of the global default.
- Resolution order for a character flag: character override ->
  global configured value -> built-in default. Server hard constraints,
  device permissions and external prerequisites are evaluated by the
  existing per-flag ``effective_state`` machinery *after* this resolver;
  this module only decides the configured/effective boolean and its
  source, it never fabricates availability for unconfigured externals.

Only consumers listed in ``CONSUMER_WIRED`` read through this resolver
today. Other character overrides are historical metadata only. Their
values may be inspected or removed, never applied or newly written.
"""
from __future__ import annotations

from typing import Any

from core.gaming.catalog import ACTIVITIES

OVERRIDES_KEY = "feature_flag_overrides"
OVERRIDES_VERSION_KEY = "feature_flag_overrides_version"
OVERRIDES_VERSION = 1

# flag name -> {"scope": "global"|"character",
#               "external_prerequisite": str | None,
#               "note": str}
# Must cover exactly the admin FLAGS allowlist; a contract test asserts
# set(FLAG_SCOPE) == set(admin FLAGS).
FLAG_SCOPE: dict[str, dict[str, Any]] = {
    # --- character scope: capability / behaviour choices -----------------
    "studio_spaces": {"scope": "character", "external_prerequisite": None, "note": "角色共创空间工具闸门"},
    "self_wakeup": {"scope": "character", "external_prerequisite": None, "note": "角色自唤醒 Pin"},
    "long_term_commitments": {"scope": "character", "external_prerequisite": None, "note": "长期承诺与未完事项"},
    "goal_loop": {"scope": "character", "external_prerequisite": None, "note": "目标闭环纪律"},
    "tool_preflight": {"scope": "character", "external_prerequisite": None, "note": "工具执行前置检查"},
    "session_working_memory": {"scope": "character", "external_prerequisite": None, "note": "会话工作记忆召回协调"},
    "session_working_memory_anchor": {"scope": "character", "external_prerequisite": None, "note": "历史话题摘录"},
    "prompt_speaker_boundary": {"scope": "character", "external_prerequisite": None, "note": "说话人边界提示层"},
    "affective_engine": {"scope": "character", "external_prerequisite": None, "note": "情绪与认知重评（按角色回合运行）"},
    "web_autosearch": {"scope": "character", "external_prerequisite": "联网搜索服务", "note": "自主联网搜索"},
    "image_gen": {"scope": "character", "external_prerequisite": "生图模型连接", "note": "角色生图"},
    "vision": {"scope": "character", "external_prerequisite": "视觉模型连接", "note": "图片识别"},
    "thinking": {"scope": "character", "external_prerequisite": "支持思考的模型 preset", "note": "内部思考链"},
    "private_exchange": {"scope": "character", "external_prerequisite": None, "note": "角色私下往来"},
    "coplay": {"scope": "character", "external_prerequisite": "陪玩部署", "note": "陪玩"},
    "agent_tasks": {"scope": "character", "external_prerequisite": "本地执行环境（remote_server 禁用）", "note": "后台 Agent 任务"},
    "memory_consolidation": {"scope": "character", "external_prerequisite": None, "note": "夜间记忆整理"},
    "memory_incremental_digest": {"scope": "character", "external_prerequisite": None, "note": "增量对话摘要"},
    "memory_rumination": {"scope": "character", "external_prerequisite": None, "note": "夜间反刍"},
    "memory_rumination_self_wake": {"scope": "character", "external_prerequisite": None, "note": "反刍温和自唤醒"},
    "episodic_two_hop": {"scope": "character", "external_prerequisite": None, "note": "情景记忆二跳召回"},
    "dream_impression_recall": {"scope": "character", "external_prerequisite": None, "note": "出梦印象召回"},
    "anti_collapse": {"scope": "character", "external_prerequisite": None, "note": "输出防坍缩"},
    "performance_mapping": {"scope": "character", "external_prerequisite": None, "note": "表演标注映射"},
    "action_trace": {"scope": "character", "external_prerequisite": None, "note": "行为痕迹记录"},
    "character_doc_retain_raw": {"scope": "character", "external_prerequisite": None, "note": "角色文档库保留原始上传"},
    "pseudo_stream": {"scope": "character", "external_prerequisite": None, "note": "伪流式回放"},
    "qzone": {"scope": "character", "external_prerequisite": "QQ 通道与凭据", "note": "QQ 空间互动"},
    **{key: {"scope": "character", "external_prerequisite": game.label + "部署", "note": game.label}
       for key, game in ACTIVITIES.items()},
    "music_autonomy": {"scope": "character", "external_prerequisite": "听歌账本/播放器", "note": "听歌主动性"},
    "event_edge_proposer": {"scope": "character", "external_prerequisite": None, "note": "Memory Event 候选边（实验）"},
    "task_routing_async_hint": {"scope": "character", "external_prerequisite": "intent 类别小模型路由", "note": "话题判断异步提示（枚举型行为，默认关有意为之）"},
    "video_call_frame_diff": {"scope": "character", "external_prerequisite": "视频通话与视觉连接", "note": "视频通话帧差分"},
    # --- global scope: deployment / channel / device / credentials -------
    "screen_observation": {"scope": "global", "external_prerequisite": "设备本地授权", "note": "按需截图（设备能力）"},
    "computer_use": {"scope": "global", "external_prerequisite": "桌面本机授权", "note": "Windows Computer Use（设备能力）"},
    "device_file_agent": {"scope": "global", "external_prerequisite": "桌面授权目录", "note": "本地文件 Agent（设备能力）"},
    "sandbox": {"scope": "global", "external_prerequisite": "sandbox.provider/endpoint 配置", "note": "云沙盒子代理"},
    "unified_owner_auth": {"scope": "global", "external_prerequisite": None, "note": "单人统一鉴权（部署级安全策略）"},
    "ime_ingest": {"scope": "global", "external_prerequisite": "输入法回传", "note": "IME 草稿接收（设备管线）"},
    "ime_awareness": {"scope": "global", "external_prerequisite": "ime_judge 模型路由", "note": "IME 活动理解"},
    "qq": {"scope": "global", "external_prerequisite": "OneBot 连接", "note": "QQ 通道"},
    "qq_group": {"scope": "global", "external_prerequisite": "QQ 通道", "note": "QQ 群聊回复"},
    "qq_other_users": {"scope": "global", "external_prerequisite": "QQ 通道", "note": "QQ 其他用户私聊"},
    "wechat": {"scope": "global", "external_prerequisite": "微信绑定与凭据", "note": "个人微信通道"},
    "mail": {"scope": "global", "external_prerequisite": "邮件账号配置", "note": "邮件通道"},
    "visual_perception": {"scope": "global", "external_prerequisite": "视觉模型连接", "note": "视觉感知管线"},
    "spend": {"scope": "global", "external_prerequisite": None, "note": "支出意向（冻结）"},
    "self_management": {"scope": "global", "external_prerequisite": None, "note": "Self Capability overlay 总闸（关=恢复全局默认）"},
    "mcp_servers": {"scope": "global", "external_prerequisite": "MCP 服务配置", "note": "MCP 外部工具（共享连接与凭据）"},
    "fs_access": {"scope": "global", "external_prerequisite": None, "note": "文件只读访问总闸"},
    "fs_backend_read": {"scope": "global", "external_prerequisite": None, "note": "后端只读（部署安全策略）"},
    "fs_external_read": {"scope": "global", "external_prerequisite": None, "note": "本机外部文件只读（部署安全策略，remote 禁用）"},
    "workspace_access": {"scope": "global", "external_prerequisite": None, "note": "Workspace 文件能力"},
    "voice_character": {"scope": "global", "note": "角色留下心情"},
    "voice_stance": {"scope": "global", "note": "短期立场与表达选择"},
    "voice_preference": {"scope": "global", "note": "按用户心情调整语气示例排序"},
    "voice_master": {"scope": "global", "note": "日常对话总开关"},
    "voice_history": {"scope": "global", "note": "隔离角色示例"},
    "voice_judge": {"scope": "global", "note": "判断模型"},
    "speech_analysis": {"scope": "global", "external_prerequisite": "STT 配置", "note": "语音声学分析管线"},
    "music_analysis": {"scope": "global", "external_prerequisite": "受控可读音频", "note": "音乐声音分析管线"},
    "music_control": {"scope": "global", "external_prerequisite": "自有播放器", "note": "共同听歌控制"},
    "embodiment_heart": {"scope": "global", "external_prerequisite": "已连接硬件设备", "note": "具身硬件爱心动作（设备能力）"},
    "hds_local": {"scope": "global", "external_prerequisite": "HDS 本地服务", "note": "本地心率接收（设备能力）"},
    "life_records": {"scope": "global", "external_prerequisite": "手机本机收集", "note": "生活记录同步管线"},
    "stt_presets": {"scope": "global", "external_prerequisite": "云端 STT 预设与凭据", "note": "云端语音识别"},
    "mobile_realtime": {"scope": "global", "external_prerequisite": None, "note": "手机前台实时 WS（通道管线）"},
    "desktop_channel": {"scope": "global", "external_prerequisite": None, "note": "电脑前端通道"},
    "mobile_channel": {"scope": "global", "external_prerequisite": None, "note": "手机前端通道"},
    "logging_console_quiet": {"scope": "global", "external_prerequisite": None, "note": "控制台日志模式（保存后需重启）"},
    "notify": {"scope": "global", "external_prerequisite": "QQ 通道", "note": "启动上线通知"},
}

# Character flags whose runtime consumers resolve through this module today.
CONSUMER_WIRED: frozenset[str] = frozenset({"studio_spaces", "self_wakeup", "goal_loop", "long_term_commitments",
                                               "session_working_memory", "session_working_memory_anchor"})


def flag_scope(name: str) -> str:
    info = FLAG_SCOPE.get(name)
    return str(info["scope"]) if info else "global"


def character_override(cfg: dict | None, char_id: str | None, name: str) -> bool | None:
    """Return the explicit character override, or None when inheriting."""
    if not cfg or not char_id:
        return None
    per_char = cfg.get(OVERRIDES_KEY)
    if not isinstance(per_char, dict):
        return None
    entry = per_char.get(str(char_id))
    if not isinstance(entry, dict) or name not in entry:
        return None
    value = entry.get(name)
    return bool(value) if isinstance(value, bool) else None


def resolve_flag(
    cfg: dict | None,
    name: str,
    *,
    global_enabled: bool,
    char_id: str | None = None,
) -> dict[str, Any]:
    """Resolve one flag for an optional character context.

    ``global_enabled`` is the caller-computed global configured value
    (global config value, falling back to the built-in default); the
    caller also reports whether that value was explicit in config via
    ``source`` refinement below.
    """
    override = character_override(cfg, char_id, name) if flag_scope(name) == "character" else None
    if override is not None and name in CONSUMER_WIRED:
        return {
            "effective_enabled": override,
            "source": "character_override",
            "override_value": override,
            "configured_value": global_enabled,
        }
    return {
        "effective_enabled": bool(global_enabled),
        "source": "global_default" if char_id else "global",
        "override_value": override,
        "configured_value": global_enabled,
    }


def flag_enabled_for_character(
    cfg: dict | None,
    name: str,
    *,
    global_enabled: bool,
    char_id: str | None,
) -> bool:
    """Boolean convenience wrapper used by wired runtime consumers."""
    return bool(resolve_flag(cfg, name, global_enabled=global_enabled, char_id=char_id)["effective_enabled"])
