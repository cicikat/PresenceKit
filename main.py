"""Emerald-Presence process entry point and backwards-compatible facade."""
import asyncio
import logging
import os
import sys
import time
from pathlib import Path
from contextlib import nullcontext

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s", handlers=[logging.StreamHandler(sys.stdout)])
from admin.log_filter import install_asyncio_proactor_noise_filter, install_url_redaction_filter
install_url_redaction_filter()
for _name in ("httpx", "httpcore", "mcp"):
    logging.getLogger(_name).setLevel(logging.WARNING)
logger = logging.getLogger(__name__)
install_asyncio_proactor_noise_filter()
os.chdir(os.path.dirname(os.path.abspath(__file__)))

_pipeline = None
_registry: dict = {}
def register_pipeline(pipeline) -> None:
    _registry["pipeline"] = pipeline
def get_pipeline():
    return _registry.get("pipeline")

from core.pretool_router import FAST_PATH_TOOL_ALLOWLIST, fast_path_match as _fast_path_match
from core.ingress import qq_message_handler as _qq_handler
from core import bootstrap as _bootstrap
_check_admin_auth_startup_impl = _bootstrap._check_admin_auth_startup
_validate_data_root_contract_impl = _bootstrap._validate_data_root_contract
_init_modules_impl = _bootstrap._init_modules
_run_long_lived_service_impl = _bootstrap._run_long_lived_service
from core.qq_service import qq_reply_handler

_handler_group_impl = _qq_handler._handle_group_message
_handler_reply_impl = _qq_handler._reply_with_tool_result
_handler_adapter_impl = _qq_handler._qq_reality_reply_adapter

def _sync_handler():
    # Preserve legacy monkeypatch seams: handlers always observe main.* values.
    pipeline = globals().get("_pipeline")
    if pipeline is None:
        pipeline = getattr(_bootstrap, "_pipeline", None)
        if pipeline is not None:
            globals()["_pipeline"] = pipeline
    _qq_handler._pipeline = pipeline
    for _key in ("logger", "time", "nullcontext"):
        if _key in globals(): setattr(_qq_handler, _key, globals()[_key])
    _qq_handler._handle_group_message = globals().get("_handle_group_message", _handler_group_impl)
    _qq_handler._qq_reality_reply_adapter = globals().get("_qq_reality_reply_adapter", _handler_adapter_impl)

def _sync_bootstrap():
    if globals().get("_check_admin_auth_startup") is _check_admin_auth_startup:
        _bootstrap._check_admin_auth_startup = _check_admin_auth_startup_impl
    else: _bootstrap._check_admin_auth_startup = globals()["_check_admin_auth_startup"]
    if globals().get("_validate_data_root_contract") is _validate_data_root_contract:
        _bootstrap._validate_data_root_contract = _validate_data_root_contract_impl
    else: _bootstrap._validate_data_root_contract = globals()["_validate_data_root_contract"]
    _bootstrap.logger = logger
    _bootstrap._pipeline = _pipeline
    _bootstrap.handle_message = handle_message
    _bootstrap._init_modules = _init_modules_impl if globals().get("_init_modules") is _init_modules else globals()["_init_modules"]
    _bootstrap._run_long_lived_service = _run_long_lived_service_impl if globals().get("_run_long_lived_service") is _run_long_lived_service else globals()["_run_long_lived_service"]

def _check_admin_auth_startup(secret: str, has_tokens: bool) -> None:
    _sync_bootstrap(); return _check_admin_auth_startup_impl(secret, has_tokens)
def _validate_data_root_contract(cfg: dict, *, sandbox_mode: str) -> None:
    _sync_bootstrap(); return _validate_data_root_contract_impl(cfg, sandbox_mode=sandbox_mode)
def _init_modules():
    global _pipeline
    _sync_bootstrap(); _init_modules_impl()
    _pipeline = _bootstrap._pipeline

# Function signatures remain inspectable and dynamically resolve patched seams.
@qq_reply_handler
async def handle_message(message: dict, *, ingress=None):
    _sync_handler()
    return await _qq_handler.handle_message.__wrapped__(message, ingress=ingress) if hasattr(_qq_handler.handle_message, "__wrapped__") else await _qq_handler.handle_message(message, ingress=ingress)

async def _reply_with_tool_result(tool_result: str, user_id: str, target_id: str, is_group: bool, frozen_scope=None, event_context=None):
    _sync_handler(); return await _handler_reply_impl(tool_result,user_id,target_id,is_group,frozen_scope,event_context)
async def _handle_group_message(group_id: str, sender_name: str, content: str, target_id: str, *, char_id: str | None = None) -> None:
    _sync_handler(); return await _handler_group_impl(group_id,sender_name,content,target_id,char_id=char_id)
async def _qq_reality_reply_adapter(segments, user_id, user_content, target_id, is_group, frozen_scope, pending_paths=None, web_echo=False, coplay_echo=False, loop_executed=False, memory_reply=None, raw_user_text=None, media_refs=None, event_context=None, ingress=None) -> None:
    _sync_handler(); return await _handler_adapter_impl(segments,user_id,user_content,target_id,is_group,frozen_scope,pending_paths,web_echo,coplay_echo,loop_executed,memory_reply,raw_user_text,media_refs,event_context,ingress)

async def _run_long_lived_service(name: str, service) -> None:
    _sync_bootstrap(); return await _run_long_lived_service_impl(name, service)
async def _main_with_services():
    _sync_bootstrap(); return await _bootstrap._main_with_services()
async def main():
    _sync_bootstrap(); return await _bootstrap.main()

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "backup-state":
        from core.backup_state import main as backup_state_main
        sys.exit(backup_state_main(sys.argv[2:]))
    try: asyncio.run(main())
    except KeyboardInterrupt: logger.info("Bot 已停止")
