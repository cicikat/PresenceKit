"""Read-only deployment capability and preflight projections."""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path

from fastapi import APIRouter, Depends

from admin.auth import require_scopes
from core.config_loader import get_config
from core.deployment_capabilities import capability_projection, deployment_mode
from core.sandbox import get_paths

router = APIRouter()


def _persistent_root_state() -> str:
    root = get_paths().root_dir()
    if not root.exists():
        return "missing"
    return "writable" if os.access(root, os.W_OK) else "read_only"


def deployment_capability_projection() -> dict:
    from channels import desktop_ws

    ack_at = desktop_ws.get_last_ack_time()
    rows = capability_projection(
        desktop_ws_online=desktop_ws.is_connected(),
        last_ack_at=ack_at,
    )
    return {
        "mode": deployment_mode(),
        "desktop_ws_online": desktop_ws.is_connected(),
        "capabilities": [
            {
                "logical_name": row.logical_name,
                "status": row.status,
                "reason": row.reason,
                "last_ack_at": row.last_ack_at,
            }
            for row in rows
        ],
    }


@router.get("/observability/deployment-capabilities", summary="Read deployment capability projection")
async def get_deployment_capabilities(_auth=Depends(require_scopes("state.read"))):
    return deployment_capability_projection()


@router.get("/system/deployment-preflight", summary="Read redacted deployment preflight")
async def get_deployment_preflight(_auth=Depends(require_scopes("state.read"))):
    cfg = get_config()
    admin_cfg = cfg.get("admin", {}) if isinstance(cfg.get("admin"), dict) else {}
    reverse_proxy = cfg.get("reverse_proxy", {})
    reverse_proxy = reverse_proxy if isinstance(reverse_proxy, dict) else {}
    mode = deployment_mode(cfg)
    capabilities = deployment_capability_projection()
    blocked = [
        row["logical_name"] for row in capabilities["capabilities"]
        if row["status"] == "disabled"
    ]
    frozen = [
        row["logical_name"] for row in capabilities["capabilities"]
        if row["status"] == "frozen"
    ]
    tls_declared = bool(cfg.get("tls") or cfg.get("https") or cfg.get("wss") or reverse_proxy.get("tls"))
    owner_id = str(cfg.get("scheduler", {}).get("owner_id", "owner"))
    from core import owner_turn_receipts
    from core.owner_turn_service import is_currently_inflight

    owner_turn_summary = owner_turn_receipts.summary(is_inflight=is_currently_inflight)
    return {
        "mode": mode,
        "bind": {
            "host": str(admin_cfg.get("host") or "127.0.0.1"),
            "public_listener": str(admin_cfg.get("host") or "127.0.0.1") not in {"127.0.0.1", "localhost"},
        },
        "tls_wss_declared": tls_declared,
        "persistent_data": _persistent_root_state(),
        "desktop_ws": "online" if capabilities["desktop_ws_online"] else "offline",
        "disabled_capabilities": blocked,
        "frozen_capabilities": frozen,
        "owner_turns": owner_turn_summary,
        "port_scan": "not_performed",
        "credentials": "redacted",
    }

def _sandbox_readiness(cfg):
    from core.agent_runtime.sandbox_contracts import sandbox_config_snapshot

    state = sandbox_config_snapshot(cfg)
    required = {"remote_http": "sandbox.endpoint", "local_docker": "sandbox.local_docker_enabled"}
    missing = [] if state["configured"] else [required.get(state["provider"], "sandbox.provider")]
    return {"tool_permission": state["enabled"], "missing": missing, "connection": "unknown"}


def _video_readiness(cfg):
    from core.video_call import connection_state

    state = connection_state(cfg)
    reason = state.get("blocking_reason")
    if state.get("retry_after_seconds"):
        reason = "backoff"
    elif state.get("effective"):
        reason = "configured"
    elif reason not in {"not_routed", "vision_connection_required", "connection_not_ready",
                       "chat_completions_required", "loopback_http_required"}:
        reason = "unknown"
    return {"route": reason, "device": "unknown"}


async def _weekly_readiness(auth):
    from admin.routers.observability import mail_weekly_state

    state = await mail_weekly_state(auth)
    for key, reason in (("enabled", "disabled"), ("scheduler_enabled", "scheduler_disabled"),
                        ("scope_ready", "scope_missing"), ("configured", "mail_missing")):
        if not state.get(key):
            return reason
    weekly = state.get("weekly") or {}
    if weekly.get("status") in {"sent", "outcome_unknown"}:
        return weekly["status"]
    if float(weekly.get("next_attempt_ts") or 0) > time.time():
        return "backoff"
    if weekly.get("status") == "failed":
        return "failed"
    return "pending" if state.get("in_weekly_window") else "outside_window"


@router.get("/system/deployment-readiness", summary="部署依赖及业务就绪状态（不发起探测或任务）")
async def get_deployment_readiness(auth=Depends(require_scopes("admin"))):
    from core import credential_vault
    from core.backup_state import service_state

    cfg = get_config()
    result = {"gateway": {"runtime": "unknown"}, "backup": "unknown", "weekly": "unknown"}
    for key, project in (("sandbox", _sandbox_readiness), ("video", _video_readiness),
                         ("vault", credential_vault.readiness)):
        try:
            result[key] = project(cfg)
        except Exception:
            result[key] = {}
    try:
        result["weekly"] = await _weekly_readiness(auth)
    except Exception:
        pass
    try:
        result["backup"] = (await asyncio.to_thread(service_state, Path.cwd())).value
    except Exception:
        pass
    return result
