"""
tool loop 多步工具执行器配置接口（Brief 28 §3.7）
GET  /settings/tool-loop   — 读取当前 tool_loop 配置 + chat preset 是否支持 function_calling
POST /settings/tool-loop   — 更新 enabled / max_steps / categories / exclude_tools 并热重载
"""

from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StrictBool

from admin.auth import require_scopes
from admin.config_control import read_config_file, write_config_file, reload_after_write
from core.config_loader import get_config

router = APIRouter()
CONFIG_FILE: Path | None = None

_MAX_STEPS_MIN = 1
_MAX_STEPS_MAX = 8

_DEFAULTS = {
    "enabled": False,
    "max_steps": 5,
    "total_timeout_s": 300,
    "nudge_hint": "",
}


def _chat_preset_supports_fc() -> bool:
    """当前 chat preset 的 tool_call_mode 是否为 function_calling。

    只读 preset 配置字段，不走 get_model_client()（避免为了一次只读检查
    顺带建出真实的 AsyncOpenAI/httpx 客户端）。
    """
    from core.model_registry import _get_preset_config, _resolve_preset_name
    try:
        mp = _get_preset_config()
        preset_name = _resolve_preset_name("chat")
    except ValueError:
        return False
    preset = mp.get("presets", {}).get(preset_name, {})
    return preset.get("tool_call_mode", "function_calling") == "function_calling"


class ToolLoopUpdate(BaseModel):
    enabled: Optional[bool] = None
    stable_owner_prompt_prefix: Optional[bool] = None
    max_steps: Optional[int] = None
    categories: Optional[list[str]] = None
    exclude_tools: Optional[list[str]] = None
    total_timeout_s: Optional[int] = None
    nudge_hint: Optional[str | StrictBool] = None
    nudge_enabled: Optional[StrictBool] = None
    # Batch 04 · B2 预算分账（热更新；read/write 共用 max_steps 业务信封）
    retry_max_steps: Optional[int] = Field(None, strict=True, ge=0, le=4)
    read_max_steps: Optional[int] = Field(None, strict=True, ge=1, le=8)
    write_max_steps: Optional[int] = Field(None, strict=True, ge=1, le=8)
    closing_reserve_s: Optional[int] = Field(None, strict=True, ge=0, le=120)
    # 瘦执行器灰度（工具循环瘦身工单 2026-12-09）：默认关，关闭即回到旧循环
    slim_executor_enabled: Optional[StrictBool] = None
    slim_executor_categories: Optional[list[str]] = None


def _effective(cfg: dict) -> dict:
    """Configuration gates, not a promise that a future turn will dispatch."""
    from core import character_context, turn_evidence
    from core.owner_chat.slim_dispatch import read_categories, resolve_read_worker
    from core.owner_chat.tool_loop_steps import LoopBudget, effective_reserve
    from core.tool_runtime.registry import _TOOL_REGISTRY
    from core.tool_runtime.runtime_ports import loaded_tool_loop_override

    try:
        character = character_context.routing_character_id()
    except (ValueError, OSError):
        character = None
    facts = turn_evidence.diagnostic(cfg, character, False, None, False)
    budget = LoopBudget.from_config(cfg, int(cfg.get("max_steps", _DEFAULTS["max_steps"])))
    reserve = effective_reserve(float(cfg.get("total_timeout_s", _DEFAULTS["total_timeout_s"])), cfg)
    worker, reason = resolve_read_worker(character)
    slim = cfg.get("slim_executor") or {}
    allowed = set(slim.get("categories") or ())
    candidates = read_categories(_TOOL_REGISTRY)
    return {
        "read_steps": min(budget.read_max_steps, budget.max_business_steps),
        "write_steps": min(budget.write_max_steps, budget.max_business_steps),
        "read_inherits": cfg.get("read_max_steps") is None,
        "write_inherits": cfg.get("write_max_steps") is None,
        "retry_steps": budget.retry_max_steps,
        "reserve_s": round(reserve, 3),
        "character_override": loaded_tool_loop_override(),
        "orchestration_entry": facts["projection_enabled"],
        "orchestration_character": facts["projection_character"],
        "executor_configured": bool(worker),
        "executor_route": reason,
        "read_categories": candidates,
        "category_filter": sorted(allowed.intersection(candidates)) if allowed else candidates,
    }


def _settings_view(cfg: dict) -> dict:
    from core.owner_chat.tool_loop_prompt import nudge_enabled, nudge_text
    return {
        "effective": _effective(cfg),
        "nudge_enabled": nudge_enabled(cfg),
        "nudge_preview": nudge_text(),
    }


@router.get("/settings/tool-loop", summary="获取 tool loop 配置")
async def get_tool_loop(auth=Depends(require_scopes("persona"))):
    cfg = get_config().get("tool_loop", {})
    from core.tool_exposure import resolve
    path_a = resolve("path_a")
    path_c = resolve("path_c")
    return {
        **_settings_view(cfg),
        "enabled": bool(cfg.get("enabled", _DEFAULTS["enabled"])),
        "stable_owner_prompt_prefix": cfg.get("stable_owner_prompt_prefix") is True,
        "max_steps": int(cfg.get("max_steps", _DEFAULTS["max_steps"])),
        "retry_max_steps": int(cfg.get("retry_max_steps", 2)),
        "read_max_steps": int(cfg["read_max_steps"] if cfg.get("read_max_steps") is not None else cfg.get("max_steps", 5)),
        "write_max_steps": int(cfg["write_max_steps"] if cfg.get("write_max_steps") is not None else cfg.get("max_steps", 5)),
        "closing_reserve_s": int(cfg.get("closing_reserve_s", 30)),
        "total_timeout_s": cfg.get("total_timeout_s", _DEFAULTS["total_timeout_s"]),
        "categories": list(path_c.categories),
        "exclude_tools": sorted(path_c.exclude_tools),
        "nudge_hint": cfg.get("nudge_hint", _DEFAULTS["nudge_hint"]),
        "slim_executor": {
            "enabled": bool((cfg.get("slim_executor") or {}).get("enabled", False)),
            "categories": list((cfg.get("slim_executor") or {}).get("categories") or []),
        },
        "chat_preset_supports_fc": _chat_preset_supports_fc(),
        "path_exposure": {
            "path_a": {
                "categories": list(path_a.categories),
                "tools": sorted(path_a.tools) if path_a.tools is not None else None,
                "exclude_tools": sorted(path_a.exclude_tools),
                "source": path_a.source,
            },
            "path_c": {
                "categories": list(path_c.categories),
                "tools": sorted(path_c.tools) if path_c.tools is not None else None,
                "exclude_tools": sorted(path_c.exclude_tools),
                "source": path_c.source,
            },
        },
    }


@router.post("/settings/tool-loop", summary="更新 tool loop 配置并热重载")
async def update_tool_loop(body: ToolLoopUpdate, auth=Depends(require_scopes("persona"))):
    full_cfg = read_config_file(CONFIG_FILE)

    tl = full_cfg.setdefault("tool_loop", {})
    if body.enabled is not None:
        tl["enabled"] = body.enabled
    if body.stable_owner_prompt_prefix is not None:
        tl["stable_owner_prompt_prefix"] = body.stable_owner_prompt_prefix
    if body.max_steps is not None:
        tl["max_steps"] = max(_MAX_STEPS_MIN, min(_MAX_STEPS_MAX, body.max_steps))
    if body.categories is not None:
        full_cfg.setdefault("tool_exposure", {}).setdefault("path_c", {})["categories"] = body.categories
    if body.exclude_tools is not None:
        full_cfg.setdefault("tool_exposure", {}).setdefault("path_c", {})["exclude_tools"] = body.exclude_tools
    if body.total_timeout_s is not None:
        tl["total_timeout_s"] = max(5, min(720, body.total_timeout_s))
    for key in ("retry_max_steps", "read_max_steps", "write_max_steps", "closing_reserve_s"):
        value = getattr(body, key)
        if value is not None:
            tl[key] = value
        elif key in {"read_max_steps", "write_max_steps"} and key in body.model_fields_set:
            tl.pop(key, None)  # Explicit null restores inheritance; omitted keeps the override.
    if body.nudge_enabled is not None and body.nudge_hint is not None:
        raise HTTPException(status_code=422, detail="validation.invalid_request")
    if body.nudge_enabled is not None:
        tl["nudge_hint"] = body.nudge_enabled
    elif body.nudge_hint is not None:
        tl["nudge_hint"] = body.nudge_hint[:1000] if isinstance(body.nudge_hint, str) else body.nudge_hint
    if body.slim_executor_enabled is not None or body.slim_executor_categories is not None:
        slim = tl.setdefault("slim_executor", {})
        if body.slim_executor_enabled is not None:
            slim["enabled"] = body.slim_executor_enabled
        if body.slim_executor_categories is not None:
            from core.tool_exposure import global_exposure
            known = set(global_exposure({}, "path_c")["categories"]) | set(slim.get("categories") or ())
            if not set(body.slim_executor_categories).issubset(known):
                raise HTTPException(status_code=422, detail="validation.invalid_request")
            slim["categories"] = list(dict.fromkeys(body.slim_executor_categories))

    from core.tool_exposure import validate_config, ToolExposureConfigError
    try:
        validate_config(full_cfg)
    except ToolExposureConfigError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    write_config_file(CONFIG_FILE, full_cfg)

    from core import config_loader
    reload_after_write(config_loader.reload_config)

    from core.tool_exposure import resolve
    path_a = resolve("path_a")
    path_c = resolve("path_c")
    return {
        **_settings_view(tl),
        "message": "tool loop 配置已更新",
        "tool_loop": {**full_cfg["tool_loop"], "categories": list(path_c.categories),
                      "exclude_tools": sorted(path_c.exclude_tools)},
        "chat_preset_supports_fc": _chat_preset_supports_fc(),
        "path_exposure": {
            "path_a": {"categories": list(path_a.categories), "tools": sorted(path_a.tools) if path_a.tools is not None else None, "exclude_tools": sorted(path_a.exclude_tools), "source": path_a.source},
            "path_c": {"categories": list(path_c.categories), "tools": sorted(path_c.tools) if path_c.tools is not None else None, "exclude_tools": sorted(path_c.exclude_tools), "source": path_c.source},
        },
    }
