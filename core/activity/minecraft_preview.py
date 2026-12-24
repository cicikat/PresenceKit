"""Read a registered Figura pack into a bounded, static triangle list."""
import base64
import json
import math
import re

from core.activity import minecraft_wardrobe as wardrobe

# Corners in texture order (top left, top right, bottom right, bottom left).
# Each bit selects the high endpoint of X, Y or Z respectively.
CORNERS = {"north": (3, 2, 0, 1), "south": (6, 7, 5, 4),
           "west": (2, 6, 4, 0), "east": (7, 3, 1, 5),
           "up": (6, 7, 3, 2), "down": (0, 1, 5, 4)}


def vector(values, size=3):
    if len(values) != size or not all(type(v) in (int, float) and abs(v) <= 8192 for v in values):
        raise ValueError("invalid_coordinate")
    return values


def transform(node, parent):
    origin = vector(node.get("origin", [0]*3))
    angles = [math.radians(v) for v in vector(node.get("rotation", [0]*3))]
    if not any(angles):
        return parent
    rotations = [(math.cos(a), math.sin(a)) for a in angles]

    def apply(point):
        xyz = [v - o for v, o in zip(point, origin)]
        for axis, (c, s) in enumerate(rotations):
            i, j = (axis + 1) % 3, (axis + 2) % 3
            xyz[i], xyz[j] = xyz[i]*c - xyz[j]*s, xyz[i]*s + xyz[j]*c
        return parent([v + o for v, o in zip(xyz, origin)])
    return apply


def corners(element, side, face):
    if element["type"] == "mesh":
        origin = vector(element["origin"])
        keys = face["vertices"]
        if len(keys) not in (3, 4):
            raise ValueError("unsupported_polygon")
        for key in keys:
            xyz = vector(element["vertices"][key])
            yield [a+b for a, b in zip(origin, xyz)], vector(face["uv"][key], 2)
    elif element["type"] == "cube":
        low, high = vector(element["from"]), vector(element["to"])
        pad, = vector([element.get("inflate", 0)], 1)
        u, v, right, bottom = vector(face["uv"], 4)
        uv = [(u, v), (right, v), (right, bottom), (u, bottom)]
        angle = face.get("rotation", 0)
        if angle not in (0, 90, 180, 270):
            raise ValueError("unsupported_uv")
        for i, bits in enumerate(CORNERS[side]):
            yield [high[k]+pad if bits & (1 << k) else low[k]-pad for k in range(3)], uv[(i-int(angle)//90) % 4]
    else:
        raise ValueError("unsupported_element")


def preview(key):
    if not re.fullmatch("[a-f0-9]{64}", key) or key not in wardrobe.catalog():
        raise LookupError
    base = wardrobe.root() / "avatars"
    folder = base / key
    if base.is_symlink() or folder.resolve() != wardrobe.root().resolve() / "avatars" / key:
        raise ValueError("invalid_folder")
    digest, files = wardrobe.read_pack(folder)
    if digest != key:
        raise ValueError("changed_pack")
    model_bytes, = [data for name, data in files.items() if name.endswith(".bbmodel")]
    if len(model_bytes) > 4_194_304:
        raise ValueError("oversized_model")
    try:
        return geometry(json.loads(model_bytes), files.get("script.lua", b""))
    except (KeyError, IndexError) as exc:
        raise ValueError("invalid_model") from exc


def geometry(model, script):
    texture, = model["textures"]
    source = texture["source"]
    prefix = "data:image/png;base64,"
    if not source.startswith(prefix) or len(source) > 2_000_000:
        raise ValueError("embedded_png_required")
    raw = base64.b64decode(source[len(prefix):], validate=True)
    if not raw.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR") or not all(
            0 < int.from_bytes(raw[i:i+4], "big") <= 2048 for i in (16, 20)):
        raise ValueError("invalid_texture")
    w, h = vector([model["resolution"][k] for k in ("width", "height")], 2)
    if min(w, h) < 1 or len(model["elements"]) > 1024:
        raise ValueError("invalid_geometry")
    elements = {e["uuid"]: e for e in model["elements"]}
    # read_pack has already restricted this to the literal veil template.
    opacity = re.search(rb"veil:setOpacity\((0\.\d+)\)", script)
    triangles = []

    def walk(nodes, parent, path=(), alpha=1):
        if len(path) > 24:
            raise ValueError("deep_hierarchy")
        for ref in nodes:
            group = isinstance(ref, dict)
            node = ref if group else elements.pop(ref)
            if not node.get("visibility", True) or not node.get("export", True):
                continue
            apply = transform(node, parent)
            if group:
                names = (*path, node["name"])
                veil = opacity and names == ("Head", "Veil")
                walk(node["children"], apply, names, float(opacity[1]) if veil else alpha)
                continue
            for side, face in node["faces"].items():
                if face.get("texture") is None:
                    continue
                if face["texture"] != 0 or len(triangles) >= 16000:
                    raise ValueError("unsupported_face")
                pts = [[*(round(c, 5) for c in apply(xyz)), u/w, v/h]
                       for xyz, (u, v) in corners(node, side, face)]
                triangles.append([alpha, *pts[:3]])
                if len(pts) == 4:
                    triangles.append([alpha, pts[0], pts[2], pts[3]])
    walk(model["outliner"], lambda p: p)
    if not triangles:
        raise ValueError("empty_model")
    return {"texture": source, "triangles": triangles}
