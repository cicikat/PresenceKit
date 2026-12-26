"""Scoped attachment references for private chat. Never persist prompt markers."""
import re
from datetime import date, datetime, time, timedelta

from core.memory import event_query
from core.memory.scope import MemoryScope
from core.reality_clock import chat_time


def uploads(uid, char_id, **filters):
    scope = MemoryScope.reality_scope(str(uid), char_id)
    for tid, ts, refs in event_query.image_turns(scope, **filters):
        images = []
        for ref in refs:
            if ref.get("kind") != "image":
                continue
            digest = ref.get("sha256", "").lower()
            live = ref.get("availability", "available") == "available"
            images.append(digest if live and re.fullmatch("[0-9a-f]{64}", digest) else "")
        if images:
            yield tid, ts, images


def annotate(history, uid, char_id):
    ids = {m["_turn_id"] for m in history if m.get("role") == "user" and m.get("_turn_id")}
    if not ids:
        return history
    try:
        markers = {tid: "、".join(f"图{i} " + (d[:8] or "不可用") for i, d in enumerate(images[:10], 1))
                   for tid, _, images in uploads(uid, char_id, turn_ids=ids, limit=len(ids))}
    except (event_query.EventQueryError, ValueError):
        return history
    return [dict(m, _image_marker=markers[m["_turn_id"]])
            if m.get("role") == "user" and m.get("_turn_id") in markers else m for m in history]


def locate(uid, char_id, key):
    """Accept a unique fingerprint or a specific local day's ordinal, never guess."""
    key = str(key or "").strip().lower()
    if re.fullmatch("[0-9a-f]{64}", key):
        return key
    if re.fullmatch("[0-9a-f]{8,63}", key):
        turns = list(uploads(uid, char_id, prefix=key, limit=101))
        matches = {d for _, _, images in turns for d in images if d.startswith(key)}
        if len(turns) > 100 or len(matches) > 1:
            raise ValueError("图片短码不唯一，请用完整指纹或日期和序号确认。")
        return next(iter(matches), "")
    match = re.fullmatch(r"(latest|[0-9]{4}-[0-9]{2}-[0-9]{2})#([1-9][0-9]{0,2})", key)
    if not match:
        return ""
    day, number = match.groups()
    if day == "latest":
        turns = list(uploads(uid, char_id, limit=1))
    else:
        try:
            dt = date.fromisoformat(day)
            tz = chat_time().tzinfo
            start = datetime.combine(dt, time.min, tz)
            end = start + timedelta(days=1)
        except (ValueError, OverflowError):
            return ""
        turns = list(uploads(uid, char_id, start=start.timestamp(), end=end.timestamp(), limit=101))
        if len(turns) > 100:
            raise ValueError("这一天图片过多，请用指纹确认。")
    ordered = [d for _, _, images in reversed(turns) for d in images]
    return ordered[int(number)-1] if len(ordered) >= int(number) else ""


class ImageReading(str):
    """Only tool-produced text can become a pin. Keep linkage out of the summary."""
    def __new__(cls, body, digest):
        obj = super().__new__(cls, body)
        obj.digest = digest
        return obj


def pin_visible(uid, char_id, digest):
    from core.character_document_library import search
    if not re.fullmatch("[0-9a-f]{64}", digest):
        return False
    if search(uid, char_id, source="upload_image", sha256=digest):
        return True
    try:
        original(uid, char_id, digest)
        return True
    except (OSError, ValueError, event_query.EventQueryError):
        return False


def original(uid, char_id, key):
    from core.chat_media import resolve_chat_media
    digest = locate(uid, char_id, key)
    if not digest:
        raise ValueError("当前角色找不到这张图片，请确认日期和图序。")
    from core.character_document_library import image_deleted, search
    if image_deleted(uid, char_id, digest):
        raise ValueError("当前角色找不到已删除的图片。")
    if not search(uid, char_id, source="upload_image", sha256=digest) and not any(
            digest in images for _, _, images in uploads(uid, char_id, prefix=digest, limit=100)):
        raise ValueError("当前角色找不到这张图片。")
    record = resolve_chat_media(digest, uid=uid, char_id=char_id)
    if not record.mime.startswith("image/"):
        raise ValueError("当前角色找不到这张图片。")
    return record
