"""Process startup, module bootstrap, and long-lived service lifecycle."""
import asyncio
import logging
import os
import sys
from pathlib import Path
logger = logging.getLogger("main")
_pipeline = None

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

    async def _deliver_autonomy(*args, **kwargs):
        return await _autonomy_delivery(*args, pipeline=_pipeline, **kwargs)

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

    configure_autonomy_runtime_ports(
        loaded_role_reader=_pipeline_registry.get,
        scheduler_runtime_reader=_scheduler_runtime_status,
        delivery_channel_reader=lambda: len(_get_active_channels()),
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
