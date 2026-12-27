import base64
import io
import json
import struct
import zipfile
import zlib

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from admin import auth
from admin.routers.minecraft import control_router
from core.activity import game_art, minecraft_wardrobe as wardrobe

SV = "/settings/stardew/art"
MC = "/settings/minecraft/wardrobe/upload"


def png(width, height):
    def chunk(name, data):
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))
    row = bytes(5) + bytes([1, 2, 3, 255]) * (width - 1)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(row * height)) + chunk(b"IEND", b""))


def pack(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buf.getvalue()


def cube():
    source = "data:image/png;base64," + base64.b64encode(png(16, 16)).decode()
    return json.dumps(dict(resolution=dict(width=16, height=16), textures=[dict(source=source)],
                           elements=[{"type": "cube", "uuid": "a", "from": [0]*3, "to": [1]*3,
                                      "faces": {"north": {"texture": 0, "uv": [0, 0, 1, 1]}}}],
                           outliner=["a"])).encode()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(game_art, "art_path", lambda: tmp_path / "stardew/art.json")
    monkeypatch.setattr(wardrobe, "root", lambda: tmp_path / "minecraft")
    monkeypatch.setattr(auth, "resolve_token", lambda raw: auth.TokenInfo("fixture", frozenset([raw])))
    monkeypatch.setattr(auth.audit, "log_event", lambda *a, **kw: None)
    app = FastAPI()
    app.include_router(control_router)
    with TestClient(app, headers={"Authorization": "Bearer admin"}) as session:
        yield session


def test_private_art_and_preview(client):
    data = {k + ".png": png(*v) for k, v in game_art.SIZES.items()}
    parts = [("files", item) for item in data.items()]
    denied = {"Authorization": "Bearer companion"}
    for url in (SV, MC):
        assert client.post(url, files=parts, headers=denied).status_code == 403
    assert client.get(SV, headers=denied).status_code == 403
    assert client.get(SV + "/export", headers=denied).status_code == 403
    assert len(client.post(SV, files=parts).json()["changed"]) == 4
    assert not game_art.art_path().exists()
    assert client.get(SV + "/export").status_code == 422
    assert client.post(SV + "?save=true", files=parts).status_code == 200
    result = client.get(SV + "/export")
    assert "no-store" in result.headers["cache-control"]
    with zipfile.ZipFile(io.BytesIO(result.content)) as archive:
        assert len(archive.namelist()) == 4
        for k, raw in data.items():
            folder = k.split(".")[0].split("_")[0]
            name = "YeXuan_Beach.png" if "Beach" in k else "YeXuan.png"
            assert archive.read(f"EmeraldCompanion/assets/{folder}/{name}") == raw
    assert client.post(SV, files={"files": ("set.zip", result.content)}).status_code == 200
    assert client.post(SV+"?save=true&slot=Portraits_Beach", files={
        "files": ("abc.png", png(128, 256))}).json()["changed"] == ["Portraits_Beach"]


def test_invalid_art_rolls_back(client):
    parts = {"a.png": png(64, 128)}
    assert client.post(SV+"?save=true", files={"files": ("set.zip", pack(parts))}).is_success
    before = game_art.art_path().read_bytes()
    for bad in ({"../x.png": png(128, 256)}, {"a.png": b"bad"}, {"a.png": png(128, 128)},
                {"a.png": png(64, 128), "b.png": png(64, 128)}, {"bad.png": png(64, 128)[:35]}):
        assert client.post(SV+"?save=true", files={"files": ("bad.zip", pack(bad))}).status_code == 422
        assert game_art.art_path().read_bytes() == before


def test_wardrobe_upload(client):
    model = cube()
    files = {"pack/model.bbmodel": model, "pack/avatar.json": b'{"name":"Cube"}'}
    bad = pack({**files, "pack/script.lua": b"invalid"})
    assert client.post(MC, files={"files": ("bad.zip", bad)}).status_code == 422
    assert not wardrobe.catalog()
    for part in [("Cube.bbmodel", model), ("a.zip", pack(files))]:
        reply = client.post(MC, files={"files": part}).json()
        assert wardrobe.catalog()[reply["key"]] == "Cube"
        preview = client.get("/settings/minecraft/wardrobe/preview/" + reply["key"])
        assert len(preview.json()["triangles"]) == 2
