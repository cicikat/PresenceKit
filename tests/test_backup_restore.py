from __future__ import annotations

import json
import sqlite3
import shutil
from pathlib import Path

import pytest

from core import backup_state as backup
from core.no_outbound import OutboundAttempted, recovery_no_outbound
from tests.test_conversation_recovery import seeded


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _snapshot(tmp_path: Path) -> tuple[Path, Path]:
    install = tmp_path / "install"
    _write(install / "VERSION", "v1.0.0")
    _write(install / "config.yaml", "character:\n  default: default\n")
    _write(install / "data" / "layout_version.json", json.dumps({"product_baseline":"v1","data_layout_schema_version":1,"first_initialized_version":"v1.0.0"}))
    _write(install / "data" / "runtime" / "memory" / "c" / "u" / "history.json", "[]")
    _write(install / "userdata" / "characters" / "cards" / "x.json", "{}")
    backup_dir = tmp_path / "backups" / "snapshot"
    backup_dir.parent.mkdir()
    backup.create_snapshot(install, backup_dir, protection_mode="protected_volume", get_service_state=lambda _: backup.ServiceState.OFFLINE)
    return install, backup_dir


@pytest.mark.parametrize("active", ["fixture_ascii", "角色测试", "Cafe\u0301"])
def test_unicode_character_full_recovery_preserves_all_scopes(tmp_path, active):
    """Registered Unicode cards must survive full read-only startup, even inactive."""
    import yaml
    from contextlib import closing
    from core.sandbox import paths_for_installation
    install = tmp_path / "unicode-install"
    _write(install / "config.yaml", yaml.safe_dump({
        "character": {"default": active},
        "admin": {"secret_key": "synthetic-recovery-secret", "token": "synthetic-token"},
    }, allow_unicode=True))
    _write(install / "data/layout_version.json", json.dumps({"data_layout_schema_version": 1}))
    selection = {"active_character": active, "by_character": {}}
    for cid in ("fixture_ascii", "角色测试", "Cafe\u0301"):
        _write(install / f"userdata/characters/cards/{cid}.json", json.dumps({"name": cid, "world_book": []}))
        selection["by_character"][cid] = {"enabled_lorebooks": [], "enabled_jailbreaks": []}
        _write(install / f"data/runtime/memory/{cid}/fixture_owner/history.json", json.dumps([{"role": "user", "content": cid}]))
        dbpath = install / f"data/runtime/memory/{cid}/fixture_owner/evidence.sqlite3"
        with closing(sqlite3.connect(dbpath)) as db:
            db.execute("CREATE TABLE identity(character_id TEXT)")
            db.execute("INSERT INTO identity VALUES (?)", (cid,))
            db.commit()
    _write(install / "data/runtime/active_prompt_assets.json", json.dumps(selection, ensure_ascii=False))
    shutil.copytree(Path(__file__).resolve().parents[1] / "bundled", install / "bundled")
    snapshot = tmp_path / "unicode-snapshot"
    backup.create_snapshot(install, snapshot, protection_mode="protected_volume")
    assert backup.verify_snapshot(snapshot)["ok"]
    assert backup.snapshot_coverage(install, snapshot)["ok"]
    target = tmp_path / "unicode-restored"
    backup.restore_snapshot(install, snapshot, target)
    report = json.loads((target / ".presencekit-recovery/recovery-report.json").read_text())
    assert report["startup_check"] == "ok"
    assert report["file_read_only"] == "enforced"
    assert report["outbound_attempts_blocked"] == 0
    assert report["sqlite_databases_checked"] == 3
    paths = paths_for_installation(target)
    assert set(paths._memory_character_ids()) == {"fixture_ascii", "角色测试", "Cafe\u0301"}
    for cid in ("fixture_ascii", "角色测试", "Cafe\u0301"):
        path = paths.user_memory_root("fixture_owner", char_id=cid)
        assert json.loads((path / "history.json").read_text()) == [{"role": "user", "content": cid}]
        with closing(sqlite3.connect((path / "evidence.sqlite3").as_uri() + "?mode=ro", uri=True)) as db:
            assert db.execute("SELECT character_id FROM identity").fetchall() == [(cid,)]
    for record in json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))["files"]:
        assert backup._sha256(target / record["path"]) == record["sha256"]


def test_snapshot_refuses_unicode_equivalent_character_directories(tmp_path):
    """Different filenames must not conceal equivalent directory identity collisions."""
    install, _ = _snapshot(tmp_path)
    _write(install / "data/runtime/memory/Café/fixture_owner/history.json", "[]")
    _write(install / "data/runtime/memory/Cafe\u0301/fixture_owner/profile.json", "{}")
    target = tmp_path / "ambiguous-snapshot"
    with pytest.raises(backup.BackupError) as exc:
        backup.create_snapshot(install, target, protection_mode="protected_volume")
    assert exc.value.code == "path_collision"
    assert not target.exists()


def test_restore_round_trip_to_missing_and_empty_targets(tmp_path: Path):
    install, snapshot = _snapshot(tmp_path)
    target = tmp_path / "restored"
    result = backup.restore_snapshot(install, snapshot, target, startup_check=False)
    assert result["ok"] and (target / "config.yaml").is_file()
    assert (target / ".presencekit-recovery" / "recovery-report.json").is_file()

    empty = tmp_path / "empty"
    empty.mkdir()
    assert backup.restore_snapshot(install, snapshot, empty, startup_check=False)["ok"]


@pytest.mark.parametrize("target_kind, code", [("nonempty", "target_not_empty"), ("live", "target_is_live_path"), ("data", "target_is_live_path"), ("inside_snapshot", "target_is_live_path")])
def test_restore_rejects_unsafe_targets(tmp_path: Path, target_kind: str, code: str):
    install, snapshot = _snapshot(tmp_path)
    target = {"nonempty": tmp_path / "occupied", "live": install, "data": install / "data", "inside_snapshot": snapshot / "child"}[target_kind]
    if target_kind == "nonempty":
        target.mkdir(); _write(target / "x", "x")
    with pytest.raises(backup.BackupError) as raised:
        backup.restore_snapshot(install, snapshot, target, startup_check=False)
    assert raised.value.code == code


def test_restore_rejects_tampering_collision_and_limits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    install, snapshot = _snapshot(tmp_path)
    _write(snapshot / "unexpected", "x")
    with pytest.raises(backup.BackupError) as raised:
        backup.restore_snapshot(install, snapshot, tmp_path / "out", startup_check=False)
    assert raised.value.code == "backup_verify_failed"

    install, snapshot = _snapshot(tmp_path / "second")
    monkeypatch.setattr(backup, "MAX_RESTORE_FILES", 1)
    with pytest.raises(backup.BackupError) as raised:
        backup.restore_snapshot(install, snapshot, tmp_path / "second" / "out", startup_check=False)
    assert raised.value.code == "archive_limit_exceeded"


@pytest.mark.asyncio
async def test_no_outbound_guard_blocks_real_boundary_calls():
    from core.llm_client import chat
    from core.mcp_client import init_mcp_servers
    from core.hardware.buttplug_client import ensure_connected
    from core.qq_adapter import connect_and_listen
    from channels.registry import broadcast
    from core.scheduler.loop import start
    from core.tools.weather import get_weather
    from core.tools.web_search import search
    with recovery_no_outbound() as guard:
        for call in (chat([]), get_weather("x"), search("x"), init_mcp_servers(), ensure_connected(), connect_and_listen(), broadcast("x", "u")):
            with pytest.raises(OutboundAttempted):
                await call
        with pytest.raises(OutboundAttempted):
            start()
    assert guard.attempts == ["llm", "weather", "web_search", "mcp_init", "hardware_gateway", "qq_connect", "channel_fanout", "scheduler_start"]


@pytest.mark.parametrize("corrupt", [False, True])
def test_restore_checks_real_sqlite_and_retains_source_bytes(tmp_path, corrupt):
    """Byte-valid snapshots containing corrupt databases must not be published."""
    install, _ = _snapshot(tmp_path)
    path = install / "data/runtime/memory/role/owner/event_store.sqlite3"
    path.parent.mkdir(parents=True)
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE events(id TEXT PRIMARY KEY, turn_id TEXT)")
        db.execute("INSERT INTO events VALUES ('event-1', 'turn-1')")
    if corrupt:
        path.write_bytes(b"not a database")
    snapshot = tmp_path / "sqlite-snapshot"
    backup.create_snapshot(install, snapshot, protection_mode="protected_volume", get_service_state=lambda _: backup.ServiceState.OFFLINE)
    target = tmp_path / "restored"
    before = path.read_bytes()
    if corrupt:
        with pytest.raises(backup.BackupError) as raised:
            backup.restore_snapshot(install, snapshot, target, startup_check=False)
        assert raised.value.code == "sqlite_integrity_failed"
        assert not target.exists()
    else:
        backup.restore_snapshot(install, snapshot, target, startup_check=False)
        report = json.loads((target / ".presencekit-recovery/recovery-report.json").read_text())
        assert report["sqlite_databases_checked"] == 1
        assert report["overall_status"] == "bytes_and_structure_only"
        with sqlite3.connect(target / path.relative_to(install)) as db:
            assert db.execute("SELECT * FROM events").fetchall() == [("event-1", "turn-1")]
    assert path.read_bytes() == before


@pytest.mark.parametrize("normalizing_lore", [False, True])
def test_startup_worker_ignores_live_config_and_does_not_write(tmp_path, monkeypatch, normalizing_lore):
    """Fresh defaults use the isolated config even with an inherited absolute override."""
    install, _ = _snapshot(tmp_path)
    _write(install / "config.yaml", "character:\n  default: default\nadmin:\n  secret_key: synthetic-recovery-secret\n  token: synthetic-recovery-token\n")
    (install / "userdata/characters/cards/x.json").unlink()
    # Same-version bundled public assets are dependencies, never live private files.
    source = Path(__file__).resolve().parents[1]
    shutil.copytree(source / "bundled", install / "bundled")
    _write(install / "data/runtime/active_prompt_assets.json", '{"active_character":"default","enabled_lorebooks":[],"enabled_jailbreaks":[]}')
    if normalizing_lore:
        _write(install / "userdata/characters/reality/lorebooks/base.yaml", "entries:\n- keywords: [trigger]\n  content: synthetic content\n  enabled: true\n")
        _write(install / "data/runtime/active_prompt_assets.json", '{"active_character":"default","enabled_lorebooks":["base"],"enabled_jailbreaks":[]}')
    snapshot = tmp_path / "startup-snapshot"
    backup.create_snapshot(install, snapshot, protection_mode="protected_volume", get_service_state=lambda _: backup.ServiceState.OFFLINE)
    monkeypatch.setenv("PRESENCEKIT_CONFIG_PATH", str(tmp_path / "never-read-live-config.yaml"))
    target = tmp_path / "restored"
    if normalizing_lore:
        with pytest.raises(backup.BackupError) as exc:
            backup.restore_snapshot(install, snapshot, target)
        assert exc.value.code == "validation_write_attempted"
        assert not target.exists()
        assert backup.verify_snapshot(snapshot)["ok"]
        return
    try:
        backup.restore_snapshot(install, snapshot, target)
    except backup.BackupError as exc:
        pytest.fail(exc.code)
    report = json.loads((target / ".presencekit-recovery/recovery-report.json").read_text())
    assert report["startup_check"] == "ok"
    assert report["file_read_only"] == "enforced"
    assert report["outbound_attempts_blocked"] == 0
    for record in json.loads((snapshot / "manifest.json").read_text())["files"]:
        assert backup._sha256(target / record["path"]) == record["sha256"]


@pytest.fixture
def backup_install(sandbox, tmp_path):
    root = tmp_path / "install"
    sandbox._base = root / "data"
    sandbox._project_root = root
    _write(root / "config.yaml", "character:\n  default: character_fixture\n")
    _write(sandbox.layout_version(), '{"data_layout_schema_version":1}')
    return root


@pytest.fixture
def backup_conversation(backup_install, seeded):
    return backup_install, seeded


@pytest.mark.asyncio
async def test_restore_preserves_recovery_fences_and_real_repair(backup_conversation, tmp_path, monkeypatch):
    """Recovery archive, event ledger and later history remain consistent after restore."""
    from core import conversation_control as control, conversation_recovery as recovery
    from core.memory import event_store, event_query, short_term, vector_store
    from core.memory.scope import MemoryScope
    from core.mobile_realtime import history
    from core.data_paths import DataPaths
    import core.sandbox as sandbox
    from unittest.mock import AsyncMock
    root, (scope, turn, other, _) = backup_conversation
    # Include a second owner and character in the same protected installation.
    second = MemoryScope.reality_scope("owner_second", "character_second")
    _write(root / "data/inbox/original.wav", "synthetic media")
    assert event_store.append_event(second, event_store.EventRecord(event_id="second:user", turn_id="second", actor="user", kind="user_message", raw_text="second scope", visible_text="second scope", memory_text="second scope", media_refs_json='[{"kind":"audio","filename":"original.wav","path":"data/inbox/original.wav"}]')).ok
    from core import conversation_execution as execution
    from tests.fixtures.session_grants import issue
    grant = issue(monkeypatch, owner=scope.uid, char=scope.character_id, label="mobile_fixture")
    execution.stop_request(scope, label=grant.token_label, request_id="stopped_backup")
    async def forbidden():
        pytest.fail("stopped backup must never run the model")
    stopped = await execution.execute(grant=grant, request_id="stopped_backup", payload={"message": "synthetic stopped input"}, executor=forbidden)
    deleted = await recovery.delete(scope, turn_id=turn, operation_id="delete_backup", label="desktop_fixture")
    await recovery.restore(scope, deletion_id=deleted["deletion_id"], operation_id="restore_backup", expected_revision=deleted["revision"])
    with monkeypatch.context() as failure:
        failure.setattr(recovery, "_write", lambda *args: (_ for _ in ()).throw(OSError("fixture disk failure")))
        pending = await recovery.delete(scope, turn_id=turn, operation_id="delete_again_backup", label="desktop_fixture")
    assert pending["state"] == "repair_pending"
    before = control.snapshot(scope)
    # Offline backup requires all fixture writers/SQLite finalizers to have stopped.
    import gc
    gc.collect()
    snapshot = tmp_path / "snapshot"
    backup.create_snapshot(root, snapshot, protection_mode="protected_volume", get_service_state=lambda _: backup.ServiceState.OFFLINE)
    restored = tmp_path / "restored"
    backup.restore_snapshot(root, snapshot, restored, startup_check=False)
    monkeypatch.chdir(restored)
    monkeypatch.setattr(sandbox, "_instance", DataPaths(mode="production", project_root=restored))
    assert control.snapshot(scope) == before
    assert execution.stopped_turns(scope)[0]["turn_id"] == stopped["turn_id"]
    assert not any(item.get("_turn_id") == stopped["turn_id"] for item in short_term.load(scope.uid, char_id=scope.character_id))
    assert recovery.hidden(scope, turn)
    assert recovery.blocked(scope, "ep_fixture")
    assert event_query.get_event(scope, turn + ":assistant", include_isolated=True)["tombstoned"]
    assert event_query.get_event(second, "second:user")["turn_id"] == "second"
    assert event_query.get_event(second, "second:user")["media_refs"] == [{"kind": "audio", "filename": "original.wav"}]
    assert (restored / "data/inbox/original.wav").read_text() == "synthetic media"
    assert {item["_turn_id"] for item in short_term.load(scope.uid, char_id=scope.character_id)} == {other}
    assert {row["turn_id"] for row in history(scope)["messages"]} == {other}
    assert (await recovery.repair(scope, pending["deletion_id"]))["state"] == "completed"
    # Only the external embedding boundary is simulated; rebuild and SQLite are real.
    monkeypatch.setattr(vector_store, "_configured_dim", lambda: 4)
    monkeypatch.setattr("core.memory.embedding.embed", AsyncMock(return_value=[[0.1, 0.2, 0.3, 0.4]]))
    await vector_store.rebuild(scope.uid, scope.character_id)
    rows = vector_store.query(scope.uid, scope.character_id, [0.1, 0.2, 0.3, 0.4], k=10)
    assert not any(row[0] == "ep_fixture" for row in rows)
    assert recovery.hidden(scope, turn)
    again = await recovery.delete(scope, turn_id=turn, operation_id="delete_again_backup", label="desktop_fixture")
    assert again["deletion_id"] == pending["deletion_id"]


def test_sqlite_wal_committed_rows_survive_isolated_restore(tmp_path):
    """Committed WAL frames are part of the backup consistency family."""
    from contextlib import closing
    install, _ = _snapshot(tmp_path)
    path = install / "data/runtime/wal.sqlite3"
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA wal_autocheckpoint=0")
        db.execute("CREATE TABLE evidence(id TEXT)")
        db.execute("INSERT INTO evidence VALUES ('committed-in-wal')")
        db.commit()
        assert Path(str(path) + "-wal").is_file()
        snapshot = tmp_path / "wal-snapshot"
        backup.create_snapshot(install, snapshot, protection_mode="protected_volume", get_service_state=lambda _: backup.ServiceState.OFFLINE)
        target = tmp_path / "restored"
        backup.restore_snapshot(install, snapshot, target, startup_check=False)
    with closing(sqlite3.connect(target / path.relative_to(install))) as db:
        assert db.execute("SELECT id FROM evidence").fetchall() == [("committed-in-wal",)]


def test_empty_restore_publish_failure_leaves_empty_target(tmp_path, monkeypatch):
    """An interrupted publication must not leave a partial successful-looking install."""
    install, snapshot = _snapshot(tmp_path)
    target = tmp_path / "empty"
    target.mkdir()
    original = Path.rename
    def fail_publish(path, destination):
        if ".restore-tmp-" in path.name:
            raise OSError("synthetic rename failure")
        return original(path, destination)
    monkeypatch.setattr(Path, "rename", fail_publish)
    with pytest.raises(OSError):
        backup.restore_snapshot(install, snapshot, target, startup_check=False)
    assert target.is_dir() and list(target.iterdir()) == []
    assert not list(tmp_path.glob(".empty.restore-tmp-*"))
