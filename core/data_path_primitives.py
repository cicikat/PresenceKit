"""Path identity validation primitives shared by the DataPaths accessors."""

import re
import unicodedata
from pathlib import Path

_SAFE_USER_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")


class CharacterIdError(ValueError):
    """Non-sensitive identity syntax error, before filesystem or runtime effects."""

    code = "invalid_character_id"


def safe_user_id(value: str | int) -> str:
    """Return a user id safe for use as a filename stem or directory name."""
    safe = str(value)
    if not safe or not _SAFE_USER_ID_RE.fullmatch(safe):
        raise ValueError(f"unsafe user_id: {value!r}")
    return safe


def character_id_collision_key(value: str) -> str:
    """Comparison only: never use this key as a path, grant or persisted ID."""
    return unicodedata.normalize("NFKC", value).casefold()


def safe_character_id(value: object) -> str:
    """A portable single component; preserve the exact canonical Unicode identity.

    Owner, world and opaque request identifiers retain their separate contracts.
    These names collide with shared runtime namespaces, so cannot be characters.
    """
    if (not isinstance(value, str) or not value or value != value.strip()
            or value.startswith(".") or value.endswith(".")
            or len(value.encode("utf-8", errors="surrogatepass")) > 128
            or any(c in '<>:"/\\|?*%' or unicodedata.category(c).startswith("C") for c in value)):
        raise CharacterIdError("invalid_character_id")
    key = character_id_collision_key(value)
    device = key.split(".", 1)[0].rstrip(" ")
    if (key.startswith(".") or key.endswith(".") or "__" in key
            or key in {"global", "reading", "_lookup", "_stage"}
            or device in {"con", "prn", "aux", "nul", "conin$", "conout$"}
            or re.fullmatch(r"(?:com|lpt)[1-9¹²³]", device)):
        raise CharacterIdError("reserved_character_id")
    return value


def checked_character_path(root: Path, component: str) -> Path:
    """Resolve one character path component without following links or escaping."""
    target = root / component
    for path in (target, *target.parents):
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            raise CharacterIdError("character_path_link")
    if not target.resolve().is_relative_to(root.resolve()):
        raise CharacterIdError("character_path_escape")
    return target
