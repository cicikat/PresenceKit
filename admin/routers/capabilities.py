"""桌面能力只读投影（桌面 v5 Phase 2.2）。

``GET /capabilities/mcp``：MCP 服务脱敏摘要，``state.read`` scope 即可读，
不需要也不得要求 ``admin``。字段白名单见 ``core.mcp_projection``。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from admin.auth import require_scopes
from core.mcp_projection import list_mcp_capabilities

router = APIRouter()


@router.get("/capabilities/mcp", summary="MCP 服务只读状态投影（脱敏）")
async def get_mcp_capabilities(auth=Depends(require_scopes("state.read"))):
    return {"servers": list_mcp_capabilities()}
