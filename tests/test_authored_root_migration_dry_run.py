"""C1.3 dry-run: migration inventory is resolver-aligned and input read-only."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import pytest
from pathlib import Path


def _module():
    path = Path(__file__).parents[1] / "scripts" / "authored_root_migration_dry_run.py"
    spec = importlib.util.spec_from_file_location("authored_root_migration_dry_run", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _write(path: Path, content: bytes | str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    return path


def _records(manifest: dict, category: str) -> dict[str, dict]:
    return {record["logical_id"]: record for record in manifest["resources"] if record["category"] == category}


@pytest.mark.parametrize("remote", [True, False])
def test_reference_dispositions_follow_actual_consumers(tmp_path, remote):
    """Retired diary field is unused; local desktop and scoped diary stay protected."""
    module = _module()
    config = {"deployment": {"mode": "remote_server" if remote else "local"},
              "diary": {"obsidian_path": str(tmp_path / "retired"), "by_character": {"fixture": {"obsidian_path": str(tmp_path / "current")}}},
              "emerald_desktop": {"path": str(tmp_path / "desktop")}}
    _write(tmp_path / "config.yaml", module.yaml.safe_dump(config))
    refs = {r["reference_type"]: r for r in module.build_manifest(tmp_path)["config_references"]}
    assert refs["diary.obsidian_path"]["disposition"] == "retired-unconsumed-field"
    assert refs["diary.by_character.fixture.obsidian_path"]["disposition"] == "requires-protection"
    assert refs["emerald_desktop.path"]["disposition"] == ("disabled-remote-local-capability" if remote else "requires-protection")
    assert refs["diary.obsidian_path"]["status"] == "excluded-inactive-reference"
    assert refs["emerald_desktop.path"]["status"] == ("excluded-inactive-reference" if remote else "BLOCKED")
    assert module.yaml.safe_load((tmp_path / "config.yaml").read_text()) == config


def test_dry_run_classifies_assets_completeness_and_keeps_inputs_unchanged(tmp_path):
    module = _module()
    repo = tmp_path / "install"
    user = repo / "userdata"

    # Cards cover canonical-only, legacy-only, exact, diverged, invalid, and ID collision.
    _write(user / "characters/cards/user.json", '{}')
    _write(repo / "characters/legacy.json", '{}')
    _write(user / "characters/cards/exact.json", '{}')
    _write(repo / "characters/exact.json", '{}')
    _write(user / "characters/cards/diverged.json", '{"v": 1}')
    _write(repo / "characters/diverged.json", '{"v": 2}')
    _write(user / "characters/cards/broken.json", '{broken')
    _write(repo / "characters/broken.json", '{}')
    _write(repo / "characters/collision.json", '{}')
    _write(repo / "characters/collision.md", 'card')
    _write(repo / "characters/default.json", '{}')
    _write(repo / "content/characters/default/traits.yaml", 'seed: true')
    _write(repo / "bundled/characters/default/card.json", '{}')
    _write(repo / "bundled/characters/default/traits.yaml", 'seed: true')
    _write(repo / "characters/memeval_generated.json", '{}')

    # Resource-level assets include a normal legacy authored file and a Chinese stable preset ID.
    _write(repo / "content/characters/role/knowledge/fact.md", 'legacy fact')
    _write(user / "characters/dream/presets/审讯.md", 'preset')
    _write(user / "assets/stickers/happy/a.png", b"\x89PNG\r\n\x1a\nasset")

    # The selected user world is intentionally incomplete; legacy is complete but must not be merged.
    _write(user / "characters/dream/worlds/space/ruleset.md", 'rules')
    _write(repo / "characters/dream_worlds/space/ruleset.md", 'legacy rules')
    _write(repo / "characters/dream_worlds/space/mes_example.md", 'legacy example')
    _write(repo / "characters/dream_worlds/space/vocab.json", '[]')
    _write(repo / "characters/dream_worlds/legacy_only/ruleset.md", 'rules')

    _write(repo / "data/runtime/active_prompt_assets.json", json.dumps({
        "active_character": "legacy", "enabled_lorebooks": [], "enabled_jailbreaks": [],
        "active_dream_preset": "interrogation",
    }))
    _write(repo / "config.yaml", "tts:\n  gpt_model_path: characters/legacy-model.ckpt\n")
    before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in repo.rglob("*") if path.is_file()}

    manifest = module.build_manifest(repo)
    again = module.build_manifest(repo)

    assert manifest == again
    cards = _records(manifest, "character_card")
    assert cards["user"]["status"] == "canonical-only"
    assert cards["legacy"]["status"] == "legacy-only"
    assert cards["legacy"]["active_reference"] == ["active-character"]
    assert cards["exact"]["status"] == "exact-duplicate"
    assert cards["diverged"]["status"] == "diverged"
    assert cards["broken"]["status"] == "invalid-canonical"
    assert cards["collision"]["status"] == "unresolved-id"
    assert "default" not in cards
    assert "default/traits.yaml" not in _records(manifest, "authored_character")
    assert _records(manifest, "generated_fixture")["memeval_generated"]["status"] == "ignored-generated-fixture"
    assert _records(manifest, "dream_preset")["interrogation"]["active_reference"] == ["active-dream-preset"]
    worlds = _records(manifest, "dream_world")
    assert worlds["space"]["status"] == "incomplete-canonical-package"
    assert worlds["space"]["completeness"]["required_fields_missing"] == ["mes_example.md", "vocab.json"]
    assert worlds["space"]["recommended_action"] == "manual-review"
    assert worlds["legacy_only"]["status"] == "incomplete-legacy-package"
    sticker = _records(manifest, "sticker")["happy/a.png"]
    assert sticker["canonical_size"] == len(b"\x89PNG\r\n\x1a\nasset")
    assert len(sticker["canonical_sha256"]) == 64
    assert manifest["config_references"] == [{
        "disposition": "requires-protection",
        "path": "legacy/<redacted>", "reference_type": "tts.gpt_model_path",
        "source": "legacy", "status": "active-legacy-reference",
    }]
    assert all("install" not in json.dumps(record, ensure_ascii=False) for record in manifest["resources"])
    after = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in repo.rglob("*") if path.is_file()}
    assert after == before


def test_dry_run_matches_production_registry_precedence_and_cli_failures(tmp_path, monkeypatch):
    module = _module()
    repo = tmp_path / "install"
    _write(repo / "characters/reality/lorebooks/base.yaml", "legacy: true")
    _write(repo / "userdata/characters/reality/lorebooks/base.yaml", "user: true")
    _write(repo / "characters/dream_presets/审讯.md", "legacy")
    _write(repo / "userdata/characters/dream/presets/审讯.md", "user")

    monkeypatch.chdir(repo)
    import core.sandbox as sandbox
    from core.asset_registry import AssetRegistry
    from core.data_paths import DataPaths

    monkeypatch.setattr(sandbox, "_instance", DataPaths(mode="production"))
    registry = AssetRegistry()
    manifest = module.build_manifest(repo)
    lore = _records(manifest, "reality_lorebook")["base"]
    preset = _records(manifest, "dream_preset")["interrogation"]
    assert registry.resolve("base", "reality_lorebook").source_path.resolve() == (repo / "userdata/characters/reality/lorebooks/base.yaml").resolve()
    assert registry.resolve("interrogation", "dream_preset").source_path.resolve() == (repo / "userdata/characters/dream/presets/审讯.md").resolve()
    assert lore["effective_read_source"] == "user" and lore["status"] == "diverged"
    assert preset["effective_read_source"] == "user" and preset["status"] == "diverged"

    json_output = tmp_path / "report.json"
    markdown_output = tmp_path / "report.md"
    assert module.main(["--repo-root", str(repo), "--json-output", str(json_output), "--markdown-output", str(markdown_output), "--fail-on-diverged"]) == 2
    assert json.loads(json_output.read_text(encoding="utf-8"))["schema_version"] == module.SCHEMA_VERSION
    assert "Authored Root Migration Dry-Run" in markdown_output.read_text(encoding="utf-8")
    direct_output = tmp_path / "direct-report.json"
    result = subprocess.run(
        [sys.executable, str(Path(module.__file__)), "--repo-root", str(repo), "--json-output", str(direct_output)],
        cwd=repo, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(direct_output.read_text(encoding="utf-8"))["schema_version"] == module.SCHEMA_VERSION


def test_scenarios_use_loader_validation_precedence_and_active_ids(tmp_path, monkeypatch):
    """Historical data/scenarios is authored; runtime dream files stay outside plan."""
    module = _module()
    repo = tmp_path / "install"
    script = Path("tests/fixtures/dream_scenarios/test_short.yaml").read_bytes()
    _write(repo / "data/dream/scenarios/demo.yaml", script)
    _write(repo / "data/dream/scenarios/broken.yaml", "title: invalid")
    _write(repo / "data/runtime/dreams/role/state.json", '{"scenario_core":{"script_id":"demo"}}')
    from core.dream import scenario_loader
    monkeypatch.setattr(scenario_loader, "_SCRIPTS_BASE", None)
    from core.data_paths import DataPaths
    import core.sandbox as sandbox
    monkeypatch.chdir(repo)
    monkeypatch.setattr(sandbox, "_instance", DataPaths(mode="production", project_root=repo))
    before = module.yaml.safe_load(script)
    with pytest.raises(FileNotFoundError):
        scenario_loader.load_script("demo")
    record = _records(module.build_manifest(repo), "dream_scenario")
    assert record["demo"]["status"] == "legacy-only"
    assert record["demo"]["active_reference"] == ["active-dream-scenario"]
    assert record["broken"]["status"] == "invalid-legacy"
    _write(repo / "userdata/characters/dream/scenarios/demo.yaml", script)
    assert scenario_loader.load_script("demo") == before
    assert _records(module.build_manifest(repo), "dream_scenario")["demo"]["status"] == "exact-duplicate"


@pytest.mark.parametrize("character_id", ["role_fixture", "角色测试", "Cafe\u0301"])
def test_verified_restore_apply_rollback_preserves_loader_identity(tmp_path, monkeypatch, character_id):
    """Only backed-up authored inputs move; replay and rollback preserve real readers."""
    from core import backup_state as backup
    from tests.test_backup_state import _install
    from core.data_paths import DataPaths
    from core.dream import scenario_loader
    import core.sandbox as sandbox
    module = _module()
    root = _install(tmp_path)
    _write(root / "data/runtime/memory/character/owner/history.json", '[]')
    # Avoid the intentionally non-card fixtures used by the byte-level backup tests.
    (root / "characters/legacy.json").unlink()
    (root / "characters/default.json").unlink()
    _write(root / f"characters/{character_id}.json", '{"name":"Fixture","description":"public synthetic card"}')
    _write(root / "characters/other_fixture.json", '{"name":"Other Fixture"}')
    notes = '[{"text":"synthetic note","weight":1}]'
    _write(root / f"characters/{character_id}_author_notes.json", notes)
    _write(root / f"content/characters/{character_id}/{character_id}_author_notes.json", notes)
    _write(root / "characters/reality/lorebooks/base.yaml", 'entries:\n- id: stable_fixture\n  keywords: [trigger]\n  content: synthetic lore\n  enabled: true\n')
    _write(root / "data/runtime/active_prompt_assets.json", json.dumps({"active_character":character_id, "enabled_lorebooks":["base"], "by_character":{"other_fixture":{"enabled_lorebooks":[]}}}))
    for filename, content in (("ruleset.md", "synthetic rules"), ("mes_example.md", "synthetic example"), ("vocab.json", "[]")):
        _write(root / "characters/dream_worlds/world_fixture" / filename, content)
    script = Path("tests/fixtures/dream_scenarios/test_short.yaml").read_bytes()
    _write(root / "data/dream/scenarios/demo.yaml", script)
    _write(root / f"content/characters/{character_id}/knowledge/private.example.md", "synthetic knowledge")
    snapshot = tmp_path / "snapshot"
    backup.create_snapshot(root, snapshot, protection_mode="protected_volume", get_service_state=lambda _: backup.ServiceState.OFFLINE)
    monkeypatch.setattr(backup, "service_state", lambda _: backup.ServiceState.OFFLINE)
    assert backup.snapshot_coverage(root, snapshot)["ok"]
    restored = tmp_path / "restored"
    backup.restore_snapshot(root, snapshot, restored, startup_check=False)
    monkeypatch.chdir(restored)
    monkeypatch.setattr(sandbox, "_instance", DataPaths(mode="production", project_root=restored))
    monkeypatch.setattr(scenario_loader, "_SCRIPTS_BASE", None)
    before = module.yaml.safe_load(script)
    with pytest.raises(FileNotFoundError):
        scenario_loader.load_script("demo")
    plan = module.migration_plan(restored)
    assert any(row["category"] == "dream_scenario" for row in plan["operations"])
    original_copy = module.shutil.copy2
    def interrupted_copy(source, target, **kwargs):
        result = original_copy(source, target, **kwargs)
        if Path(source).name == "demo.yaml":
            raise OSError("synthetic interruption after scenario copy")
        return result
    with monkeypatch.context() as fault:
        fault.setattr(module.shutil, "copy2", interrupted_copy)
        with pytest.raises(OSError):
            module.apply_to_restored_fixture(restored, plan)
    assert (restored / "data/dream/scenarios/demo.yaml").read_bytes() == script
    assert module.apply_to_restored_fixture(restored, plan)["ok"]
    assert module.apply_to_restored_fixture(restored, plan)["ok"]
    from core.asset_registry import AssetRegistry
    identity = AssetRegistry().resolve(character_id, "character").id
    from core.character_loader import load
    from core.character_session import CharacterSession
    from core.lore_engine import LoreEngine
    from core.dream.world_loader import load_world
    lore = LoreEngine()
    lore.load(char_id=identity)
    session = CharacterSession(load(identity), lore, identity)
    frozen = session.context_snapshot()
    world_before = load_world("world_fixture")
    assert world_before.ruleset == "synthetic rules"
    notes_before = json.loads(sandbox.get_paths().author_notes_pool(char_id=identity).read_text())
    assert notes_before == json.loads(notes)
    assert scenario_loader.load_script("demo") == before
    assert AssetRegistry().resolve(character_id, "character").id == identity
    assert json.loads(sandbox.get_paths().author_notes_pool(char_id=identity).read_text()) == notes_before
    assert load_world("world_fixture") == world_before
    session.reload_character(identity)
    assert session.lore_engine.match("trigger") == frozen.lore_engine.match("trigger")
    session.reload_character("other_fixture")
    assert session.lore_engine.match("trigger") == []
    assert frozen.lore_engine.match("trigger") == ["synthetic lore"]
    session.reload_character(identity)
    assert session.lore_engine.match("trigger") == ["synthetic lore"]
    assert module.rollback_restored_fixture(restored)["ok"]
    assert module.rollback_restored_fixture(restored)["removed"] == 0
    with pytest.raises(FileNotFoundError):
        scenario_loader.load_script("demo")
    assert frozen.lore_engine.match("trigger") == ["synthetic lore"]
    assert module.apply_to_restored_fixture(restored, plan)["ok"]
    target = restored / "userdata/characters/dream/scenarios/demo.yaml"
    target.write_text("edited", encoding="utf-8")
    with pytest.raises(backup.BackupError) as exc:
        module.rollback_restored_fixture(restored)
    assert exc.value.code == "migration_conflict"
    assert target.read_text() == "edited"


@pytest.mark.parametrize("files", [
    ("happy/cat.png", "sad/cat.png", "happy/dog.png"),
    ("happy/only.png",),
])
def test_sticker_plan_preserves_picker_set_and_rollback(tmp_path, monkeypatch, files):
    """Migration must preserve the directory-level reader before and after rollback."""
    from core import backup_state as backup
    from core.data_paths import DataPaths
    from core.output import sticker
    import core.sandbox as sandbox
    from tests.test_backup_state import _install
    module = _module()
    install = _install(tmp_path)
    (install / "characters/default.json").unlink()
    for name in files:
        _write(install / "assets/stickers" / name, name)
    _write(install / "assets/stickers/.gitkeep", "")
    assert not any(item["category"] == "sticker" and item["logical_id"].endswith(".gitkeep") for item in module.build_manifest(install)["resources"])
    snapshot = tmp_path / "snapshot"
    backup.create_snapshot(install, snapshot, protection_mode="protected_volume", get_service_state=lambda _: backup.ServiceState.OFFLINE)
    restored = tmp_path / "restored"
    backup.restore_snapshot(install, snapshot, restored, startup_check=False)
    monkeypatch.chdir(restored)
    monkeypatch.setattr(sandbox, "_instance", DataPaths(mode="production", project_root=restored))
    monkeypatch.setattr(backup, "service_state", lambda _: backup.ServiceState.OFFLINE)
    def visible():
        result = {}
        for emotion in {Path(name).parts[0] for name in files}:
            choices = sticker.sticker_candidates(emotion, pack=None)
            values = set()
            for candidate in choices:
                with monkeypatch.context() as choice:
                    choice.setattr(sticker.random, "choice", lambda pool, selected=candidate: pool[pool.index(selected)])
                    values.add(Path(sticker._pick_sticker(emotion)).read_bytes())
            result[emotion] = values
        return result
    before = {emotion: {name.encode() for name in files if Path(name).parts[0] == emotion} for emotion in {Path(name).parts[0] for name in files}}
    assert all(not values for values in visible().values())
    manifest = module.build_manifest(restored)
    assert not any(item["category"] == "sticker" and item["logical_id"].endswith(".gitkeep") for item in manifest["resources"])
    plan = module.migration_plan(restored)
    assert module.apply_to_restored_fixture(restored, plan)["ok"]
    assert visible() == before
    assert module.rollback_restored_fixture(restored)["ok"]
    assert all(not values for values in visible().values())
    assert not (restored / "userdata/assets/stickers").exists()
    assert all((restored / "assets/stickers" / name).is_file() for name in files)
    report_path = restored / ".presencekit-recovery/recovery-report.json"
    report = json.loads(report_path.read_text())
    report["public_resources"]["sha256"] = "0" * 64
    _write(report_path, json.dumps(report))
    with pytest.raises(backup.BackupError) as exc:
        module.migration_plan(restored)
    assert exc.value.code == "public_dependency_mismatch"


def test_partial_canonical_sticker_root_cannot_expose_hidden_legacy(tmp_path, monkeypatch):
    """The runtime selects a whole root; resource-level merging would expose hidden files."""
    from core import backup_state as backup
    from tests.test_backup_state import _install
    from core.data_paths import DataPaths
    from core.output import sticker
    import core.sandbox as sandbox
    module = _module()
    install = _install(tmp_path)
    (install / "characters/default.json").unlink()
    _write(install / "assets/stickers/happy/cat.png", b"same")
    _write(install / "assets/stickers/sad/hidden.png", b"hidden")
    _write(install / "userdata/assets/stickers/happy/cat.png", b"same")
    snapshot = tmp_path / "snapshot"
    backup.create_snapshot(install, snapshot, protection_mode="protected_volume", get_service_state=lambda _: backup.ServiceState.OFFLINE)
    restored = tmp_path / "restored"
    backup.restore_snapshot(install, snapshot, restored, startup_check=False)
    monkeypatch.setattr(backup, "service_state", lambda _: backup.ServiceState.OFFLINE)
    monkeypatch.chdir(restored)
    monkeypatch.setattr(sandbox, "_instance", DataPaths(mode="production", project_root=restored))
    assert Path(sticker._pick_sticker("happy")).read_bytes() == b"same"
    assert sticker._pick_sticker("sad") is None
    with pytest.raises(backup.BackupError) as exc:
        module.migration_plan(restored)
    assert exc.value.code == "sticker_visibility_conflict"
    assert not (restored / "userdata/assets/stickers/sad").exists()
    assert Path(sticker._pick_sticker("happy")).read_bytes() == b"same"
    assert sticker._pick_sticker("sad") is None


def test_restored_plan_uses_worker_public_dependency_and_keeps_shadowed_default(tmp_path, monkeypatch):
    """A snapshot omits bundled; a plan must still honor the same public card precedence."""
    import shutil
    from core import backup_state as backup, character_loader, data_paths
    import core.sandbox as sandbox
    from tests.test_backup_state import _install
    module = _module()
    install = _install(tmp_path)
    (install / "characters/legacy.json").unlink()  # Unrelated legacy-only card from byte-backup fixture.
    source = Path(__file__).resolve().parents[1]
    shutil.rmtree(install / "bundled")
    shutil.copytree(source / "bundled", install / "bundled")
    _write(install / "characters/default.json", '{"name":"Private Shadowed Fixture"}')
    _write(install / "config.yaml", "character:\n  default: default\nadmin:\n  secret_key: synthetic-recovery-secret\n")
    _write(install / "data/runtime/active_prompt_assets.json", '{"active_character":"default","enabled_lorebooks":[],"enabled_jailbreaks":[]}')
    _write(install / "data/runtime/memory/character/owner/history.json", "[]")
    monkeypatch.chdir(install)
    monkeypatch.setattr(sandbox, "_instance", data_paths.DataPaths(mode="production", project_root=install))
    public_name = character_loader.load("default").name
    assert public_name != "Private Shadowed Fixture"
    snapshot = tmp_path / "snapshot"
    backup.create_snapshot(install, snapshot, protection_mode="protected_volume", get_service_state=lambda _: backup.ServiceState.OFFLINE)
    restored = tmp_path / "restored"
    backup.restore_snapshot(install, snapshot, restored)
    assert not (restored / "bundled").exists()
    report = json.loads((restored / ".presencekit-recovery/recovery-report.json").read_text())
    assert report["migration_ready"] is False and report["business_validation"] == "not_run"
    monkeypatch.chdir(restored)
    monkeypatch.setattr(data_paths, "_BUNDLED_ROOT", source / "bundled")
    monkeypatch.setattr(sandbox, "_instance", data_paths.DataPaths(mode="production", project_root=restored))
    assert character_loader.load("default").name == public_name
    monkeypatch.setattr(backup, "service_state", lambda _: backup.ServiceState.OFFLINE)
    with pytest.raises(backup.BackupError) as exc:
        module.migration_plan(restored)
    assert exc.value.code == "migration_conflict"
    assert not (restored / "userdata/characters/cards/default.json").exists()
    assert (restored / "characters/default.json").is_file()
