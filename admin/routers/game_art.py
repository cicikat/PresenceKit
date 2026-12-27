"""Private Stardew artwork endpoints."""
from fastapi import APIRouter, Depends, Request, Response

from admin.auth import require_scopes
from admin.game_art_upload import PRIVATE, parse_art, read_files
from core.activity import game_art

router = APIRouter(dependencies=[Depends(require_scopes("admin", strict=True))])


@router.get("/settings/stardew/art")
async def current(response: Response):
    response.headers.update(PRIVATE)
    return {"images": await parse_art(game_art.read_art)}


@router.post("/settings/stardew/art")
async def upload(request: Request, response: Response, save: bool = False, slot: str = "auto"):
    response.headers.update(PRIVATE)
    return await parse_art(game_art.stardew, await read_files(request), save, slot)


@router.get("/settings/stardew/art/export")
async def download():
    return Response(await parse_art(game_art.export), media_type="application/zip",
                    headers={**PRIVATE, "Content-Disposition": "attachment; filename=EmeraldCompanion-art.zip"})
