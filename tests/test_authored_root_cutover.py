"""Retired authored roots never re-enter discovery after installation cutover."""
import json
import ast
from pathlib import Path
import pytest

from core.data_paths import DataPaths


def write(path, value="retired"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")


def test_retired_roots_cannot_resurrect_assets(tmp_path, monkeypatch):
    """Real registry, scenario and path consumers ignore stale originals, even after deletion."""
    import core.sandbox as sandbox
    from core.asset_registry import AssetRegistry
    from core.dream.scenario_loader import load_script
    from core import userdata_assets
    monkeypatch.chdir(tmp_path)
    paths = DataPaths(mode="production", project_root=tmp_path)
    monkeypatch.setattr(sandbox, "_instance", paths)
    write(tmp_path / "characters/retired_fixture.json", '{"name":"Retired"}')
    write(tmp_path / "characters/角色测试.json", '{"name":"Stale same-ID card"}')
    write(tmp_path / "characters/reality/lorebooks/retired.yaml", "entries: []")
    write(tmp_path / "characters/reality/jailbreaks/retired.json", "{}")
    write(tmp_path / "characters/dream_presets/retired.md")
    write(tmp_path / "content/characters/角色测试/knowledge/retired.md")
    write(tmp_path / "content/characters/角色测试/letter_samples/retired.md")
    write(tmp_path / "content/characters/角色测试/traits.yaml", "retired: true")
    write(tmp_path / "content/characters/角色测试/voice/retired.wav")
    write(tmp_path / "characters/角色测试_author_notes.json", '[]')
    write(tmp_path / "assets/stickers/happy/retired.png")
    source = Path(__file__).resolve().parents[1]
    write(tmp_path / "data/dream/scenarios/retired.yaml", (source / "tests/fixtures/dream_scenarios/test_short.yaml").read_text(encoding="utf-8"))
    registry = AssetRegistry()
    for kind in ("character", "reality_lorebook", "reality_jailbreak", "dream_preset"):
        with pytest.raises(ValueError):
            registry.resolve("retired_fixture" if kind == "character" else "retired", kind)
    with pytest.raises(FileNotFoundError):
        load_script("retired")
    assert paths.letter_knowledge_dir(char_id="角色测试") == paths.user_authored_character_dir(char_id="角色测试") / "knowledge"
    assert paths.author_notes_pool(char_id="角色测试") == paths.user_authored_character_dir(char_id="角色测试") / "author_notes.json"
    assert paths.yexuan_traits(char_id="角色测试") == paths.user_authored_character_dir(char_id="角色测试") / "traits.yaml"
    assert paths.stickers_dir() == paths.user_stickers_dir()
    assert userdata_assets.list_assets(category="sticker") == []
    assert userdata_assets.resolve_asset_path(category="reference_audio", logical_id="retired", char_id="角色测试") is None
    card = paths.character_card_write_path("角色测试")
    write(card, json.dumps({"name": "Synthetic"}))
    assert AssetRegistry().resolve("角色测试", "character").path() == card
    card.unlink()
    assert not any(e.id == "角色测试" for e in AssetRegistry().list_all("character"))


def test_http_card_reads_never_resurrect_same_id_legacy_file(tmp_path, monkeypatch):
    """Mounted HTTP reader returns 404 after canonical removal, despite an old same-ID card."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from admin.routers import character
    import core.sandbox as sandbox
    paths = sandbox.paths_for_installation(tmp_path)
    monkeypatch.setattr(sandbox, "_instance", paths)
    monkeypatch.setattr(character, "CHARACTERS_DIR", paths.user_character_cards_dir())
    monkeypatch.chdir(tmp_path)
    stale = tmp_path / "characters/fixture_role.json"
    write(stale, '{"name":"Retired same-ID card"}')
    canonical = paths.character_card_write_path("fixture_role")
    write(canonical, '{"name":"Canonical card"}')
    app = FastAPI()
    app.include_router(character.router)
    for route in character.router.routes:
        for dependency in route.dependant.dependencies:
            app.dependency_overrides[dependency.call] = lambda: "synthetic-auth"
    with TestClient(app) as client:
        response = client.get("/characters/fixture_role.json")
        assert response.status_code == 200
        assert response.json()["name"] == "Canonical card"
        canonical.unlink()
        assert client.get("/characters/fixture_role.json").status_code == 404
    assert json.loads(stale.read_text())["name"] == "Retired same-ID card"


def test_production_cannot_reintroduce_retired_authored_path_accessors():
    """Architecture guard: historical path vocabulary belongs to offline import only."""
    retired = {"legacy_character_cards_dir", "legacy_authored_character_dir", "legacy_character_voice_dir",
               "legacy_reality_dir", "legacy_dream_worlds_dir", "legacy_dream_presets_dir",
               "legacy_dream_scenarios_dir", "legacy_stickers_dir"}
    source = Path(__file__).resolve().parents[1]
    violations = []
    for folder in ("core", "admin"):
        for path in (source / folder).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Attribute) and node.attr in retired:
                    violations.append((path.relative_to(source).as_posix(), node.lineno, node.attr))
                if isinstance(node, ast.FunctionDef) and node.name in retired:
                    violations.append((path.relative_to(source).as_posix(), node.lineno, node.name))
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Path"
                        and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
                    literal = node.args[0].value.replace("\\", "/")
                    roots = ("characters", "content", "defaults", "examples", "assets/stickers", "data/dream/scenarios", "data/jailbreak_presets")
                    if any(literal == root or literal.startswith(root + "/") for root in roots):
                        violations.append((path.relative_to(source).as_posix(), node.lineno, "retired authored literal"))
    assert violations == []
