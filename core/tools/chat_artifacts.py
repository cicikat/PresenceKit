"""Sandbox chat artifacts: bounded files the character can write for the user.

Product files live under get_paths() only. They are not workspace, repo, or
data/ memory. Tool results and channel payloads never include absolute paths
or file bodies.
"""

from __future__ import annotations
from core.data_paths import safe_character_id

import hashlib
import json
import logging
import re
import shutil
import threading
import time
import uuid
from contextvars import ContextVar
from pathlib import Path

from core.data_paths import DEFAULT_CHAR_ID, safe_user_id
from core.safe_write import safe_write_bytes, safe_write_json, safe_write_text
from core.sandbox import get_paths

logger = logging.getLogger(__name__)

MAX_CONTENT_CHARS = 256_000
MAX_READ_CHARS = 12_000
MAX_FILES_PER_SCOPE = 50
MAX_FILES_PER_TURN = 4
MAX_FILENAME_CHARS = 80
MAX_LIST_ITEMS = 20

_ARTIFACT_ID_RE = re.compile(r"^[A-Fa-f0-9]{32}$")
_UNSAFE_FILENAME_CHARS = re.compile(r'[\\/:\0<>"|?*]')

ALLOWED_EXTENSIONS: dict[str, str] = {
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".py": "text/x-python; charset=utf-8",
    ".yaml": "text/yaml; charset=utf-8",
    ".yml": "text/yaml; charset=utf-8",
    ".xml": "application/xml; charset=utf-8",
    ".toml": "text/plain; charset=utf-8",
}

PREVIEWABLE_EXTENSIONS = frozenset({
    ".txt", ".md", ".html", ".htm", ".css", ".json", ".csv", ".xml", ".yaml", ".yml", ".toml",
    ".png", ".jpg", ".jpeg", ".webp",
})

IMAGE_EXTENSIONS: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}

MAX_IMAGE_BYTES = 25 * 1024 * 1024

PREVIEW_CSP = (
    "sandbox; default-src 'none'; img-src data:; style-src 'unsafe-inline'; "
    "font-src 'none'; connect-src 'none'; script-src 'none'; frame-ancestors 'self'"
)

_turn_artifacts: ContextVar[list[dict] | None] = ContextVar("chat_artifact_turn", default=None)
_index_locks: dict[str, threading.Lock] = {}
_index_locks_guard = threading.Lock()


class ArtifactError(ValueError):
    """User-visible artifact tool failure."""


def begin_turn_collection() -> None:
    _turn_artifacts.set([])


def drain_turn_artifacts() -> list[dict]:
    items = list(_turn_artifacts.get() or [])
    _turn_artifacts.set(None)
    return items


def peek_turn_artifacts() -> list[dict]:
    return list(_turn_artifacts.get() or [])


def public_payload(record: dict) -> dict:
    from core.artifact_preview import preview_descriptor

    artifact_id = str(record.get("id") or "")
    filename = str(record.get("filename") or "")
    ext = Path(filename).suffix.lower()
    previewable = ext in PREVIEWABLE_EXTENSIONS
    payload = {
        "id": artifact_id,
        "filename": filename,
        "mime": str(record.get("mime") or "application/octet-stream"),
        "size": int(record.get("size") or 0),
        "previewable": previewable,
        "preview_v1": preview_descriptor(filename),
        "download_url": f"/chat/artifacts/{artifact_id}",
    }
    if previewable:
        payload["preview_url"] = f"/chat/artifacts/{artifact_id}/preview"
    if record.get("kind") == "image":
        payload["kind"] = "image"
    if record.get("source_host"):
        payload["source_host"] = record["source_host"]
    return payload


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


def _safe_filename(raw: str) -> str:
    name = str(raw or "").strip()
    if not name or name in {".", ".."}:
        raise ArtifactError("文件名不合法")
    if len(name) > MAX_FILENAME_CHARS:
        raise ArtifactError(f"文件名不能超过 {MAX_FILENAME_CHARS} 个字符")
    if _UNSAFE_FILENAME_CHARS.search(name) or name.startswith("."):
        raise ArtifactError("文件名不合法")
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted({e.lstrip(".") for e in ALLOWED_EXTENSIONS}))
        raise ArtifactError(f"只支持这些文本扩展名：{allowed}")
    return name


def _require_scope(user_id: str | None, char_id: str | None) -> tuple[str, str]:
    if not user_id or not char_id:
        raise ArtifactError("当前对话没有可用的用户与角色范围，无法访问产物文件")
    try:
        uid = safe_user_id(user_id)
        cid = safe_character_id(char_id)
    except ValueError as exc:
        raise ArtifactError("用户或角色标识不合法") from exc
    return uid, cid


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
    uid = str(data.get("uid") or "")
    char_id = str(data.get("char_id") or "")
    if not uid or not char_id:
        return None
    return {"id": artifact_id, "uid": uid, "char_id": char_id}


def _collect(record: dict, *, updated: bool = False) -> None:
    if record.get("private_draft") is True:
        return
    bucket = _turn_artifacts.get()
    if bucket is None:
        return
    payload = public_payload(record)
    if updated:
        payload["updated"] = True
        for index, existing in enumerate(bucket):
            if existing.get("id") == payload["id"]:
                bucket[index] = payload
                return
    if len(bucket) >= MAX_FILES_PER_TURN:
        raise ArtifactError(f"这一轮最多写 {MAX_FILES_PER_TURN} 个文件")
    bucket.append(payload)


def _prev_path(root: Path, artifact_id: str, filename: str) -> Path:
    ext = Path(filename).suffix.lower()
    target = root / f"{artifact_id}.prev{ext}"
    _assert_within(root, target)
    return target


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def write_artifact(
    filename: str,
    content: str,
    *,
    user_id: str | None = None,
    char_id: str | None = None,
    private_draft: bool = False,
) -> str:
    if not isinstance(content, str):
        raise ArtifactError("产物只接受文本内容")
    if len(content) > MAX_CONTENT_CHARS:
        raise ArtifactError(f"单次写入不能超过 {MAX_CONTENT_CHARS} 个字符")

    uid, cid = _require_scope(user_id, char_id)
    filename = _safe_filename(filename)
    mime = ALLOWED_EXTENSIONS[Path(filename).suffix.lower()]
    artifact_id = uuid.uuid4().hex
    paths = get_paths()
    root = paths.chat_artifacts_dir(uid, char_id=cid)
    index_path = paths.chat_artifacts_index(uid, char_id=cid)
    target = _file_path(root, artifact_id, filename)

    with _lock_for(uid, cid):
        root.mkdir(parents=True, exist_ok=True)
        items = _load_index(index_path)
        pending = _turn_artifacts.get()
        if private_draft and len(items) >= MAX_FILES_PER_SCOPE:
            raise ArtifactError("产物容量已满，未创建私稿。")
        if not private_draft and pending is not None and len(pending) >= MAX_FILES_PER_TURN:
            raise ArtifactError(f"这一轮最多写 {MAX_FILES_PER_TURN} 个文件")
        if not safe_write_text(target, content):
            raise OSError("产物文件写入失败")
        record = {
            "id": artifact_id,
            "filename": filename,
            "mime": mime,
            "size": len(content.encode("utf-8")),
            "created_at": time.time(),
            "revision": 1,
            "uid": uid,
            "char_id": cid,
            **({"private_draft": True} if private_draft else {}),
        }
        items.append(record)
        overflow = items[:-MAX_FILES_PER_SCOPE] if len(items) > MAX_FILES_PER_SCOPE else []
        kept = items[-MAX_FILES_PER_SCOPE:]
        for old in overflow:
            try:
                old_id = str(old.get("id") or "")
                old_name = str(old.get("filename") or "")
                old_file = _file_path(root, old_id, old_name)
                logger.info(
                    "[chat_artifacts] 超过 %d 个上限，淘汰最旧产物 id=%s filename=%s",
                    MAX_FILES_PER_SCOPE, old_id, old_name,
                )
                if old_file.exists():
                    old_file.unlink()
                old_prev = _prev_path(root, old_id, old_name)
                if old_prev.exists():
                    old_prev.unlink()
                lookup = _lookup_path(old_id)
                if lookup.exists():
                    lookup.unlink()
            except Exception:
                pass
        _store_index(index_path, kept)
        _record_lookup(artifact_id, uid, cid)
        _collect(record)

    payload = public_payload(record)
    return json.dumps({
        "status": "written",
        "id": payload["id"],
        "filename": payload["filename"],
        "mime": payload["mime"],
        "size": payload["size"],
        "note": ("私稿已保存，不会发到聊天。只有放入创作空间才会在那里可见。不要主动透露私稿。" if private_draft else "文件已写好，会附在聊天中；不要说出工具名或编造本机路径。"),
    }, ensure_ascii=False)


def store_generated_image(
    data: bytes,
    *,
    ext: str = ".png",
    user_id: str | None = None,
    char_id: str | None = None,
) -> dict:
    return store_generated_images([(data, ext)], user_id=user_id, char_id=char_id)[0]


def store_web_image(data: bytes, *, ext: str, source_host: str, source_session: str,
                    user_id: str, char_id: str) -> dict:
    if (_turn_artifacts.get() is None or not re.fullmatch(r"[a-z0-9.-]{1,253}", source_host, re.I)
            or not re.fullmatch(r"[a-f0-9]{64}", source_session)):
        raise ArtifactError("当前私聊没有可用的图片附件范围。")
    return store_generated_images([(data, ext)], user_id=user_id, char_id=char_id,
                                  source_host=source_host, source_session=source_session)[0]


def store_generated_images(images, *, user_id, char_id, source_host="", source_session=""):
    """Publish one whole image batch or none to the scope index and turn."""
    uid, cid = _require_scope(user_id, char_id)
    paths = get_paths()
    root = paths.chat_artifacts_dir(uid, char_id=cid)
    index_path = paths.chat_artifacts_index(uid, char_id=cid)
    with _lock_for(uid, cid):
        pending = _turn_artifacts.get() or []
        if not images or len(pending) + len(images) > MAX_FILES_PER_TURN:
            raise ArtifactError(f"这一轮最多写 {MAX_FILES_PER_TURN} 个文件")
        items = _load_index(index_path)
        records, written = [], []
        try:
            for data, ext in images:
                ext = str(ext or "").lower()
                if not isinstance(data, bytes) or not data or len(data) > MAX_IMAGE_BYTES:
                    raise ArtifactError("生成图为空或超过大小限制。")
                if ext not in IMAGE_EXTENSIONS:
                    raise ArtifactError("不支持的生成图格式。")
                artifact_id = uuid.uuid4().hex
                filename = f"{'web-image' if source_host else 'generated'}{ext}"
                target = _file_path(root, artifact_id, filename)
                lookup = _lookup_path(artifact_id)
                if target.exists() or lookup.exists() or not safe_write_bytes(target, data):
                    raise OSError("生成图写入失败")
                written.append(target)
                _record_lookup(artifact_id, uid, cid)
                written.append(lookup)
                record = {
                    "id": artifact_id, "filename": filename, "mime": IMAGE_EXTENSIONS[ext],
                    "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                    "kind": "image", "created_at": time.time(), "revision": 1,
                    "uid": uid, "char_id": cid,
                }
                if source_host:
                    record.update(source_host=source_host, source_session=source_session)
                records.append(record)
            items.extend(records)
            overflow, kept = items[:-MAX_FILES_PER_SCOPE], items[-MAX_FILES_PER_SCOPE:]
            _store_index(index_path, kept)
        except Exception:
            for path in written:
                path.unlink(missing_ok=True)
            raise
        for old in overflow:
            try:
                old_id = str(old.get("id") or "")
                old_name = str(old.get("filename") or "")
                old_file = _file_path(root, old_id, old_name)
                if old_file.exists():
                    old_file.unlink()
                old_prev = _prev_path(root, old_id, old_name)
                if old_prev.exists():
                    old_prev.unlink()
                lookup = _lookup_path(old_id)
                if lookup.exists():
                    lookup.unlink()
            except Exception:
                pass
        for record in records:
            _collect(record)
    return [public_payload(record) for record in records]


def _is_image_record(record: dict) -> bool:
    return record.get("kind") == "image" or Path(str(record.get("filename") or "")).suffix.lower() in IMAGE_EXTENSIONS


def update_artifact(
    artifact_id: str,
    content: str,
    *,
    expected_sha256: str | None = None,
    mode: str = "replace",
    old_text: str | None = None,
    user_id: str | None = None,
    char_id: str | None = None,
) -> str:
    """Replace, append, or edit an artifact under the same scope lock."""
    if mode not in {"replace", "append", "edit"}:
        raise ArtifactError("mode 只支持 replace、append、edit")
    if mode == "edit" and (not isinstance(old_text, str) or not old_text):
        raise ArtifactError("edit 模式需要非空 old_text")
    if mode != "edit" and old_text is not None:
        raise ArtifactError("old_text 仅用于 edit 模式")
    if not isinstance(content, str):
        raise ArtifactError("产物只接受文本内容")
    if len(content) > MAX_CONTENT_CHARS:
        raise ArtifactError(f"单次写入不能超过 {MAX_CONTENT_CHARS} 个字符")
    uid, cid = _require_scope(user_id, char_id)
    artifact_id = _validate_artifact_id(artifact_id)
    paths = get_paths()
    root = paths.chat_artifacts_dir(uid, char_id=cid)
    index_path = paths.chat_artifacts_index(uid, char_id=cid)

    with _lock_for(uid, cid):
        items = _load_index(index_path)
        position = next(
            (i for i, item in enumerate(items)
             if str(item.get("id") or "").lower() == artifact_id),
            None,
        )
        if position is None:
            raise ArtifactError("找不到这个产物文件")
        record = dict(items[position])
        if _is_image_record(record):
            raise ArtifactError("生成图是二进制产物，不能用文本编辑工具修改。")
        filename = str(record.get("filename") or "")
        target = _file_path(root, artifact_id, filename)
        if not target.exists() or not target.is_file():
            raise ArtifactError("找不到这个产物文件")
        if expected_sha256 or mode != "replace":
            try:
                previous = target.read_text(encoding="utf-8")
            except UnicodeDecodeError as exc:
                raise ArtifactError("产物文件不是 UTF-8 文本") from exc
            if expected_sha256 and _sha256_text(previous) != str(expected_sha256).strip().lower():
                raise ArtifactError("文件在你读取之后已被修改（sha256 不一致），请先重新读取再更新")
            if mode == "append":
                content = previous + content
            elif mode == "edit":
                if previous.count(old_text) != 1:
                    raise ArtifactError("old_text 必须在文件中精确匹配一次，请重新读取并提供唯一片段")
                content = previous.replace(old_text, content, 1)
        if len(content) > MAX_CONTENT_CHARS:
            raise ArtifactError(f"修改后的文件不能超过 {MAX_CONTENT_CHARS} 个字符")
        pending = _turn_artifacts.get()
        if (
            record.get("private_draft") is not True
            and pending is not None
            and len(pending) >= MAX_FILES_PER_TURN
            and not any(entry.get("id") == artifact_id for entry in pending)
        ):
            raise ArtifactError(f"这一轮最多写 {MAX_FILES_PER_TURN} 个文件")
        shutil.copyfile(target, _prev_path(root, artifact_id, filename))
        if not safe_write_text(target, content):
            raise OSError("产物文件写入失败")
        record["size"] = len(content.encode("utf-8"))
        record["updated_at"] = time.time()
        record["revision"] = int(record.get("revision") or 1) + 1
        items[position] = record
        _store_index(index_path, items)
        _collect(record, updated=True)

    payload = public_payload(record)
    return json.dumps({
        "status": "updated",
        "id": payload["id"],
        "filename": payload["filename"],
        "mime": payload["mime"],
        "size": payload["size"],
        "revision": record["revision"],
        "sha256": _sha256_text(content),
        "note": ("私稿已更新，不会发到聊天；若仍在创作空间，修改将在那里可见。"
                 if record.get("private_draft") is True else "文件已原地更新，会附在聊天中。"),
    }, ensure_ascii=False)


def read_artifact(
    artifact_id: str,
    *,
    user_id: str | None = None,
    char_id: str | None = None,
) -> str:
    uid, cid = _require_scope(user_id, char_id)
    artifact_id = _validate_artifact_id(artifact_id)
    record = get_artifact_record(artifact_id, uid=uid, char_id=cid)
    if record is None:
        raise ArtifactError("找不到这个产物文件")
    if _is_image_record(record):
        raise ArtifactError("生成图是二进制产物，不能用文本读取工具读取。")
    text = read_artifact_text(record)
    digest = _sha256_text(text)
    from core.sensitive_redaction import redact_for_export, RedactionError
    try:
        text = redact_for_export(text)
    except RedactionError as exc:
        raise ArtifactError("sensitive_redaction_failed") from exc
    truncated = len(text) > MAX_READ_CHARS
    body = text[:MAX_READ_CHARS]
    return json.dumps({
        "id": record["id"],
        "filename": record["filename"],
        "mime": record["mime"],
        "size": record["size"],
        "truncated": truncated,
        "revision": int(record.get("revision") or 1),
        "sha256": digest,
        "content": body,
    }, ensure_ascii=False)


def list_artifacts(
    *,
    offset: int = 0,
    user_id: str | None = None,
    char_id: str | None = None,
) -> str:
    uid, cid = _require_scope(user_id, char_id)
    from core.studio_spaces import work_space_ids

    items = list_artifact_records(uid=uid, char_id=cid, limit=MAX_FILES_PER_SCOPE)
    refs = work_space_ids(user_id=uid, char_id=cid)
    start = max(0, int(offset or 0))
    page = items[start:start + MAX_LIST_ITEMS]
    linked = chat_history_artifact_ids(uid=uid, char_id=cid)
    return json.dumps({
        "count": len(page),
        "next_offset": start + len(page) if start + len(page) < len(items) else None,
        "items": [
            {
                "id": item["id"],
                "filename": item["filename"],
                "mime": item["mime"],
                "size": item["size"],
                **artifact_visibility(item, refs, linked),
            }
            for item in page
        ],
    }, ensure_ascii=False)


def list_artifact_records(
    *,
    uid: str,
    char_id: str,
    limit: int = MAX_LIST_ITEMS,
) -> list[dict]:
    uid, char_id = _require_scope(uid, char_id)
    index_path = get_paths().chat_artifacts_index(uid, char_id=char_id)
    items = [item for item in _load_index(index_path) if _session_allows(item)]
    items.reverse()
    return items[: max(1, min(int(limit), MAX_FILES_PER_SCOPE))]


def artifact_visibility(record: dict, refs: dict, linked: set[str]) -> dict:
    artifact_id = str(record.get("id") or "").lower()
    spaces = refs.get(("artifact_ref", artifact_id), [])
    in_chat = artifact_id in linked and record.get("private_draft") is not True
    if record.get("source_host"):
        return {"visibility": "current_chat_only", "space_ids": [], "in_chat_history": in_chat}
    visible = bool(spaces) or in_chat or record.get("private_draft") is not True
    return {
        "visibility": ("in_space" if spaces else "chat_history" if in_chat else
                       "library_only" if visible else "private"),
        "space_ids": spaces,
        "in_chat_history": in_chat,
    }


def is_owner_visible(record: dict, *, refs: dict | None = None) -> bool:
    if record.get("private_draft") is not True:
        return True
    if refs is None:
        from core.studio_spaces import work_space_ids

        refs = work_space_ids(user_id=record["uid"], char_id=record["char_id"])
    return bool(refs.get(("artifact_ref", str(record["id"]).lower())))


def list_owner_visible_records(*, uid: str, char_id: str, limit: int) -> list[dict]:
    from core.studio_spaces import work_space_ids

    records = list_artifact_records(uid=uid, char_id=char_id, limit=MAX_FILES_PER_SCOPE)
    refs = work_space_ids(user_id=uid, char_id=char_id) if any(r.get("private_draft") is True for r in records) else {}
    return [record for record in records if is_owner_visible(record, refs=refs)][:limit]


def _session_allows(record: dict, credential: str | None = None) -> bool:
    if not record.get("source_host"):
        return True
    from core.tools.web_image_attachment import active_session_digest, session_digest

    bound = str(record.get("source_session") or "")
    current = session_digest(credential) if credential is not None else active_session_digest()
    return bool(bound and current == bound)


def get_artifact_record(artifact_id: str, *, uid: str, char_id: str,
                        credential: str | None = None) -> dict | None:
    artifact_id = _validate_artifact_id(artifact_id)
    uid, char_id = _require_scope(uid, char_id)
    for item in _load_index(get_paths().chat_artifacts_index(uid, char_id=char_id)):
        if str(item.get("id") or "").lower() == artifact_id and _session_allows(item, credential):
            return item
    return None


def artifact_file_path(record: dict) -> Path:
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


MAX_TURN_LINKS = 500


def _turn_links_path(uid: str, char_id: str) -> Path:
    return get_paths().chat_artifacts_dir(uid, char_id=char_id) / "turn_links.json"


def _load_turn_links(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    links = data.get("turns") if isinstance(data, dict) else None
    return links if isinstance(links, dict) else {}


def chat_history_artifact_ids(*, uid: str, char_id: str) -> set[str]:
    return {
        str(payload["id"]).lower()
        for payloads in _load_turn_links(_turn_links_path(uid, char_id)).values()
        if isinstance(payloads, list)
        for payload in payloads
        if isinstance(payload, dict) and payload.get("id")
    }


def link_turn_artifacts(
    turn_id: str, artifacts: list[dict], *, uid: str, char_id: str
) -> bool:
    """Persist artifact metadata (public payload only, no file copy) for a turn.

    Fail-open: history linkage must never break message delivery.
    """
    turn_id = str(turn_id or "").strip()
    if not turn_id or not artifacts:
        return False
    try:
        uid, char_id = _require_scope(uid, char_id)
        payloads = [
            public_payload(a) for a in artifacts
            if isinstance(a, dict) and a.get("id")
        ]
        if not payloads:
            return False
        path = _turn_links_path(uid, char_id)
        with _lock_for(uid, char_id):
            links = _load_turn_links(path)
            links.pop(turn_id, None)
            links[turn_id] = payloads
            while len(links) > MAX_TURN_LINKS:
                links.pop(next(iter(links)))
            return bool(safe_write_json(path, {"turns": links}))
    except Exception:
        logger.warning("[chat_artifacts] turn 关联写入失败 turn_id=%s", turn_id, exc_info=True)
        return False


def scoped_chat_cards(items, *, uid, char_id, credential=None):
    return [
        card for card in items or []
        if not card.get("source_host") or get_artifact_record(
            card["id"], uid=uid, char_id=char_id, credential=credential)
    ]


def artifacts_for_turns(turn_ids, *, uid: str, char_id: str,
                        credential: str | None = None) -> dict[str, list[dict]]:
    """Return {turn_id: [public payload]} for turns that have linked artifacts."""
    try:
        uid, char_id = _require_scope(uid, char_id)
    except ArtifactError:
        return {}
    links = _load_turn_links(_turn_links_path(uid, char_id))
    return {
        t: scoped
        for t in turn_ids if t in links
        if (scoped := scoped_chat_cards(links[t], uid=uid, char_id=char_id, credential=credential))
    }


def observability_snapshot(*, uid: str = "", char_id: str = "", limit: int = 50) -> dict:
    limit = max(1, min(int(limit), MAX_FILES_PER_SCOPE))
    if uid and char_id:
        items = list_owner_visible_records(uid=uid, char_id=char_id, limit=limit)
        return {
            "turn_links": len(_load_turn_links(_turn_links_path(*_require_scope(uid, char_id)))),
            "turn_links_retention": f"fifo_{MAX_TURN_LINKS}",
            "retention": f"fifo_{MAX_FILES_PER_SCOPE}",
            "max_chars": MAX_CONTENT_CHARS,
            "count": len(items),
            "items": [
                {
                    **public_payload(item),
                    "created_at": item.get("created_at"),
                    "updated_at": item.get("updated_at"),
                    "revision": int(item.get("revision") or 1),
                    "uid": item.get("uid"),
                    "char_id": item.get("char_id"),
                }
                for item in items
            ],
        }
    return {
        "retention": f"fifo_{MAX_FILES_PER_SCOPE}",
        "max_chars": MAX_CONTENT_CHARS,
        "count": 0,
        "items": [],
        "note": "提供 uid 与 char_id 后返回该范围的产物元数据，不含正文。",
    }


def register_tools(registry: dict) -> None:
    """Path C artifact tools; scope is injected only by the dispatcher."""
    async def write(filename, content, private_draft=False, *, user_id, char_id):
        return write_artifact(filename, content, user_id=user_id, char_id=char_id, private_draft=private_draft is True)

    async def update(artifact_id, content, expected_sha256=None, mode="replace", old_text=None, *, user_id, char_id):
        return update_artifact(
            artifact_id, content, expected_sha256=expected_sha256,
            mode=mode, old_text=old_text,
            user_id=user_id, char_id=char_id,
        )

    async def read(artifact_id, *, user_id, char_id):
        return read_artifact(artifact_id, user_id=user_id, char_id=char_id)

    async def listing(offset=0, *, user_id, char_id):
        return list_artifacts(user_id=user_id, char_id=char_id, offset=offset)

    for name, func, description, properties, required, keywords in (
        ("write_artifact", write, "创建文本产物（默认附在聊天）；private_draft=true 只私下保存，显式放入空间才可见。",
         {"filename": {"type": "string", "description": "产物文件名，含扩展名。"},
          "content": {"type": "string", "maxLength": MAX_CONTENT_CHARS, "description": "要写入产物的文本内容。"},
          "private_draft": {"type": "boolean", "description": "只保存私稿，不附在聊天。默认 false。"}},
         ["filename", "content"], ["生成文件", "做成文件"]),
        ("update_artifact", update, "修改已有工件并保留同一 ID 和上一版：replace 整份覆盖，append 末尾追加，edit 精确替换唯一片段。先 list_artifacts 找 ID；修改前 read_artifact 并传 expected_sha256 防冲突。读取被截断时使用 append/edit，避免整份覆盖丢失未读内容。",
         {"artifact_id": {"type": "string", "description": "要更新的产物 ID。"},
          "content": {"type": "string", "maxLength": MAX_CONTENT_CHARS, "description": "replace 为完整正文；append 为追加文本（换行须自行提供）；edit 为替换后的片段，可为空以删除片段。"},
          "mode": {"type": "string", "enum": ["replace", "append", "edit"], "description": "可选，默认 replace；append 追加，edit 局部修改。"},
          "old_text": {"type": "string", "description": "仅 edit 使用，必须非空且在原文件中精确出现一次。"},
          "expected_sha256": {"type": "string", "description": "可选：read_artifact 返回的 sha256，用于防止覆盖他人新改动。"}},
         ["artifact_id", "content"], ["修改文件", "更新文件", "改文件", "追加工件", "局部修改工件"]),
        ("read_artifact", read, "读取当前用户与角色的既有产物。",
         {"artifact_id": {"type": "string", "description": "要读取的产物 ID。"}}, ["artifact_id"], ["读取产物"]),
        ("list_artifacts", listing, "列出产物及可见状态：空间内、聊天历史、仅作品库或私稿。不要主动透露私稿。",
         {"offset": {"type": "integer", "minimum": 0, "description": "继续列出时使用上次的 next_offset。"}},
         [], ["列出产物"]),
    ):
        registry[name] = {
            "func": func, "description": description, "category": "artifacts",
            "allow_in_group": False,
            "parameters": {"type": "object", "properties": properties, "required": required},
            "dangerous": False, "effect": "write" if name in {"write_artifact", "update_artifact"} else "read",
            "examples": keywords, "keywords": keywords, "trace_args": [],
            "trace_result": False, "echo_event_log": False,
        }
