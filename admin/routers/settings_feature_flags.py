"""Allowlisted runtime feature flags for the admin panel.

Only boolean switches with an implemented config consumer are exposed. Secrets and
deployment paths deliberately stay out of this generic endpoint.
"""
from pathlib import Path

from admin import editor_binding as editor
from fastapi import APIRouter, Depends, Request, Response, HTTPException
from pydantic import BaseModel, StrictBool, conint

from core.gaming.catalog import ACTIVITIES
from admin.auth import require_scopes
from admin.config_control import read_config_file, write_config_file, reload_after_write, applying_saved_config
from core.config_loader import get_config

router = APIRouter()
CONFIG_FILE: Path | None = None

FLAGS = {
    "affective_engine": ("affective_engine", "enabled", "事件驱动的混合情绪与认知重评"),
    "screen_observation": ("screen_observation", "enabled", "角色按需截图（电脑与手机）"),
    "computer_use": ("computer_use", "enabled", "Windows Computer Use"),
    "device_file_agent": ("device_file_agent", "enabled", "本地文件 Agent"),
    "sandbox": ("sandbox", "enabled", "云沙盒子代理（第三层）"),
    "self_wakeup": ("self_wakeup", "enabled", "角色自唤醒 Pin（自己给自己定闹钟）"),
    "studio_spaces": ("studio_spaces", "enabled", "创作空间（角色共创画布、便签与空间文件）"),
    "unified_owner_auth": ("admin", "unified_owner_auth", "单人统一鉴权（所有者 token 等价）"),
    "ime_ingest": ("ime_ingest", "enabled", "IME 草稿与编辑事件接收"),
    "ime_awareness": ("ime_awareness", "enabled", "IME 活动理解与主动关心"),
    "qq":   ("qq",   "enabled", "QQ 通道"),
    "qq_group": ("qq", "group_enabled", "QQ 群聊回复"),
    "qq_other_users": ("qq", "allow_other_users", "QQ 其他用户私聊回复"),
    "wechat": ("wechat", "enabled", "个人微信通道"),
    "mail": ("mail", "enabled", "邮件通道"),
    "visual_perception": ("visual_perception", "enabled", "视觉感知"),
    "spend": ("spend", "enabled", "支出意向"),
    "action_trace": ("action_trace", "enabled", "行为痕迹"),
    "self_management": ("self_management", "enabled", "Self Capability overlay（关=恢复全局默认，不是关能力）"),
    "mcp_servers": ("mcp_servers", "enabled", "MCP 外部工具"),
    "fs_access": ("fs_access", "enabled", "文件只读访问"),
    "workspace_access": ("workspace_access", "enabled", "Workspace 文件能力"),
    "anti_collapse": ("anti_collapse", "enabled", "输出防坍缩"),
    "coplay": ("coplay", "enabled", "陪玩部署"),
    "web_autosearch": ("web_autosearch", "enabled", "自主联网搜索"),
    "performance_mapping": ("performance_mapping", "enabled", "表演标注映射"),
    "private_exchange": ("private_exchange", "enabled", "角色私下往来"),
    "event_edge_proposer": ("event_edge_proposer", "enabled", "Memory Event 候选关联边"),
    "session_working_memory": ("session_working_memory", "enabled", "会话工作记忆（多通道召回协调）"),
    "tool_preflight": ("tool_preflight", "enabled", "工具执行 Preflight（前置检查与写后验证）"),
    "long_term_commitments": ("long_term_commitments", "enabled", "长期承诺与未完事项"),
    "goal_loop": ("goal_loop", "enabled", "目标闭环（Goal 生命周期与 Pin 关联纪律）"),
    "task_routing_async_hint": ("task_routing", "async_transition_hint", "话题判断异步小模型提示（默认关；开=模糊轮次后台请 intent 类别判断，不阻塞回复）"),
    "prompt_speaker_boundary": ("prompt_assembly", "speaker_boundary_layer", "说话人边界提示层（本轮含引用/转述时注入）"),
    "voice_judge": ("chat_voice", "judge", "日常对话判断（需配置 voice_judge）"),
    "voice_character": ("chat_voice", "character", "角色留下心情"),
    "voice_stance": ("chat_voice", "stance", "短期立场与表达选择"),
    "voice_preference": ("chat_voice", "preference", "按用户心情调整语气示例排序"),
    "voice_master": ("chat_voice", "enabled", "日常对话与留下心情（总开关）"),
    "voice_history": ("chat_voice", "history", "日常对话 · 隔离语气资料"),
    "speech_analysis": ("audio_music", "speech_analysis", "语音声学分析"),
    "music_analysis": ("audio_music", "music_analysis", "音乐声音分析"),
    "music_control": ("audio_music", "music_control", "共同听歌控制"),
    "music_autonomy": ("audio_music", "music_autonomy", "听歌主动性"),
    "video_call_frame_diff": ("video_call_frame_diff", "enabled", "视频通话帧差分（首帧全量、后续只描述变化）"),
    "memory_consolidation": ("memory_consolidation", "enabled", "夜间记忆整理（记忆档案整合）"),
    "memory_incremental_digest": ("memory_consolidation", "incremental_digest_enabled", "增量对话摘要"),
    "memory_rumination": ("memory_consolidation", "rumination_enabled", "夜间反刍记忆联想"),
    "memory_rumination_self_wake": ("memory_consolidation", "rumination_self_wake_enabled", "反刍温和自唤醒"),
    "agent_tasks": ("agent_tasks", "enabled", "后台 Agent 编码/检查任务"),
    "fs_backend_read": ("fs_access", "backend_read", "后端代码/配置/日志只读"),
    "fs_external_read": ("fs_access", "external_read", "本机外部普通文件只读"),
    "pseudo_stream": ("pseudo_stream", "enabled", "伪流式打字机回放（群聊/梦境/陪玩）"),
    "episodic_two_hop": ("episodic", "two_hop_enabled", "情景记忆二跳关联召回"),
    "session_working_memory_anchor": ("session_working_memory", "anchor_enabled", "历史话题摘录"),
    "embodiment_heart": ("embodiment.heart", "enabled", "回复爱意探针与设备画爱心"),
    "character_doc_retain_raw": ("character_document_library", "retain_raw_uploads", "角色文档库保留原始上传文件"),
    "dream_impression_recall": ("dream.impression", "recall_enabled", "出梦后印象话题召回"),
    "qzone": ("qzone", "enabled", "QQ 空间说说与互动"),
    **{key: (key, "enabled", game.label) for key, game in ACTIVITIES.items()},
    "hds_local": ("hds_local", "enabled", "HDS 本地实时心率接收"),
    "life_records": ("life_records", "enabled", "生活记录同步"),
    "image_gen": ("image_gen", "enabled", "角色生图（generate_image）"),
    "vision": ("vision", "enabled", "图片识别（Vision）"),
    "stt_presets": ("stt_presets", "enabled", "云端语音识别（STT）"),
    "mobile_realtime": ("mobile_realtime", "enabled", "手机前台实时 WS 连接"),
    "desktop_channel": ("client_channels", "desktop", "电脑前端通道"),
    "mobile_channel": ("client_channels", "mobile", "手机前端通道"),
    "logging_console_quiet": ("logging", "console_quiet", "控制台精简日志模式"),
    "notify": ("notify", "enabled", "启动上线 QQ 通知"),
    "thinking": ("thinking", "enabled", "内部思考链（原生思考/前置独白）"),
}
_DEFAULT_ENABLED_FLAGS = frozenset({
    "self_management", "affective_engine", "unified_owner_auth", "self_wakeup",
    "session_working_memory", "session_working_memory_anchor", "tool_preflight",
    "goal_loop", "prompt_speaker_boundary", "studio_spaces",
    "memory_incremental_digest", "fs_backend_read", "pseudo_stream",
    "dream_impression_recall", "mobile_realtime", "logging_console_quiet",
})
_EXPERIMENTAL_FLAGS = frozenset({"event_edge_proposer"})
_FROZEN_FLAGS = frozenset({"spend"})
_RESTART_REQUIRED_FLAGS = frozenset({"logging_console_quiet"})


def _read_flag_section(cfg: dict, section: str) -> dict:
    current = cfg
    for part in section.split("."):
        current = current.get(part) if isinstance(current, dict) else None
        if not isinstance(current, dict):
            return {}
    return current


def _write_flag_section(full_cfg: dict, section: str) -> dict:
    current = full_cfg
    for part in section.split("."):
        nxt = current.get(part)
        if not isinstance(nxt, dict):
            nxt = {}
            current[part] = nxt
        current = nxt
    return current


class FeatureFlagsUpdate(BaseModel):
    flags: dict[str, bool] = {}
    # Work order 02: explicit character binding. When char_id is present the
    # update writes *character overrides only* (character-scope flags);
    # global-scope flags are rejected so a global save cannot masquerade
    # as a character save. clear_overrides removes overrides (restore
    # inheritance) for the named flags of that character.
    char_id: str | None = None
    clear_overrides: list[str] = []


def _validate_char_id(char_id: str) -> str:
    """Validate an explicitly bound character id; never fall back silently."""
    from core.asset_registry import get_registry
    from core.data_paths import CharacterIdError, safe_character_id

    try:
        cid = safe_character_id(char_id)
        get_registry().resolve(cid, "character")
    except (CharacterIdError, ValueError):
        raise HTTPException(status_code=422, detail=f"unknown character id: {char_id!r}")
    return cid


class EventContextObserverUpdate(BaseModel):
    mode: str


def _flag_revision(cfg, cid):
    from core.feature_flag_scope import OVERRIDES_KEY
    from core.owner_config import configured_owner_id
    values = {name: _read_flag_section(cfg, section).get(key) for name, (section, key, _) in FLAGS.items()}
    overrides = cfg.get(OVERRIDES_KEY)
    entry = overrides.get(cid) if cid and isinstance(overrides, dict) else None
    return editor.revision("flags", configured_owner_id(), cid, [values, entry])


@router.get("/settings/feature-flags", summary="读取功能开关白名单")
async def get_feature_flags(char_id: str | None = None, auth=Depends(require_scopes("admin")),
                            response: Response = None):
    from core.feature_flag_scope import FLAG_SCOPE, CONSUMER_WIRED, resolve_flag
    from core.client_channels import enabled as channel_enabled

    cfg = get_config()
    context_char = _validate_char_id(char_id) if char_id else None
    flags = {}
    for name, (section, key, label) in FLAGS.items():
        section_cfg = _read_flag_section(cfg, section)
        enabled = (channel_enabled(key, config=cfg) if section == "client_channels"
                   else bool(section_cfg.get(key, name in _DEFAULT_ENABLED_FLAGS)))
        resolution = resolve_flag(cfg, name, global_enabled=enabled, char_id=context_char)
        if context_char is not None:
            # In a character context the switch shows the value that the
            # resolver yields for that character; the global configured
            # value stays visible as configured_value.
            enabled = bool(resolution["effective_enabled"])
        restart_req = name in _RESTART_REQUIRED_FLAGS
        item = {
            "experimental": name in _EXPERIMENTAL_FLAGS,
            "frozen": name in _FROZEN_FLAGS,
            "enabled": enabled,
            "desired_enabled": enabled,
            "label": label,
            "apply_mode": "restart_required" if restart_req else "hot_reload",
            "restart_required": restart_req,
            # Work order 02 scope contract (docs/contracts/three-repo/settings-scope-matrix.md)
            "scope": FLAG_SCOPE.get(name, {}).get("scope", "global"),
            "external_prerequisite": FLAG_SCOPE.get(name, {}).get("external_prerequisite"),
            "consumer_wired": name in CONSUMER_WIRED,
            "configured_value": resolution["configured_value"],
            "override_value": resolution["override_value"],
            "source": resolution["source"],
        }
        if name == "affective_engine":
            item["effective_state"] = "enabled" if enabled else "expression-only"
            item["description"] = "默认开启；发送后评价真实用户对话，每回合最多一次、8秒总预算。关闭即回到仅明确表达余韵；既有事件保留但不参与心理提示。"
        elif name == "qq":
            from core.qq_service import operational_state
            item.update(operational_state())
            item["description"] = "默认关闭；保存后热启停，standalone 模式阻止连接。connected 只表示 OneBot 已连接。"
        elif name in {"qq_group", "qq_other_users"}:
            item["effective_state"] = (
                "disabled" if not enabled else "standalone-blocked" if cfg.get("standalone_mode", False)
                else "qq-disabled" if not cfg.get("qq", {}).get("enabled", False) else "enabled"
            )
            item["description"] = "默认关闭；逐消息热生效，关闭后不处理对应输入；开启不代表多用户状态已完全隔离。"
        elif name == "wechat":
            from core.wechat_service import operational_state
            item["effective_state"] = operational_state(enabled=enabled)["effective_state"]
            item["description"] = "默认关闭；需绑定 owner 和连接凭据，关闭即停止微信收发；详见运行配置"
        elif name == "device_file_agent":
            from core.agent_runtime.device_file_agent import snapshot
            device_status = snapshot()
            item["effective_state"] = ("disabled" if not enabled else "ready"
                                       if device_status["devices_online"] else "no-active-device")
            item["description"] = "默认关闭。开启后仍需在桌面授权文件或目录。关闭会停止发放命令，恢复普通聊天。"
        elif name == "sandbox":
            from core.agent_runtime.sandbox_contracts import sandbox_config_snapshot
            snap = sandbox_config_snapshot()
            item["effective_state"] = (
                "disabled" if not enabled else "ready" if snap["configured"] else "enabled-not-configured"
            )
            item["description"] = "默认关闭；开启后还需配置 sandbox.provider/endpoint 才能派活，未配置时 fail-closed。关闭即隐藏沙盒工具并停止新任务，回到纯伴侣态。"
        elif name == "unified_owner_auth":
            item["effective_state"] = "enabled" if enabled else "strict-scopes"
            item["description"] = "默认开启（单人部署）：手机/桌面/面板等常规所有者 token 等价放行普通业务、日志与管理接口，development.run 测试 token 仍硬隔离，纯外设 token 不受影响。关闭恢复按 scope 严格分层。无/无效 token 的 401 与同 IP 失败限速 429 不受此开关影响。"
        elif name == "computer_use":
            from core.agent_runtime.computer_use import snapshot
            status = snapshot(cfg)
            item["enabled"] = item["desired_enabled"] = status["enabled"]
            item["effective_state"] = ("ready" if status["device_online"] else "no-active-device"
                                       if status["enabled"] else "disabled")
            item["description"] = "默认关闭；开启后需桌面本机授权。关闭立即结束授权与任务，恢复普通聊天。"
        elif name == "screen_observation":
            from core.perception.screen_observation import state
            snapshot = state()
            item["effective_state"] = "ready" if snapshot["enabled"] and snapshot["active_device"] else "no-active-device" if snapshot["enabled"] else "disabled"
            item["description"] = "需要视觉感知及设备本地授权；实时设备和请求回执：/perception/screen/status"
        elif name == "ime_awareness":
            from core.ime_awareness import effective_state
            awareness = effective_state()
            item['effective_state'] = 'enabled' if awareness['effective'] else awareness['blocking_reason']
            item['description'] = '独立 ime_judge 路由；观测 → 记录与状态总览 · IME 查看判断和阻塞原因'
        elif name.startswith("voice_"):
            effective = enabled and (cfg.get("chat_voice") or {}).get("enabled") is True
            item["effective_state"] = "enabled" if effective else "disabled"
            if effective and name not in ("voice_master", "voice_history"):
                from core.model_registry import resolve_category_info
                route = resolve_category_info("voice_judge", char_id=context_char)
                item["route"] = route.get("effective_preset")
                if (section_cfg.get("judge") is not True or not item["route"]
                        or (name == "voice_preference" and section_cfg.get("history") is not True)):
                    item["effective_state"] = "disabled"
            item["description"] = "默认关闭。依赖日常对话总开关，判断另需配置 voice_judge，关闭保留已有反馈。"
        elif name == "event_edge_proposer":
            from core.scheduler.triggers.event_edge_proposer import discovery_observability_snapshot
            discovery = discovery_observability_snapshot()
            if not enabled:
                item["effective_state"] = "disabled"
            elif discovery.get("runs") and not discovery.get("eligible_scopes"):
                item["effective_state"] = "enabled-but-no-scope"
            elif discovery.get("completed_scopes"):
                item["effective_state"] = "enabled-and-running"
            else:
                item["effective_state"] = "enabled-not-run"
            item["description"] = "只生成未采纳的候选关系；不改变正式记忆或确定性关系边"
        elif name == "session_working_memory":
            item["effective_state"] = "enabled" if enabled else "disabled"
            item["description"] = (
                "默认开启；每轮先做话题状态迁移（延续/插话/切换/恢复/分支/关闭）"
                "再多通道召回，历史摘录只补当前话题。关闭即回退原 "
                "Reality Context 召回与 low-information 闸门，已写入的线程"
                "状态保留不删除。通道权重在 config 的 "
                "session_working_memory.channel_weights 调整。"
            )
        elif name == "tool_preflight":
            item["effective_state"] = "enabled" if enabled else "disabled"
            item["description"] = (
                "默认开启；工具执行前做确定性前置检查（服务可用性、数据版本、"
                "重复提交拦截），执行后对声明了读回验证的写工具核对落库，"
                "失败形态以结构化 failure_code 回执。关闭即整段回到原执行"
                "行为（不检查、不验证、不拦截重复提交）。单工具超时与幂等"
                "窗口在 config 的 tool_preflight.timeout_s / "
                "idempotency_ttl_s 调整。"
            )
        elif name == "long_term_commitments":
            item["effective_state"] = "enabled" if enabled else "disabled"
            item["description"] = "只记录新对话中的明确约定；关闭后停止记录和跟进，已有提醒与目标不受影响。"
        elif name == "goal_loop":
            item["effective_state"] = "enabled" if enabled else "disabled"
            item["description"] = (
                "默认开启；Goal 生命周期（创建→计划→执行→观察→等待/阻塞/完成）"
                "与自唤醒 Pin 的关联纪律生效：Pin 必须挂 Goal、带下一步动作与"
                "到期时间，权限阻塞不重试，完成后自动关 Pin。关闭即停止新建 "
                "Goal 与 Goal 关联 Pin，已有 Goal/Pin 记录保留不删除，"
                "intentions 与 self_wake 各自回到原有独立行为。"
            )
        elif name == "self_wakeup":
            from core.agent_runtime.self_wake import observability_snapshot

            snap = observability_snapshot()
            item["effective_state"] = "enabled" if enabled else "disabled"
            item["description"] = (
                "默认开启；角色可给自己设唤醒 Pin，到点静默醒来干自己的事，不受主动冷却限制；"
                "关闭即停止新建与触发，已有 Pin 保留。步数/上限在 /settings/self-wakeup 调整，"
                f"当前活跃与历史计数见观测（总 Pin {snap['total']}）。"
            )
        elif name == "studio_spaces":
            item["effective_state"] = "enabled" if enabled else "disabled"
            item["description"] = "默认开启；角色可用 space_* 工具建/改/删共创空间、便签与空间自有文件。关闭即热生效：角色侧空间工具全部拒绝调用（studio_spaces_disabled），已有空间与文件保留，桌面端查看不受影响。"
        elif name == "self_management":
            item["description"] = (
                "关闭 overlay、恢复全局工具/自主默认；不删除授权或审计，也不是能力总闸"
            )
        elif name in {"speech_analysis", "music_analysis", "music_control", "music_autonomy"}:
            from core.audio_perception import audio_music_flags_snapshot

            switch = audio_music_flags_snapshot()[name]
            item["effective_state"] = switch["effective_state"]
            item["blocking_reason"] = switch.get("blocking_reason") or ""
            item["description"] = switch["description"]
        elif name == "memory_consolidation":
            item["effective_state"] = "paused" if enabled and cfg.get("memory_consolidation", {}).get("paused") else ("enabled" if enabled else "disabled")
            item["description"] = "默认关闭；夜间空闲窗口自动整理记忆档案。关闭即停止自动与增量触发，保留已有档案。"
        elif name == "memory_incremental_digest":
            consolidation_on = bool(cfg.get("memory_consolidation", {}).get("enabled", False))
            item["effective_state"] = "disabled" if not enabled else ("consolidation-disabled" if not consolidation_on else "enabled")
            item["description"] = "默认开启；对话达到阈值时生成增量摘要。关闭即跳过增量摘要，仅保留夜间整批整理。"
        elif name == "memory_rumination":
            consolidation_on = bool(cfg.get("memory_consolidation", {}).get("enabled", False))
            item["effective_state"] = "disabled" if not enabled else ("consolidation-disabled" if not consolidation_on else "enabled")
            item["description"] = "默认关闭；夜间整理空闲期做低频记忆反刍联想。关闭即不运行反刍。"
        elif name == "memory_rumination_self_wake":
            rumination_on = bool(cfg.get("memory_consolidation", {}).get("rumination_enabled", False))
            wakeup_on = resolve_flag(cfg, "self_wakeup", char_id=context_char,
                                     global_enabled=bool(cfg.get("self_wakeup", {}).get("enabled", True)))["effective_enabled"]
            item["effective_state"] = "disabled" if not enabled else ("rumination-disabled" if not rumination_on else ("self-wakeup-disabled" if not wakeup_on else "enabled"))
            item["description"] = "默认关闭；反刍联想命中高价值线索时温和生成自唤醒。关闭即仅保留静默反刍。"
        elif name == "agent_tasks":
            from core.deployment_capabilities import is_remote_server
            item["effective_state"] = "disabled" if not enabled else ("remote-blocked" if is_remote_server() else "enabled")
            item["description"] = "默认关闭；允许同角色在受控工作区执行后台编码/检查任务（remote_server 下自动禁用）。关闭即回到普通对话。"
        elif name == "fs_backend_read":
            item["effective_state"] = "enabled" if enabled else "disabled"
            item["description"] = "默认开启；允许 fs_list/fs_read 读取后端代码、配置与脱敏日志。关闭即拒绝后端路径读取。"
        elif name == "fs_external_read":
            from core.deployment_capabilities import is_remote_server
            item["effective_state"] = "disabled" if not enabled else ("remote-blocked" if is_remote_server() else "enabled")
            item["description"] = "默认关闭；允许 fs_list/fs_read 读取本机外部普通文件。关闭即回到仅后端只读。"
        elif name == "pseudo_stream":
            item["effective_state"] = "enabled" if enabled else "disabled"
            item["description"] = "默认开启；Stage 群聊、梦境与陪玩回复按分块打字机式回放。关闭即整段直出。"
        elif name == "episodic_two_hop":
            item["effective_state"] = "enabled" if enabled else "disabled"
            item["description"] = "默认关闭；按主题关键词扩展第二跳相关情景记忆。关闭即回到单跳召回。"
        elif name == "session_working_memory_anchor":
            from core.memory.session_working_memory import session_working_memory_settings
            swm_on = session_working_memory_settings(cfg, char_id=context_char)["enabled"]
            item["effective_state"] = "disabled" if not enabled else ("swm-disabled" if not swm_on else "enabled")
            item["description"] = "仅补充当前话题的带日期历史原话，最多两条。关闭不影响承诺与提醒。"
        elif name == "embodiment_heart":
            item["effective_state"] = "enabled" if enabled else "disabled"
            item["description"] = "默认关闭；回复后触发爱意探针并在已连接硬件画爱心。关闭即跳过探针与动作。"
        elif name == "character_doc_retain_raw":
            item["effective_state"] = "enabled" if enabled else "disabled"
            item["description"] = "默认关闭；角色文档库保留原始上传文件，关闭即仅保留脱敏文本与视觉索引。"
        elif name == "dream_impression_recall":
            item["effective_state"] = "enabled" if enabled else "disabled"
            item["description"] = "默认开启；出梦强注期结束后启用话题召回。关闭即强注轮次结束后沉默。"
        elif name == "qzone":
            item["effective_state"] = "enabled" if enabled else "disabled"
            item["description"] = "默认关闭；控制 QQ 空间桥读取、发布与事件扫描。关闭即停止空间调用。"
        elif name in ACTIVITIES:
            item["effective_state"] = "enabled" if enabled else "disabled"
            item["description"] = f"默认关闭；控制 {ACTIVITIES[name].label}会话。关闭即停止会话，普通聊天不受影响。"
        elif name == "hds_local":
            item["effective_state"] = "enabled" if enabled else "disabled"
            item["description"] = "默认关闭；接收本地 HDS 心率数据。关闭即停止接收。"
        elif name == "life_records":
            item["effective_state"] = "enabled" if enabled else "disabled"
            item["description"] = "默认关闭；接收手机生活记录（饮食/账单/购物车）同步。关闭即停止同步并保留历史。"
        elif name == "image_gen":
            item["effective_state"] = "enabled" if enabled else "disabled"
            item["description"] = "默认关闭；控制角色生图（generate_image）总闸。关闭即禁止生图调用。"
        elif name == "vision":
            item["effective_state"] = "enabled" if enabled else "disabled"
            item["description"] = "默认关闭；控制图片识别（Vision）。关闭即停止图像理解。"
        elif name == "stt_presets":
            item["effective_state"] = "enabled" if enabled else "disabled"
            item["description"] = "默认关闭；启用远程 OpenAI 兼容 STT 转写预设。关闭即回到本地 STT（若已配置）。"
        elif name == "mobile_realtime":
            mobile_on = channel_enabled("mobile", config=cfg)
            item["effective_state"] = "disabled" if not enabled else ("mobile-channel-disabled" if not mobile_on else "enabled")
            item["description"] = "默认开启；手机前台独立 WebSocket 实时推送最终消息。关闭即回到 HTTP 轮询。"
        elif name == "desktop_channel":
            item["effective_state"] = "enabled" if enabled else "disabled"
            item["description"] = "默认开启；控制桌面前端通道收发。关闭即停止桌面收发并保留消息队列。"
        elif name == "mobile_channel":
            item["effective_state"] = "enabled" if enabled else "disabled"
            item["description"] = "默认开启；控制手机前端通道收发。关闭即停止手机收发并保留消息队列。"
        elif name == "logging_console_quiet":
            item["effective_state"] = "enabled" if enabled else "disabled"
            item["description"] = "默认开启；控制台仅输出 WARNING+ 与异常访问日志（保存后需重启生效）。"
        elif name == "notify":
            item["effective_state"] = "enabled" if enabled else "disabled"
            item["description"] = "默认关闭；启动完成时向目标 QQ 发送上线提示。关闭即静默启动。"
        elif name == "thinking":
            item["effective_state"] = "enabled" if enabled else "disabled"
            item["description"] = "默认关闭；开启主回复前的内部思考链（原生思考或前置独白）。关闭即直接回复。"
        else:
            item["effective_state"] = "enabled" if enabled else "disabled"
        if context_char and item["scope"] == "character" and not item["consumer_wired"]:
            item["apply_mode"] = "global_only"
        flags[name] = item
    characters: list[dict] = []
    try:
        from core.asset_registry import get_registry

        characters = [
            {"id": entry.id, "label": entry.label or entry.id}
            for entry in get_registry().list_all("character")
        ]
    except Exception:
        characters = []
    from core.character_context import selected_character_id_or_none
    if response is not None:
        editor.publish(response, _flag_revision(cfg, context_char))
    return {
        "flags": flags,
        "context": {
            "char_id": context_char,
            "running_char_id": selected_character_id_or_none(),
            "mode": "character" if context_char else "global_default",
        },
        "characters": characters,
    }


@router.put("/settings/feature-flags", summary="批量更新功能开关并返回实际生效方式")
async def update_feature_flags(body: FeatureFlagsUpdate, auth=Depends(require_scopes("admin")),
                               char_id: str | None = None, request: Request = None, response: Response = None):
    target = editor.target(request, char_id, body.model_dump(exclude_unset=True), global_ok=True)
    if target is None and body.clear_overrides:
        raise HTTPException(422, "恢复继承需要指定编辑角色")
    if request is not None and "if-match" in request.headers:
        editor.check(request, _flag_revision(get_config(), target))
    unknown = sorted((set(body.flags) | set(body.clear_overrides)) - set(FLAGS))
    if unknown:
        raise HTTPException(status_code=422, detail=f"未知功能开关: {unknown}")
    if target is not None:
        # Character-bound update: write overrides for the bound character
        # only. The target was fixed by the caller and is validated here;
        # nothing in this branch can touch the global default or another
        # character, even if the active character changed mid-request.
        from core.feature_flag_scope import (
            CONSUMER_WIRED,
            OVERRIDES_KEY,
            OVERRIDES_VERSION,
            OVERRIDES_VERSION_KEY,
            flag_scope,
        )

        cid = _validate_char_id(target)
        global_scoped = sorted(
            name for name in (set(body.flags) | set(body.clear_overrides))
            if flag_scope(name) != "character"
        )
        if global_scoped:
            raise HTTPException(
                status_code=422,
                detail=f"全局开关不能按角色保存: {global_scoped}",
            )
        inactive = sorted(set(body.flags) - CONSUMER_WIRED)
        if inactive:
            raise HTTPException(422, detail=f"仅支持全局设置，可清除旧角色覆盖: {inactive}")
        full_cfg = read_config_file(CONFIG_FILE)
        overrides = full_cfg.setdefault(OVERRIDES_KEY, {})
        if not isinstance(overrides, dict):
            overrides = {}
            full_cfg[OVERRIDES_KEY] = overrides
        entry = overrides.setdefault(cid, {})
        if not isinstance(entry, dict):
            entry = {}
            overrides[cid] = entry
        for name, enabled in body.flags.items():
            entry[name] = bool(enabled)
        for name in body.clear_overrides:
            entry.pop(name, None)
        if not entry:
            overrides.pop(cid, None)
        full_cfg[OVERRIDES_VERSION_KEY] = OVERRIDES_VERSION
        write_config_file(CONFIG_FILE, full_cfg)
        from core import config_loader
        reload_after_write(config_loader.reload_config)
        with applying_saved_config():
            if "long_term_commitments" in body.flags or "long_term_commitments" in body.clear_overrides:
                from core.chat_delivery_receipts import invalidate
                invalidate(cid)
        result = await get_feature_flags(char_id=cid, auth=auth, response=response)
        result.update({
            "reload_status": "reloaded",
            "restart_required": [],
            "message": "角色覆盖已保存" if body.flags else "已恢复继承",
        })
        return result
    full_cfg = read_config_file(CONFIG_FILE)
    if body.flags.get("unified_owner_auth") is False:
        from admin.auth import require_independent_admin
        require_independent_admin(auth)
    for name, enabled in body.flags.items():
        section, key, _ = FLAGS[name]
        _write_flag_section(full_cfg, section)[key] = enabled
    if "vision" in body.flags:
        from admin.routers.settings_llm_shared import _sync_legacy_image_slot
        _sync_legacy_image_slot(full_cfg, "general")
    write_config_file(CONFIG_FILE, full_cfg)
    from core import config_loader
    reload_after_write(config_loader.reload_config)
    with applying_saved_config():
        if "long_term_commitments" in body.flags:
            from core.chat_delivery_receipts import invalidate
            invalidate()
        if "vision" in body.flags:
            from core import llm_client
            await llm_client.reload_client()
        if "qq" in body.flags:
            from core.qq_service import get_service
            service = get_service()
            if service:
                await service.apply()
        if "wechat" in body.flags:
            from core.wechat_service import get_service
            service = get_service()
            if service:
                await service.apply()
        if "mcp_servers" in body.flags:
            from core import mcp_client
            await mcp_client.sync_mcp_servers()
    restart_required = [name for name in body.flags if name in _RESTART_REQUIRED_FLAGS]
    result = await get_feature_flags(auth=auth, response=response)
    result.update({
        "reload_status": "restart_required" if restart_required else "reloaded",
        "restart_required": restart_required,
        "message": "部分设置需重启生效" if restart_required else "设置已保存并热生效",
    })
    return result


def _event_context_observer_settings() -> dict:
    from core.event_context_observer import snapshot
    return snapshot()


class StateAuthorityUpdate(BaseModel):
    shadow_enabled: bool | None = None
    shadow_uids: list[str] | None = None
    shadow_char_ids: list[str] | None = None
    dossier_suppression: str | None = None
    dossier_prompt_injection: bool | None = None
    hidden_confidence_gating: bool | None = None
    hidden_min_confidence: float | None = None
    recall_semantic_min_similarity: float | None = None


def _state_authority_settings() -> dict:
    cfg = get_config()
    shadow = (cfg.get("state_composer") or {}).get("shadow") or {}
    dossiers = cfg.get("memory_dossiers") or {}
    hidden = cfg.get("hidden_state") or {}
    recall = cfg.get("recall") or {}
    enabled = bool(shadow.get("enabled", False))
    uids = [str(v) for v in (shadow.get("uids") or []) if str(v)]
    char_ids = [str(v) for v in (shadow.get("char_ids") or []) if str(v)]
    suppression = str(dossiers.get("suppression", "global") or "global")
    return {
        "state_composer_shadow": {
            "enabled": enabled,
            "uids": uids,
            "char_ids": char_ids,
            "effective_state": (
                "enabled-for-all" if enabled
                else "allowlist-active" if uids or char_ids
                else "disabled"
            ),
        },
        "memory_dossiers": {
            "suppression": suppression if suppression in {"global", "overlap"} else "global",
            "prompt_injection": bool(dossiers.get("prompt_injection", True)),
        },
        "hidden_state": {
            "confidence_gating": bool(hidden.get("confidence_gating", False)),
            "min_confidence": float(hidden.get("min_confidence", 0.3)),
        },
        "recall": {
            "semantic_min_similarity": float(recall.get("semantic_min_similarity", 0.0) or 0.0),
        },
        "apply_mode": "hot_reload",
    }


def _clean_id_list(values: list[str]) -> list[str]:
    cleaned = set()
    for value in values[:100]:
        value = str(value).strip()
        if value and len(value) <= 128:
            cleaned.add(value)
    return sorted(cleaned)


@router.get("/settings/state-authority", summary="读取状态权威相关开关（StatePacket 影子/Dossier/隐性状态置信度/召回相似度）")
async def get_state_authority_settings(auth=Depends(require_scopes("admin"))):
    return _state_authority_settings()


@router.put("/settings/state-authority", summary="更新状态权威相关开关（热生效）")
async def update_state_authority_settings(
    body: StateAuthorityUpdate,
    auth=Depends(require_scopes("admin")),
):
    if body.dossier_suppression is not None and body.dossier_suppression not in {"global", "overlap"}:
        raise HTTPException(status_code=422, detail="dossier_suppression must be global or overlap")
    for name in ("hidden_min_confidence", "recall_semantic_min_similarity"):
        value = getattr(body, name)
        if value is not None and not (0.0 <= value <= 1.0):
            raise HTTPException(status_code=422, detail=f"{name} must be between 0 and 1")
    full_cfg = read_config_file(CONFIG_FILE)
    shadow = full_cfg.setdefault("state_composer", {}).setdefault("shadow", {})
    if body.shadow_enabled is not None:
        shadow["enabled"] = bool(body.shadow_enabled)
    if body.shadow_uids is not None:
        shadow["uids"] = _clean_id_list(body.shadow_uids)
    if body.shadow_char_ids is not None:
        shadow["char_ids"] = _clean_id_list(body.shadow_char_ids)
    dossiers = full_cfg.setdefault("memory_dossiers", {})
    if body.dossier_suppression is not None:
        dossiers["suppression"] = body.dossier_suppression
    if body.dossier_prompt_injection is not None:
        dossiers["prompt_injection"] = bool(body.dossier_prompt_injection)
    hidden = full_cfg.setdefault("hidden_state", {})
    if body.hidden_confidence_gating is not None:
        hidden["confidence_gating"] = bool(body.hidden_confidence_gating)
    if body.hidden_min_confidence is not None:
        hidden["min_confidence"] = float(body.hidden_min_confidence)
    if body.recall_semantic_min_similarity is not None:
        full_cfg.setdefault("recall", {})["semantic_min_similarity"] = float(body.recall_semantic_min_similarity)
    write_config_file(CONFIG_FILE, full_cfg)
    from core import config_loader
    reload_after_write(config_loader.reload_config)
    return {**_state_authority_settings(), "reload_status": "reloaded"}


@router.get("/settings/event-context-observer", summary="读取 EventContext 旁路观测设置")
async def get_event_context_observer_settings(auth=Depends(require_scopes("admin"))):
    return _event_context_observer_settings()


@router.put("/settings/event-context-observer", summary="更新 EventContext 旁路观测设置")
async def update_event_context_observer_settings(
    body: EventContextObserverUpdate,
    auth=Depends(require_scopes("admin")),
):
    # Enforcing is available only after the durable S1 sample gate passes.
    mode = str(body.mode).strip().lower()
    if mode not in {"disabled", "observe", "enforcing"}:
        raise HTTPException(status_code=422, detail="mode must be disabled, observe, or enforcing")
    if mode == "enforcing":
        from core.event_context_observer import enforcing_readiness
        readiness = enforcing_readiness()
        if not readiness["ready"]:
            raise HTTPException(status_code=409, detail={"code": "event_context_soak_not_ready", "readiness": readiness})
    if mode == "observe":
        from core.memory.event_store import initialize_existing_ledgers
        readiness = initialize_existing_ledgers()
        if readiness.get("status") != "ok":
            raise HTTPException(
                status_code=503,
                detail={
                    "code": "event_ledger_not_ready",
                    "startup_readiness": readiness,
                },
            )
    full_cfg = read_config_file(CONFIG_FILE)
    full_cfg.setdefault("event_context_observer", {})["mode"] = mode
    write_config_file(CONFIG_FILE, full_cfg)
    from core import config_loader
    reload_after_write(config_loader.reload_config)
    return {**_event_context_observer_settings(), "reload_status": "reloaded"}


class SelfWakeupUpdate(BaseModel):
    enabled: bool | None = None
    max_steps: int | None = None
    max_active_pins: int | None = None
    total_timeout_s: int | None = None


def _self_wakeup_settings() -> dict:
    from core.agent_runtime.self_wake import self_wakeup_settings

    return {**self_wakeup_settings(), "apply_mode": "hot_reload"}


@router.get("/settings/self-wakeup", summary="读取角色自唤醒 Pin 设置")
async def get_self_wakeup_settings(auth=Depends(require_scopes("admin"))):
    return _self_wakeup_settings()


@router.put("/settings/self-wakeup", summary="更新角色自唤醒 Pin 设置（热生效）")
async def update_self_wakeup_settings(
    body: SelfWakeupUpdate,
    auth=Depends(require_scopes("admin")),
):
    if body.max_steps is not None and not (4 <= body.max_steps <= 24):
        raise HTTPException(status_code=422, detail="max_steps must be between 4 and 24")
    if body.max_active_pins is not None and not (1 <= body.max_active_pins <= 64):
        raise HTTPException(status_code=422, detail="max_active_pins must be between 1 and 64")
    if body.total_timeout_s is not None and not (30 <= body.total_timeout_s <= 900):
        raise HTTPException(status_code=422, detail="total_timeout_s must be between 30 and 900")
    full_cfg = read_config_file(CONFIG_FILE)
    section = full_cfg.setdefault("self_wakeup", {})
    if body.enabled is not None:
        section["enabled"] = bool(body.enabled)
    if body.max_steps is not None:
        section["max_steps"] = int(body.max_steps)
    if body.max_active_pins is not None:
        section["max_active_pins"] = int(body.max_active_pins)
    if body.total_timeout_s is not None:
        section["total_timeout_s"] = int(body.total_timeout_s)
    write_config_file(CONFIG_FILE, full_cfg)
    from core import config_loader
    reload_after_write(config_loader.reload_config)
    return {**_self_wakeup_settings(), "reload_status": "reloaded"}


class CharacterDbReviewUpdate(BaseModel):
    enabled: StrictBool
    interval_hours: conint(strict=True, ge=8, le=168)


@router.get("/settings/character-db-review/{char_id}")
async def get_character_db_review(char_id: str, auth=Depends(require_scopes("admin"))):
    from core.character_db_review import review_settings

    return review_settings(_validate_char_id(char_id))


@router.put("/settings/character-db-review/{char_id}")
async def update_character_db_review(
    char_id: str, body: CharacterDbReviewUpdate, auth=Depends(require_scopes("admin")),
):
    from core import config_loader
    from core.character_db_review import review_settings

    char_id = _validate_char_id(char_id)
    path = config_loader.get_config_path()
    cfg = read_config_file(path)
    if not isinstance(cfg.get("self_db_review"), dict):
        cfg["self_db_review"] = {}
    cfg["self_db_review"][char_id] = {"enabled": body.enabled, "interval_hours": body.interval_hours}
    write_config_file(path, cfg)
    return review_settings(char_id, config=config_loader.reload_config())
