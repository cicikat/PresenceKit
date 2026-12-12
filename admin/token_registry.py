"""
Token registry — 多 token + scope 存储（SEC-AUTH-2 P1 加载/校验 + P3 管理 API 支持）。
加载 data/runtime/auth/tokens.yaml，按 mtime 热重载（模式抄 core/config_loader.py）。
只存 sha256(token)，不存明文。
"""

import hmac
import hashlib
import logging
import re
import secrets
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import wraps

import yaml

from core.sandbox import get_paths
from core.safe_write import safe_write_text
from admin.scopes import expand_scopes

logger = logging.getLogger(__name__)

_LABEL_RE = re.compile(r"^[a-z0-9-]{1,32}$")
RESERVED_LABEL = "legacy-admin"
PLACEHOLDER_ADMIN_SECRET = "YOUR_ADMIN_SECRET"


class TokenStorageError(RuntimeError):
    """The registry cannot be read or the requested change cannot be confirmed."""


_registry_lock = threading.RLock()


def _serialized(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        with _registry_lock:
            return fn(*args, **kwargs)
    return wrapped


class TokenLabelError(ValueError):
    """label 非法 / 已存在 / 是保留字 时抛出。"""


@dataclass(frozen=True)
class TokenRecord:
    label: str
    hash: str                  # "sha256:<hex>"
    scopes: frozenset[str]     # profile 已展开
    expires_at: str | None
    disabled: bool
    created_at: str | None = None
    profiles: frozenset[str] = frozenset()


_records: list[TokenRecord] | None = None
_mtime: float | None = None


def hash_token(raw: str) -> str:
    return "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _generate_plaintext() -> str:
    return "emt_" + secrets.token_urlsafe(32)


def _read_raw(*, for_update: bool = False) -> list[dict]:
    path = get_paths().auth_tokens_file()
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        entries = data.get("tokens") if isinstance(data, dict) else None
        if not isinstance(entries, list) or any(not isinstance(e, dict) for e in entries):
            raise TokenStorageError()
        return entries
    except FileNotFoundError:
        return []
    except (OSError, UnicodeError, yaml.YAMLError, TokenStorageError):
        if for_update:
            raise TokenStorageError() from None
        logger.error("[token_registry] tokens.yaml 读取失败，registry 视为空")
        return []


def _write_raw(entries: list[dict]) -> None:
    global _records, _mtime
    path = get_paths().auth_tokens_file()
    try:
        content = yaml.safe_dump(
            {"tokens": entries}, allow_unicode=True, default_flow_style=False, sort_keys=False,
        )
        if not safe_write_text(path, content):
            raise TokenStorageError()
        # A replacement may have occurred, even if read-back fails and mtime is unchanged.
        _records = _mtime = None
        if path.read_text(encoding="utf-8") != content:
            raise TokenStorageError()
    except (OSError, UnicodeError, yaml.YAMLError):
        raise TokenStorageError() from None


def _load() -> list[TokenRecord]:
    records: list[TokenRecord] = []
    for entry in _read_raw():
        label = entry.get("label", "?")
        try:
            raw_scopes = list(entry.get("scopes", []) or [])
            records.append(TokenRecord(
                label=entry["label"],
                hash=entry["hash"],
                scopes=expand_scopes(raw_scopes),
                expires_at=entry.get("expires_at"),
                disabled=bool(entry.get("disabled", False)),
                created_at=entry.get("created_at"),
                profiles=frozenset(
                    item[len("profile:"):]
                    for item in raw_scopes
                    if isinstance(item, str) and item.startswith("profile:")
                ),
            ))
        except (KeyError, ValueError) as e:
            logger.error(f"[token_registry] 跳过非法 token 记录 label={label!r}: {e}")
    return records


@_serialized
def get_records() -> list[TokenRecord]:
    """返回当前 registry；tokens.yaml mtime 变化时自动重载。文件不存在时返回空表。"""
    global _records, _mtime
    path = get_paths().auth_tokens_file()
    try:
        mtime = path.stat().st_mtime
    except OSError:
        mtime = None
    if _records is None or mtime != _mtime:
        _records = _load()
        _mtime = mtime
    return _records


def list_records() -> list[TokenRecord]:
    return get_records()


def expiry_state(value: str | None) -> str:
    """Use the same expiry check for authentication, validation and display."""
    if value is None:
        return "active"
    if not isinstance(value, str) or not value.strip():
        return "invalid_expiry"
    try:
        expires = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
        now = datetime.now(expires.tzinfo) if expires.tzinfo else datetime.now()
        return "expired" if now >= expires else "active"
    except (ValueError, OverflowError):
        return "invalid_expiry"


def token_status(record: TokenRecord) -> str:
    return "disabled" if record.disabled else expiry_state(record.expires_at)


def find_by_hash(token_hash: str) -> TokenRecord | None:
    """按 sha256 摘要查表；跳过 disabled / 已过期记录。用 hmac.compare_digest 逐条比对。"""
    for record in get_records():
        if token_status(record) != "active":
            continue
        if hmac.compare_digest(record.hash, token_hash):
            return record
    return None


# ── 管理操作（P3：admin/routers/auth_tokens.py 调用）────────────────────────────

def _validate_label(label: str, *, allow_reserved: bool = False) -> None:
    if not _LABEL_RE.fullmatch(label or ""):
        raise TokenLabelError(f"非法 label：{label!r}（须匹配 ^[a-z0-9-]{{1,32}}$）")
    if not allow_reserved and label == RESERVED_LABEL:
        raise TokenLabelError(f"label {RESERVED_LABEL!r} 是保留字，不可创建/吊销")


@_serialized
def create_token(label: str, *, scopes: list[str], expires_at: str | None = None) -> str:
    """新建一条 token 记录，返回明文（仅此一次，调用方负责展示后立即丢弃）。"""
    _validate_label(label)
    if expiry_state(expires_at) == "invalid_expiry":
        raise ValueError("到期时间无效，请使用 ISO 8601 日期时间")
    expand_scopes(scopes)  # 校验 scope/profile 名称合法，展开结果本身不需要
    entries = _read_raw(for_update=True)
    if any(e.get("label") == label for e in entries):
        raise TokenLabelError(f"label {label!r} 已存在")
    raw = _generate_plaintext()
    entries.append({
        "label": label,
        "hash": hash_token(raw),
        "scopes": list(scopes),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "expires_at": expires_at,
        "disabled": False,
    })
    _write_raw(entries)
    return raw


@_serialized
def rotate_token(label: str) -> str:
    """给已有 label 换新 token 值，scope 不变，返回新明文（仅此一次）。旧值立即失效。"""
    _validate_label(label, allow_reserved=False)
    entries = _read_raw(for_update=True)
    for entry in entries:
        if entry.get("label") == label:
            raw = _generate_plaintext()
            entry["hash"] = hash_token(raw)
            _write_raw(entries)
            return raw
    raise KeyError(label)


@_serialized
def set_disabled(label: str, disabled: bool) -> bool:
    """启用/停用 token（标记，不删除）。返回是否找到该 label。"""
    _validate_label(label, allow_reserved=False)
    entries = _read_raw(for_update=True)
    found = False
    for entry in entries:
        if entry.get("label") == label:
            entry["disabled"] = disabled
            found = True
            break
    if found:
        _write_raw(entries)
    return found


@_serialized
def delete_token(label: str) -> bool:
    """吊销一条 token（物理删除）。返回是否真的删除了（label 不存在返回 False）。"""
    _validate_label(label, allow_reserved=False)
    entries = _read_raw(for_update=True)
    remaining = [e for e in entries if e.get("label") != label]
    if len(remaining) == len(entries):
        return False
    _write_raw(remaining)
    return True
