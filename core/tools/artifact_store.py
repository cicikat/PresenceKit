"""Storage index and path-safety primitives for chat artifacts."""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path

from core.data_paths import safe_character_id, safe_user_id
from core.safe_write import safe_write_json
from core.sandbox import get_paths

_ARTIFACT_ID_RE = re.compile(r"^[A-Fa-f0-9]{32}$")
_UNSAFE_FILENAME_CHARS = re.compile(r'[\\/:\0<>"|?*]')
_index_locks: dict[str, threading.Lock] = {}
_index_locks_guard = threading.Lock()

class ArtifactError(ValueError):
    """User-visible artifact tool failure."""

def _lock_for(uid: str, char_id: str) -> threading.Lock:
    key = f"{uid}:{char_id}"
    with _index_locks_guard:
        lock = _index_locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _index_locks[key] = lock
        return lock

def _assert_within(root: Path, candidate: Path) -> None:
    root_resolved = root.resolve()
    try:
        candidate.resolve().relative_to(root_resolved)
    except ValueError as exc:
        raise ArtifactError("产物路径越过了沙盒边界") from exc

def _safe_filename(raw: str, *, max_chars: int, allowed_extensions: dict[str, str]) -> str:
    name = str(raw or "").strip()
    if not name or name in {".", ".."}:
        raise ArtifactError("文件名不合法")
    if len(name) > max_chars:
        raise ArtifactError(f"文件名不能超过 {max_chars} 个字符")
    if _UNSAFE_FILENAME_CHARS.search(name) or name.startswith("."):
        raise ArtifactError("文件名不合法")
    ext = Path(name).suffix.lower()
    if ext not in allowed_extensions:
        allowed = ", ".join(sorted({e.lstrip(".") for e in allowed_extensions}))
        raise ArtifactError(f"只支持这些文本扩展名：{allowed}")
    return name

def _require_scope(user_id: str | None, char_id: str | None) -> tuple[str, str]:
    if not user_id or not char_id:
        raise ArtifactError("当前对话没有可用的用户与角色范围，无法访问产物文件")
    try:
        return safe_user_id(user_id), safe_character_id(char_id)
    except ValueError as exc:
        raise ArtifactError("用户或角色标识不合法") from exc

def _validate_artifact_id(artifact_id: str) -> str:
    value = str(artifact_id or "").strip()
    if not _ARTIFACT_ID_RE.fullmatch(value):
        raise ArtifactError("产物编号不合法")
    return value.lower()

def _load_index(path: Path) -> list[dict]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return []
    items = data.get("items") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict) and item.get("id")]

def _store_index(path: Path, items: list[dict]) -> None:
    if not safe_write_json(path, {"items": items}):
        raise OSError("产物索引写入失败")

def _file_path(root: Path, artifact_id: str, filename: str) -> Path:
    ext = Path(filename).suffix.lower()
    target = root / f"{artifact_id}{ext}"
    _assert_within(root, target)
    _assert_within(root, target.with_suffix(target.suffix + ".tmp"))
    return target

def _lookup_path(artifact_id: str) -> Path:
    return get_paths().chat_artifact_lookup(artifact_id)

def _record_lookup(artifact_id: str, uid: str, char_id: str) -> None:
    path = _lookup_path(artifact_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not safe_write_json(path, {"uid": uid, "char_id": char_id, "id": artifact_id}):
        raise OSError("产物查找表写入失败")

def resolve_artifact_scope(artifact_id: str) -> dict | None:
    try:
        artifact_id = _validate_artifact_id(artifact_id)
    except ArtifactError:
        return None
    path = _lookup_path(artifact_id)
    if not path.exists() or not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    uid, char_id = str(data.get("uid") or ""), str(data.get("char_id") or "")
    if not uid or not char_id:
        return None
    return {"id": artifact_id, "uid": uid, "char_id": char_id}

MAX_TURN_LINKS = 500

def _prev_path(root: Path, artifact_id: str, filename: str) -> Path:
    ext = Path(filename).suffix.lower()
    target = root / f"{artifact_id}.prev{ext}"
    _assert_within(root, target)
    return target

def _turn_links_path(uid: str, char_id: str) -> Path:
    return get_paths().chat_artifacts_dir(uid, char_id=char_id) / "turn_links.json"

def _load_turn_links(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    links = data.get("turns") if isinstance(data, dict) else None
    return links if isinstance(links, dict) else {}

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}

def _is_image_record(record: dict) -> bool:
    return record.get("kind") == "image" or Path(
        str(record.get("filename") or "")
    ).suffix.lower() in IMAGE_EXTENSIONS

def artifact_file_path(record: dict) -> Path:
    from core.data_paths import DEFAULT_CHAR_ID
    uid = str(record.get("uid") or "")
    char_id = str(record.get("char_id") or DEFAULT_CHAR_ID)
    root = get_paths().chat_artifacts_dir(uid, char_id=char_id)
    return _file_path(root, str(record["id"]), str(record["filename"]))

def read_artifact_text(record: dict) -> str:
    if _is_image_record(record):
        raise ArtifactError("生成图是二进制产物，不能用文本读取工具读取。")
    target = artifact_file_path(record)
    if not target.exists() or not target.is_file():
        raise ArtifactError("找不到这个产物文件")
    try:
        return target.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ArtifactError("产物文件不是 UTF-8 文本") from exc
