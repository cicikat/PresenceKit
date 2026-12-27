"""Private, owner-uploaded game artwork. Never extract an archive onto the host."""
import base64
import io
import json
import re
import tempfile
import threading
import zipfile
from pathlib import Path

from core.activity import minecraft_wardrobe as wardrobe
from core.safe_write import safe_write_json
from core.sandbox import get_paths

LIMIT = 16 * 1024 * 1024
SIZES = {"Characters": (64, 128), "Characters_Beach": (64, 160),
         "Portraits": (128, 256), "Portraits_Beach": (128, 256)}
_lock = threading.Lock()


def art_path():
    return get_paths().userdata_root() / "stardew" / "art.json"


def unpack(parts):
    if not parts or len(parts) > 64 or sum(len(b) for _, b in parts) > LIMIT:
        raise ValueError("size")
    if len(parts) == 1 and parts[0][0].lower().endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(parts[0][1])) as archive:
            entries = archive.infolist()
            if len(entries) > 96 or sum(e.file_size for e in entries) > LIMIT:
                raise ValueError("size")
            parts = []
            for e in entries:
                if e.is_dir():
                    continue
                if (e.flag_bits & 1 or e.compress_type not in (0, 8)
                        or (e.external_attr >> 16) & 0o170000 == 0o120000):
                    raise ValueError("archive")
                parts.append((e.filename, archive.read(e)))
    if not parts or len(parts) > 64:
        raise ValueError("size")
    for name, data in parts:
        if (not data or len(name) > 300 or ":" in name or "\\" in name or
                any(p in ("", ".", "..") for p in name.split("/"))):
            raise ValueError("path")
    return parts


def inspect_png(data, *, texture=False):
    from PIL import Image
    if not data.startswith(b"\x89PNG\r\n\x1a\n") or len(data) > 2_097_152:
        raise ValueError("png")
    size = tuple(int.from_bytes(data[i:i+4], "big") for i in (16, 20))
    if not (all(0 < x <= 2048 for x in size) if texture else size in SIZES.values()):
        raise ValueError("dimensions")
    with Image.open(io.BytesIO(data), formats=["PNG"]) as im:
        im.verify()
    with Image.open(io.BytesIO(data), formats=["PNG"]) as im:
        if im.size != size or getattr(im, "n_frames", 1) != 1:
            raise ValueError("png")
        im.load()
        if not texture:
            alpha = im.convert("RGBA").getchannel("A")
            if alpha.getextrema()[0] != 0:
                raise ValueError("opaque")
            w, h = (16, 32) if im.width == 64 else (64, 64)
            for y in range(0, im.height, h):
                for x in range(0, im.width, w):
                    if not alpha.crop((x, y, x+w, y+h)).getbbox():
                        raise ValueError("empty_frame")
    return size


def read_art():
    path = art_path()
    return json.loads(path.read_text("utf-8")) if path.exists() else {}


def stardew(parts, save=False, slot="auto"):
    parsed = {}
    for name, data in unpack(parts):
        if not name.lower().endswith(".png"):
            raise ValueError("png")
        size = inspect_png(data)
        if slot != "auto":
            key = slot
        elif size[0] == 64:
            key = "Characters_Beach" if size[1] == 160 else "Characters"
        else:
            key = "Portraits_Beach" if re.search(r"beach|island|姜岛|海滩", name, re.I) else "Portraits"
        if SIZES.get(key) != size or key in parsed:
            raise ValueError("ambiguous")
        parsed[key] = base64.b64encode(data).decode("ascii")
    with _lock:
        merged = {**read_art(), **parsed}
        if save and not safe_write_json(art_path(), merged):
            raise OSError("art_write")
        return {"images": merged, "changed": list(parsed)}


def export():
    images = read_art()
    if images.keys() != SIZES.keys():
        raise ValueError("incomplete")
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for key, size in SIZES.items():
            data = base64.b64decode(images[key], validate=True)
            if inspect_png(data) != size:
                raise ValueError("dimensions")
            folder, _, suffix = key.partition("_")
            file = "YeXuan_Beach.png" if suffix else "YeXuan.png"
            archive.writestr(f"EmeraldCompanion/assets/{folder}/{file}", data)
    return out.getvalue()


def minecraft(parts):
    from core.activity.minecraft_preview import geometry
    files = {}
    for path, data in unpack(parts):
        name = path.split("/")[-1]
        if (not re.fullmatch(r"[\w .-]{1,120}\.(?:bbmodel|png|json|lua)", name)
                or name.rstrip(" .") != name or Path(name).is_reserved()
                or name.casefold() in files):
            raise ValueError("filename")
        files[name.casefold()] = (name, data)
    (model_name, raw), = [v for k, v in files.items() if k.endswith(".bbmodel")]
    if len(raw) > 4_194_304:
        raise ValueError("model_size")
    model = json.loads(raw)
    if not isinstance(model, dict):
        raise ValueError("model")
    if "avatar.json" not in files:
        files["avatar.json"] = ("avatar.json", json.dumps({"name": Path(model_name).stem}).encode())
    if "script.lua" not in files:
        files["script.lua"] = ("script.lua", b"vanilla_model.PLAYER:setVisible(false)")
    with tempfile.TemporaryDirectory() as stage:
        folder = Path(stage)
        for name, data in files.values():
            if name.endswith(".png"):
                inspect_png(data, texture=True)
            (folder / name).write_bytes(data)
        _, checked = wardrobe.read_pack(folder)
        label = json.loads(checked["avatar.json"]).get("name") or Path(model_name).stem
        if not isinstance(label, str) or not label.strip():
            raise ValueError("name")
        texture = geometry(model, checked["script.lua"])["texture"]
        inspect_png(base64.b64decode(texture.split(",", 1)[1], validate=True), texture=True)
        with wardrobe._scan_lock:
            key = wardrobe.import_pack(folder)
            catalog = wardrobe.catalog()
            catalog.setdefault(key, label.strip()[:80])
            if not safe_write_json(wardrobe.root() / "catalog.json", catalog):
                raise OSError("catalog_write")
        return {"key": key, "name": catalog[key]}
