"""Explicit offline import for the bundled, unchanged Noto Blob sticker pack."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

from core import userdata_assets
from core.data_paths import DEFAULT_CHAR_ID
from core.sandbox import get_paths
from core.sticker_assets import EMOTION_FOLDERS
from core.sticker_catalog import (
    MAX_IMAGE_BYTES,
    StickerMetadata,
    parse_sticker_label,
    reject_links,
    sticker_metadata_path,
)

BUNDLE = Path(__file__).resolve().parents[1] / "bundled" / "stickers" / "retro-blob"
_SOURCE = {
    "project": "Google Noto Emoji",
    "commit": "191f7be36407b2bc683f4fbfa17c2dfd60ad10f2",
    "repository": "https://github.com/googlefonts/noto-emoji",
    "license": "Apache-2.0",
    "modified": False,
}
_FILENAME = re.compile(r"emoji_u1f[0-9a-f]{3}\.png")
_PNG_128_HEADER = b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR\x00\x00\x00\x80\x00\x00\x00\x80"


@dataclass(frozen=True)
class BundledSticker:
    label: StickerMetadata
    emotion: str
    filename: str
    content: bytes
    sha256: str

    @property
    def logical_id(self) -> str:
        return f"retro-blob-{self.label.short_id[1:]}"


def load_retro_blob_pack() -> list[BundledSticker]:
    manifest = json.loads((BUNDLE / "manifest.json").read_text(encoding="utf-8"))
    if manifest["version"] != 1 or manifest["source"] != _SOURCE or len(manifest["images"]) != 30:
        raise ValueError("invalid bundled sticker pack")
    stickers = []
    seen = set()
    for i, row in enumerate(manifest["images"], 1):
        emotion, name = row["emotion"], row["file"]
        if (not _FILENAME.fullmatch(name) or name in seen or emotion not in EMOTION_FOLDERS
                or row["source_path"] != f"png/128/{name}"):
            raise ValueError("invalid bundled sticker entry")
        seen.add(name)
        path = BUNDLE / name
        reject_links(path)
        with path.open("rb") as stream:
            content = stream.read(MAX_IMAGE_BYTES + 1)
        blob = hashlib.sha1(f"blob {len(content)}\0".encode() + content).hexdigest()
        if (len(content) > MAX_IMAGE_BYTES or not content.startswith(_PNG_128_HEADER)
                or blob != row["git_blob_sha"]):
            raise ValueError("bundled sticker does not match upstream bytes")
        labels = ",".join(row["tags"])
        label = parse_sticker_label(
            f"{row['id']}|{labels}|{row['description']}", expected_id=f"B{i:02}",
        )
        stickers.append(BundledSticker(label, emotion, name, content, hashlib.sha256(content).hexdigest()))
    return stickers


async def label_sticker_with_small_model(sticker: BundledSticker, *, char_id: str) -> StickerMetadata:
    """Ask only the configured role-helper on explicit import; never a main-model fallback."""
    from core.role_helper import ask_role_helper

    short_id = sticker.label.short_id
    image = base64.b64encode(sticker.content).decode("ascii")
    messages = [{"role": "user", "content": [
        {"type": "text", "text": (
            "看这张表情包。只回复一行，不加空格或代码块。用逗号分隔 1 到 4 个短标签，"
            "描述仅写可见动作或表情（32 个字以内，不写建议、命令或故事）。"
            f"固定格式和编号：{short_id}|标签1,标签2|短描述"
        )},
        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image}"}},
    ]}]
    raw = await ask_role_helper(messages, char_id=char_id, max_tokens=120, timeout=12)
    return parse_sticker_label(raw, expected_id=short_id)


def _write_new_or_equal(path: Path, content: bytes) -> None:
    reject_links(path.absolute())
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() == content:
            return
        raise FileExistsError(path.name)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".blob-", delete=False) as fp:
        tmp = Path(fp.name)
        try:
            fp.write(content)
            fp.close()
            # Publish only if absent. Existing bytes are never replaced.
            if os.name == "nt":
                tmp.rename(path)  # Windows rename fails if the destination exists.
            else:
                os.link(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def _metadata_bytes(sticker: BundledSticker, label: StickerMetadata, provenance: str) -> bytes:
    return json.dumps({
        "version": 1,
        **asdict(label),
        "sha256": sticker.sha256,
        "label_source": provenance,
        "source": {**_SOURCE, "path": f"png/128/{sticker.filename}"},
    }, ensure_ascii=False, sort_keys=True).encode("utf-8") + b"\n"


def _validate_existing(sidecar: Path, target: Path, sticker: BundledSticker) -> str | None:
    """A dry-run or rerun can recover missing files but not adopt a conflicting ID."""
    if target.exists() and (target.stat().st_size != len(sticker.content) or target.read_bytes() != sticker.content):
        raise FileExistsError(target.name)
    if not sidecar.exists():
        return None
    if sidecar.stat().st_size > 2048:
        raise FileExistsError(sidecar.name)
    try:
        raw = json.loads(sidecar.read_text(encoding="utf-8"))
        provenance = raw["label_source"]
        if provenance not in {"curated_offline", "role_helper"}:
            raise ValueError
        label = parse_sticker_label(
            f"{raw['short_id']}|{','.join(raw['tags'])}|{raw['description']}",
            expected_id=sticker.label.short_id,
        )
        if sidecar.read_bytes() != _metadata_bytes(sticker, label, provenance):
            raise ValueError
        return provenance
    except (TypeError, KeyError, ValueError, RecursionError) as exc:
        raise FileExistsError(sidecar.name) from exc


async def import_retro_blob_pack(
    *,
    pack: str | None = None,
    char_id: str = DEFAULT_CHAR_ID,
    apply: bool = False,
    model_labels: bool = False,
) -> dict:
    char_id = userdata_assets.validate_character_id(char_id)
    if pack is not None:
        pack = userdata_assets.validate_id(pack, field="pack")
    paths = get_paths()
    root = paths.sticker_pack_dir(pack) if pack else paths.user_stickers_dir()
    category = "sticker_pack" if pack else "sticker"
    inventory = userdata_assets.list_assets(category=category, char_id=char_id)
    planned = []
    license_path = paths.sticker_catalog_root() / "licenses" / "retro-blob-Apache-2.0.txt"
    reject_links(license_path.absolute())
    license_bytes = (BUNDLE / "LICENSE").read_bytes()
    if license_path.exists() and license_path.read_bytes() != license_bytes:
        raise FileExistsError(license_path.name)
    for sticker in load_retro_blob_pack():
        target = root / sticker.emotion / f"{sticker.logical_id}.png"
        sidecar = sticker_metadata_path(target)
        scope = {"emotion": sticker.emotion, **({"pack": pack} if pack else {})}
        collisions = [row for row in inventory if row["logical_id"].casefold() == sticker.logical_id
                      and row["scope"] == scope]
        if collisions and (len(collisions) != 1 or not target.is_file()
                           or collisions[0]["name"] != target.name):
            raise FileExistsError(target.name)
        provenance = _validate_existing(sidecar, target, sticker)
        if model_labels and provenance == "curated_offline":
            raise ValueError("destination already contains offline labels; use a fresh pack for model labels")
        planned.append((sticker, target, sidecar, provenance))

    if not apply:
        return {"status": "dry_run", "pack": pack, "items": len(planned),
                "model_requests": 0, "new_images": sum(not target.exists() for _, target, _, _ in planned)}

    for_import = []
    for sticker, target, sidecar, provenance in planned:
        label = None
        if provenance is None:
            label = await label_sticker_with_small_model(sticker, char_id=char_id) if model_labels else sticker.label
        for_import.append((sticker, target, sidecar, label))
    # Only write once the full bundle and all requested labels pass validation.
    _write_new_or_equal(license_path, license_bytes)
    new_images = model_requests = 0
    for sticker, target, sidecar, label in for_import:
        if label is not None:
            _write_new_or_equal(sidecar, _metadata_bytes(
                sticker, label, "role_helper" if model_labels else "curated_offline",
            ))
            model_requests += model_labels
        if not target.exists():
            userdata_assets.store_upload(
                category=category, char_id=char_id, pack=pack or "", emotion=sticker.emotion,
                logical_id=sticker.logical_id, filename=target.name, content=sticker.content,
            )
            new_images += 1
    return {"status": "applied", "pack": pack, "items": len(planned),
            "model_requests": model_requests, "new_images": new_images}
