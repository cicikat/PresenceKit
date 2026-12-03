"""Verified snapshot creation, verification, and recovery drills."""
from __future__ import annotations


def create_verified_backup(output: Path) -> dict[str, Any]:
    """Create an offline private-state snapshot using the existing verifier."""
    from core.backup_state import PROTECTION_MODE_PROTECTED_VOLUME, create_snapshot
    result = create_snapshot(Path.cwd(), Path(output), protection_mode=PROTECTION_MODE_PROTECTED_VOLUME)
    return {"verified": bool(result.get("ok")), "backup_id": result.get("backup_id"),
            "backup_path": result.get("backup_path"), "file_count": result.get("file_count", 0)}


def recovery_drill(snapshot: Path, target: Path) -> dict[str, Any]:
    """Verify and restore only into a new, empty target directory."""
    from core.backup_state import restore_snapshot, verify_snapshot
    verified = verify_snapshot(Path(snapshot))
    if not verified.get("ok"):
        return {"ok": False, "stage": "verify", "errors": verified.get("errors", [])}
    restored = restore_snapshot(Path.cwd(), Path(snapshot), Path(target), startup_check=False)
    return {"ok": bool(restored.get("ok")), "stage": "restore", "backup_id": restored.get("backup_id"),
            "target_path": restored.get("target_path")}
