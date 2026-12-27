"""Private game artwork endpoints mounted on the game control router."""
import asyncio
import zipfile
import zlib

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from starlette.datastructures import UploadFile

from admin.auth import require_scopes
from core.activity import game_art

router = APIRouter(dependencies=[Depends(require_scopes("admin", strict=True))])
PRIVATE = {"Cache-Control": "private, no-store"}


async def _files(request):
    if int(request.headers.get("content-length", "0")) > game_art.LIMIT + 131072:
        raise HTTPException(413, "上传总计不能超过 16 MiB")
    result = []
    remaining = game_art.LIMIT
    async with request.form(max_files=64, max_fields=0) as form:
        for key, file in form.multi_items():
            if key != "files" or not isinstance(file, UploadFile):
                raise HTTPException(422, "请选择文件")
            data = await file.read(remaining + 1)
            remaining -= len(data)
            if remaining < 0:
                raise HTTPException(413, "上传总计不能超过 16 MiB")
            result.append((file.filename or "", data))
    return result


async def _parse(func, *args):
    try:
        return await asyncio.to_thread(func, *args)
    except ImportError:
        raise HTTPException(503, "后端缺少 Pillow 图像组件") from None
    except (PermissionError, FileNotFoundError):
        raise HTTPException(500, "请检查私人素材目录权限") from None
    except (ValueError, TypeError, AttributeError, OSError, ArithmeticError, KeyError,
            IndexError, RecursionError, zipfile.BadZipFile, zlib.error, SyntaxError) as exc:
        message = {
            "dimensions": "行走图需 64×128 或 64×160，头像需 128×256",
            "opaque": "请使用透明背景 PNG", "empty_frame": "贴图含空白帧",
            "ambiguous": "槽位重复或尺寸不匹配，请分别指定用途导入",
            "incomplete": "请先补齐并保存四张贴图",
            "unsupported_script": "仅支持衣柜允许的 Figura 脚本",
            "size": "请检查文件数量和解压后大小（上限 16 MiB）",
            "art_write": "贴图保存失败", "catalog_write": "衣柜保存失败",
        }.get(str(exc), "请检查文件格式和目录结构，模型需要内嵌 PNG 贴图")
        raise HTTPException(422, message) from None


@router.get("/settings/stardew/art")
async def current(response: Response):
    response.headers.update(PRIVATE)
    return {"images": await _parse(game_art.read_art)}


@router.post("/settings/stardew/art")
async def upload(request: Request, response: Response, save: bool = False, slot: str = "auto"):
    response.headers.update(PRIVATE)
    return await _parse(game_art.stardew, await _files(request), save, slot)


@router.get("/settings/stardew/art/export")
async def download():
    return Response(await _parse(game_art.export), media_type="application/zip",
                    headers={**PRIVATE, "Content-Disposition": "attachment; filename=EmeraldCompanion-art.zip"})


@router.post("/settings/minecraft/wardrobe/upload")
async def import_outfit(request: Request, response: Response):
    response.headers.update(PRIVATE)
    return await _parse(game_art.minecraft, await _files(request))
