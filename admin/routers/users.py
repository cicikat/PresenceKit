"""
用户管理路由
"""

from typing import Any

from admin import editor_binding as editor
from fastapi import APIRouter, Depends, Request, Response, HTTPException
from pydantic import BaseModel

from admin.auth import require_scopes
from admin import profile_scope

router = APIRouter()


# ── 工具函数 ─────────────────────────────────────────────────────────────────

def _get_known_users() -> list[str]:
    """扫描 history/ / profiles/（legacy）和 memory/{char_id}/（v1）目录，收集所有已知用户 ID。"""
    from core.sandbox import get_paths
    from core.data_paths import safe_user_id
    from core.test_data_guard import is_test_identifier
    user_ids: set[str] = set()

    # legacy 扫描（含过渡期仍存在旧文件的情况）
    history_dir = get_paths().history()
    if history_dir.exists():
        user_ids.update(f.stem for f in history_dir.glob("*.json"))

    profiles_dir = get_paths().profiles()
    if profiles_dir.exists():
        user_ids.update(f.stem for f in profiles_dir.glob("*.json"))

    # v1 扫描：memory/{char_id}/ 下每个子目录名即为 uid
    char_root = get_paths().memory_char_root()
    if char_root.exists():
        user_ids.update(d.name for d in char_root.iterdir() if d.is_dir())

    valid_ids = []
    for uid in user_ids:
        if is_test_identifier(uid):
            continue
        try:
            valid_ids.append(safe_user_id(uid))
        except ValueError:
            # Legacy display-name directories are not authoritative user IDs.
            # Keep their data intact without exposing an unusable UI option.
            continue
    return sorted(valid_ids)




# ── 接口 ─────────────────────────────────────────────────────────────────────

@router.get("/", summary="获取所有用户列表")
async def get_users(auth=Depends(require_scopes("admin"))):
    """返回所有有对话记录或画像的用户 ID 列表"""
    user_ids = _get_known_users()
    return {"users": user_ids, "total": len(user_ids)}


@router.get("/{user_id}/profile", summary="获取用户画像")
async def get_user_profile(
    user_id: str,
    char_id: str | None = None,
    auth=Depends(require_scopes("admin")),
    response: Response = None,
):
    """返回指定用户的画像 JSON。

    char_id 为空时使用当前 active_character；非法 char_id 返回错误，不默认 yexuan。
    """
    from core.memory import user_profile
    resolved = profile_scope.resolve_profile_character_id(char_id)
    profile = user_profile.load(user_id, char_id=resolved)
    editor.publish(response, editor.revision("profile", user_id, resolved, profile))
    return {"user_id": user_id, "char_id": resolved, "profile": profile}


@router.put("/{user_id}/profile", summary="更新用户画像")
async def update_user_profile(
    user_id: str,
    body: dict[str, Any],
    char_id: str | None = None,
    auth=Depends(require_scopes("admin")),
    request: Request = None, response: Response = None,
):
    """直接覆盖更新用户画像字段；HTTP 编辑必须显式绑定目标。
    """
    from core.memory import user_profile
    resolved = profile_scope.resolve_profile_character_id(editor.target(request, char_id, body))
    profile = user_profile.load(user_id, char_id=resolved)
    reset = body.get("important_facts") == [] and all(
        key in body and not body[key] for key in ("name", "location", "pets", "interests", "occupation")
    )
    editor.check(request, editor.revision("profile", user_id, resolved, profile), required=reset)
    for k, v in body.items():
        if k == "char_id":
            continue
        profile[k] = v
    user_profile.save(user_id, profile, char_id=resolved)
    # Preserve explicit admin edits as dated assertions too. Periodic LLM
    # writers do not use this route and cannot promote stale scalar summaries.
    if "temporal_facts" not in body:
        from core.memory.scope import MemoryScope
        from core.memory.temporal_facts import claim, record
        import time
        import uuid
        claims = []
        for field, topic in (("location", "residence"), ("occupation", "employment")):
            if field in body:
                value = str(body[field] or "").strip()[:500] or "未知（管理员已清空）"
                claims.append(claim(topic, value, source_id="admin-profile:" + uuid.uuid4().hex,
                                    occurred_at=time.time(), source="admin"))
        if claims:
            record(MemoryScope.reality_scope(user_id, resolved), claims)
            profile = user_profile.load(user_id, char_id=resolved)
    editor.publish(response, editor.revision("profile", user_id, resolved, profile))
    return {"message": f"用户 {user_id} 画像已更新", "char_id": resolved, "profile": profile}


@router.get("/{user_id}/pronoun", summary="获取用户称谓")
async def get_user_pronoun(user_id: str, char_id: str | None = None, auth=Depends(require_scopes("admin"))):
    """返回该用户的第三人称称谓（她/他/祂/TA/它）。"""
    from core.memory.user_facts import get_user_pronoun as _get_pronoun
    return {"user_id": user_id, "pronoun": _get_pronoun(user_id, char_id=profile_scope.resolve_profile_character_id(char_id))}


@router.get("/{user_id}/facts", summary="获取角色用户信息（只读）")
async def get_user_facts(user_id: str, char_id: str | None = None, auth=Depends(require_scopes("admin"))):
    """返回该用户完整的 角色范围 user_facts。

    只读观测端点（Brief 89）：确认固化链/抢救链自动写入的 key 落盘可见。
    写入仍走 update_user_facts（pronoun PATCH 或固化链分流），此端点不提供写。
    """
    from core.memory.user_facts import load_user_facts
    return {"user_id": user_id, "facts": load_user_facts(user_id, char_id=profile_scope.resolve_profile_character_id(char_id))}


class _PronounBody(BaseModel):
    pronoun: str


@router.patch("/{user_id}/pronoun", summary="设置用户称谓")
async def set_user_pronoun(
    user_id: str,
    body: _PronounBody,
    char_id: str | None = None,
    auth=Depends(require_scopes("admin")),
):
    """更新该用户的第三人称称谓（允许值：她/他/祂/TA/它）。"""
    from core.memory.user_facts import update_user_facts, _VALID_PRONOUNS
    if body.pronoun not in _VALID_PRONOUNS:
        raise HTTPException(status_code=422, detail=f"非法称谓值 {body.pronoun!r}，允许：{sorted(_VALID_PRONOUNS)}")
    updated, rejected = update_user_facts(user_id, {"pronoun": body.pronoun}, char_id=profile_scope.resolve_profile_character_id(char_id))
    if rejected:
        raise HTTPException(status_code=422, detail=f"字段被拒绝: {rejected}")
    return {"user_id": user_id, "pronoun": updated.get("pronoun", body.pronoun)}


@router.delete("/{user_id}/memory", summary="清除用户所有记忆")
async def delete_user_memory(
    user_id: str,
    char_id: str | None = None,
    auth=Depends(require_scopes("admin")),
    request: Request = None,
):
    """清除用户的短期历史、画像和长期 RAG 记忆（冻结）。

    HTTP 清理必须携带读取时的角色、画像与历史修订。
    """
    from core.memory import short_term, user_profile

    resolved = profile_scope.resolve_profile_character_id(editor.target(request, char_id, {}))
    if request is not None:
        profile = user_profile.load(user_id, char_id=resolved)
        history = short_term.load(user_id, char_id=resolved)
        editor.check(request, editor.revision("profile", user_id, resolved, profile), required=True)
        editor.check(request, editor.revision("history", user_id, resolved, history),
                     required=True, header="x-presence-history-match")
    short_term.clear(user_id, char_id=resolved)
    user_profile.clear(user_id, char_id=resolved)

    return {"message": f"用户 {user_id} 角色 {resolved} 的所有记忆已清除", "char_id": resolved}
