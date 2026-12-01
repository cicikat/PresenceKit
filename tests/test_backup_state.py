"""Contract tests for offline private-state backup snapshots."""
from __future__ import annotations

import hashlib
import json
import os
import sys
from types import SimpleNamespace
from pathlib import Path

import pytest

from core import backup_state as backup


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _install(tmp_path: Path) -> Path:
    root = tmp_path / "install"
    _write(root / "VERSION", "v1.2.3\n")
    _write(root / "config.yaml", "api_key: test-token-should-never-appear\n")
    _write(
        root / "data" / "layout_version.json",
        json.dumps({"product_baseline": "v1", "data_layout_schema_version": 1, "first_initialized_version": "v1.0.0"}),
    )
    _write(root / "data" / "runtime" / "memory" / "character" / "owner" / "history.json", "private memory body")
    _write(root / "data" / "runtime" / "memory" / "character" / "owner" / "vector_store.db", "derived")
    _write(root / "data" / "logs" / "error.log", "ordinary log")
    _write(root / "userdata" / "characters" / "cards" / "private.json", '{"name":"private"}')
    _write(root / "characters" / "legacy.json", '{"private":true}')
    _write(root / "characters" / "default.json", '{"public":true}')
    _write(root / "bundled" / "characters" / "default" / "card.json", '{"public":true}')
    _write(root / "main.py", "source must not be selected")
    return root


def _offline(_: Path) -> backup.ServiceState:
    return backup.ServiceState.OFFLINE


def _create(root: Path, tmp_path: Path) -> Path:
    target = tmp_path / "backups" / "snapshot"
    target.parent.mkdir(parents=True)
    result = backup.create_snapshot(root, target, protection_mode="protected_volume", get_service_state=_offline)
    assert result["ok"] is True
    return target


def _rewrite_manifest_checksum(snapshot: Path) -> None:
    digest = hashlib.sha256((snapshot / backup.MANIFEST_NAME).read_bytes()).hexdigest()
    (snapshot / backup.MANIFEST_CHECKSUM_NAME).write_text(digest + "\n", encoding="ascii")


def test_coverage_rejects_same_size_content_change(tmp_path, monkeypatch):
    """A byte-count match must not certify a different source generation."""
    root = _install(tmp_path)
    snapshot = _create(root, tmp_path)
    monkeypatch.setattr(backup, "service_state", _offline)
    path = root / "characters/legacy.json"
    path.write_bytes(b"x" * path.stat().st_size)
    report = backup.snapshot_coverage(root, snapshot)
    assert report["ok"] is False
    assert report["roots"]["legacy_private_assets"]["ok"] is False


@pytest.mark.parametrize("mutation", ["modify", "add", "delete", "restart"])
def test_snapshot_rejects_changes_during_copy(tmp_path, monkeypatch, mutation):
    """Never publish a mixed generation or a snapshot made across a restart."""
    root = _install(tmp_path)
    output = tmp_path / "snapshot"
    original = backup.shutil.copy2
    changed = False
    def copy(source, destination):
        nonlocal changed
        result = original(source, destination)
        if not changed:
            changed = True
            if mutation == "modify":
                Path(source).write_bytes(b"x" * Path(source).stat().st_size)
            elif mutation == "add":
                _write(root / "userdata/new.txt", "new")
            elif mutation == "delete":
                Path(source).unlink()
        return result
    monkeypatch.setattr(backup.shutil, "copy2", copy)
    with pytest.raises(backup.BackupError):
        backup.create_snapshot(root, output, protection_mode="protected_volume",
            get_service_state=lambda _: backup.ServiceState.RUNNING if changed and mutation == "restart" else backup.ServiceState.OFFLINE)
    assert not output.exists()
    assert not list(tmp_path.glob(".snapshot.tmp-*"))


def test_create_offline_snapshot_and_manifest_excludes_content_and_caches(tmp_path: Path):
    root = _install(tmp_path)
    retained = {
        "data/inbox/original.jpg",
        "data/runtime/memory/character/owner/event_store.sqlite3",
        "data/runtime/memory/character/owner/event_store.sqlite3-wal",
        "data/runtime/self_db/character/owner/self.db",
        "data/runtime/other/event_store.sqlite3",
        "data/runtime/memory/character/owner/vector_store.db.notes",
        "config.local.yaml",
    }
    for path in retained:
        _write(root / path, path)
    _write(root / "data/cache/image_cache/derived.json", "cache")
    _write(root / "data/runtime/memory/character/owner/vector_store.db-wal", "derived")
    target = _create(root, tmp_path)

    manifest_text = (target / backup.MANIFEST_NAME).read_text(encoding="utf-8")
    manifest = json.loads(manifest_text)
    paths = {entry["path"] for entry in manifest["files"]}
    assert manifest["manifest_version"] == 1
    assert manifest["product_version"] == "v1.2.3"
    assert manifest["protection_mode"] == "protected_volume"
    assert "data/runtime/memory/character/owner/history.json" in paths
    assert "userdata/characters/cards/private.json" in paths
    assert "characters/legacy.json" in paths
    assert "characters/default.json" not in paths
    assert "main.py" not in paths
    assert "data/runtime/memory/character/owner/vector_store.db" not in paths
    assert "data/logs/error.log" not in paths
    assert retained <= paths
    assert "data/cache/image_cache/derived.json" not in paths
    assert "data/runtime/memory/character/owner/vector_store.db-wal" not in paths
    assert "test-token-should-never-appear" not in manifest_text
    assert "private memory body" not in manifest_text
    assert backup.verify_snapshot(target) == {"ok": True, "errors": []}


@pytest.mark.parametrize("state, code", [(backup.ServiceState.RUNNING, "service_running"), (backup.ServiceState.UNKNOWN, "service_state_unknown")])
def test_create_rejects_running_or_unknown_service(tmp_path: Path, state: backup.ServiceState, code: str):
    root = _install(tmp_path)
    target = tmp_path / "backups" / "snapshot"
    target.parent.mkdir()
    with pytest.raises(backup.BackupError) as raised:
        backup.create_snapshot(root, target, protection_mode="protected_volume", get_service_state=lambda _: state)
    assert raised.value.code == code
    assert not target.exists()


def test_windows_marker_pid_alive_is_running_not_unknown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    marker = tmp_path / "service_state.json"
    marker.write_text(
        json.dumps({"pid": os.getpid(), "installation_root": str(tmp_path.resolve())}),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        backup,
        "paths_for_installation",
        lambda _installation: SimpleNamespace(service_state=lambda: marker),
    )
    monkeypatch.setattr(backup, "os", SimpleNamespace(name="nt", getpid=os.getpid))
    monkeypatch.setattr(backup, "_pid_is_alive", lambda pid: True if pid == os.getpid() else None)

    assert backup.service_state(tmp_path) is backup.ServiceState.RUNNING


def test_windows_stale_marker_falls_through_to_offline_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    marker = tmp_path / "service_state.json"
    marker.write_text(
        json.dumps({"pid": 1, "installation_root": str(tmp_path.resolve())}),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        backup,
        "paths_for_installation",
        lambda _installation: SimpleNamespace(service_state=lambda: marker),
    )
    monkeypatch.setattr(backup, "os", SimpleNamespace(name="nt", getpid=os.getpid))
    monkeypatch.setattr(backup, "_pid_is_alive", lambda _pid: False)

    class FakeCompleted:
        returncode = 0
        stdout = "[]"
        stderr = ""

    monkeypatch.setattr(backup.subprocess, "run", lambda *args, **kwargs: FakeCompleted())
    assert backup.service_state(tmp_path) is backup.ServiceState.OFFLINE


def test_linux_service_scan_ignores_backup_process_itself(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    current = SimpleNamespace(
        pid=os.getpid(),
        info={"name": "python", "cmdline": ["python", "main.py", "backup-state", "create"]},
    )
    fake_psutil = SimpleNamespace(
        process_iter=lambda _attrs: [current],
        AccessDenied=RuntimeError,
        NoSuchProcess=RuntimeError,
        Error=RuntimeError,
    )
    monkeypatch.setattr(
        backup,
        "paths_for_installation",
        lambda _installation: SimpleNamespace(service_state=lambda: tmp_path / "missing-marker"),
    )
    monkeypatch.setattr(backup, "os", SimpleNamespace(name="posix", getpid=os.getpid))
    monkeypatch.setitem(sys.modules, "psutil", fake_psutil)

    assert backup.service_state(tmp_path) is backup.ServiceState.OFFLINE


def test_linux_service_scan_keeps_other_relative_main_process_fail_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    other = SimpleNamespace(
        pid=os.getpid() + 1,
        info={"name": "python", "cmdline": ["python", "main.py"]},
    )
    fake_psutil = SimpleNamespace(
        process_iter=lambda _attrs: [other],
        AccessDenied=RuntimeError,
        NoSuchProcess=RuntimeError,
        Error=RuntimeError,
    )
    monkeypatch.setattr(
        backup,
        "paths_for_installation",
        lambda _installation: SimpleNamespace(service_state=lambda: tmp_path / "missing-marker"),
    )
    monkeypatch.setattr(backup, "os", SimpleNamespace(name="posix", getpid=os.getpid))
    monkeypatch.setitem(sys.modules, "psutil", fake_psutil)

    assert backup.service_state(tmp_path) is backup.ServiceState.UNKNOWN


def test_missing_required_root_and_optional_files(tmp_path: Path):
    root = _install(tmp_path)
    (root / "data").rename(root / "missing-data")
    target = tmp_path / "backups" / "snapshot"
    target.parent.mkdir(parents=True)
    with pytest.raises(backup.BackupError) as raised:
        backup.create_snapshot(root, target, protection_mode="protected_volume", get_service_state=_offline)
    assert raised.value.code == "missing_required_root"

    root = _install(tmp_path / "optional")
    target = _create(root, tmp_path / "optional")
    manifest = json.loads((target / backup.MANIFEST_NAME).read_text(encoding="utf-8"))
    assert "secrets.local.yaml" in manifest["optional_missing_files"]
    assert "config.local.yaml" in manifest["optional_missing_files"]
    assert backup.verify_snapshot(target)["ok"]


@pytest.mark.parametrize("version", [1, 2])
def test_versioned_inventory_verifies_and_restores(tmp_path: Path, version):
    root = _install(tmp_path)
    target = _create(root, tmp_path)
    manifest_path = target / backup.MANIFEST_NAME
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["private_roots_version"] = version
    manifest["included_roots"] = backup._manifest_root_entries(backup._PROTECTION_ROOTS_BY_VERSION[version])
    manifest["optional_missing_files"] = ["secrets.local.yaml"] + (["config.local.yaml"] if version == 2 else [])
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    _rewrite_manifest_checksum(target)
    assert backup.verify_snapshot(target)["ok"]
    recovery = tmp_path / "recovery"
    backup.restore_snapshot(root, target, recovery, startup_check=False)
    assert (recovery / "config.yaml").read_bytes() == (root / "config.yaml").read_bytes()


def test_verify_rejects_incorrect_config_local_presence(tmp_path: Path):
    root = _install(tmp_path)
    _write(root / "config.local.yaml", "local: true")
    target = _create(root, tmp_path)
    manifest_path = target / backup.MANIFEST_NAME
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["optional_missing_files"].append("config.local.yaml")
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    _rewrite_manifest_checksum(target)
    assert not backup.verify_snapshot(target)["ok"]


def test_coverage_detects_missing_source_path_despite_valid_manifest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys):
    root = _install(tmp_path)
    _write(root / "data/inbox/original.jpg", "abc")
    target = _create(root, tmp_path)
    monkeypatch.chdir(root)
    monkeypatch.delenv("PRESENCEKIT_CONFIG_PATH", raising=False)
    monkeypatch.setattr(backup, "service_state", _offline)

    assert backup.main(["coverage", str(target)]) == 0
    complete = json.loads(capsys.readouterr().out)
    assert complete["roots"]["data"]["source_files"] == 3
    assert complete["excluded"]["data/logs"]["files"] == 1
    original = root / "data/inbox/original.jpg"
    moved = root / "data/another-directory" / original.name
    moved.parent.mkdir()
    original.rename(moved)
    assert backup.verify_snapshot(target)["ok"]
    assert backup.main(["coverage", str(target)]) == 1
    incomplete = json.loads(capsys.readouterr().out)
    assert incomplete["roots"]["data"]["matched_files"] == 2
    assert incomplete["roots"]["data"]["source_files"] == incomplete["roots"]["data"]["manifest_files"]
    assert str(moved) not in json.dumps(incomplete)


@pytest.mark.parametrize("relative", ["inside", "data/inside", "userdata/inside"])
def test_output_cannot_be_inside_installation_or_protected_roots(tmp_path: Path, relative: str):
    root = _install(tmp_path)
    with pytest.raises(backup.BackupError) as raised:
        backup.create_snapshot(root, root / relative, protection_mode="protected_volume", get_service_state=_offline)
    assert raised.value.code == "output_inside_installation"


def test_verify_detects_file_and_manifest_tampering(tmp_path: Path):
    root = _install(tmp_path)
    target = _create(root, tmp_path)
    (target / "userdata" / "characters" / "cards" / "private.json").write_text("changed", encoding="utf-8")
    assert backup.verify_snapshot(target)["errors"][0]["code"] in {"size_mismatch", "hash_mismatch"}

    target = _create(root, tmp_path / "second")
    manifest_path = target / backup.MANIFEST_NAME
    manifest_path.write_text(manifest_path.read_text(encoding="utf-8").replace("v1.2.3", "v9.9.9"), encoding="utf-8")
    assert backup.verify_snapshot(target)["errors"][0]["code"] == "hash_mismatch"


def test_verify_rejects_path_traversal_and_extra_file(tmp_path: Path):
    root = _install(tmp_path)
    target = _create(root, tmp_path)
    manifest_path = target / backup.MANIFEST_NAME
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"][0]["path"] = "../outside"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    _rewrite_manifest_checksum(target)
    assert backup.verify_snapshot(target)["errors"][0]["code"] == "unsafe_path"

    target = _create(root, tmp_path / "second")
    _write(target / "unexpected.txt", "extra")
    assert backup.verify_snapshot(target)["errors"][0]["code"] == "manifest_invalid"


def test_create_rejects_reparse_points_in_protected_roots(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    root = _install(tmp_path)
    target = tmp_path / "backups" / "snapshot"
    target.parent.mkdir(parents=True)
    original = backup._is_reparse_point
    monkeypatch.setattr(backup, "_is_reparse_point", lambda path: path.name == "private.json" or original(path))
    with pytest.raises(backup.BackupError) as raised:
        backup.create_snapshot(root, target, protection_mode="protected_volume", get_service_state=_offline)
    assert raised.value.code == "unsafe_link"


def test_unclassified_root_and_copy_failure_do_not_publish_snapshot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    root = _install(tmp_path)
    target = tmp_path / "backups" / "snapshot"
    target.parent.mkdir(parents=True)
    monkeypatch.setattr(backup, "UNCLASSIFIED_PRIVATE_ROOTS", ("future_private_root",))
    with pytest.raises(backup.BackupError) as raised:
        backup.create_snapshot(root, target, protection_mode="protected_volume", get_service_state=_offline)
    assert raised.value.code == "unclassified_private_root"
    monkeypatch.setattr(backup, "UNCLASSIFIED_PRIVATE_ROOTS", ())
    def broken_copy(*_args, **_kwargs):
        raise OSError("copy failed")
    monkeypatch.setattr(backup.shutil, "copy2", broken_copy)
    with pytest.raises(OSError):
        backup.create_snapshot(root, target, protection_mode="protected_volume", get_service_state=_offline)
    assert not target.exists()
    assert not list(target.parent.glob(".snapshot.tmp-*"))


def test_create_runs_internal_verify_and_requires_explicit_protected_volume(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    root = _install(tmp_path)
    target = tmp_path / "backups" / "snapshot"
    target.parent.mkdir(parents=True)
    with pytest.raises(backup.BackupError) as raised:
        backup.create_snapshot(root, target, protection_mode="", get_service_state=_offline)
    assert raised.value.code == "encryption_required"

    called = False
    original = backup.verify_snapshot
    def checked(path: Path):
        nonlocal called
        called = True
        return original(path)
    monkeypatch.setattr(backup, "verify_snapshot", checked)
    backup.create_snapshot(root, target, protection_mode="protected_volume", get_service_state=_offline)
    assert called is True


def test_modified_default_and_example_names_are_not_silently_public(tmp_path):
    """Publicity follows packaged bytes, never names such as default/example."""
    root = _install(tmp_path)
    _write(root / "characters/default.json", '{"private":true}')
    _write(root / "characters/default_author_notes.json", '["private note"]')
    _write(root / "content/characters/default/traits.yaml", 'private: true')
    _write(root / "content/characters/role/knowledge/private.example.md", 'private')
    _write(root / "characters/dream_postcards/templates/custom.md", 'synthetic template')
    snapshot = _create(root, tmp_path)
    paths = {row['path'] for row in json.loads((snapshot / backup.MANIFEST_NAME).read_text())["files"]}
    assert {"characters/default.json", "characters/default_author_notes.json", "content/characters/default/traits.yaml",
            "content/characters/role/knowledge/private.example.md", "characters/dream_postcards/templates/custom.md"} <= paths


def test_authored_registry_paths_are_covered_by_real_inventory(tmp_path, monkeypatch):
    """Exercise every authored DataPaths entry; a new unprotected root fails here."""
    import inspect
    from core.data_registry import REGISTRY
    from core.data_paths import DataPaths
    root = _install(tmp_path)
    monkeypatch.chdir(root)
    _write(root / "content/jailbreak_presets/legacy.json", '{}')
    paths = DataPaths(mode="production", project_root=root)
    inputs = set()
    arguments = {"char_id": "role_fixture", "script_id": "script_fixture", "world_id": "world_fixture",
                 "preset_id": "preset_fixture", "pack_name": "pack_fixture", "filename": "card_fixture.json",
                 "stem": "lore_fixture", "name": "fixture", "user_id": "owner_fixture"}
    for name, meta in REGISTRY.items():
        if meta.durability != "authored":
            continue
        method = getattr(paths, name)
        kwargs = {key: arguments[key] for key in inspect.signature(method).parameters if key in arguments}
        result = method(**kwargs)
        for value in result if isinstance(result, tuple) else (result,):
            if value is None:
                continue
            path = Path(value).absolute()
            if path.is_relative_to(root / "bundled"):
                continue
            if not path.suffix:
                path = path / "inventory_fixture.md"
            _write(path, "fixture")
            inputs.add(path.relative_to(root).as_posix())
    target = _create(root, tmp_path)
    manifest = json.loads((target / backup.MANIFEST_NAME).read_text())
    assert inputs <= {row["path"] for row in manifest["files"]}


@pytest.mark.parametrize("limit", ["MAX_RESTORE_BYTES", "MAX_RESTORE_FILES"])
def test_create_refuses_unrestorable_capacity_before_copy(tmp_path, monkeypatch, limit):
    root = _install(tmp_path)
    monkeypatch.setattr(backup, limit, 1)
    with pytest.raises(backup.BackupError) as exc:
        _create(root, tmp_path)
    assert exc.value.code == "archive_limit_exceeded"
    assert not (tmp_path / "backups/snapshot").exists()


def test_real_directory_link_in_legacy_parent_is_refused(tmp_path):
    """A parent junction must not redirect a selected legacy subtree outside the install."""
    import subprocess
    root = _install(tmp_path)
    external = tmp_path / "outside"
    _write(external / "stickers/private.png", "synthetic")
    link = root / "assets"
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(external)], check=True, capture_output=True)
    else:
        link.symlink_to(external, target_is_directory=True)
    try:
        with pytest.raises(backup.BackupError) as exc:
            _create(root, tmp_path)
        assert exc.value.code == "unsafe_link"
        assert (external / "stickers/private.png").read_text() == "synthetic"
    finally:
        if os.name == "nt":
            link.rmdir()
        else:
            link.unlink()


@pytest.mark.parametrize("command", ["create", "coverage"])
def test_cli_external_effective_config_is_not_silently_certified(tmp_path, monkeypatch, capsys, command):
    """A fixed-root snapshot cannot certify an environment-selected external config."""
    root = _install(tmp_path)
    external = _write(tmp_path / "external/config.yaml", "private: synthetic")
    snapshot = _create(root, tmp_path)
    monkeypatch.chdir(root)
    monkeypatch.setenv("PRESENCEKIT_CONFIG_PATH", str(external))
    monkeypatch.setattr(backup, "service_state", _offline)
    # The source liveness probe is already covered; only isolate that OS boundary.
    original = backup.create_snapshot
    monkeypatch.setattr(backup, "create_snapshot", lambda *args, **kwargs: original(*args, **kwargs, get_service_state=_offline))
    target = tmp_path / "external-snapshot"
    args = ["--json", "create", "--output", str(target), "--protection-mode", "protected_volume"] if command == "create" else ["--json", "coverage", str(snapshot)]
    assert backup.main(args) == 1
    output = capsys.readouterr().out
    assert json.loads(output)["error"]["code"] == "effective_config_unprotected"
    assert str(external) not in output and "private: synthetic" not in output
    assert not target.exists()
