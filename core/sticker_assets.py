"""Shared sticker formats and selectable folders for upload, checks and delivery."""
from pathlib import Path

STICKER_MIMES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
}
EMOTION_FOLDERS = {
    "happy": "开心",
    "sad": "委屈",
    "gentle": "心疼",
    "surprised": "害羞",
    "angry": "无奈",
    "calm": "沉默",
}


def _images(folder: Path) -> list[Path]:
    if folder.is_symlink() or not folder.is_dir():
        return []
    return [
        f for f in folder.iterdir()
        if f.suffix.lower() in STICKER_MIMES and not f.is_symlink() and f.is_file()
    ]


def sticker_candidates(emotion: str, pack: str | None) -> list[Path]:
    """Prefer an exact match in either pool before trying generic uploads."""
    from core.sandbox import get_paths

    paths = get_paths()
    pools = [paths.stickers_dir()]
    if (isinstance(pack, str) and pack.strip() not in {"", ".", ".."}
            and not any(c in pack for c in "/\\:")):
        root = paths.sticker_pack_dir(pack)
        if not root.is_symlink():
            pools.insert(0, root)

    for key, label in EMOTION_FOLDERS.items():
        if emotion in (key, label):
            for root in pools:
                files = _images(root / label) + _images(root / key)
                if files:
                    return files
            break
    for root in pools:
        files = _images(root / "neutral")
        if files:
            return files
    return []
