"""Read-only, no-outbound initialization checks for a restored instance."""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing, redirect_stdout, redirect_stderr
from io import StringIO
from pathlib import Path
from typing import Any

import yaml

from core.no_outbound import recovery_no_outbound
from core.sandbox import paths_for_installation


class RecoveryValidationError(RuntimeError):
    def __init__(self, code: str, message: str, *, stage: str | None = None):
        super().__init__(message)
        self.code = code
        self.stage = stage


def _validate_json_states(root: Path) -> tuple[int, int]:
    checked = dream_or_stage = 0
    for path in paths_for_installation(root).root_dir().rglob("*.json"):
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RecoveryValidationError("state_validation_failed", "恢复状态 JSON 无法读取。") from exc
        checked += 1
        if "dream" in path.as_posix().lower() or "stage" in path.as_posix().lower():
            dream_or_stage += 1
    return checked, dream_or_stage


def _has_live_absolute_reference(payload: object, live_root: Path) -> bool:
    live = str(live_root.resolve()).lower()
    if isinstance(payload, str):
        return live in payload.lower()
    if isinstance(payload, dict):
        return any(_has_live_absolute_reference(value, live_root) for value in payload.values())
    if isinstance(payload, list):
        return any(_has_live_absolute_reference(value, live_root) for value in payload)
    return False


def validate_sqlite_states(root: Path) -> dict[str, Any]:
    """Check disposable DB families, including WAL; never open the evidence DB."""
    checked = 0
    try:
        with tempfile.TemporaryDirectory(prefix="presencekit-sqlite-check-", dir=root.parent) as scratch:
            for path in paths_for_installation(root).root_dir().rglob("*"):
                if not path.is_file() or path.suffix.lower() not in {".db", ".sqlite", ".sqlite3"}:
                    continue
                with path.open("rb") as stream:
                    if stream.read(16) != b"SQLite format 3\x00":
                        raise RecoveryValidationError("sqlite_integrity_failed", "恢复数据库缺少 SQLite 文件头。")
                family = Path(scratch) / str(checked)
                family.mkdir()
                from core.backup_state import _check_space
                _check_space(family, sum(Path(str(path) + suffix).stat().st_size for suffix in ("", "-wal", "-shm", "-journal") if Path(str(path) + suffix).is_file()))
                for suffix in ("", "-wal", "-shm", "-journal"):
                    source = Path(str(path) + suffix)
                    if source.is_file():
                        shutil.copy2(source, family / ("check.db" + suffix))
                with closing(sqlite3.connect((family / "check.db").as_uri() + "?mode=ro", uri=True)) as db:
                    for pragma in ("quick_check", "integrity_check"):
                        if db.execute("PRAGMA " + pragma).fetchall() != [("ok",)]:
                            raise RecoveryValidationError("sqlite_integrity_failed", "恢复 SQLite 完整性检查失败。")
                    if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
                        raise RecoveryValidationError("sqlite_foreign_key_failed", "恢复 SQLite 关联检查失败。")
                checked += 1
    except (sqlite3.Error, OSError) as exc:
        raise RecoveryValidationError("sqlite_integrity_failed", "恢复 SQLite 无法检查。") from exc
    return {"sqlite_validation": "ok", "sqlite_databases_checked": checked}


def validate_restored_initialization(restored_root: Path, *, live_root: Path) -> dict[str, Any]:
    """Fresh imports bind defaults to the restore, with no inherited credentials."""
    source = Path(__file__).resolve().parents[1]
    env = {key: value for key, value in os.environ.items() if key.upper() in {
        "SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "LANG", "LC_ALL",
    }}
    env.update(PRESENCEKIT_CONFIG_PATH=str(restored_root / "config.yaml"),
               PYTHONPATH=str(source), PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    try:
        # Select the owning validator explicitly. An installation cwd can
        # contain an older core package and otherwise shadows PYTHONPATH/-m.
        result = subprocess.run([sys.executable, "-B", str(source / "core/recovery_validation.py"), str(live_root)],
            cwd=restored_root, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120)
        report = json.loads(result.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        raise RecoveryValidationError("initialization_worker_failed", "隔离恢复校验进程未正常完成。") from exc
    if result.returncode or not report.get("ok"):
        raise RecoveryValidationError(report.get("code", "initialization_worker_failed"), "隔离恢复校验失败；未发布恢复目录。", stage=report.get("stage"))
    return report["validation"]


def _validate_initialization(restored_root: Path, *, live_root: Path) -> dict[str, Any]:
    """Assemble real local dependencies without starting services or writing state."""
    restored_root = restored_root.resolve()
    try:
        config_payload = yaml.safe_load((restored_root / "config.yaml").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise RecoveryValidationError("configuration_invalid", "恢复配置无法解析。") from exc
    if not isinstance(config_payload, dict):
        raise RecoveryValidationError("configuration_invalid", "恢复配置顶层必须是 mapping。")
    if _has_live_absolute_reference(config_payload, live_root):
        raise RecoveryValidationError("configuration_invalid", "恢复配置仍引用当前线上安装路径。")

    with recovery_no_outbound() as guard:
        try:
            from core.config_loader import get_config
            cfg = get_config()
        except Exception as exc:
            raise RecoveryValidationError("configuration_invalid", "恢复配置无法由运行时加载。") from exc
        try:
            from admin.auth import get_admin_secret
            from admin.token_registry import list_records
            get_admin_secret()
            token_count = len(list_records())
        except Exception as exc:
            raise RecoveryValidationError("auth_initialization_failed", "恢复鉴权配置无法初始化。") from exc
        from scripts.authored_root_migration_dry_run import build_manifest
        inventory = build_manifest(restored_root, bundled_root=Path(__file__).resolve().parents[1] / "bundled")
        if any(item["status"] == "legacy-only" for item in inventory["resources"]):
            raise RecoveryValidationError("authored_migration_required", "旧资产须先在离线恢复副本显式迁移。", stage="authored_migration")
        try:
            from core.sandbox import get_paths
            import core.character_loader as character_loader
            from core.asset_registry import AssetRegistry
            from core.lore_engine import LoreEngine
            paths = get_paths()
            active_path = paths.active_prompt_assets()
            active_id = ""
            if active_path.is_file():
                active_id = str(json.loads(active_path.read_text(encoding="utf-8")).get("active_character") or "")
            char_id = active_id or str(cfg.get("character", {}).get("default") or "")
            if not char_id:
                raise ValueError("missing active/default character")
            character = character_loader.load(char_id)
            assets = AssetRegistry()
            characters = assets.list_all("character")
            # Validate all registered cards, not just the active one.
            for entry in characters:
                candidate = character_loader.load(entry.id)
                candidate_lore = LoreEngine()
                candidate_lore.load(char_id=entry.id)
                if candidate.world_book:
                    candidate_lore.load_entries(candidate.world_book)
            lore = LoreEngine()
            lore.load(char_id=char_id)
            if character.world_book:
                lore.load_entries(character.world_book)
        except Exception as exc:
            raise RecoveryValidationError("character_initialization_failed", "恢复角色或 authored 资产无法初始化。", stage="character_initialization") from exc
        try:
            from core.pipeline import Pipeline
            Pipeline(character, lore, active_character_id=char_id)
        except Exception as exc:
            raise RecoveryValidationError("pipeline_initialization_failed", "恢复 Pipeline 无法装配。") from exc
        state_files, dream_state_files = _validate_json_states(restored_root)
        try:
            from scripts.authored_root_migration_dry_run import build_manifest
            from core.dream.scenario_loader import load_script
            from core.dream.world_loader import load_world
            manifest = build_manifest(restored_root, bundled_root=Path(__file__).resolve().parents[1] / "bundled")
            for item in manifest["resources"]:
                if item["status"] in {"invalid-canonical", "invalid-legacy", "unresolved-id", "incomplete-canonical-package", "incomplete-legacy-package"}:
                    raise ValueError("invalid authored input")
                if item["category"] == "dream_scenario":
                    load_script(item["logical_id"])
                elif item["category"] == "dream_world":
                    load_world(item["logical_id"])
        except Exception as exc:
            raise RecoveryValidationError("authored_validation_failed", "恢复 authored 资产校验失败。", stage="authored_validation") from exc
        if guard.attempts:
            raise RecoveryValidationError("outbound_attempted", "恢复验证出现被阻止的外发尝试。")
    return {
        "configuration": "ok",
        "auth_initialization": "ok",
        "token_records": token_count,
        "character_initialization": "ok",
        "pipeline_initialization": "ok",
        "authored_asset_validation": "ok",
        "state_validation": "ok",
        "state_files_checked": state_files,
        "dream_or_stage_state_files_checked": dream_state_files,
        "outbound_attempts_blocked": 0,
        "startup_check": "ok",
        "file_read_only": "enforced",
        "business_validation": "not_run",
    }


def _worker() -> int:
    """The audit hook is confined to this disposable process."""
    root = Path.cwd().resolve()
    source = Path(__file__).resolve().parents[1]
    import core.data_paths as data_paths
    data_paths._BUNDLED_ROOT = source / "bundled"
    write_attempts: list[str] = []
    boundary_attempts: list[str] = []
    def audit(event, args):
        if event == "open":
            filename, mode, flags = args
            if isinstance(filename, (str, bytes, os.PathLike)):
                path = Path(os.fsdecode(filename)).resolve()
                if (isinstance(mode, str) and any(c in mode for c in "wax+")) or flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
                    write_attempts.append("write")
                    raise PermissionError("recovery read-only boundary")
                allowed = path.is_relative_to(root) or path.is_relative_to(Path(sys.base_prefix).resolve()) or path.is_relative_to(Path(sys.prefix).resolve()) or path.is_relative_to(source / "bundled") or (path.is_relative_to(source) and path.suffix in {".py", ".pyc", ".pyd"})
                if not allowed:
                    boundary_attempts.append("read")
                    raise RecoveryValidationError("validation_read_denied", "恢复验证尝试访问未授权文件。")
        if event in {"os.mkdir", "os.remove", "os.rmdir", "os.rename", "os.link", "os.symlink", "os.truncate", "os.chmod", "os.utime"}:
            write_attempts.append("mutation")
            raise PermissionError("recovery read-only boundary")
        if event.startswith(("socket.", "subprocess.", "os.system")):
            boundary_attempts.append("outbound")
            raise PermissionError("recovery outbound boundary")
    sys.addaudithook(audit)
    try:
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            validation = _validate_initialization(root, live_root=Path(sys.argv[1]))
        if write_attempts:
            raise RecoveryValidationError("validation_write_attempted", "恢复验证尝试写入文件。")
        if boundary_attempts:
            raise RecoveryValidationError("validation_boundary_attempted", "恢复验证尝试越过读或外发边界。")
        report = {"ok": True, "validation": validation}
    except Exception as exc:
        report = {"ok": False, "code": "validation_write_attempted" if write_attempts else getattr(exc.__cause__, "code", getattr(exc, "code", "initialization_worker_failed")), "stage": getattr(exc, "stage", None), "failure_type": type(exc.__cause__ or exc).__name__}
    print(json.dumps(report))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(_worker())
