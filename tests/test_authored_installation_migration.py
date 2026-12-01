"""Installation transaction preserves runtime bytes and refuses unreviewed changes."""
from pathlib import Path
import json
import shutil
import sys

import pytest

from core import backup_state as backup
from scripts import authored_root_migration as migration


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")


def fixture(tmp_path, monkeypatch):
    root = tmp_path / "install"
    write(root / "config.yaml", 'character:\n  default: 角色测试\nadmin:\n  secret_key: synthetic-key\n  token: synthetic-token\ndeployment:\n  mode: remote_server\ndiary:\n  obsidian_path: /unused/retired\nemerald_desktop:\n  path: /unused/desktop\n')
    write(root / "data/layout_version.json", '{"data_layout_schema_version":1}')
    write(root / "data/runtime/active_prompt_assets.json", json.dumps({"active_character": "角色测试", "enabled_lorebooks": [], "enabled_jailbreaks": []}))
    write(root / "data/runtime/memory/角色测试/fixture_owner/history.json", '[]')
    write(root / "userdata/characters/cards/角色测试.json", '{"name":"Synthetic"}')
    source = Path(__file__).resolve().parents[1]
    shutil.copytree(source / "bundled", root / "bundled")
    script = (source / "tests/fixtures/dream_scenarios/test_short.yaml").read_text(encoding="utf-8")
    write(root / "data/dream/scenarios/demo.yaml", script)
    name = "userdata/characters/authored/角色测试/knowledge/reviewed.md"
    write(root / name, "original synthetic text")
    monkeypatch.setattr(backup, "service_state", lambda _: backup.ServiceState.OFFLINE)
    snapshot = tmp_path / "snapshot"
    backup.create_snapshot(root, snapshot, protection_mode="protected_volume")
    with pytest.raises(backup.BackupError) as exc:
        backup.restore_snapshot(root, snapshot, tmp_path / "requires-offline-upgrade")
    assert exc.value.code == "authored_migration_required"
    staged = tmp_path / "staged"
    backup.restore_snapshot(root, snapshot, staged, startup_check=False)
    write(staged / name, "reviewed synthetic text")
    derived = tmp_path / "derived"
    backup.create_snapshot(staged, derived, protection_mode="protected_volume")
    restored = tmp_path / "restored"
    backup.restore_snapshot(root, derived, restored, startup_check=False)
    # Process inspection is the external boundary already fixed to OFFLINE in
    # this fixture. Exercise the real CLI parser/entry without allowing other
    # parallel tests' relative main.py processes to change that precondition.
    with monkeypatch.context() as command:
        command.setattr(sys, "argv", [str(Path(migration.__file__)), "rehearse", "--root", str(restored)])
        assert migration.main() == 0
    proof = json.loads((restored / ".presencekit-recovery/authored-rehearsal.json").read_text(encoding="utf-8"))
    assert len(proof["plan"]["operations"]) == 1
    assert proof["validation"]["file_read_only"] == "enforced"
    assert proof["validation"]["outbound_attempts_blocked"] == 0
    return root, snapshot, restored, {name: migration._hash(restored / name)}


def test_installation_apply_replay_complete_rollback_preserves_runtime(tmp_path, monkeypatch):
    """Real protected snapshots/readers, repair and scenario copy, no runtime rewrite."""
    root, snapshot, restored, approved = fixture(tmp_path, monkeypatch)
    before = {p.relative_to(root): p.read_bytes() for p in (root / "data/runtime").rglob("*") if p.is_file()}
    with pytest.raises(backup.BackupError, match="恢复副本与原备份"):
        migration.prepare(root, snapshot, restored, {})
    plan = migration.prepare(root, snapshot, restored, approved)
    assert len(plan["plan"]["operations"]) == 1
    assert migration.apply(root, plan)["copied"] == 1
    assert migration.apply(root, plan)["ok"]
    # A real installation contains an older core package; it must not replace
    # the explicitly selected validation implementation in the child process.
    write(root / "core/__init__.py", "")
    write(root / "core/recovery_validation.py", "raise SystemExit(0)\n")
    assert migration.complete(root)["installation_complete"]
    assert {name: (root / name).read_bytes() for name in before} == before
    assert migration._journal(root).is_relative_to(root / "data/runtime")
    target = root / "userdata/characters/dream/scenarios/demo.yaml"
    assert target.read_bytes() == (root / "data/dream/scenarios/demo.yaml").read_bytes()
    assert migration.rollback(root)["ok"]
    assert not target.exists()
    for item in json.loads((snapshot / "manifest.json").read_text())["files"]:
        assert migration._hash(root / item["path"]) == item["sha256"]
    assert json.loads(migration._journal(root).read_text())["state"] == "rolled_back"
    # A later offline window gets a fresh backup and supersedes only a fully
    # rolled-back transaction; the earlier journal remains in that backup.
    snapshot2 = tmp_path / "snapshot2"
    backup.create_snapshot(root, snapshot2, protection_mode="protected_volume")
    staged2 = tmp_path / "staged2"
    backup.restore_snapshot(root, snapshot2, staged2, startup_check=False)
    for name in approved:
        shutil.copy2(restored / name, staged2 / name)
    derived2 = tmp_path / "derived2"
    backup.create_snapshot(staged2, derived2, protection_mode="protected_volume")
    restored2 = tmp_path / "restored2"
    backup.restore_snapshot(root, derived2, restored2, startup_check=False)
    assert migration.rehearse(restored2)["ok"]
    plan2 = migration.prepare(root, snapshot2, restored2, approved)
    assert plan2["backup_id"] != plan["backup_id"]
    assert migration.apply(root, plan2)["ok"]
    assert migration.complete(root)["installation_complete"]
    records = json.loads((snapshot2 / "manifest.json").read_text())["files"]
    changed = {i["path"] for i in records if migration._hash(root / i["path"]) != i["sha256"]}
    assert changed == set(approved) | {migration._journal(root).relative_to(root).as_posix()}
    target.write_text("subsequent user edit", encoding="utf-8")
    with pytest.raises(backup.BackupError):
        migration.rollback(root)
    assert target.read_text() == "subsequent user edit"


def test_installation_admission_rejects_source_drift_and_running_writer(tmp_path, monkeypatch):
    """A recovered report cannot authorize a different source or an active writer."""
    root, snapshot, restored, approved = fixture(tmp_path, monkeypatch)
    write(root / "data/runtime/memory/角色测试/fixture_owner/history.json", '[{"role":"user","content":"new turn"}]')
    with pytest.raises(backup.BackupError) as exc:
        migration.prepare(root, snapshot, restored, approved)
    assert exc.value.code == "backup_verify_failed"
    monkeypatch.setattr(backup, "service_state", lambda _: backup.ServiceState.RUNNING)
    with pytest.raises(backup.BackupError) as exc:
        migration.prepare(root, snapshot, restored, approved)
    assert exc.value.code == "service_not_offline"
