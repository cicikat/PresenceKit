"""Optional, content-bound metadata for existing sticker-pool images."""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from core.sandbox import get_paths

MAX_IMAGE_BYTES = 128 * 1024
_SHORT_ID = re.compile(r"[A-Z][0-9]{2}")
_TAG = re.compile(r"[\w -]{1,12}", re.UNICODE)
_SHA256 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class StickerMetadata:
    short_id: str
    tags: tuple[str, ...]
    description: str


def _validate_metadata(short_id: str, tags: tuple[str, ...], description: str) -> StickerMetadata:
    if (not _SHORT_ID.fullmatch(short_id) or not 1 <= len(tags) <= 4
            or len(set(tags)) != len(tags)
            or any(not _TAG.fullmatch(tag) or tag != tag.strip() for tag in tags)
            or not 1 <= len(description) <= 32 or description != description.strip()
            or "|" in description or "<" in description or ">" in description
            or any(unicodedata.category(char)[0] in {"C", "Z"} and char != " "
                   for char in description)):
        raise ValueError("invalid sticker label")
    return StickerMetadata(short_id, tags, description)


def parse_sticker_label(raw: str, *, expected_id: str) -> StickerMetadata:
    """One plain line, no code fence or extra IDs; this never interprets instructions."""
    if not isinstance(raw, str) or len(raw) > 128 or len(raw.splitlines()) != 1:
        raise ValueError("expected one sticker label line")
    fields = raw.split("|")
    if len(fields) != 3 or fields[0] != expected_id:
        raise ValueError("unexpected sticker label ID")
    return _validate_metadata(fields[0], tuple(fields[1].split(",")), fields[2])


def reject_links(path: Path) -> None:
    if any(parent.is_symlink() or getattr(parent, "is_junction", lambda: False)()
           for parent in (path, *path.parents)):
        raise ValueError("sticker path contains a link")


def sticker_metadata_path(path: Path) -> Path:
    """Accept only canonical global or role-pack image locations."""
    paths = get_paths()
    reject_links(path.absolute())
    for pool, depth in ((paths.user_stickers_dir(), 2), (paths.sticker_packs_root(), 3)):
        try:
            relative = path.absolute().relative_to(pool.absolute())
        except ValueError:
            continue
        if len(relative.parts) == depth and ".." not in relative.parts:
            meta = paths.sticker_catalog_root() / pool.name / relative.with_suffix(path.suffix + ".json")
            reject_links(meta.absolute())
            return meta
    raise ValueError("not a canonical sticker path")


def read_sticker_metadata(path: Path) -> StickerMetadata | None:
    """Untagged, missing, edited or malformed images do not inherit stale labels."""
    try:
        sidecar = sticker_metadata_path(path)
        if sidecar.stat().st_size > 2048 or path.stat().st_size > MAX_IMAGE_BYTES:
            return None
        payload = json.loads(sidecar.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or payload.get("version") != 1:
            return None
        expected = payload.get("sha256")
        tags = payload.get("tags")
        short_id = payload.get("short_id")
        description = payload.get("description")
        if (not isinstance(expected, str) or not _SHA256.fullmatch(expected)
                or not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags)
                or not isinstance(short_id, str) or not isinstance(description, str)):
            return None
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            return None
        return _validate_metadata(short_id, tuple(tags), description)
    except (OSError, ValueError, RecursionError):
        return None

