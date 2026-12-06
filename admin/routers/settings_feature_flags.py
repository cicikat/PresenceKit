"""Allowlisted runtime feature flags for the admin panel.

Only boolean switches with an implemented config consumer are exposed. Secrets and
deployment paths deliberately stay out of this generic endpoint.
"""
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from admin.auth import require_scopes
from admin.config_control import read_config_file, write_config_file
from core.config_loader import get_config

router = APIRouter()
CONFIG_FILE = Path("config.yaml")

FLAGS = {
    "finance_ingest": ("finance_ingest", "enabled", "自动记账"),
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
    "toy_autogrow": ("toy_autogrow", "enabled", "玩具自主生长"),
    "web_autosearch": ("web_autosearch", "enabled", "自主联网搜索"),
    "performance_mapping": ("performance_mapping", "enabled", "表演标注映射"),
    "private_exchange": ("private_exchange", "enabled", "角色私下往来"),
    "event_edge_proposer": ("event_edge_proposer", "enabled", "Memory Event 候选关联边"),
    "session_working_memory": ("session_working_memory", "enabled", "会话工作记忆（多通道召回协调）"),
    "tool_preflight": ("tool_preflight", "enabled", "工具执行 Preflight（前置检查与写后验证）"),
    "goal_loop": ("goal_loop", "enabled", "目标闭环（Goal 生命周期与 Pin 关联纪律）"),
    "task_routing_async_hint": ("task_routing", "async_transition_hint", "话题判断异步小模型提示（默认关；开=模糊轮次后台请 intent 类别判断，不阻塞回复）"),
    "prompt_speaker_boundary": ("prompt_assembly", "speaker_boundary_layer", "说话人边界提示层（本轮含引用/转述时注入）"),
    "speech_analysis": ("audio_music", "speech_analysis", "语音声学分析"),
    "music_analysis": ("audio_music", "music_analysis", "音乐声音分析"),
    "music_control": ("audio_music", "music_control", "共同听歌控制"),
    "music_autonomy": ("audio_music", "music_autonomy", "听歌主动性"),
    "video_call_frame_diff": ("video_call_frame_diff", "enabled", "视频通话帧差分（首帧全量、后续只描述变化）"),
}
_DEFAULT_ENABLED_FLAGS = frozenset({"self_management", "affective_engine", "unified_owner_auth", "self_wakeup", "session_working_memory", "tool_preflight", "goal_loop", "prompt_speaker_boundary", "studio_spaces"})
_EXPERIMENTAL_FLAGS = frozenset({"event_edge_proposer"})
_FROZEN_FLAGS = frozenset({"spend", "toy_autogrow"})


class FeatureFlagsUpdate(BaseModel):
    flags: dict[str, bool]


class EventContextObserverUpdate(BaseModel):
    mode: str


@router.get("/settings/feature-flags", summary="读取功能开关白名单")
async def get_feature_flags(auth=Depends(require_scopes("admin"))):
    cfg = get_config()
    flags = {}
    for name, (section, key, label) in FLAGS.items():
        enabled = bool(cfg.get(section, {}).get(key, name in _DEFAULT_ENABLED_FLAGS))
        item = {
            "experimental": name in _EXPERIMENTAL_FLAGS,
            "frozen": name in _FROZEN_FLAGS,
            "enabled": bool(cfg.get(section, {}).get(key, name in _DEFAULT_ENABLED_FLAGS)),
            "desired_enabled": enabled,
            "label": label,
            "apply_mode": "hot_reload",
            "restart_required": False,
        }
        if name == "finance_ingest":
            item["effective_state"] = "enabled" if enabled else "disabled"
            item["description"] = "默认关闭；控制手机财务候选同步。关闭即停止同步及角色读取，保留账本。手机仍需开启本机收集并授予通知读取权限；角色只读授权在细分设置单独控制。"
        elif name == "affective_engine":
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
                "再多通道召回，Thread Anchor 只注入当前主线。关闭即回退原 "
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
        else:
            item["effective_state"] = "enabled" if enabled else "disabled"
        flags[name] = item
    return {"flags": flags}


@router.put("/settings/feature-flags", summary="批量更新功能开关并返回实际生效方式")
async def update_feature_flags(body: FeatureFlagsUpdate, auth=Depends(require_scopes("admin"))):
    unknown = sorted(set(body.flags) - set(FLAGS))
    if unknown:
        raise HTTPException(status_code=422, detail=f"未知功能开关: {unknown}")
    full_cfg = read_config_file(CONFIG_FILE)
    for name, enabled in body.flags.items():
        section, key, _ = FLAGS[name]
        full_cfg.setdefault(section, {})[key] = enabled
    write_config_file(CONFIG_FILE, full_cfg)
    from core import config_loader
    config_loader.reload_config()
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
    result = await get_feature_flags(auth)
    result.update({
        "reload_status": "reloaded",
        "restart_required": [],
        "message": "设置已保存并热生效",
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
    config_loader.reload_config()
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
    config_loader.reload_config()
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
    config_loader.reload_config()
    return {**_self_wakeup_settings(), "reload_status": "reloaded"}
