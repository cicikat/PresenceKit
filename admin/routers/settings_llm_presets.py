"""Model presets CRUD, desktop model routing and preset connectivity.

Split from settings_llm: /model-presets (snapshot, preset CRUD, test),
/settings/model-routing, /model-presets/routing-profiles (list),
/model-presets/active-routing, /model-presets/default-preset and
/observability/decisions.
"""

import logging
from typing import Literal, Optional

from pydantic import BaseModel

from core.gaming.catalog import REACTION_TIMEOUTS
from admin.routers.settings_llm_shared import (
    _mask_presets, _persist_model_presets, _require_model_presets_block,
    _validate_decision_routes, facade_override,
)
from core import character_context

logger = logging.getLogger(__name__)

from fastapi import APIRouter, Depends, HTTPException
from admin.auth import require_scopes
from admin.routing_changes import commit_routing
from admin.routers.settings_llm_shared import (
    config_file, get_config, read_config_file, write_config_file,
)

router = APIRouter()



def _active_character_routing_override() -> dict | None:
    """Return the active card's valid explicit routing binding for admin display.

    This is deliberately fail-soft: model routing remains readable even while an
    authored card or active prompt asset file is temporarily unavailable.
    """
    char_id = character_context.routing_character_id()
    if not char_id:
        return None

    try:
        from core.character_loader import load as load_character
        from core.model_registry import resolve_routing_info

        character = load_character(char_id)
        routing = resolve_routing_info(char_id)
    except Exception as exc:
        logger.debug("[model-routing] unable to resolve active character %r: %s", char_id, exc)
        return None

    model_routing = routing.get("model_routing")
    effective_profile = routing.get("effective_profile")
    if not isinstance(model_routing, str) or not model_routing:
        return None
    if model_routing != effective_profile:
        # A stale card binding already falls back to the global route. Do not
        # claim that it still overrides the global selection.
        return None

    result = {
        "char_id": char_id,
        "label": character.name or char_id,
        "model_routing": model_routing,
        "effective_profile": effective_profile,
        "resolved_chat_preset": routing.get("resolved_chat_preset", ""),
    }
    if "resolved_scenario_reconcile_preset" in routing:
        result["resolved_scenario_reconcile_preset"] = routing.get("resolved_scenario_reconcile_preset", "")
    return result


# Public facade-compat export: tests call/patch this on the settings_llm
# facade, which binds its private name from this public alias (AR-02
# router-private rule forbids cross-router private imports).
active_character_routing_override = _active_character_routing_override


@router.get("/model-presets", summary="获取多模型 preset 配置")
async def get_model_presets(auth=Depends(require_scopes("admin"))):
    """返回 presets 列表（api_key 打码）、routing_profiles、active_routing。
    无 model_presets 块时 400，不再合成扁平 llm: 视图。
    """
    from core.model_registry import _get_preset_config
    try:
        mp = _get_preset_config()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    from core.model_registry import resolve_category_info
    routing_effective = {
        profile_name: {
            **{category: resolve_category_info(category, profile_name=profile_name)
               for category in ('voice_judge', 'ime_judge', 'probe', 'summary', 'detect_emotion', 'letter_eval', 'invariants_relation')},
            "scenario_reconcile": resolve_category_info(
                "scenario_reconcile", profile_name=profile_name
            ),
            "event_edge_proposer": resolve_category_info(
                "event_edge_proposer", profile_name=profile_name
            ),
            "rpg_kp": resolve_category_info("rpg_kp", profile_name=profile_name),
            **{key: resolve_category_info(key, profile_name=profile_name) for key in REACTION_TIMEOUTS},
            "sensor_judge": resolve_category_info(
                "sensor_judge", profile_name=profile_name
            ),
            "monologue": resolve_category_info(
                "monologue", profile_name=profile_name
            ),
            "role_helper": resolve_category_info("role_helper", profile_name=profile_name),
            "tool_executor": resolve_category_info("tool_executor", profile_name=profile_name),
            "sandbox_worker": resolve_category_info(
                "sandbox_worker", profile_name=profile_name
            ),
        }
        for profile_name in mp.get("routing_profiles", {})
    }
    from core.model_registry import normalize_fallback_routes
    return {
        "active_routing":    mp.get("active_routing", "default"),
        "default_preset":    str(mp.get("default_preset") or ""),
        "presets":           _mask_presets(mp.get("presets", {})),
        "routing_profiles":  mp.get("routing_profiles", {}),
        "fallback_routes":   normalize_fallback_routes(mp),
        "defaults":          mp.get("defaults", {}),
        "active_character_routing": facade_override(
            "_active_character_routing_override", _active_character_routing_override)(),
        "routing_effective": routing_effective,
    }


class ActiveRoutingUpdate(BaseModel):
    active_routing: str


class DefaultPresetUpdate(BaseModel):
    default_preset: str



@router.get("/settings/model-routing", summary="桌面和手机端读取可选模型路由")
async def get_desktop_model_routing(auth=Depends(require_scopes("persona"))):
    """Return safe display data; API keys and endpoint credentials stay admin-only."""
    from core.model_registry import _get_preset_config
    try:
        mp = _get_preset_config()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    presets = mp.get("presets", {})
    profiles = mp.get("routing_profiles", {})
    from core.model_registry import resolve_category_info
    rows = []
    for name in profiles:
        preset_name = resolve_category_info("chat", profile_name=name)["effective_preset"]
        preset = presets.get(preset_name, {})
        reconcile_route = resolve_category_info("scenario_reconcile", profile_name=name)
        rows.append({
            "name": name,
            "chat_preset": preset_name,
            "provider_kind": preset.get("provider_kind", "openai"),
            "model": preset.get("model", ""),
            "tool_call_mode": preset.get("tool_call_mode", "function_calling"),
            "scenario_reconcile_preset": reconcile_route.get("effective_preset", ""),
            "scenario_reconcile_source": reconcile_route.get("source", ""),
        })
    return {
        "active_routing": mp.get("active_routing", "default"),
        "profiles": rows,
    }


@router.put("/settings/model-routing", summary="桌面和手机端切换已有模型路由")
async def set_desktop_model_routing(body: ActiveRoutingUpdate, auth=Depends(require_scopes("persona"))):
    """Allow client selection without exposing preset secrets."""
    full_cfg = read_config_file(config_file())

    mp = full_cfg.get("model_presets")
    if not mp:
        raise HTTPException(status_code=409, detail="请先在管理面板初始化 model_presets")
    if body.active_routing not in mp.get("routing_profiles", {}):
        raise HTTPException(status_code=422, detail="未知 routing profile")

    mp["active_routing"] = body.active_routing
    await _persist_model_presets(full_cfg)
    return {"message": "模型路由已切换", "active_routing": body.active_routing}


@router.get("/model-presets/routing-profiles", summary="可选 routing profile 清单（角色绑定下拉框数据源）")
async def list_routing_profiles(auth=Depends(require_scopes("persona"))):
    """返回全部 routing profile 名 + 各 category→preset 映射摘要（Brief 87 §1）。

    persona scope（非 admin-only）：不暴露 preset 的 api_key/base_url，
    只暴露 profile 结构本身，供角色模型绑定下拉框使用。
    """
    from core.model_registry import _get_preset_config, normalize_fallback_routes, resolve_category_info
    try:
        mp = _get_preset_config()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    profiles = mp.get("routing_profiles", {})
    return {
        "active_routing": mp.get("active_routing", "default"),
        "profiles": [
            {
                "name": name,
                "categories": dict(mapping),
                "fallback": dict(normalize_fallback_routes(mp).get(name) or {}),
                "effective": {
                    **{category: resolve_category_info(category, profile_name=name)
                       for category in ('voice_judge', 'ime_judge', 'probe', 'detect_emotion', 'letter_eval', 'invariants_relation')},
                    "scenario_reconcile": resolve_category_info("scenario_reconcile", profile_name=name),
                    "event_edge_proposer": resolve_category_info("event_edge_proposer", profile_name=name),
                    "rpg_kp": resolve_category_info("rpg_kp", profile_name=name),
                    **{key: resolve_category_info(key, profile_name=name) for key in REACTION_TIMEOUTS},
                    "sensor_judge": resolve_category_info("sensor_judge", profile_name=name),
                    "monologue": resolve_category_info("monologue", profile_name=name),
                    "role_helper": resolve_category_info("role_helper", profile_name=name),
                    "tool_executor": resolve_category_info("tool_executor", profile_name=name),
                    "sandbox_worker": resolve_category_info("sandbox_worker", profile_name=name),
                },
            }
            for name, mapping in profiles.items()
        ],
    }


@router.put("/model-presets/active-routing", summary="切换当前生效的路由方案")
async def set_active_routing(body: ActiveRoutingUpdate, auth=Depends(require_scopes("admin"))):
    """切换 active_routing（如 'default' → 'claude-main'）并热重载。
    只支持已有 model_presets 块的配置；legacy 模式下无意义，会返回 400。
    """
    full_cfg = read_config_file(config_file())

    mp = full_cfg.get("model_presets")
    if not mp:
        raise HTTPException(
            status_code=400,
            detail="当前配置缺少 model_presets 块，不支持切换路由方案。请先配置 model_presets。",
        )

    profiles = mp.get("routing_profiles", {})
    if body.active_routing not in profiles:
        raise HTTPException(
            status_code=422,
            detail=f"routing profile '{body.active_routing}' 不存在。可用: {list(profiles.keys())}",
        )

    mp["active_routing"] = body.active_routing

    write_config_file(config_file(), full_cfg)

    from core import config_loader, llm_client
    config_loader.reload_config()
    await llm_client.reload_client()
    return {"message": f"已切换到路由方案 '{body.active_routing}'", "active_routing": body.active_routing}


@router.put("/model-presets/default-preset", summary="设置未映射 category 的默认 preset")
async def set_default_preset(body: DefaultPresetUpdate, auth=Depends(require_scopes("admin"))):
    """未选 / 新建 profile 未填的 category 先落到这个 preset，再回退 chat → 第一个 preset。

    空字符串清除 default_preset，解析链回到 chat → 第一个 preset。
    """
    full_cfg = read_config_file(config_file())
    mp = _require_model_presets_block(full_cfg)
    name = (body.default_preset or "").strip()
    if name and name not in mp.get("presets", {}):
        raise HTTPException(
            status_code=422,
            detail=f"preset {name!r} 不存在。可用: {list(mp.get('presets', {}))}",
        )
    if name:
        mp["default_preset"] = name
    else:
        mp.pop("default_preset", None)
    await _persist_model_presets(full_cfg)
    return {"message": "默认 preset 已更新", "default_preset": name}


# ---------------------------------------------------------------------------
# /model-presets/presets/{name} — preset CRUD（Phase 4）
# ---------------------------------------------------------------------------

class PresetUpsert(BaseModel):
    provider_kind: Optional[str] = None
    force_stream: Optional[bool] = None
    stream_compatibility: Optional[Literal["strict", "openlux"]] = None
    protocol_recovery: Optional[Literal["off", "fallback", "nonstream_then_fallback"]] = None
    api_protocol: Optional[str] = None
    image_input: Optional[str] = None
    anthropic_auth_mode: Optional[str] = None
    base_url: Optional[str] = None
    api_key: Optional[str] = None
    model: Optional[str] = None
    tool_call_mode: Optional[str] = None
    prompt_style: Optional[str] = None
    params: Optional[dict] = None
    reasoning_native: Optional[bool] = None
    reasoning_extra_body: Optional[dict] = None
    tool_preset: Optional[str] = None


class PresetRename(BaseModel):
    new_name: str


class ModelPresetRename(PresetRename):
    changes: PresetUpsert | None = None


def _require_model_presets_block(full_cfg: dict) -> dict:
    mp = full_cfg.get("model_presets")
    if not mp:
        raise HTTPException(
            status_code=400,
            detail="当前配置缺少 model_presets 块，不支持 preset/routing profile 管理。请先配置 model_presets。",
        )
    return mp


def _validate_decision_routes(mp: dict) -> None:
    from core.decision_contract import validate_routes
    errors = validate_routes(mp)
    if errors:
        raise HTTPException(status_code=422, detail="; ".join(errors))


@router.get('/observability/decisions', summary='读取封闭判断结果元数据（无输入正文）')
async def get_decision_observability(auth=Depends(require_scopes('state.read'))):
    from core.decision_contract import snapshot
    return snapshot()


def _merge_preset(mp: dict, name: str, body: PresetUpsert) -> bool:
    from core.model_registry import PROVIDER_PROFILES
    if body.provider_kind is not None and body.provider_kind not in PROVIDER_PROFILES:
        raise HTTPException(
            status_code=422,
            detail=f"未知 provider_kind: {body.provider_kind!r}，可选: {sorted(PROVIDER_PROFILES)}",
        )
    if body.image_input not in (None, "auto", "enabled", "disabled"):
        raise HTTPException(status_code=422, detail="未知图片输入模式")
    if body.api_protocol is not None:
        from core.llm_protocol import VALID_API_PROTOCOLS
        if body.api_protocol not in VALID_API_PROTOCOLS:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"未知 api_protocol: {body.api_protocol!r}，"
                    f"可选: {sorted(VALID_API_PROTOCOLS)}"
                ),
            )
    if body.anthropic_auth_mode is not None:
        from core.llm_protocol import VALID_ANTHROPIC_AUTH_MODES
        if body.anthropic_auth_mode not in VALID_ANTHROPIC_AUTH_MODES:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"未知 anthropic_auth_mode: {body.anthropic_auth_mode!r}，"
                    f"可选: {sorted(VALID_ANTHROPIC_AUTH_MODES)}"
                ),
            )

    presets = mp.setdefault("presets", {})
    is_new = name not in presets
    if is_new and body.provider_kind is None:
        raise HTTPException(status_code=422, detail="新建 preset 必须提供 provider_kind")

    existing = dict(presets.get(name, {}))
    update_data = body.model_dump(exclude_none=True)

    if "params" in update_data and "params" in existing:
        merged_params = dict(existing["params"])
        merged_params.update(update_data.pop("params"))
        existing["params"] = merged_params
    elif "params" in update_data:
        existing["params"] = update_data.pop("params")

    existing.update(update_data)
    from core.llm_gemini_protocol import validate_preset
    try:
        validate_preset(existing)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if existing.get("force_stream") and existing.get("api_protocol", "chat_completions") not in {"chat_completions", "gemini_generate_content"}:
        raise HTTPException(status_code=422, detail="强制流式请求支持 Chat Completions 与 Gemini generateContent。")
    if existing.get("api_protocol", "chat_completions") != "chat_completions" and (
        existing.get("stream_compatibility", "strict") != "strict" or existing.get("protocol_recovery", "off") != "off"
    ):
        raise HTTPException(status_code=422, detail="流兼容与协议恢复目前仅支持 Chat Completions。")
    presets[name] = existing
    _validate_decision_routes(mp)
    return is_new


@router.put("/model-presets/presets/{name}", summary="新增或更新一个 model preset")
async def upsert_preset(name: str, body: PresetUpsert, auth=Depends(require_scopes("admin"))):
    """合并更新指定 preset；preset 不存在时新建（新建必须提供 provider_kind）。"""
    full_cfg = read_config_file(config_file())
    mp = _require_model_presets_block(full_cfg)
    is_new = _merge_preset(mp, name, body)
    await commit_routing(full_cfg, [])
    presets = mp["presets"]
    return {
        "message": f"preset '{name}' 已{'创建' if is_new else '更新'}",
        "name": name,
        "preset": _mask_presets({name: presets[name]})[name],
    }


@router.post("/model-presets/presets/{name}/rename", summary="重命名 model preset 并更新 routing profile 引用")
async def rename_preset(name: str, body: ModelPresetRename, auth=Depends(require_scopes("admin"))):
    """Rename one preset atomically with every routing-profile reference to it."""
    new_name = body.new_name.strip()
    if not new_name:
        raise HTTPException(status_code=422, detail="新的 preset 名称不能为空")

    full_cfg = read_config_file(config_file())
    mp = _require_model_presets_block(full_cfg)
    presets = mp.setdefault("presets", {})
    if name not in presets:
        raise HTTPException(status_code=404, detail=f"preset {name!r} 不存在")
    if new_name != name and new_name in presets:
        raise HTTPException(status_code=409, detail=f"preset {new_name!r} 已存在")

    updated_references: list[str] = []
    if new_name != name:
        # Rebuild instead of pop+append so the renamed item preserves its order
        # in the admin UI and config file.
        mp["presets"] = {
            (new_name if preset_name == name else preset_name): preset
            for preset_name, preset in presets.items()
        }
        presets = mp["presets"]
        for profile_name, profile in mp.get("routing_profiles", {}).items():
            for category, preset_name in profile.items():
                if preset_name == name:
                    profile[category] = new_name
                    updated_references.append(f"{profile_name}.{category}")
        if mp.get("default_preset") == name:
            mp["default_preset"] = new_name
            updated_references.append("default_preset")
        from core.model_registry import rewrite_fallback_preset_references
        updated_references.extend(
            rewrite_fallback_preset_references(mp, old_name=name, new_name=new_name)
        )

    if body.changes is not None:
        _merge_preset(mp, new_name, body.changes)
    elif new_name != name:
        _validate_decision_routes(mp)
    if new_name != name or body.changes is not None:
        await commit_routing(full_cfg, [])

    return {
        "message": f"preset {name!r} 已重命名为 {new_name!r}",
        "name": new_name,
        "old_name": name,
        "updated_references": updated_references,
        "preset": _mask_presets({new_name: presets[new_name]})[new_name],
    }


@router.delete("/model-presets/presets/{name}", summary="删除一个 model preset")
async def delete_preset(name: str, auth=Depends(require_scopes("admin"))):
    """删除指定 preset。仍被某个 routing profile 的任意 call_category 引用时拒绝（409），
    唯一剩余的 preset 也拒绝删除（409），避免路由解析无 preset 可用。
    """
    full_cfg = read_config_file(config_file())

    mp = _require_model_presets_block(full_cfg)
    presets = mp.get("presets", {})
    if name not in presets:
        raise HTTPException(status_code=404, detail=f"preset {name!r} 不存在")
    if len(presets) <= 1:
        raise HTTPException(status_code=409, detail="不能删除唯一的 preset，至少保留一个")

    from core.model_registry import collect_fallback_preset_references
    referencing = [
        f"{profile_name}.{category}"
        for profile_name, profile in mp.get("routing_profiles", {}).items()
        for category, preset_name in profile.items()
        if preset_name == name
    ]
    referencing.extend(collect_fallback_preset_references(mp, name))
    if referencing:
        raise HTTPException(
            status_code=409,
            detail=f"preset {name!r} 仍被以下 routing profile 引用，请先改指向再删除: {referencing}",
        )
    if mp.get("default_preset") == name:
        raise HTTPException(
            status_code=409,
            detail=f"preset {name!r} 仍是 default_preset，请先改默认 preset 再删除",
        )

    del presets[name]

    write_config_file(config_file(), full_cfg)

    from core import config_loader, llm_client
    config_loader.reload_config()
    await llm_client.reload_client()

    return {"message": f"preset {name!r} 已删除", "name": name}



# ---------------------------------------------------------------------------
# /model-presets/presets/{name}/test — 连通性测试（Phase 4）
# ---------------------------------------------------------------------------

@router.post("/model-presets/presets/{name}/test", summary="模型连通性与协议诊断")
async def test_preset_connectivity(name: str, auth=Depends(require_scopes("admin")), image: bool = False):
    """Bounded probe; report protocol failures without echoing provider bodies."""
    from core.model_registry import build_client_for_preset
    import time as _time
    import asyncio
    from core.model_diagnostics import diagnose, request_metadata

    try:
        client = build_client_for_preset(name)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

    t0 = _time.monotonic()
    try:
        from core.llm_protocol import create as create_protocol_response
        if image:
            from core.image_input import probe as image_probe
            expected, messages = image_probe()
            probe = create_protocol_response(client, messages, tools=None, tool_choice=None,
                                             gen_kwargs={"max_tokens": 256, "timeout": 30.0})
        elif client.api_protocol == 'systemone':
            from core.decision_contract import DecisionRequest, Question, create
            probe = create(client, DecisionRequest('connectivity', 'ping', {
                'ping': Question('choice', 'Select the literal state.', {'ping': 'ping', 'other': 'Any other state'}),
            }), timeout=30)
        else:
            probe = create_protocol_response(client, [{"role": "user", "content": "ping"}],
                tools=None, tool_choice=None, gen_kwargs={"max_tokens": 256, "timeout": 30.0})
        resp = await asyncio.wait_for(probe, timeout=30.0)
        latency_ms = round((_time.monotonic() - t0) * 1000, 1)
        if image:
            return {"ok": (resp.assistant_text or "").strip() == expected, "latency_ms": latency_ms}
        reply_preview = ""
        try:
            reply_preview = resp.assistant_text[:20]
        except Exception:
            pass
        return {
            "ok": True, "name": name, "model": client.model,
            "latency_ms": latency_ms, "reply_preview": reply_preview,
            "warning": "连接成功，但没有返回可见文字；可能 token 预算被推理消耗，尚不能确认正常对话可用。" if not reply_preview else "",
            **request_metadata(client),
        }
    except Exception as e:
        latency_ms = round((_time.monotonic() - t0) * 1000, 1)
        return {
            "ok": False, "name": name, "model": client.model,
            "latency_ms": latency_ms, **diagnose(e), **request_metadata(client),
        }
    finally:
        try:
            close = getattr(client.client, "close", None) or getattr(client.client, "aclose", None)
            if callable(close):
                await close()
        except Exception:
            pass

