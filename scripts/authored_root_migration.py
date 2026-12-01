"""Controlled offline installation migration, using a verified recovery rehearsal.

Copies only planned authored assets. Original legacy files and the inventory
snapshot remain intact. Run with every installation writer stopped.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import backup_state as backup
from core.safe_write import safe_write_json
from scripts import authored_root_migration_dry_run as offline

def _journal(root: Path) -> Path:
    from core.sandbox import paths_for_installation
    path = paths_for_installation(root).authored_migration_journal()
    backup._assert_no_links(path)
    return path


def _hash(path: Path) -> str:
    return backup._sha256(path)


def _path(root: Path, name: str) -> Path:
    relative = backup._safe_relative(PurePosixPath(name))
    backup._restore_safe_path(relative, root)
    result = root / relative
    backup._assert_no_links(result)
    return result


def _offline(root: Path) -> None:
    backup._assert_no_links(root)
    if backup.service_state(root) != backup.ServiceState.OFFLINE:
        raise backup.BackupError("service_not_offline", "所有安装写入者必须停止。")


def _save(root: Path, payload: dict) -> None:
    path = _journal(root)
    if not safe_write_json(path, payload, keep_bak=False):
        raise backup.BackupError("migration_journal_failed", "无法持久化迁移状态。")


def prepare(root: Path, snapshot: Path, restored: Path, approved_repairs: dict[str, str]) -> dict:
    """Admit exactly one backed-up source generation and reviewed replacement hashes."""
    root, snapshot, restored = root.resolve(), snapshot.resolve(), restored.resolve()
    _offline(root)
    if root == restored or root.is_relative_to(snapshot) or snapshot.is_relative_to(root):
        raise backup.BackupError("unsafe_path", "安装、独立备份及恢复副本必须分离。")
    if not backup.verify_snapshot(snapshot)["ok"] or not backup.snapshot_coverage(root, snapshot)["ok"]:
        raise backup.BackupError("backup_verify_failed", "当前安装与备份不一致；重新备份。")
    report = json.loads((restored / ".presencekit-recovery/recovery-report.json").read_text(encoding="utf-8"))
    if report.get("startup_check") != "ok" or report.get("file_read_only") != "enforced" or report.get("outbound_attempts_blocked") != 0:
        raise backup.BackupError("isolated_restore_required", "恢复副本尚未完整通过只读无外发验证。")
    plan = offline.migration_plan(restored)
    manifest = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
    selected = {str(backup._relative_to_installation(restored, p)) for p, _ in backup._selected_files(restored)[0]}
    if selected != {item["path"] for item in manifest["files"]}:
        raise backup.BackupError("unapproved_recovery_change", "恢复副本的保护文件集合已改变。")
    repairs = []
    seen = set()
    for item in manifest["files"]:
        name = item["path"]
        actual = _hash(_path(restored, name))
        if actual == item["sha256"]:
            continue
        if not name.startswith("userdata/") or approved_repairs.get(name) != actual:
            raise backup.BackupError("unapproved_recovery_change", "恢复副本与原备份存在未批准差异。")
        repairs.append({"target": name, "before": item["sha256"], "after": actual})
        seen.add(name)
    if seen != set(approved_repairs):
        raise backup.BackupError("repair_plan_mismatch", "修复审批与实际差异不一致。")
    from core.recovery_validation import validate_restored_initialization
    validate_restored_initialization(restored, live_root=root)
    return {"schema": "presencekit.authored-installation.v1", "backup_id": manifest["backup_id"],
            "snapshot": str(snapshot), "restored": str(restored), "plan": plan, "repairs": repairs,
            "config_sha256": _hash(root / "config.yaml"), "state": "prepared"}


def apply(root: Path, payload: dict) -> dict:
    root = root.resolve()
    _offline(root)
    journal = _journal(root)
    fresh = not journal.exists()
    if journal.exists():
        current = json.loads(journal.read_text(encoding="utf-8"))
        if {k: v for k, v in current.items() if k != "state"} != {k: v for k, v in payload.items() if k != "state"}:
            if current["state"] != "rolled_back":
                raise backup.BackupError("migration_plan_changed", "安装迁移日志与计划不一致。")
            if any(_path(root, i["target"]).exists() for i in current["plan"]["operations"]) or any(_hash(_path(root, i["target"])) != i["before"] for i in current["repairs"]):
                raise backup.BackupError("migration_conflict", "先前回滚后的输出已改变。")
            fresh = True
    if fresh:
        checked = prepare(root, Path(payload["snapshot"]), Path(payload["restored"]), {r["target"]: r["after"] for r in payload["repairs"]})
        if checked != payload:
            raise backup.BackupError("migration_plan_changed", "迁移源或恢复证据发生变化。")
        for item in payload["plan"]["operations"] + payload["repairs"]:
            target = _path(root, item["target"])
            if target.with_name(target.name + ".migration-tmp").exists():
                raise backup.BackupError("migration_conflict", "未拥有的暂存路径已存在。")
    if _hash(root / "config.yaml") != payload["config_sha256"]:
        raise backup.BackupError("source_changed", "安装配置已改变。")
    payload = dict(payload, state="applying")
    _save(root, payload)
    restored = Path(payload["restored"])
    for repair in payload["repairs"]:
        target = _path(root, repair["target"])
        if _hash(target) not in {repair["before"], repair["after"]}:
            raise backup.BackupError("source_changed", "修复目标已改变。")
        source = _path(restored, repair["target"])
        if _hash(source) != repair["after"]:
            raise backup.BackupError("source_changed", "修复输入已改变。")
        if _hash(target) != repair["after"]:
            temporary = target.with_name(target.name + ".migration-tmp")
            if temporary.exists():
                temporary.unlink()  # Exclusive name was checked before the durable intent.
            shutil.copy2(source, temporary)
            if _hash(temporary) != repair["after"]:
                raise backup.BackupError("source_changed", "修复复制校验失败。")
            _offline(root)
            temporary.replace(target)
    for item in payload["plan"]["operations"]:
        source, target = _path(root, item["source"]), _path(root, item["target"])
        if not item["target"].startswith("userdata/") or offline._operation_hash(source, item["package"]) != item["sha256"]:
            raise backup.BackupError("source_changed", "迁移输入不符。")
        if target.exists():
            if offline._operation_hash(target, item["package"]) != item["sha256"]:
                raise backup.BackupError("migration_conflict", "目标已有不同内容。")
            continue
        temporary = target.with_name(target.name + ".migration-tmp")
        backup._assert_no_links(temporary)
        if temporary.is_dir():
            shutil.rmtree(temporary)
        elif temporary.exists():
            temporary.unlink()  # Owned by this journal, including interrupted copies.
        target.parent.mkdir(parents=True, exist_ok=True)
        if item["package"]:
            shutil.copytree(source, temporary)
        else:
            shutil.copy2(source, temporary)
        if offline._operation_hash(temporary, item["package"]) != item["sha256"] or offline._operation_hash(source, item["package"]) != item["sha256"]:
            raise backup.BackupError("source_changed", "复制校验失败。")
        _offline(root)
        temporary.rename(target)
    payload["state"] = "applied"
    _save(root, payload)
    return {"ok": True, "copied": len(payload["plan"]["operations"]), "repaired": len(payload["repairs"]), "installation_complete": False}


def complete(root: Path) -> dict:
    """Record completion only after the actual installed readers initialize safely."""
    root = root.resolve()
    _offline(root)
    payload = json.loads(_journal(root).read_text(encoding="utf-8"))
    if payload["state"] not in {"applied", "complete"}:
        raise backup.BackupError("migration_incomplete", "迁移尚未成功。")
    if _hash(root / "config.yaml") != payload["config_sha256"]:
        raise backup.BackupError("source_changed", "安装配置已改变。")
    for item in payload["repairs"]:
        if _hash(_path(root, item["target"])) != item["after"]:
            raise backup.BackupError("migration_conflict", "修复输出已改变。")
    for item in payload["plan"]["operations"]:
        if offline._operation_hash(_path(root, item["target"]), item["package"]) != item["sha256"]:
            raise backup.BackupError("migration_conflict", "输出已改变，拒绝完成标记。")
    from core.recovery_validation import validate_restored_initialization
    validation = validate_restored_initialization(root, live_root=Path(payload["snapshot"]))
    payload["state"] = "complete"
    _save(root, payload)
    return {"ok": True, "installation_complete": True, "validation": validation}


def rollback(root: Path) -> dict:
    root = root.resolve()
    _offline(root)
    payload = json.loads(_journal(root).read_text(encoding="utf-8"))
    # Preflight every target before removing or replacing any output.
    for item in payload["plan"]["operations"]:
        target = _path(root, item["target"])
        if target.exists() and offline._operation_hash(target, item["package"]) != item["sha256"]:
            raise backup.BackupError("migration_conflict", "迁移输出有后续修改；拒绝回滚。")
    for item in payload["repairs"]:
        if _hash(_path(root, item["target"])) not in {item["before"], item["after"]} or _hash(_path(Path(payload["snapshot"]), item["target"])) != item["before"]:
            raise backup.BackupError("migration_conflict", "修复输出或备份已改变。")
    for item in payload["plan"]["operations"]:
        target = _path(root, item["target"])
        if target.is_dir():
            shutil.rmtree(target)
        elif target.exists():
            target.unlink()
    for item in payload["repairs"]:
        shutil.copy2(_path(Path(payload["snapshot"]), item["target"]), _path(root, item["target"]))
    payload["state"] = "rolled_back"
    _save(root, payload)
    return {"ok": True, "state": "rolled_back"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "apply", "complete", "rollback", "status"))
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--snapshot", type=Path)
    parser.add_argument("--restored", type=Path)
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--approved-repairs", type=Path, help="Private JSON mapping of exact relative paths to approved replacement hashes")
    args = parser.parse_args()
    try:
        if args.action == "prepare":
            if not args.snapshot or not args.restored or not args.plan:
                parser.error("prepare requires --snapshot, --restored and --plan")
            repairs = json.loads(args.approved_repairs.read_text(encoding="utf-8")) if args.approved_repairs else {}
            payload = prepare(args.root, args.snapshot, args.restored, repairs)
            args.plan.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
            result = {"ok": True, "state": "prepared", "operations": len(payload["plan"]["operations"]), "repairs": len(payload["repairs"])}
        elif args.action == "apply":
            result = apply(args.root, json.loads(args.plan.read_text(encoding="utf-8")))
        elif args.action == "status":
            state = json.loads(_journal(args.root.resolve()).read_text(encoding="utf-8"))
            result = {"ok": True, "state": state["state"], "backup_id": state["backup_id"]}
        else:
            result = {"complete": complete, "rollback": rollback}[args.action](args.root)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except backup.BackupError as exc:
        print(json.dumps({"ok": False, "code": exc.code}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
