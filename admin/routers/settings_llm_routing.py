"""Routing-profile CRUD and character-card routing rewrites.

Split from settings_llm: /model-presets/routing-profiles/{name} PUT/rename/
DELETE plus _rewrite_character_model_routing.  Internal callers resolve
_rewrite_character_model_routing through the facade (facade_override) so
tests patching ``admin.routers.settings_llm._rewrite_character_model_routing``
keep taking effect.
"""

import hashlib
import json

from admin.routers.settings_llm_presets import PresetRename
from admin.routers.settings_llm_shared import (
    _require_model_presets_block,
    _validate_decision_routes, facade_override,
)

from admin.routing_changes import commit_routing, plan_bindings

from fastapi import APIRouter, Depends, HTTPException
from admin.auth import require_scopes
from admin.routers.settings_llm_shared import (
    config_file, read_config_file,
)

router = APIRouter()


rewrite_character_model_routing = plan_bindings


def _plan(name: str, new_name: str | None):
    return facade_override("_rewrite_character_model_routing", plan_bindings)(
        old_name=name, new_name=new_name,
    )


class RoutingRename(PresetRename):
    changes: dict | None = None
    revision: str | None = None


# ---------------------------------------------------------------------------
# /model-presets/routing-profiles/{name} — routing profile CRUD（Phase 4）
# ---------------------------------------------------------------------------

def _split_routing_profile_body(body: dict) -> tuple[dict[str, str], dict[str, str] | None]:
    """Keep category→preset strings independent of optional fallback mapping."""
    if not isinstance(body, dict) or not body:
        raise HTTPException(status_code=422, detail="body 不能为空，至少提供一个 call_category")
    fallback_raw = body.get("fallback") if "fallback" in body else None
    categories: dict[str, str] = {}
    for key, value in body.items():
        if key == "fallback":
            continue
        if not isinstance(key, str) or not key.strip():
            raise HTTPException(status_code=422, detail=f"非法 category: {key!r}")
        if value is None:
            categories[key] = ""
            continue
        if not isinstance(value, str):
            raise HTTPException(status_code=422, detail=f"{key} 必须是 preset 名字符串")
        categories[key] = value
    fallback_map: dict[str, str] | None = None
    if fallback_raw is not None:
        if not isinstance(fallback_raw, dict):
            raise HTTPException(status_code=422, detail="fallback 必须是 category → preset 映射")
        fallback_map = {}
        for key, value in fallback_raw.items():
            if not isinstance(key, str) or not key.strip():
                raise HTTPException(status_code=422, detail=f"非法兜底 category: {key!r}")
            fallback_map[key] = "" if value is None else str(value)
    if not categories and fallback_map is None:
        raise HTTPException(status_code=422, detail="body 不能为空，至少提供一个 call_category")
    return categories, fallback_map


@router.put("/model-presets/routing-profiles/{name}", summary="新增或更新一个 routing profile")
async def upsert_routing_profile(name: str, body: dict, auth=Depends(require_scopes("admin"))):
    """合并更新指定 routing profile 的 call_category → preset 映射。

    body 例：{"chat": "claude-sonnet", "probe": "deepseek-default"}
    只传入需要修改的 category；未传入的沿用已有映射。所有非空值必须是已存在的 preset 名。
    空字符串清除该 category 映射，解析时走 default_preset → chat → 第一个 preset。
    可选 ``fallback`` 是独立的失败兜底映射，不嵌进 category 字符串；缺省表示不改已有兜底。
    """
    full_cfg = read_config_file(config_file())
    mp = _require_model_presets_block(full_cfg)
    result = _merge_profile(mp, name, body)
    await commit_routing(full_cfg, [])
    return result


def _merge_profile(mp: dict, name: str, body: dict) -> dict:
    categories, fallback_map = _split_routing_profile_body(body)
    presets = mp.get("presets", {})
    unknown = sorted({v for v in categories.values() if v and v not in presets})
    if unknown:
        raise HTTPException(status_code=422, detail=f"routing profile 引用了不存在的 preset: {unknown}")

    helper = presets.get(categories.get("role_helper")) or {}
    if helper.get("api_protocol") == "systemone" or (fallback_map or {}).get("role_helper"):
        raise HTTPException(status_code=422, detail="角色用小模型需要独立文本预设，不接受决策协议或兜底模型")
    worker = presets.get(categories.get("tool_executor")) or {}
    if worker and (worker.get("tool_call_mode", "function_calling") != "function_calling"
                   or worker.get("api_protocol") == "systemone"):
        raise HTTPException(status_code=422, detail="只读工具执行器需要支持原生工具调用的预设")
    if (fallback_map or {}).get("tool_executor"):
        raise HTTPException(status_code=422, detail="只读工具执行器不使用兜底模型")
    profiles = mp.setdefault("routing_profiles", {})
    profile = dict(profiles.get(name, {}))
    for category, preset_name in categories.items():
        if preset_name:
            profile[category] = preset_name
        else:
            profile.pop(category, None)
    profiles[name] = profile

    fallback_result: dict[str, str] | None = None
    if fallback_map is not None:
        from core.model_registry import validate_fallback_mapping
        cleaned, errors = validate_fallback_mapping(
            fallback_map, presets=presets, primary=profile,
        )
        if errors:
            raise HTTPException(status_code=422, detail="; ".join(errors))
        routes = mp.setdefault("fallback_routes", {})
        if not isinstance(routes, dict):
            routes = {}
            mp["fallback_routes"] = routes
        if cleaned:
            routes[name] = cleaned
        else:
            routes.pop(name, None)
        fallback_result = cleaned

    _validate_decision_routes(mp)
    payload = {"message": f"routing profile '{name}' 已更新", "name": name, "profile": profile}
    if fallback_result is not None:
        payload["fallback"] = fallback_result
    return payload


def _impact(mp: dict, name: str, cards: list) -> dict:
    profiles = mp.get("routing_profiles") or {}
    remaining = [key for key in profiles if key != name]
    active = mp.get("active_routing", "default")
    next_active = active if active != name else ("default" if "default" in remaining else next(iter(remaining), None))
    identifiers = sorted(change.char_id for change in cards)
    inputs = [name, profiles.get(name), (mp.get("fallback_routes") or {}).get(name), active, next_active, identifiers]
    return {
        "name": name, "active": active == name, "remaining": len(remaining),
        "next_active": next_active, "characters": identifiers,
        "revision": hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest(),
    }


@router.get("/model-presets/routing-profiles/{name}/impact", summary="核对路由方案和相关角色")
async def routing_impact(name: str, auth=Depends(require_scopes("admin"))):
    mp = _require_model_presets_block(read_config_file(config_file()))
    if name not in mp.get("routing_profiles", {}):
        raise HTTPException(status_code=404, detail="路由方案不存在")
    return _impact(mp, name, _plan(name, None))


def _verify_revision(mp, name, changes, revision):
    if revision is not None and revision != _impact(mp, name, changes)["revision"]:
        raise HTTPException(status_code=409, detail="方案或关联角色已变化，请重新确认")


@router.post("/model-presets/routing-profiles/{name}/rename", summary="重命名 routing profile 并改写角色卡绑定")
async def rename_routing_profile(name: str, body: RoutingRename, auth=Depends(require_scopes("admin"))):
    """Rename one routing profile atomically with active_routing and character-card bindings."""
    new_name = body.new_name.strip()
    if not new_name:
        raise HTTPException(status_code=422, detail="新的 routing profile 名称不能为空")

    full_cfg = read_config_file(config_file())
    mp = _require_model_presets_block(full_cfg)
    profiles = mp.setdefault("routing_profiles", {})
    if name not in profiles:
        raise HTTPException(status_code=404, detail=f"routing profile {name!r} 不存在")
    if new_name != name and new_name in profiles:
        raise HTTPException(status_code=409, detail=f"routing profile {new_name!r} 已存在")

    changes = _plan(name, new_name) if new_name != name else []
    if new_name != name:
        _verify_revision(mp, name, changes, body.revision)
        mp["routing_profiles"] = {
            (new_name if profile_name == name else profile_name): profile
            for profile_name, profile in profiles.items()
        }
        if mp.get("active_routing", "default") == name:
            mp["active_routing"] = new_name
        from core.model_registry import rewrite_fallback_profile_name
        rewrite_fallback_profile_name(mp, old_name=name, new_name=new_name)
    if body.changes is not None:
        _merge_profile(mp, new_name, body.changes)
    else:
        _validate_decision_routes(mp)
    rewritten_cards = []
    if new_name != name or body.changes is not None:
        rewritten_cards = await commit_routing(full_cfg, changes)

    return {
        "message": f"routing profile {name!r} 已重命名为 {new_name!r}",
        "name": new_name,
        "old_name": name,
        "active_routing": mp.get("active_routing", "default"),
        "rewritten_character_cards": rewritten_cards,
    }


@router.delete("/model-presets/routing-profiles/{name}", summary="删除一个 routing profile")
async def delete_routing_profile(name: str, auth=Depends(require_scopes("admin")), revision: str | None = None):
    """删除指定 routing profile。不能删最后一个；删当前生效方案时切到剩余方案（优先 default）。

    角色卡绑定该 profile 的声明会被清除，回落全局 active_routing。
    """
    full_cfg = read_config_file(config_file())
    mp = _require_model_presets_block(full_cfg)
    profiles = mp.get("routing_profiles", {})
    if name not in profiles:
        raise HTTPException(status_code=404, detail=f"routing profile {name!r} 不存在")
    if len(profiles) <= 1:
        raise HTTPException(status_code=409, detail="不能删除唯一的 routing profile，至少保留一个")

    changes = _plan(name, None)
    _verify_revision(mp, name, changes, revision)
    del profiles[name]
    remaining = list(profiles)
    if mp.get("active_routing", "default") == name:
        mp["active_routing"] = "default" if "default" in profiles else remaining[0]
    from core.model_registry import drop_fallback_profile
    drop_fallback_profile(mp, name)
    _validate_decision_routes(mp)
    rewritten_cards = await commit_routing(full_cfg, changes)
    return {
        "message": f"routing profile {name!r} 已删除",
        "name": name,
        "active_routing": mp.get("active_routing", "default"),
        "rewritten_character_cards": rewritten_cards,
    }


