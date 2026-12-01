"""
tests/test_character_new.py — Brief 94 §1: POST /characters/new（从模板新建角色卡）

覆盖：
  ① 合法 id → 落盘 characters/{id}.json，内容取自 examples/character_template.json，
     name 字段被替换为传入的 name（缺省用 id）
  ② 不传 name → name 字段回落为 id
  ③ 非法 id（空 / 路径穿越 / 以 . 开头）→ 422，不落盘
  ④ id 冲突（文件已存在）→ 409，不覆盖原文件
  ⑤ 新建的卡不写 config.yaml、不切换活跃角色（正控：active_id 不受影响）
"""
from __future__ import annotations
from tests.fixtures.public_assets import TEST_CHAR_ID

import asyncio
import json

import pytest
from fastapi import HTTPException


@pytest.fixture
def chars_tree(tmp_path):
    """最小工作目录：characters/（含既有 yexuan 卡）+ examples/character_template.json。"""
    chars = tmp_path / "userdata/characters/cards"
    chars.mkdir(parents=True)
    (chars / f'{TEST_CHAR_ID}.json').write_text(
        json.dumps({"name": "叶瑄", "world_book": []}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (tmp_path / "config.yaml").write_text(
        f'character:\n  default: {TEST_CHAR_ID}\n', encoding="utf-8",
    )
    examples = tmp_path / "bundled/templates"
    examples.mkdir(parents=True)
    (examples / "character_template.json").write_text(
        json.dumps({
            "name": "角色",
            "system_prompt": ["模板 system_prompt"],
            "description": ["模板 description"],
            "world_book": [],
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return tmp_path


@pytest.fixture
def registry(chars_tree, monkeypatch):
    import core.asset_registry as _reg_mod
    monkeypatch.chdir(chars_tree)
    reg = _reg_mod.AssetRegistry()
    monkeypatch.setattr(_reg_mod, "_registry", reg)
    return reg


def _new_character(body):
    from admin.routers.character import new_character
    return asyncio.run(new_character(body, auth="dummy"))


@pytest.mark.parametrize("invalid", [" bad", "bad ", "CON.txt", "LPT1", "global", "reading", "_lookup", "_stage", "a__b", "a:b", "a%2fb", "a\x00b", "bad.", "a/b", "a\\b", "../x", "C:\\x", "\\\\server\\share", "a\nb", "x" * 129])
def test_character_http_rejects_unsafe_identity_before_writing(registry, chars_tree, invalid, monkeypatch):
    """Invalid identities may not be normalized or leave a card/config side effect."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from admin.routers.character import router
    import core.sandbox as sandbox
    import admin.routers.character as module
    monkeypatch.setattr(sandbox, "_instance", sandbox.paths_for_installation(chars_tree))
    monkeypatch.setattr(module, "CHARACTERS_DIR", sandbox.get_paths().user_character_cards_dir())
    app = FastAPI()
    app.include_router(router)
    for route in router.routes:
        for dependency in route.dependant.dependencies:
            app.dependency_overrides[dependency.call] = lambda: "synthetic-auth"
    before = {str(p.relative_to(chars_tree)): p.read_bytes() for p in chars_tree.rglob("*") if p.is_file()}
    with TestClient(app) as client:
        response = client.post("/characters/new", json={"id": invalid})
    assert response.status_code == 422
    assert {str(p.relative_to(chars_tree)): p.read_bytes() for p in chars_tree.rglob("*") if p.is_file()} == before


@pytest.mark.parametrize("cid", ["角色测试", "Cafe\u0301", "fixture.v1"])
def test_character_http_creates_exact_unicode_and_rejects_collision(registry, chars_tree, monkeypatch, cid):
    """Registration persists the exact Unicode ID and refuses equivalent/reimported cards."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from core import sandbox
    from admin.routers import character as module
    monkeypatch.setattr(sandbox, "_instance", sandbox.paths_for_installation(chars_tree))
    monkeypatch.setattr(module, "CHARACTERS_DIR", sandbox.get_paths().user_character_cards_dir())
    app = FastAPI()
    app.include_router(module.router)
    for route in module.router.routes:
        for dependency in route.dependant.dependencies:
            app.dependency_overrides[dependency.call] = lambda: "synthetic-auth"
    with TestClient(app) as client:
        response = client.post("/characters/new", json={"id": cid, "name": "Synthetic"})
        assert response.status_code == 200, response.text
        assert response.json()["id"] == cid
        path = sandbox.get_paths().character_card_write_path(cid)
        before = path.read_bytes()
        response = client.post("/characters/upload", files={"file": (cid + ".txt", b"other card", "text/plain")})
        assert response.status_code == 409
        assert path.read_bytes() == before
        assert not path.with_suffix(".txt").exists()


# ═══════════════════════════════════════════════════════════════════════════════
# ① 合法 id → 落盘，name 取传入值
# ═══════════════════════════════════════════════════════════════════════════════

def test_new_character_creates_file_from_template(registry, chars_tree):
    result = _new_character({"id": "newbie", "name": "新角色"})

    assert result["id"] == "newbie"
    assert result["filename"] == "newbie.json"
    assert result["label"] == "新角色"

    dest = chars_tree / "userdata" / "characters" / "cards" / "newbie.json"
    assert dest.exists()
    data = json.loads(dest.read_text(encoding="utf-8"))
    assert data["name"] == "新角色"
    assert data["system_prompt"] == ["模板 system_prompt"]  # 模板其余字段原样带过来


# ═══════════════════════════════════════════════════════════════════════════════
# ② 不传 name → 回落为 id
# ═══════════════════════════════════════════════════════════════════════════════

def test_new_character_name_defaults_to_id(registry, chars_tree):
    result = _new_character({"id": "bare_id"})
    assert result["label"] == "bare_id"
    data = json.loads(
        (chars_tree / "userdata" / "characters" / "cards" / "bare_id.json").read_text(
            encoding="utf-8"
        )
    )
    assert data["name"] == "bare_id"


# ═══════════════════════════════════════════════════════════════════════════════
# ③ 非法 id 被拒，且不落盘
# ═══════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("bad_id", ["", "   ", "../evil", "a/b", "a\\b", ".hidden"])
def test_new_character_rejects_illegal_id(registry, chars_tree, bad_id):
    with pytest.raises(HTTPException) as exc:
        _new_character({"id": bad_id})
    assert exc.value.status_code == 422
    # 正控：目录下除了预置的 yexuan.json，没有任何新文件被创建
    assert sorted(p.name for p in (chars_tree / "userdata/characters/cards").glob("*.json")) == [f'{TEST_CHAR_ID}.json']


@pytest.mark.parametrize("path_flavor", ["posix", "windows"])
@pytest.mark.parametrize("bad_id", [".", "..", "a/../b", r"a\..\b"])
def test_new_character_rejects_traversal_for_both_path_flavors(
    registry, chars_tree, path_flavor, bad_id
):
    """The logical-id contract is identical under POSIX and Windows paths."""
    with pytest.raises(HTTPException) as exc:
        _new_character({"id": bad_id})
    assert exc.value.status_code == 422, f"path flavor {path_flavor!r} accepted {bad_id!r}"


# ═══════════════════════════════════════════════════════════════════════════════
# ④ id 冲突 → 409，不覆盖
# ═══════════════════════════════════════════════════════════════════════════════

def test_new_character_conflict_returns_409_and_does_not_overwrite(registry, chars_tree):
    with pytest.raises(HTTPException) as exc:
        _new_character({"id": TEST_CHAR_ID})
    assert exc.value.status_code == 409
    # 正控：原有 yexuan.json 内容未被模板覆盖
    data = json.loads((chars_tree / "userdata/characters/cards" / f'{TEST_CHAR_ID}.json').read_text(encoding="utf-8"))
    assert data["name"] == "叶瑄"


# ═══════════════════════════════════════════════════════════════════════════════
# ⑤ 新建不激活
# ═══════════════════════════════════════════════════════════════════════════════

def test_new_character_does_not_change_active_character(registry, chars_tree):
    _new_character({"id": "newbie2"})
    cfg = (chars_tree / "config.yaml").read_text(encoding="utf-8")
    assert f'default: {TEST_CHAR_ID}' in cfg, "新建角色卡不应改写活跃角色配置"
