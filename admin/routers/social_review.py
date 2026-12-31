"""Strict admin-only metadata for explicitly registered, isolated adapters."""
import sqlite3
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from admin.auth import require_scopes
from core import qq_service, qzone_service
from core.social_review import Review

router = APIRouter(prefix="/settings/social", dependencies=[Depends(require_scopes("admin", strict=True))])


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    receiving: bool
    simulation: bool
    summaries: bool
    hours: int = Field(ge=1, le=168)


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    room: str = Field(pattern="^[0-9a-f]{24}$")
    action: Literal["settings", "alias", "link", "split", "forget", "correct", "purge"]
    settings: Settings | None = None
    actor: str = Field(default="", max_length=24)
    peer: str = Field(default="", max_length=24)
    alias: str = Field(default="", max_length=32, pattern=r"^[^<>\x00-\x1f]*$")
    source: int | None = None


def adapters():
    service = qq_service.get_service()
    return [a for name in ("social_inbox", "telegram_inbox") if (a := getattr(service, name, None))]


@router.get("")
async def overview(response: Response):
    response.headers["Cache-Control"] = "no-store"
    zone = qzone_service.settings()
    mailbox = getattr(qq_service.get_service(), "social_mailbox", None)
    rooms = []
    from core import qq_guard
    for adapter in adapters():
        review = Review(adapter)
        for row in review.overview():
            room = review.rooms[row["id"]]
            if room.platform == "onebot":
                row["stops"] = [s["reason"] for s in qq_guard.snapshot(room.account)["stops"]
                                if s["target"] in ("", "g:" + room.place)]
            rooms.append(row)
    return dict(rooms=rooms, gmail=mailbox.counts() if mailbox else None,
                zone_write=zone.enabled and zone.write_enabled)


@router.post("")
async def update(body: Change):
    for adapter in adapters():
        review = Review(adapter)
        try:
            review.overview()
            if body.room in review.rooms:
                return {"affected": review.change(body, peers=adapters())}
        except (ValueError, KeyError, sqlite3.IntegrityError):
            break
    raise HTTPException(409, "social scope or evidence changed")
