"""MCP 外部工具的管理面配置、连接测试与热重载（Brief 110）。"""
from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException
from admin.auth import require_scopes
from admin.character_dependencies import require_character_reader
from admin.config_control import read_config_file, write_config_file
from core.config_loader import get_config, get_config_path
from core.facade_compat import bind_module_functions
from admin.routers.settings_mcp_models import (
    McpMetadataMapping, McpMetadataOverride, McpDomainSelector, McpServerDraft,
    McpSettingsUpdate, McpToolPolicy, McpServerUpdate, McpConsoleInvoke,
)
from admin.routers import (
    settings_mcp_crud as _crud,
    settings_mcp_exposure as _exposure,
    settings_mcp_self_check as _self_check,
    settings_mcp_shared as _shared,
)
from admin.routers.settings_mcp_shared import _NAME_RE, _REMOTE_TRANSPORTS

router = APIRouter()
# Tests may override this path; production resolves the runtime loader's path.
CONFIG_FILE: Path | None = None
router.include_router(_crud.router)
router.include_router(_self_check.router)

# Rebind implementation functions into this namespace so legacy monkeypatches
# of CONFIG_FILE/get_config and helper exports keep working through the facade.
bind_module_functions(globals(), _shared, _exposure, _crud, _self_check)
