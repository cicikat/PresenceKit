import zipfile
import sqlite3
from contextlib import closing

import pytest

from core import backup_state as backup
from scripts.backup_weekly import create_zip
from tests.test_backup_state import _install


def test_weekly_zip_is_restorable_snapshot(tmp_path, monkeypatch):
    monkeypatch.delenv("PRESENCEKIT_CONFIG_PATH", raising=False)
    root = _install(tmp_path)
    database = root / "data/runtime/finance.sqlite3"
    database.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database)) as db:
        db.execute("CREATE TABLE records(id TEXT)")
        db.execute("INSERT INTO records VALUES ('synthetic-record')")
        db.commit()
    sandbox = root / "data" / "test_sandbox"
    sandbox.mkdir()
    (sandbox / "private-test.txt").write_text("not production")
    monkeypatch.setattr(backup, "service_state", lambda _: backup.ServiceState.OFFLINE)
    original = backup.create_snapshot
    monkeypatch.setattr(backup, "create_snapshot", lambda *a, **kw: original(*a, **kw, get_service_state=lambda _: backup.ServiceState.OFFLINE))
    output = create_zip(root)
    with zipfile.ZipFile(output) as archive:
        assert not any("test_sandbox" in name for name in archive.namelist())
        restored = tmp_path / "unpacked"
        archive.extractall(restored)
    assert backup.verify_snapshot(restored)["ok"]
    target = tmp_path / "recovery"
    assert backup.restore_snapshot(root, restored, target, startup_check=False)["ok"]
    assert (target / "characters/legacy.json").read_bytes() == (root / "characters/legacy.json").read_bytes()
    with closing(sqlite3.connect(target / database.relative_to(root))) as db:
        assert db.execute("SELECT id FROM records").fetchall() == [("synthetic-record",)]
    assert not list(root.glob("*.partial"))


def test_weekly_running_service_leaves_no_archive(tmp_path, monkeypatch):
    root = _install(tmp_path)
    def refuse(*args, **kwargs):
        raise backup.BackupError("service_running", "stop first")
    monkeypatch.setattr(backup, "create_snapshot", refuse)
    with pytest.raises(backup.BackupError, match="stop first"):
        create_zip(root)
    assert not list(root.glob("*.zip*"))


def test_weekly_external_effective_config_leaves_no_archive(tmp_path, monkeypatch):
    """Weekly ZIP must enforce the same effective-config boundary as the CLI."""
    root = _install(tmp_path)
    external = tmp_path / "external.yaml"
    external.write_text("synthetic: config", encoding="utf-8")
    monkeypatch.setenv("PRESENCEKIT_CONFIG_PATH", str(external))
    with pytest.raises(backup.BackupError) as exc:
        create_zip(root)
    assert exc.value.code == "effective_config_unprotected"
    assert not list(root.glob("*.zip*"))
