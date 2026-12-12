"""Muse 创作空间 / 作品库 / 今日动向（桌面 v5 Phase 3A）。

隔离口径冻结：owner（config ``scheduler.owner_id``，单用户部署的唯一所有者）
+ 请求 char_id（缺省 active char）+ realm=reality。scope：
``/spaces*`` 用 ``chat``，``/studio/*`` 用 ``memory.read``，
``/moments/today`` 用 ``state.read``；均在 desktop profile 内，
不需要也不得要求 ``admin``。
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from admin.auth import require_scopes
from admin.routers._common import active_char_id, resolve_requested_char_id
from core import studio_library, studio_moments, studio_spaces
from core.config_loader import get_config
from core.studio_spaces import SpaceError

router = APIRouter()


def _owner_id() -> str:
    owner_id = str(get_config().get("scheduler", {}).get("owner_id") or "").strip()
    if not owner_id:
        raise HTTPException(status_code=503, detail="owner_not_configured")
    return owner_id


def _scope(char_id: Optional[str]) -> tuple[str, str]:
    cid = resolve_requested_char_id(char_id, fallback=active_char_id)
    return _owner_id(), cid


def _raise_space_error(exc: SpaceError) -> None:
    raise HTTPException(
        status_code=exc.status,
        detail={"code": exc.code, "message": exc.message},
    )


class SpaceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    layout: str = "canvas"


class SpaceUpdate(BaseModel):
    name: Optional[str] = None
    layout: Optional[str] = None
    expected_revision: Optional[int] = None


class ItemCreate(BaseModel):
    type: str
    ref: Optional[str] = None
    title: Optional[str] = None
    data: Optional[dict[str, Any]] = None


class ItemUpdate(BaseModel):
    title: Optional[str] = None
    ref: Optional[str] = None
    data: Optional[dict[str, Any]] = None
    expected_revision: Optional[int] = None


# ── 创作空间 ────────────────────────────────────────────────────────────────

@router.get("/spaces", summary="列出创作空间")
async def list_spaces(
    char_id: Optional[str] = Query(default=None),
    auth=Depends(require_scopes("chat")),
):
    uid, cid = _scope(char_id)
    try:
        return {"spaces": studio_spaces.list_spaces(user_id=uid, char_id=cid)}
    except SpaceError as exc:
        _raise_space_error(exc)


@router.post("/spaces", summary="新建创作空间")
async def create_space(
    body: SpaceCreate,
    char_id: Optional[str] = Query(default=None),
    auth=Depends(require_scopes("chat")),
):
    uid, cid = _scope(char_id)
    try:
        return studio_spaces.create_space(
            user_id=uid, char_id=cid, name=body.name, layout=body.layout,
        )
    except SpaceError as exc:
        _raise_space_error(exc)


@router.get("/spaces/{space_id}", summary="创作空间详情（含元素）")
async def get_space(
    space_id: str,
    include_view_project: bool = False,
    char_id: Optional[str] = Query(default=None),
    auth=Depends(require_scopes("chat")),
):
    uid, cid = _scope(char_id)
    try:
        return studio_spaces.get_space(space_id, user_id=uid, char_id=cid,
                                      include_view_project=include_view_project)
    except SpaceError as exc:
        _raise_space_error(exc)


@router.patch("/spaces/{space_id}", summary="更新创作空间元数据")
async def update_space(
    space_id: str,
    body: SpaceUpdate,
    char_id: Optional[str] = Query(default=None),
    auth=Depends(require_scopes("chat")),
):
    uid, cid = _scope(char_id)
    try:
        return studio_spaces.update_space(
            space_id, user_id=uid, char_id=cid,
            name=body.name, layout=body.layout,
            expected_revision=body.expected_revision,
        )
    except SpaceError as exc:
        _raise_space_error(exc)


@router.delete("/spaces/{space_id}", summary="删除创作空间")
async def delete_space(
    space_id: str,
    char_id: Optional[str] = Query(default=None),
    auth=Depends(require_scopes("chat")),
):
    uid, cid = _scope(char_id)
    try:
        return studio_spaces.delete_space(space_id, user_id=uid, char_id=cid)
    except SpaceError as exc:
        _raise_space_error(exc)


@router.post("/spaces/{space_id}/items", summary="向创作空间添加元素")
async def add_item(
    space_id: str,
    body: ItemCreate,
    char_id: Optional[str] = Query(default=None),
    auth=Depends(require_scopes("chat")),
):
    uid, cid = _scope(char_id)
    try:
        return studio_spaces.add_item(
            space_id, user_id=uid, char_id=cid,
            item_type=body.type, ref=body.ref, title=body.title, data=body.data,
            owner_visible_only=True,
        )
    except SpaceError as exc:
        _raise_space_error(exc)


@router.patch("/spaces/{space_id}/items/{item_id}", summary="更新空间元素")
async def update_item(
    space_id: str,
    item_id: str,
    body: ItemUpdate,
    char_id: Optional[str] = Query(default=None),
    auth=Depends(require_scopes("chat")),
):
    uid, cid = _scope(char_id)
    try:
        return studio_spaces.update_item(
            space_id, item_id, user_id=uid, char_id=cid,
            title=body.title, ref=body.ref, data=body.data,
            expected_revision=body.expected_revision, owner_visible_only=True,
        )
    except SpaceError as exc:
        _raise_space_error(exc)


@router.delete("/spaces/{space_id}/items/{item_id}", summary="删除空间元素")
async def delete_item(
    space_id: str,
    item_id: str,
    char_id: Optional[str] = Query(default=None),
    auth=Depends(require_scopes("chat")),
):
    uid, cid = _scope(char_id)
    try:
        return studio_spaces.delete_item(space_id, item_id, user_id=uid, char_id=cid)
    except SpaceError as exc:
        _raise_space_error(exc)


@router.get("/spaces/{space_id}/items/{item_id}/file", summary="读取空间自有文本文件正文")
async def read_space_file(
    space_id: str,
    item_id: str,
    offset: int = Query(default=0, ge=0),
    char_id: Optional[str] = Query(default=None),
    auth=Depends(require_scopes("chat")),
):
    uid, cid = _scope(char_id)
    try:
        return studio_spaces.read_file_item(
            space_id, item_id, user_id=uid, char_id=cid, offset=offset,
        )
    except SpaceError as exc:
        _raise_space_error(exc)


# ── 作品库与 self 可展示清单 ────────────────────────────────────────────────

@router.get("/studio/library", summary="作品库（chat_artifacts 摘要）")
async def get_library(
    char_id: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=50),
    auth=Depends(require_scopes("memory.read")),
):
    uid, cid = _scope(char_id)
    try:
        items = studio_library.list_library(user_id=uid, char_id=cid, limit=limit)
        self_items = studio_library.list_self_items(user_id=uid, char_id=cid)
    except SpaceError as exc:
        _raise_space_error(exc)
    return {"artifacts": items, "self_items": self_items}


@router.get("/studio/self-item", summary="读取可展示的 self 空间条目正文")
async def get_self_item(
    path: str = Query(min_length=1),
    offset: int = Query(default=0, ge=0),
    char_id: Optional[str] = Query(default=None),
    auth=Depends(require_scopes("memory.read")),
):
    uid, cid = _scope(char_id)
    try:
        return studio_library.read_self_item(path, user_id=uid, char_id=cid, offset=offset)
    except SpaceError as exc:
        _raise_space_error(exc)


# ── 今日动向 ────────────────────────────────────────────────────────────────

@router.get("/moments/today", summary="今日动向人话摘要")
async def get_today_moments(
    char_id: Optional[str] = Query(default=None),
    auth=Depends(require_scopes("state.read")),
):
    uid, cid = _scope(char_id)
    try:
        return studio_moments.list_today_moments(user_id=uid, char_id=cid)
    except SpaceError as exc:
        _raise_space_error(exc)
