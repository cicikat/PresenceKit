"""
Emerald-Presence 主程序
整合所有模块，实现完整的消息处理流程

启动方式：python main.py
依赖安装：pip install openai aiohttp websockets pyyaml fastapi uvicorn ddgs
"""

import asyncio
import logging
import os
import sys
import time
from contextlib import nullcontext
from pathlib import Path

# ── 日志基础配置 ──────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
# MCP startup can make HTTP requests before ``core.llm_client`` is imported.
# Keep request URLs out of ordinary console logs from the very beginning; a URL
# may itself contain a credential when an external server was configured badly.
from admin.log_filter import install_asyncio_proactor_noise_filter, install_url_redaction_filter

install_url_redaction_filter()
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logging.getLogger("mcp").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

install_asyncio_proactor_noise_filter()

# ── 工作目录：切换到 main.py 所在目录，保证相对路径正确 ──────────────────────
os.chdir(os.path.dirname(os.path.abspath(__file__)))


# ═══════════════════════════════════════════════════════════════════════════════
# 全局对象（在 _init_modules 中初始化）
# ═══════════════════════════════════════════════════════════════════════════════

_pipeline = None   # core.pipeline.Pipeline 实例
_registry: dict = {}

def register_pipeline(pipeline) -> None:
    _registry["pipeline"] = pipeline

def get_pipeline():
    return _registry.get("pipeline")


# Compatibility imports; ownership lives in core.pretool_router.
from core.pretool_router import (
    FAST_PATH_TOOL_ALLOWLIST,
    fast_path_match as _fast_path_match,
)


def _check_admin_auth_startup(secret: str, has_tokens: bool) -> None:
    """Brief 33 §1.2：占位/空 secret 且 token registry 无任何记录 → 阻断启动。

    对齐同文件 gating_shadow 的阻断先例：安全网关不能只是 log 一行就放行。
    有 registry token 时 legacy secret 已失效（admin.auth.get_admin_secret 过滤占位），
    无风险，允许启动，仅提示。
    """
    if secret:
        return
    if has_tokens:
        logger.warning(
            "[startup] admin.secret_key 为空/占位，legacy secret 已失效；仅 registry token 可用"
        )
        return
    logger.error("=" * 60)
    logger.error("  [启动阻断] 未检测到有效鉴权配置（secret_key 为空/占位，且无任何 token）")
    logger.error("  请先运行: python scripts/setup_auth.py")
    logger.error("=" * 60)
    sys.exit(1)


def _validate_data_root_contract(cfg: dict, *, sandbox_mode: str) -> None:
    """Reject a production process that advertises a test sandbox as its data root."""
    configured_mode = str(cfg.get("mode") or "production").strip().lower()
    prefix = str(cfg.get("data_prefix") or "data").replace("\\", "/").rstrip("/").lower()
    is_test_prefix = prefix == "data/test_sandbox" or prefix.startswith("data/test_sandbox/")

    # run_test.py initializes the sandbox before importing this module.  Its
    # environment override is deliberate even when the base config remains
    # production, so validate the effective sandbox instead of blocking tests.
    if sandbox_mode == "test":
        return
    if configured_mode == "production" and is_test_prefix:
        raise RuntimeError(
            "mode=production cannot use data/test_sandbox; "
            "set data_prefix to data or start through run_test.py."
        )


def _init_modules():
    """同步初始化：加载配置、角色卡、世界书、Pipeline"""
    global _pipeline

    logger.info("正在加载配置文件...")
    from core.config_loader import get_config
    cfg = get_config()
    logger.info("配置文件加载完成")
    logger.info(f"[startup] config.yaml 路径: {os.path.abspath('config.yaml')}")

    from core.sandbox import get_paths as _get_paths_for_log
    from core.runtime_warning_log import ensure_runtime_warning_handler_after_paths
    ensure_runtime_warning_handler_after_paths()
    # error.log：启动时一次性把迁移前的未脱敏历史改名并后台脱敏归档为 .gz，再按保留期清理。
    try:
        from core import error_log as _error_log
        _error_log.ensure_migration_started()
        _error_log.maybe_prune()
    except Exception:
        logger.warning("[startup] error.log 轮转初始化失败，不影响启动", exc_info=True)
    logger.info(f"[startup] 数据根目录: {_get_paths_for_log()._base.resolve()}")

    # 安全 P0（Brief 33 §1.2）：占位/空 secret 且 registry 无 token → 阻断启动。
    from admin.auth import get_admin_secret as _get_admin_secret
    from admin.token_registry import list_records as _list_auth_tokens
    _check_admin_auth_startup(_get_admin_secret(), bool(_list_auth_tokens()))

    from core.sandbox import get_paths as _get_paths
    try:
        _validate_data_root_contract(cfg, sandbox_mode=_get_paths().mode)
    except RuntimeError as exc:
        logger.critical("[startup blocked] %s", exc)
        sys.exit(1)

    # v0.1 发布门禁：gating_shadow 必须开启，否则主动触发全部失效
    _gs_enabled = cfg.get("scheduler", {}).get("gating_shadow", {}).get("enabled", True)
    if not _gs_enabled:
        logger.error("=" * 60)
        logger.error("  [v0.1 启动阻断] scheduler.gating_shadow.enabled = false")
        logger.error("  主动触发将全部失效，v0.1 不允许在此配置下静默启动。")
        logger.error("  请将 config.yaml 中 scheduler.gating_shadow.enabled 设为 true")
        logger.error("=" * 60)
        sys.exit(1)
    logger.info("[v0.1] gating_shadow 已启用，主动触发链路正常")

    logger.info("正在加载角色卡...")
    from core import character_loader
    from core.sandbox import get_paths as _get_paths
    import json as _json

    # Priority: active_prompt_assets.json > config.yaml character.default
    _active_char_id: str = ""
    try:
        _active_data = _json.loads(_get_paths().active_prompt_assets().read_text(encoding="utf-8"))
        _active_char_id = _active_data.get("active_character", "")
    except Exception as _e:
        logger.warning(f"[startup] 读取 active_prompt_assets.json 失败，将使用 config.yaml 默认值: {_e}")

    char_ref = _active_char_id or cfg.get("character", {}).get("default", "")
    if not char_ref:
        logger.critical(
            "[startup] 无法确定角色：active_prompt_assets.json 无 active_character，"
            "且 config.yaml 缺少 character.default 字段，无法启动。"
        )
        sys.exit(1)
    if _active_char_id:
        logger.info(f"[startup] 使用 active_prompt_assets.json 中的角色: {char_ref!r}")
    else:
        logger.info(f"[startup] active_prompt_assets.json 无 active_character，回退到 config.yaml: {char_ref!r}")
    try:
        character = character_loader.load(char_ref)
    except Exception as e:
        logger.critical(f"[startup] 角色卡加载失败，无法启动: {e}")
        sys.exit(1)
    logger.info(f"角色 '{character.name}' 已就绪")

    logger.info("正在初始化世界书引擎...")
    from core.lore_engine import LoreEngine
    lore_engine = LoreEngine()
    lore_engine.load()
    if character.world_book:
        lore_engine.load_entries(character.world_book)

    logger.info("正在初始化 Pipeline...")
    from core.pipeline import Pipeline
    from core.post_process.handlers import register_slow_handlers
    _pipeline = Pipeline(character, lore_engine, active_character_id=char_ref)
    from core.pipeline_registry import register as _reg
    _reg(_pipeline)

    from core import pipeline_registry as _pipeline_registry
    from core.autonomy.runtime_ports import configure_runtime_ports as configure_autonomy_runtime_ports
    from core.tool_runtime.runtime_ports import configure_runtime_ports as configure_tool_runtime_ports
    from core.scheduler.runtime_ports import configure_runtime_ports as configure_scheduler_runtime_ports
    from core.autonomy_delivery import send as _autonomy_delivery
    from channels.registry import get_active as _get_active_channels
    from core.scheduler import loop as _scheduler_loop
    from core.agent_runtime import computer_use as _computer_use

    def _autonomy_receivers():
        from channels import desktop_ws
        return [channel for channel in _get_active_channels()
                if getattr(channel, "name", "") != "desktop" or desktop_ws.is_connected()]

    async def _deliver_autonomy(*args, **kwargs):
        return await _autonomy_delivery(
            *args, pipeline=_pipeline, receivers_reader=_autonomy_receivers, **kwargs,
        )

    def _scheduler_runtime_status() -> dict:
        task = _scheduler_loop._scheduler_task
        if task is None:
            status = "not_started"
        elif task.cancelled():
            status = "cancelled"
        elif task.done():
            status = "failed" if task.exception() is not None else "stopped"
        else:
            status = "running"
        return {"available": status == "running", "task_state": status}

    def _loaded_tool_loop_override():
        character = _pipeline.character_state.context_snapshot().character
        return (getattr(character, "presence_ext", None) or {}).get("tool_loop")

    from core import mcp_client, mcp_contract
    mcp_contract.configure_runtime_reader(lambda name: mcp_client.server_runtime(name))

    configure_autonomy_runtime_ports(
        loaded_role_reader=_pipeline_registry.get,
        scheduler_runtime_reader=_scheduler_runtime_status,
        delivery_channel_reader=lambda: len(_autonomy_receivers()),
        delivery_operation=_deliver_autonomy,
    )
    configure_tool_runtime_ports(
        loaded_tool_loop_override_reader=_loaded_tool_loop_override,
    )
    configure_scheduler_runtime_ports(
        loaded_role_reader=_pipeline.character_state.current_character_id,
    )
    _computer_use.configure_runtime(
        loaded_role_reader=_pipeline.character_state.current_character_id,
    )

    register_slow_handlers(
        read_character=_pipeline.character_state.consistency_character,
        write_author_note=_pipeline.character_state.write_author_note,
    )
    from admin.admin_server import app as admin_app
    from admin.activity_dialogue import require_turn_effects
    turn_effects = _pipeline.effects
    admin_app.dependency_overrides[require_turn_effects] = lambda: turn_effects
    from admin.character_dependencies import require_character_reader, require_character_reloader
    character_state = _pipeline.character_state
    admin_app.dependency_overrides[require_character_reader] = lambda: character_state.context_snapshot
    admin_app.dependency_overrides[require_character_reloader] = lambda: character_state.reload_character
    logger.info("慢任务 handler 已注册")

    from core.memory.pending_perception import cleanup_stale as _cleanup_stale
    _cleanup_stale()

    # Memory Event DDL is maintenance-only. Upgrade every existing canonical
    # ledger before channels, scheduler, or admin services can accept turns.
    from core.memory.event_store import initialize_existing_ledgers
    _event_init = initialize_existing_ledgers()
    from core.memory.event_recall import prepare_runtime as _prepare_event_recall
    logger.info('[startup] Unified recall modules: %s', _prepare_event_recall())
    logger.info(
        "[startup] Memory Event ledgers discovered=%s healthy=%s upgraded=%s failed=%s",
        _event_init["discovered"], _event_init["healthy"],
        _event_init["upgraded"], _event_init["failed"],
    )
    _event_observer_mode = str((cfg.get("event_context_observer") or {}).get("mode", "disabled")).lower()
    if _event_observer_mode == "observe" and (
        _event_init["failed"] or _event_init.get("truncated")
    ):
        logger.critical(
            "[startup blocked] EventContext observe requires all existing Memory Event ledgers healthy"
        )
        sys.exit(1)

    # v1 is the first supported compatibility baseline.  Do this only after
    # configuration, auth, character loading, and Pipeline initialization have
    # succeeded, so a copied preview data directory is marked only by a viable
    # v1 startup; no data rewrite or legacy-asset migration happens here.
    from core.layout_baseline import LayoutBaselineError, ensure_v1_layout_baseline
    try:
        if ensure_v1_layout_baseline():
            logger.info("[startup] 已创建 v1 data/layout_version.json baseline marker")
    except LayoutBaselineError as exc:
        logger.critical("[startup] v1 data layout baseline 无法确认: %s", exc)
        sys.exit(1)

    logger.info("模块初始化完成")


# ═══════════════════════════════════════════════════════════════════════════════
# 核心消息处理函数
# ═══════════════════════════════════════════════════════════════════════════════

from core.qq_service import qq_reply_handler


@qq_reply_handler
async def handle_message(message: dict, *, ingress=None):
    """
    处理单条消息的完整流程（骨架）

    message 格式：{user_id, group_id, content, sender_name, timestamp}
    本函数由 message_queue 串行调用，同一会话不会并发。
    """
    # mark_user_active() 延迟到 owner 确认后调用（见下方），
    # 避免群聊路人或陌生私聊重置 owner 的 120s 主动消息窗口。
    user_id: str      = message["user_id"]
    # Protocol adapters normalize messages before admission. QQ callers retain
    # their existing defaults; other transports inject per-turn delivery.
    channel = ingress.channel if ingress is not None else "qq"

    if channel == "qq":
        from core.qq_admission import allowed
        if not allowed(user_id, message.get("group_id")):
            return

    # ── Dream guard: reject owner QQ messages when dream is active ──────────
    try:
        from core.config_loader import get_config as _get_config_dg
        _owner_id_dg = str(_get_config_dg().get("scheduler", {}).get("owner_id", "")).strip()
    except Exception:
        logger.exception("[handle_message] dream guard: 无法读取 owner_id")
        _owner_id_dg = ""

    if _owner_id_dg and str(user_id) == _owner_id_dg:
        _dg_result = None
        try:
            from core.dream.dream_state import get_reality_guard_status as _dg_fn, DreamGuardStatus as _DGS
            _dg_result = _dg_fn(user_id)
        except Exception:
            logger.error(
                "[handle_message] dream guard: guard 异常 uid=%s — fail closed", user_id, exc_info=True
            )
            try:
                from core.output import text_output as _to_dg
                _tgt_dg = message.get("group_id") or user_id
                await (ingress.send_segments if ingress else _to_dg.send)(ingress.reply_address if ingress else _tgt_dg, ["梦境状态暂时无法确认，已暂停现实对话。"], bool(message.get("group_id")))
            except Exception:
                pass
            return

        if _dg_result == _DGS.BLOCK_ACTIVE:
            logger.info(
                "[handle_message] dream guard: 拒绝 owner QQ 消息 uid=%s status=BLOCK_ACTIVE", user_id
            )
            try:
                from core.output import text_output as _to_dg
                _tgt_dg = message.get("group_id") or user_id
                await (ingress.send_segments if ingress else _to_dg.send)(ingress.reply_address if ingress else _tgt_dg, ["正在梦境中，请先退出梦境再回到现实聊天。"], bool(message.get("group_id")))
            except Exception:
                pass
            return
        elif _dg_result == _DGS.BLOCK_UNCERTAIN:
            logger.error(
                "[handle_message] dream guard: 梦境状态不可确认 uid=%s — fail closed", user_id
            )
            try:
                from core.output import text_output as _to_dg
                _tgt_dg = message.get("group_id") or user_id
                await (ingress.send_segments if ingress else _to_dg.send)(ingress.reply_address if ingress else _tgt_dg, ["梦境状态暂时无法确认，已暂停现实对话。"], bool(message.get("group_id")))
            except Exception:
                pass
            return

    try:
        from core.config_loader import get_config as _get_config
        from core.scheduler.state_machine import notify_owner_turn
        from core.conversation_activity import mark_user_active

        owner_id = str(_get_config().get("scheduler", {}).get("owner_id", "")).strip()
        if owner_id and str(user_id) == owner_id:
            notify_owner_turn(user_id)
            mark_user_active()  # 仅 owner 有效输入才重置主动消息窗口
            from core.scheduler.proactive_ledger import record_user_message
            record_user_message(user_id)
            # R2-D: DND 主入口接线 — 检测 owner 消息中的"别打扰/在忙"等关键词，
            # 匹配则设置 3 小时 DND；结束词（"下课/搞定了"等）则清除 DND。
            # 仅对 owner 消息生效，不影响快速路径（detect_and_set 是纯内存操作）。
            try:
                from core.scheduler.triggers.dnd import detect_and_set as _dnd_detect
                _dnd_detect(user_id, message.get("content", ""))
            except Exception:
                logger.exception("[handle_message] DND detect_and_set 失败")
    except Exception:
        logger.exception("[handle_message] trigger state notify_owner_turn 失败")

    from core.presence import update_last_message
    update_last_message(user_id)
    group_id: str | None = message.get("group_id")
    content: str      = message["content"]
    sender_name: str  = message.get("sender_name", user_id)

    session_key = f"group_{group_id}" if group_id else f"user_{user_id}"
    target_id   = group_id if group_id else user_id
    is_group    = bool(group_id)
    if ingress is not None:
        if is_group:
            raise ValueError("shared IM ingress currently accepts private messages only")
        session_key = f"im:{channel}:{ingress.conversation_id}:{user_id}"
        target_id = ingress.reply_address

    logger.info(
        f"[handle_message] 收到消息 | {'群' if is_group else '私'} "
        f"{target_id} | {sender_name}: {content[:50]}"
    )

    from core import (
        session_state as ss,
        tool_dispatcher,
        response_processor,
    )
    from core.memory import group_context
    from core.output import text_output
    from core.error_handler import log_error as _log_error

    # ── 步骤1：群聊记录群消息流 ─────────────────────────────────────────────
    if is_group:
        if _pipeline is None:
            return
        _pipeline.character_state.refresh()
        group_char_id = _pipeline.character_state.current_character_id()
        group_context.append(group_id, sender_name, content, char_id=group_char_id)
        # 群聊走隔离路径，不进 reality 主链
        await _handle_group_message(group_id, sender_name, content, target_id, char_id=group_char_id)
        return

    # ── 步骤2.5（N1）：现实轮级 scope freeze —————————————————————————————————
    # _current_reality_scope() 内部调用 _refresh_character_if_needed()，
    # 做一次性文件读取。本轮余下所有步骤使用这个冻结的 scope / char_id，
    # 避免管理面板在轮次中切换角色导致 fetch / build / post 读写不同角色桶。
    if _pipeline is None:
        logger.error("[handle_message] pipeline 未初始化，跳过本轮")
        return
    try:
        _frozen_scope = _pipeline.character_state.reality_scope(user_id)
    except (ValueError, RuntimeError) as _char_err:
        _log_error("main.handle_message.char_refresh", _char_err)
        return
    _char_id = _frozen_scope.character_id

    try:
        import uuid as _uuid
        from core.event_context import EventContext
        _qq_ingress_id = str(message.get("event_id") or _uuid.uuid4())
        _event_context = EventContext.from_ingress(
            uid=user_id,
            char_id=_char_id,
            ingress_event_id=_qq_ingress_id,
            dedupe_key=_qq_ingress_id,
            source=channel,
            channel=channel,
            kind="user_message",
            actor="user",
            occurred_at=float(message.get("timestamp") or time.time()),
        )
        from core.event_context_observer import record as _record_event_context
        _record_event_context(stage="ingress", disposition="accepted", context=_event_context)
    except Exception as _context_err:
        _log_error("main.handle_message.event_context", _context_err)
        return

    # ── 步骤2：会话状态由共用 pre-tool router 消费 ───────────────────────────
    state = ss.get(session_key)

    # ── 步骤2.6：处理图片和文件 ─────────────────────────────────────────────
    # trusted_user_text 必须在媒体拼接之前捕获：probe 只能消费原始用户输入，
    # 不得混入 media_context（媒体抽取文本只进 prompt，不进 probe）。
    _trusted_user_text = content

    image_urls = message.get("image_urls", [])
    file_info = message.get("file_info")
    media_context = ""
    media_refs: list[dict[str, str]] = []
    audio_result = None
    if message.get("audio_url"):
        from core.media_processor import process_audio_url
        audio_result = await process_audio_url(message["audio_url"])
        if audio_result:
            # 转写文本就是用户说的话本身：成为纯净 user_text，不再借
            # media_context 拼接；未听清护栏才是模型上下文（见下方分流）。
            content = audio_result["text"] + ("\n" + content if content else "")
        else:
            media_context = "（语音未能听清，不要猜测内容或语调）"
        media_refs.append({"kind": "audio", "availability": "available" if audio_result else "unavailable"})

    if file_info:
        try:
            from core.media_processor import process_file_with_evidence
            file_text, file_ref = await process_file_with_evidence(file_info, uid=user_id, char_id=_char_id)
            media_refs.append(file_ref)
            if file_text:
                fname = file_info.get("name", "文件")
                from core.media_processor import document_upload_context
                media_context = document_upload_context(file_text, fname, file_ref.get("sha256", ""), uid=user_id, char_id=_char_id)
                logger.info(f"[handle_message] 文件已读取: {fname} {len(file_text)}字")
            else:
                reason = file_ref.get("error", "file_unavailable")
                media_context = f"用户上传文件未能处理（{reason}）；没有可读正文，不能声称已看过。TXT/MD/DOCX 超过50万字符请分卷，旧 DOC 请转 DOCX。"
        except Exception as e:
            _log_error("handle_message.file", e)

    if image_urls and not media_context:
        try:
            from core.media_processor import process_image_with_evidence
            img_desc, image_ref = await process_image_with_evidence(image_urls[0], content, uid=user_id, char_id=_char_id)
            media_refs.append(image_ref)
            if img_desc:
                # 工单 B 防串图：带指纹短码标明这是本轮新图，并声明历史里的
                # 旧图描述属于过去轮次，不得当作本轮图片内容。
                _fp = (image_ref.get("sha256") or "")[:8] or "unknown"
                media_context = (
                    f"（你发来了一张图片[本轮新图·指纹 {_fp}]，图片内容：{img_desc}，回应必须细腻且有分量；"
                    "历史对话中对其他图片的描述属于过去轮次，不要当作这张图的内容）"
                )
                logger.info(f"[handle_message] 图片已识别: {img_desc[:50]}")
            else:
                # 工单 B：识别失败不许静默跳过（此前 fail-open，模型只能说
                # 「没收到图片」）。失败原因走 core/errors 登记码（image_ref
                # 的 error 字段已在 media_processor 边界映射到登记码）。
                _reason = image_ref.get("error", "media.provider_unavailable")
                media_context = (
                    f"用户发来了一张图片，但这次没能看清（{_reason}）；不能声称看过这张图，"
                    "也不要把之前图片的内容当作这张图的内容。"
                )
                logger.warning(f"[handle_message] 图片未识别: {_reason}")
        except Exception as e:
            _log_error("handle_message.image", e)
            media_context = (
                "用户发来了一张图片，但这次没能看清（media.provider_unavailable）；不能声称看过这张图，"
                "也不要把之前图片的内容当作这张图的内容。"
            )

    # media_context（文档摘录 / 图片描述 / 文件失败说明 / ASR 护栏）是模型
    # 上下文而非用户正文：经 build_prompt 的 12_turn_context 独立层注入，
    # 不再拼进 content 落盘。content 至此恒为纯净 user_text（语音轮为转写）。
    turn_context_texts = [media_context] if media_context else []

    # ── 步骤3–9：conversation_lock 内串行执行（R1）──────────────────────────
    # conversation_lock 保证多端（QQ / desktop / mobile）不并行跑同一用户的 pipeline。
    # 同时保证 scope freeze 的一致性：同一把锁内 char_id 不会被另一轮入侵。
    from core.conversation_gate import conversation_lock
    # N2-B: qq envelope 提前构造，供 thinking helper 传入 envelope 参数
    from core.write_envelope import stamp_qq as _stamp_qq_early
    _qq_envelope = ingress.envelope if ingress else _stamp_qq_early()
    from core.tools.dream_recall import bind as bind_recall
    from contextlib import AsyncExitStack
    async with (nullcontext() if ingress and ingress.lock_owned else conversation_lock(user_id)), AsyncExitStack() as stack:
        stack.enter_context(bind_recall(user_id, _char_id, enabled=not is_group))
        # ── 步骤3：统一 pre-tool routing ─────────────────────────────────────
        _loop_active = tool_dispatcher.tool_loop_active(user_id)

        from core.pretool_router import route_pretool
        _pretool = await route_pretool(
            trusted_user_text=_trusted_user_text,
            uid=user_id,
            char_id=_char_id,
            channel=channel,
            target_id=str(target_id),
            is_group=is_group,
            session_state=state,
            tool_loop_enabled=_loop_active,
            # Path A exposure is resolved centrally and is identical for QQ,
            # desktop, and mobile.  The transport no longer chooses categories.
            categories=None,
            before_execute=None,
            allowed_tool_names=ingress.allowed_tool_names if ingress else None,
        )
        if _pretool.should_stop_for_user_input:
            request = (
                _pretool.confirmation_request
                or _pretool.missing_parameter_request
                or _pretool.direct_response
            )
            if request:
                if ingress:
                    await ingress.send_segments(target_id, [request], is_group)
                else:
                    await text_output.send(target_id, [request], is_group)
            return
        tool_result_text = _pretool.prompt_tool_result
        _fast_path_exclude_tools = _pretool.exclude_tools
        if _pretool.selected_tool == "read_diary" and tool_result_text:
            _pipeline.character_state.write_author_note(_char_id, (
                "【日记回应规则】你刚刚读完了她的日记，这是她真实写下的内心世界。"
                "回应必须细腻且有分量：①摘取日记中具体的细节或句子来回应，不要泛泛而谈；"
                "②说出你读完之后真实的感受，可以是心疼、好奇、被击中、想多了解；"
                "③可以追问日记里没写完的事；"
                "④回应长度不少于150字，不要因为克制就缩短回应。"
            ))

        # ── 步骤4：拉取上下文（并发）────────────────────────────────────────
        logger.debug("[handle_message] 并发拉取上下文...")
        context = await _pipeline.context.fetch(user_id, content, group_id, frozen_scope=_frozen_scope)

        # ── 步骤5：组装 prompt ───────────────────────────────────────────────
        logger.debug("[handle_message] 组装 prompt...")
        messages, _meta = _pipeline.build_prompt(
            user_id,
            content,
            context,
            tool_result=tool_result_text,
            tool_result_status=_pretool.execution_status if _pretool.tool_results else None,
            tool_result_generated_at=_pretool.tool_result_generated_at,
            tool_call_required=_pretool.must_call_tool,
            required_tool_names=_pretool.required_tool_names,
            channel=channel,
            char_id=_char_id,
            turn_context_texts=turn_context_texts,
        )
        from core.chat_images import attach
        attach(messages, media_refs)
        _cu_prompt = _pretool.computer_use_prompt()
        if _cu_prompt:
            messages.insert(max(0, len(messages) - 1), _cu_prompt)

        if audio_result:
            from core.audio_perception import impression, prompt_hint
            with impression(audio_result):
                messages.append(prompt_hint())

        # ── 步骤6：调用主 LLM ────────────────────────────────────────────────
        logger.debug("[handle_message] 调用主 LLM...")
        if _loop_active:
            from channels import desktop_ws as _desktop_ws
            raw_reply = await _pipeline.tools.run(
                messages, uid=user_id, char_id=_char_id, session_state=state, is_group=is_group,
                exclude_tools=_fast_path_exclude_tools,
                tool_call_required=_pretool.must_call_tool,
                required_tool_names=_pretool.required_tool_names,
                media_refs=media_refs,
                tool_event_observer=_desktop_ws.push_tool_status,
                **({"allowed_tool_names": ingress.allowed_tool_names} if ingress else {}),
            )
        else:
            try:
                raw_reply = await _pipeline.generation.run_llm(messages, char_id=_char_id)
            except Exception as _llm_err:
                # E0-02: LLM failure ends this turn with a logged system
                # failure — no assistant message is fabricated or sent.
                _log_error("main.handle_message.run_llm", _llm_err)
                return
        try:
            from core.observe.prompt_capture import update_llm_output as _upd_prompt_out
            _upd_prompt_out(user_id, raw_reply)
        except Exception:
            pass
        logger.debug("[handle_message] LLM 回复长度=%d", len(raw_reply) if raw_reply else 0)

        # ── 步骤7：后处理回复 ────────────────────────────────────────────────
        segments = response_processor.process(raw_reply, context["_scoped_character"].name)
        memory_segments = response_processor.process_memory_copy(
            raw_reply, context["_scoped_character"].name,
        )
        logger.debug(f"[handle_message] 后处理完成，共 {len(segments)} 段")
        if not segments:
            logger.warning("[handle_message] LLM 回复经处理后为空，本轮不发送")
            return

        # ── 步骤8+9：QQ reality reply adapter ──────────────────────────────
        # visible strip → send → memory pre-scrub → post_process → capture_turn (authority)
        from core.coplay.session import is_active as _coplay_is_active
        await _qq_reality_reply_adapter(
            segments, user_id, content, target_id, is_group,
            frozen_scope=_frozen_scope,
            pending_paths=_meta.get("pending_paths", []),
            memory_reply="\n".join(memory_segments),
            web_echo=bool(context.get("web_recall_result")),
            dream_injected=bool(context.get("_dream_injected")),
            shown_cues=context.get("_shown_cues", ()),
            forced_dream_id=context.get("_forced_dream_id", "") if str(user_id) == _owner_id_dg else "",
            coplay_echo=_coplay_is_active(user_id, char_id=_char_id),
            loop_executed=_loop_active,
            raw_user_text=_trusted_user_text,
            media_refs=media_refs,
            event_context=_event_context,
            **({"ingress": ingress} if ingress else {}),
        )


# ═══════════════════════════════════════════════════════════════════════════════
# 辅助函数
# ═══════════════════════════════════════════════════════════════════════════════

async def _reply_with_tool_result(
    tool_result: str,
    user_id: str,
    target_id: str,
    is_group: bool,
    frozen_scope=None,
    event_context=None,
):
    """工具确认流程结束后，用完整 prompt 生成角色语气回复。

    frozen_scope: 本轮入口处已冻结的 MemoryScope（N1）。
      传入时跳过内部 char refresh，使用同一轮的 char_id。
      不传时退化到老行为（内部自行刷新，兼容直接调用场景）。
    """
    from core.memory import short_term, user_profile, group_context
    from core import user_relation, response_processor
    from core.error_handler import log_error
    from core.conversation_gate import conversation_lock

    group_id = target_id if is_group else None

    # P1-0A: use frozen_scope char_id if available (N1 scope freeze);
    # otherwise resolve active character — fail-loud if invalid.
    if frozen_scope is not None:
        _char_id = frozen_scope.character_id
    else:
        try:
            _pipeline.character_state.refresh()
        except (ValueError, RuntimeError) as _char_err:
            log_error("main._reply_with_tool_result.char_refresh", _char_err)
            return
        from core.memory.scope import MemoryScope
        _char_id = _pipeline.character_state.current_character_id()
        frozen_scope = MemoryScope.reality_scope(user_id, _char_id)

    from core.character_loader import load as load_character
    character_snapshot = _pipeline.character_state.context_snapshot()
    turn_character = (character_snapshot.character if character_snapshot.active_character_id == _char_id
                      else load_character(_char_id))
    context = {
        "_scoped_character": turn_character,
        "history":             short_term.load_for_prompt(user_id, char_id=_char_id),
        "profile":             user_profile.load(user_id, char_id=_char_id),
        "relation":            user_relation.get_relation(user_id, char_id=_char_id),
        "group_context":       group_context.get_recent(group_id, char_id=_char_id),
        "user_identity_text":  "",
        "event_search_result": "",
        "lore_entries":        [],
    }
    # Synthetic user-turn label; actual user input ("确认" / supplementary text)
    # is not forwarded here — build_prompt uses the same placeholder.
    _turn_content = "（工具已执行，请告知结果）"

    # R1: wrap pipeline steps in conversation_lock for serialisation consistency.
    async with conversation_lock(user_id):
        messages, _meta = _pipeline.build_prompt(
            user_id, _turn_content, context, tool_result=tool_result, channel="qq",
            char_id=_char_id,
        )
        try:
            raw_reply = await _pipeline.generation.run_llm(messages, char_id=_char_id)
        except Exception as e:
            log_error("main._reply_with_tool_result.llm", e)
            return

        segments = response_processor.process(raw_reply, context["_scoped_character"].name)
        memory_segments = response_processor.process_memory_copy(
            raw_reply, context["_scoped_character"].name,
        )
        if not segments:
            logger.warning("[_reply_with_tool_result] 处理后回复为空，不发送")
            return

        # QQ tool-reply: visible send + memory pre-scrub → post_process → capture_turn (authority)
        from core.coplay.session import is_active as _coplay_is_active
        await _qq_reality_reply_adapter(
            segments, user_id, _turn_content, target_id, is_group,
            frozen_scope=frozen_scope,
            pending_paths=_meta.get("pending_paths", []),
            memory_reply="\n".join(memory_segments),
            coplay_echo=_coplay_is_active(user_id, char_id=_char_id),
            event_context=event_context,
        )



# ═══════════════════════════════════════════════════════════════════════════════
# 群聊隔离路径（不写主记忆）
# ═══════════════════════════════════════════════════════════════════════════════

async def _handle_group_message(
    group_id: str,
    sender_name: str,
    content: str,
    target_id: str,
    *, char_id: str | None = None,
) -> None:
    """
    群聊隔离路径：只读 group_context + 角色卡生成回复，直发后追加到 group_context。
    不触发 record_assistant_turn / capture_turn / fixation 等主记忆写入。
    """
    from core.memory import group_context as _gc
    from core.output import text_output
    from core import response_processor
    from core.response_processor import strip_render_tags as _strip_rt
    from core.conversation_gate import conversation_lock
    from core.error_handler import log_error as _log_error

    if _pipeline is None:
        logger.error("[group_message] pipeline 未初始化，跳过群消息 group=%s", group_id)
        return

    from core.character_loader import load as load_character
    snapshot = _pipeline.character_state.context_snapshot()
    char_id = char_id or snapshot.active_character_id
    char = snapshot.character if char_id == snapshot.active_character_id else load_character(char_id)

    # 组装最简 system prompt：角色卡 + 群聊定位
    parts: list[str] = []
    if char.system_prompt:
        parts.append(char.system_prompt)
    if char.description:
        parts.append(f"外貌与背景：{char.description}")
    if char.personality:
        parts.append(f"性格：{char.personality}")
    parts.append(
        "【群聊模式】你现在在QQ群聊里，以轻松自然的方式参与群聊。"
        "回复简短有趣为主，不要写独白或旁白动作描述。"
    )

    # 拼入最近群聊历史（不含刚追加的当前消息，那条作为 user turn）
    recent = _gc.get_recent(group_id, char_id=char_id)
    history = recent[:-1] if recent else []
    if history:
        ctx_lines = "\n".join(
            f"[{m.get('timestamp', '')}] {m.get('sender_name', '')}: {m.get('content', '')}"
            for m in history
        )
        parts.append(f"以下是最近的群聊记录（供参考）：\n{ctx_lines}")

    system_prompt = "\n\n".join(parts)
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"[{sender_name}] {content}"},
    ]

    async with conversation_lock(f"group_{group_id}"):
        try:
            raw_reply = await _pipeline.generation.run_llm(messages, char_id=char_id)
        except Exception as _e:
            _log_error("group_message.run_llm", _e)
            return

        if not raw_reply:
            logger.warning("[group_message] LLM 回复为空 group=%s", group_id)
            return

        segments = response_processor.process(raw_reply, char.name)
        if not segments:
            logger.warning("[group_message] 回复处理后为空 group=%s", group_id)
            return

        clean = [s for s in (_strip_rt(seg) for seg in segments) if s]
        if not clean:
            logger.warning("[group_message] strip 后为空 group=%s", group_id)
            return

        logger.info("[group_message] 发送群 %s 共 %d 段", group_id, len(clean))
        try:
            await text_output.send(target_id, clean, is_group=True)
        except Exception as _e:
            _log_error("group_message.send", _e)
            return

        # 把机器人回复追加进群上下文，供下轮参考（可丢弃，不写主记忆）
        _gc.append(group_id, char.name, "\n".join(clean), char_id=char_id)


# ═══════════════════════════════════════════════════════════════════════════════
# QQ LLM_ASSISTANT_REPLY 统一出口
# ═══════════════════════════════════════════════════════════════════════════════

async def _qq_reality_reply_adapter(
    segments: list[str],
    user_id: str,
    user_content: str,
    target_id: str,
    is_group: bool,
    frozen_scope,
    pending_paths: list | None = None,
    web_echo: bool = False,
    dream_injected: bool = False,
    shown_cues: tuple[str, ...] = (),
    forced_dream_id: str = "",
    coplay_echo: bool = False,
    loop_executed: bool = False,
    memory_reply: str | None = None,
    raw_user_text: str | None = None,
    media_refs: list[dict] | None = None,
    event_context=None,
    ingress=None,
) -> None:
    """
    QQ LLM_ASSISTANT_REPLY 统一出口（R1-D: turn_sink 统一链路）。

    handle_message（普通 LLM 回复）和 _reply_with_tool_result（工具确认 LLM 回复）
    共用此 adapter：

      record_assistant_turn（turn_sink 统一链路）
        → scrub + post_process → capture_turn（REALITY_MEMORY 权威 scrub 点）
      → REALITY_VISIBLE strip → QQ send（text_output.send）

    顺序拍板（审计§四/裁定 2026-07-08）：轮次完整性 > 投递确认，先写记忆后发送。
    宁可"她没看到但角色记得"（发送失败，记忆已写入，下一轮语境自洽），
    不可"她看到了但我忘了"（原顺序下 send 失败会直接 return，记忆完全不写）。
    record 失败仍 fail-open（不做补偿删除、不做重发队列），之后照常尝试 send。

    只处理 LLM_ASSISTANT_REPLY。Dream guard / SYSTEM_SHORT_TEXT /
    TOOL_CONFIRMATION_PROMPT 等系统短文本继续直发，不经此 adapter，不写 memory。

    fanout=[]: visible send 由本函数自己调用 text_output.send，turn_sink 不重复发送。
    bypass_gate=True: adapter 调用方已在 conversation_lock 内，无需重入。
    loop_executed（Brief 28）：本轮是否走了 tool loop，透传给 record_assistant_turn。
    """
    from core.response_processor import strip_render_tags as _strip_rt
    from core.output import text_output
    from core.turn_sink import record_assistant_turn as _record_turn, TurnSource
    from core.write_envelope import stamp_qq
    from core.error_handler import log_error as _log_error

    # REALITY_VISIBLE: strip render/NMP tags for QQ visible output; preserve
    # action descriptions for chat texture (heavy scrub only on memory path below).
    clean = [s for s in (_strip_rt(seg) for seg in segments) if s]
    if not clean:
        logger.warning("[qq_reality_reply_adapter] 回复 strip 后为空，不发送 uid=%s", user_id)
        return

    # Route memory write through turn_sink unified chain — BEFORE visible send.
    # scrub_reality_output_text + capture_turn (authority scrub) live inside
    # record_assistant_turn → pipeline.post_process → capture_turn.
    # fanout=[] avoids double-send (visible send happens below via text_output.send).
    # bypass_gate=True: already inside conversation_lock from the call site.
    try:
        await _record_turn(
            assistant_text=memory_reply if memory_reply is not None else "\n".join(segments),
            uid=user_id,
            source=TurnSource.USER_CHAT,
            user_text=user_content,
            fanout=[],
            bypass_gate=True,
            envelope=ingress.envelope if ingress else stamp_qq(),
            # target_id in post_process is a QQ media destination, not a
            # general reply address. Keep other transport addresses out.
            target_id=target_id if ingress is None else "",
            is_group=is_group,
            pending_paths=pending_paths,
            frozen_scope=frozen_scope,
            effects=_pipeline.effects,
            web_echo=web_echo,
            dream_injected=dream_injected,
            **({"shown_cues": shown_cues} if shown_cues else {}),
            forced_dream_id=forced_dream_id,
            coplay_echo=coplay_echo,
            loop_executed=loop_executed,
            event_channel=ingress.channel if ingress else "qq",
            visible_assistant_text="\n".join(clean),
            raw_user_text=raw_user_text,
            media_refs=media_refs,
            event_context=event_context,
        )
    except Exception as _ts_err:
        _log_error("qq_reality_reply_adapter.turn_sink", _ts_err)
        from core import silent_failure
        silent_failure.note("turn_sink.record_assistant_turn", _ts_err)
        logger.error(
            "[qq_reality_reply_adapter] turn_sink 异常（记忆写入可能丢失）uid=%s: %s",
            user_id, _ts_err,
        )

    logger.debug(
        "[qq_reality_reply_adapter] 发送到 %s%s 共 %d 段",
        "群" if is_group else "私聊", target_id, len(clean),
    )
    try:
        if ingress:
            await ingress.send_segments(target_id, clean, is_group)
        else:
            await text_output.send(target_id, clean, is_group)
    except Exception as e:
        _log_error("qq_reality_reply_adapter.send", e)
        logger.error(
            "[qq_reality_reply_adapter] 发送异常 uid=%s: %s: %s",
            user_id, type(e).__name__, e,
        )
        return


# ═══════════════════════════════════════════════════════════════════════════════
# 主入口
# ═══════════════════════════════════════════════════════════════════════════════

async def _run_long_lived_service(name: str, service) -> None:
    """Keep one optional service failure from cancelling sibling services."""
    try:
        await service
    except asyncio.CancelledError:
        raise
    except (SystemExit, Exception) as exc:
        from core.error_handler import log_error

        log_error(f"runtime_service.{name}", exc)
        logger.error(
            "长期服务 %s 已退出，其他服务继续运行: %s: %s",
            name,
            type(exc).__name__,
            exc,
        )


async def main():
    from core import xiaohongshu_service
    try:
        await _main_with_services()
    finally:
        await xiaohongshu_service.shutdown()


async def _main_with_services():
    logger.info("=" * 60)
    logger.info("  Emerald-Presence 启动中...")
    logger.info("=" * 60)

    _init_modules()

    # Recover durable Agent Runtime tasks before workers or scheduler producers
    # can claim work. A running task from another process is finalized as
    # outcome_unknown; this hook never replays side effects.
    try:
        from core.agent_runtime.task_manager import recover_all_tasks

        recovery = recover_all_tasks()
        logger.info("Agent Runtime task recovery complete: %s", recovery)
        from core.agent_runtime.work_sessions import recover_all_work_sessions
        work_recovery = recover_all_work_sessions()
        logger.info("Agent Runtime work-session recovery complete: %s", work_recovery)
        from core.agent_runtime.agent_tasks import resume_queued_tasks
        agent_task_recovery = await resume_queued_tasks()
        logger.info("Agent Runtime executable-task recovery complete: %s", agent_task_recovery)
        from core.agent_runtime.browser import start_worker as _start_browser_worker
        await _start_browser_worker()
    except Exception:
        logger.warning("Agent Runtime task recovery failed closed", exc_info=True)

    # Long-running hardware actions own explicit startup/recovery and shutdown
    # cleanup; tools only enqueue jobs after this lifecycle hook runs.
    from core.hardware import jobs as _hardware_jobs
    await _hardware_jobs.startup()
    logger.info("硬件后台任务管理器已启动")

    # Private-state backups only proceed when this lifecycle marker confirms
    # that the service is offline.  It is removed on normal shutdown and is
    # explicitly excluded from snapshots as ephemeral process state.
    from core.runtime_service_state import mark_running as _mark_service_running
    _mark_service_running(installation_root=Path.cwd())

    from core.config_loader import get_config
    cfg = get_config()

    if cfg.get("logging", {}).get("console_quiet", True):
        from admin.log_filter import install_console_quiet_mode
        install_console_quiet_mode()

    from core import session_state
    session_state.start_cleanup_task()
    logger.info("会话超时清理任务已启动")

    # 本地 STT 预热（工单 B）：只在实际会用本地引擎时跑，fire-and-forget，
    # 不 await；失败不影响启动，首次请求会自己重试一次冷启动。
    from core import stt_local as _stt_local
    asyncio.create_task(_stt_local.warmup_async())

    # MCP 客户端（Brief 29 · 4）：mcp_servers.enabled=false（默认）时零开销直接返回
    from core import mcp_client
    await mcp_client.init_mcp_servers()

    # slow_queue worker 必须在调度器（可能 enqueue）之前启动
    from core.post_process import slow_queue as _slow_queue
    _slow_queue.start_worker()

    from core.autonomy.runner import set_tool_status_observer
    from channels.desktop_ws import push_tool_status
    set_tool_status_observer(push_tool_status)

    # 主动行为调度器
    from core.scheduler.loop import start as start_scheduler
    start_scheduler()
    logger.info("主动行为调度器已启动")

    standalone_mode = cfg.get("standalone_mode", False)

    # 注册通道
    from channels.registry import register as _reg_channel
    from channels.desktop import DesktopChannel
    from channels.mobile import MobileChannel
    from channels.device import DeviceChannel
    _desktop_channel = DesktopChannel()
    _reg_channel(_desktop_channel)
    _mobile_channel = MobileChannel()
    _reg_channel(_mobile_channel)
    _device_channel = DeviceChannel()
    _reg_channel(_device_channel)

    # Startup owns the service even when disabled, so admin hot enable does not
    # need a restart or implicitly start NapCat in standalone mode.
    from core.wechat_service import install_service
    from channels.wechat import WeChatChannel
    _wechat_service = install_service(handle_message)
    _reg_channel(WeChatChannel(_wechat_service))

    from core.qq_service import install_service as _install_qq_service
    from channels.qq import QQChannel
    _qq_service = _install_qq_service(handle_message)
    _reg_channel(QQChannel(str(cfg.get("scheduler", {}).get("owner_id", ""))))
    if standalone_mode:
        _desktop_channel.set_active(True)

    # Brief 170: resume durable Dream -> Reality continuations after all
    # channels are registered, without routing them through scheduler gating.
    try:
        from core.dream.reality_continuation import start_recovery_task

        start_recovery_task()
    except Exception:
        logger.warning("Dream Reality continuation recovery failed to start", exc_info=True)

    try:
        from core.dream.closeout import start_recovery_task as start_closeout_recovery

        start_closeout_recovery()
    except Exception:
        logger.warning("Dream closeout recovery failed to start", exc_info=True)

    tasks = []
    _qq_task = asyncio.create_task(_run_long_lived_service("qq", _qq_service.run()))
    tasks.append(_qq_task)
    from core.activity.minecraft import install_service as _install_minecraft
    _minecraft_service = _install_minecraft()
    _minecraft_task = asyncio.create_task(_run_long_lived_service("minecraft", _minecraft_service.run()))
    tasks.append(_minecraft_task)
    _wechat_task = asyncio.create_task(_run_long_lived_service("wechat", _wechat_service.run()))
    tasks.append(_wechat_task)
    if cfg.get("hds_local", {}).get("enabled") is True:
        from admin.hds_server import start as start_hds_local
        tasks.append(asyncio.create_task(_run_long_lived_service("hds_local", start_hds_local())))
    from core import xiaohongshu_service
    await xiaohongshu_service.startup()
    admin_cfg = cfg.get("admin", {})
    if admin_cfg.get("enabled", False) and admin_cfg.get("auto_start", True):
        logger.info("管理面板已启用，正在启动...")
        from admin.admin_server import start_admin_server
        tasks.append(asyncio.create_task(_run_long_lived_service("admin", start_admin_server())))
    else:
        logger.info("管理面板未启用（config.admin.enabled 或 auto_start 为 false）")

    logger.info("Bot 已就绪，等待消息...")
    logger.info("=" * 60)

    from core.life_records import worker as _life_records_worker
    life_records_task = asyncio.create_task(_life_records_worker())
    try:
        await asyncio.gather(*tasks)
    except KeyboardInterrupt:
        logger.info("收到退出信号，Bot 正在关闭...")
    except Exception as e:
        from core.error_handler import log_error
        log_error("main", e)
        logger.error(f"主循环异常退出: {e}")
    finally:
        _qq_task.cancel()
        await asyncio.gather(_qq_task, return_exceptions=True)
        _wechat_task.cancel()
        await asyncio.gather(_wechat_task, return_exceptions=True)
        _minecraft_task.cancel()
        await asyncio.gather(_minecraft_task, return_exceptions=True)
        life_records_task.cancel()
        await asyncio.gather(life_records_task, return_exceptions=True)
        from core.dream.scenario_reconciler import shutdown as _shutdown_scenario_reconciler
        await _shutdown_scenario_reconciler()
        await _hardware_jobs.shutdown()
        from core.hardware import buttplug_client as _buttplug_client
        await _buttplug_client.disconnect()
        await _slow_queue.shutdown()
        await mcp_client.shutdown_mcp_servers()
        try:
            from core.agent_runtime.agent_tasks import shutdown as _stop_agent_tasks
            await _stop_agent_tasks()
            from core.agent_runtime.device_file_agent import shutdown as _stop_device_file_agent
            await _stop_device_file_agent()
            from core.agent_runtime.sandbox_tasks import shutdown as _stop_sandbox_tasks
            await _stop_sandbox_tasks()
        except Exception:
            logger.warning("Agent Runtime executable-task workers failed to stop", exc_info=True)
        try:
            from core.agent_runtime.browser import stop_worker as _stop_browser_worker
            await _stop_browser_worker()
        except Exception:
            logger.warning("Agent Runtime browser worker failed to stop", exc_info=True)
        from core.runtime_service_state import clear_marker as _clear_service_marker
        _clear_service_marker()
        from core.llm_failover import mark_shutdown
        mark_shutdown()
        from core.runtime_warning_log import shutdown_runtime_warning_handler
        shutdown_runtime_warning_handler()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "backup-state":
        from core.backup_state import main as backup_state_main
        sys.exit(backup_state_main(sys.argv[2:]))
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Bot 已停止")
