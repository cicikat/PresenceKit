"""Credential Vault: encrypted-at-rest owner credentials (PR-3, §1.1).

Single home for every vault concern: encrypted persistence, the fill-in
request ledger, last-hop sandbox injection material and the metadata-only
views the LLM tools are allowed to see.

Security invariants:
- ``secret_value`` is only ever stored as Fernet ciphertext (AES-128-CBC +
  HMAC from ``cryptography``); plaintext never touches disk, config.yaml,
  memory/episodic/prompt layers, tool results or audit logs.
- Master key resolution order: ``PRESENCEKIT_VAULT_KEY`` env, then a local
  private random seed file (generated once, mode 0600), then a configured
  non-placeholder ``admin.secret_key``.  With no valid key source the vault
  is fail-closed: saves and decrypts raise ``vault_key_unavailable`` and
  nothing falls back to plaintext storage.
- The metadata surface (``list_credentials`` / tool output) contains only
  ``credential_id, label, kind, site_name, url, username, notes, enabled``
  — never plaintext and never ciphertext.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import logging
import os
import re
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from core.safe_write import safe_append_jsonl, safe_write_json
from core.sandbox import get_paths
from core.scoped_file_lock import file_lock

logger = logging.getLogger(__name__)

VAULT_SCHEMA_VERSION = 1
KINDS = frozenset({"password", "api_key", "token", "cookie", "ssh_key", "other"})
REQUEST_STATUSES = frozenset({"pending", "submitted", "cancelled", "expired"})
REQUEST_TTL_S = 1800.0
_METADATA_KEYS = (
    "credential_id", "label", "kind", "site_name", "url", "username",
    "notes", "enabled",
)
_PLACEHOLDER_SECRETS = frozenset({
    "", "your_admin_secret", "placeholder", "change-me", "changeme",
    "secret", "test-only-placeholder",
})

_LOCK = threading.RLock()
_FERNET: Any = None
_FERNET_SOURCE: str = ""


class VaultError(RuntimeError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# ── Master key resolution (fail-closed) ─────────────────────────────────────

def _derive_fernet(material: str):
    from cryptography.fernet import Fernet

    digest = hashlib.sha256(
        b"presencekit-credential-vault-v1\0" + material.encode("utf-8")
    ).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def _env_material() -> str:
    raw = str(os.environ.get("PRESENCEKIT_VAULT_KEY") or "").strip()
    if not raw:
        return ""
    # A ready-made Fernet key is accepted verbatim; anything else is a
    # passphrase and goes through the same KDF as every other source.
    try:
        from cryptography.fernet import Fernet

        Fernet(raw.encode("ascii"))
        return f"env-fernet:{raw}"
    except Exception:
        return f"env-passphrase:{raw}"


def _seed_material() -> str:
    """Read the local private seed, generating it once (mode 0600)."""
    path = get_paths().credential_vault_seed_file()
    try:
        if path.is_file():
            material = path.read_text(encoding="utf-8").strip()
            if len(material) >= 32:
                return f"seed:{material}"
    except OSError:
        pass
    material = uuid.uuid4().hex + uuid.uuid4().hex
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(fd, (material + "\n").encode("utf-8"))
        finally:
            os.close(fd)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    except FileExistsError:
        # Lost a creation race: read what the other writer landed.
        try:
            existing = path.read_text(encoding="utf-8").strip()
        except OSError:
            existing = ""
        if len(existing) >= 32:
            return f"seed:{existing}"
        raise VaultError("vault_key_unavailable")
    except OSError as exc:
        raise VaultError("vault_key_unavailable") from exc
    return f"seed:{material}"


def _admin_secret_material() -> str:
    try:
        from core.config_loader import get_config

        config = get_config()
    except Exception:
        return ""
    admin = config.get("admin") if isinstance(config, dict) else None
    secret = str((admin or {}).get("secret_key") or "").strip()
    if secret.lower() in _PLACEHOLDER_SECRETS or len(secret) < 8:
        return ""
    return f"admin-secret:{secret}"


def _fernet():
    """Resolve (and cache) the Fernet instance; VaultError when keyless."""
    global _FERNET, _FERNET_SOURCE
    with _LOCK:
        if _FERNET is not None:
            return _FERNET
        for source, loader in (
            ("env", _env_material),
            ("seed", _seed_material),
            ("admin_secret", _admin_secret_material),
        ):
            try:
                material = loader()
            except VaultError:
                material = ""
            if material:
                _FERNET = _derive_fernet(material)
                _FERNET_SOURCE = source
                return _FERNET
        raise VaultError("vault_key_unavailable")


def key_source() -> str:
    """Which key source is active ('' when the vault is keyless)."""
    try:
        _fernet()
    except VaultError:
        return ""
    return _FERNET_SOURCE


def readiness(config: dict[str, Any] | None = None) -> dict:
    """Observe the active process only. key_source() would create a seed."""
    with _LOCK:
        initialized = _FERNET is not None
    return {"tool_permission": vault_enabled(config),
            "key_service": "initialized" if initialized else "unknown"}


def reset_key_cache_for_tests() -> None:
    global _FERNET, _FERNET_SOURCE
    with _LOCK:
        _FERNET = None
        _FERNET_SOURCE = ""


def vault_enabled(config: dict[str, Any] | None = None) -> bool:
    """Tool gate, same style as ``sandbox.enabled``: a ``credential_vault``
    config block may disable the vault; absent config means available."""
    if config is None:
        try:
            from core.config_loader import get_config

            config = get_config()
        except Exception:
            config = {}
    block = config.get("credential_vault") if isinstance(config, dict) else None
    if isinstance(block, dict) and "enabled" in block:
        return bool(block.get("enabled"))
    return True


# ── Encrypted store ─────────────────────────────────────────────────────────

def _vault_path() -> Path:
    return get_paths().credential_vault_file()


@contextmanager
def _transaction():
    # The ledger and store share one lock, including across admin workers.
    try:
        with _LOCK, file_lock(_vault_path().with_suffix(".lock")):
            yield
    except OSError as exc:
        raise VaultError("vault_store_write_failed") from exc


def _load_store() -> dict[str, Any]:
    path = _vault_path()
    if not path.is_file():
        return {"version": VAULT_SCHEMA_VERSION, "credentials": []}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise VaultError("vault_store_corrupt") from exc
    if (not isinstance(raw, dict) or not isinstance(raw.get("credentials"), list)
            or not isinstance(raw.get("request_bindings", {}), dict)):
        raise VaultError("vault_store_corrupt")
    return raw


def _save_store(store: dict[str, Any]) -> None:
    path = _vault_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if not safe_write_json(path, store, keep_bak=False):
        raise VaultError("vault_store_write_failed")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _encrypt(secret_value: str) -> str:
    token = _fernet().encrypt(str(secret_value).encode("utf-8"))
    return token.decode("ascii")


def _decrypt(ciphertext: str) -> str:
    fernet = _fernet()
    try:
        return fernet.decrypt(str(ciphertext).encode("ascii")).decode("utf-8")
    except Exception as exc:
        raise VaultError("vault_decrypt_failed") from exc


def _find(store: dict[str, Any], credential_id: str) -> dict[str, Any] | None:
    for item in store.get("credentials") or []:
        if isinstance(item, dict) and item.get("credential_id") == credential_id:
            return item
    return None


def _metadata(item: dict[str, Any]) -> dict[str, Any]:
    return {key: item.get(key) for key in _METADATA_KEYS}


def _validate_kind(kind: str) -> str:
    value = str(kind or "password").strip().lower()
    if value not in KINDS:
        raise VaultError("credential_kind_invalid")
    return value


# ── CRUD (internal API; plaintext only leaves via reveal/injection) ─────────

def _new_record(
    *,
    label: str,
    secret_value: str,
    kind: str = "password",
    site_name: str = "",
    url: str = "",
    username: str = "",
    notes: str = "",
    enabled: bool = True,
) -> dict[str, Any]:
    label = str(label or "").strip()
    if not label:
        raise VaultError("credential_label_required")
    if not str(secret_value or ""):
        raise VaultError("credential_secret_required")
    kind = _validate_kind(kind)
    ciphertext = _encrypt(str(secret_value))
    now = time.time()
    item = {
        "credential_id": "cred_" + uuid.uuid4().hex[:12],
        "label": label,
        "kind": kind,
        "site_name": str(site_name or ""),
        "url": str(url or ""),
        "username": str(username or ""),
        "notes": str(notes or ""),
        "secret_ciphertext": ciphertext,
        "enabled": bool(enabled),
        "created_at": now,
        "updated_at": now,
    }
    return item


def create_credential(**fields: Any) -> dict[str, Any]:
    with _transaction():
        item = _new_record(**fields)
        store = _load_store()
        store["credentials"].append(item)
        _save_store(store)
    return _metadata(item)


def list_credentials(*, include_presence: bool = False) -> list[dict[str, Any]]:
    """Metadata-only list: no plaintext, no ciphertext, ever."""
    store = _load_store()
    return [
        dict(_metadata(item), secret_set=bool(item.get("secret_ciphertext"))) if include_presence else _metadata(item)
        for item in store.get("credentials") or []
        if isinstance(item, dict)
    ]


def get_credential_metadata(credential_id: str) -> dict[str, Any] | None:
    item = _find(_load_store(), str(credential_id or ""))
    return _metadata(item) if item is not None else None


def reveal_secret(credential_id: str) -> str:
    """Explicit one-shot decrypt for the owner's own reveal action."""
    item = _find(_load_store(), str(credential_id or ""))
    if item is None:
        raise VaultError("credential_not_found")
    return _decrypt(str(item.get("secret_ciphertext") or ""))


def update_credential(credential_id: str, **fields: Any) -> dict[str, Any]:
    with _transaction():
        store = _load_store()
        item = _find(store, str(credential_id or ""))
        if item is None:
            raise VaultError("credential_not_found")
        for key in ("label", "site_name", "url", "username", "notes"):
            if key in fields and fields[key] is not None:
                item[key] = str(fields[key])
        if "kind" in fields and fields["kind"] is not None:
            item["kind"] = _validate_kind(str(fields["kind"]))
        if "enabled" in fields and fields["enabled"] is not None:
            item["enabled"] = bool(fields["enabled"])
        if fields.get("secret_value"):
            item["secret_ciphertext"] = _encrypt(str(fields["secret_value"]))
        item["updated_at"] = time.time()
        _save_store(store)
    return _metadata(item)


def delete_credential(credential_id: str) -> bool:
    with _transaction():
        store = _load_store()
        before = len(store.get("credentials") or [])
        store["credentials"] = [
            item for item in store.get("credentials") or []
            if not (isinstance(item, dict) and item.get("credential_id") == credential_id)
        ]
        if len(store["credentials"]) == before:
            return False
        _save_store(store)
    return True


# ── Audit (metadata only; mirrors admin.audit's jsonl convention) ───────────

def record_audit(
    event: str, *, credential_id: str = "", request_id: str = "",
    source: str = "", result: str = "ok",
) -> None:
    record = {
        "ts": time.time(),
        "event": str(event),
        "label": "credential-vault",
        "credential_id": credential_id if re.fullmatch(r"cred_[0-9a-f]{12}", credential_id) else "",
        "request_id": request_id if re.fullmatch(r"creq_[0-9a-f]{16}", request_id) else "",
        "result": result,
        "source": str(source or ""),
    }
    try:
        safe_append_jsonl(get_paths().auth_audit_log(), record)
    except Exception:
        logger.warning("vault audit append failed")


# ── Last-hop injection material ─────────────────────────────────────────────

def _safe_alias(item: dict[str, Any], used: set[str]) -> str:
    base = str(item.get("site_name") or "") or str(item.get("label") or "")
    if not base:
        host = re.sub(r"^https?://", "", str(item.get("url") or "")).split("/")[0]
        base = host.split(":")[0].split(".")[0]
    alias = re.sub(r"[^A-Za-z0-9]+", "_", base).strip("_").upper()[:32] or "CRED"
    candidate, n = alias, 2
    while candidate in used:
        candidate = f"{alias}_{n}"
        n += 1
    used.add(candidate)
    return candidate


def build_injection(credential_ids: list[str]) -> dict[str, Any]:
    """Resolve ids to one-shot env material for a single sandbox session.

    Every id must exist and be enabled; any miss rejects the whole set with
    ``credential_disabled_or_missing``.  The returned plaintext lives only
    in the caller's in-process provider env construction — it is never
    persisted and never enters an LLM message (only ``handles`` metadata
    may be described to the subagent).
    """
    env: dict[str, str] = {}
    handles: list[dict[str, Any]] = []
    secrets: list[str] = []
    used: set[str] = set()
    store = _load_store()
    for credential_id in credential_ids or []:
        item = _find(store, str(credential_id or ""))
        if item is None or not item.get("enabled", False):
            raise VaultError("credential_disabled_or_missing")
        secret = _decrypt(str(item.get("secret_ciphertext") or ""))
        alias = _safe_alias(item, used)
        env_name = f"PK_CRED_{alias}"
        env[env_name] = secret
        if item.get("username"):
            env[f"{env_name}_USERNAME"] = str(item["username"])
        if item.get("url"):
            env[f"{env_name}_URL"] = str(item["url"])
        secrets.append(secret)
        handles.append({
            "env_name": env_name,
            "credential_id": item["credential_id"],
            "label": item.get("label") or "",
            "site_name": item.get("site_name") or "",
            "url": item.get("url") or "",
            "username": item.get("username") or "",
        })
    return {"env": env, "handles": handles, "secrets": secrets}


def format_handles_note(handles: list[dict[str, Any]]) -> str:
    """The only credential text a sandbox subagent may see: handle names."""
    if not handles:
        return ""
    parts = []
    for handle in handles:
        where = handle.get("url") or handle.get("site_name") or handle.get("label") or ""
        user = handle.get("username") or ""
        suffix = f" (for {where}" if where else " ("
        if user:
            suffix += f", user: {user}"
        parts.append(f"${handle['env_name']}{suffix})")
    return "Available credential handles: " + "; ".join(parts)


# ── Fill-in request ledger ──────────────────────────────────────────────────

def _requests_path() -> Path:
    return get_paths().credential_vault_requests_file()


def _load_requests() -> dict[str, Any]:
    path = _requests_path()
    if not path.is_file():
        return {"version": VAULT_SCHEMA_VERSION, "requests": []}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise VaultError("vault_requests_corrupt") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("requests"), list):
        raise VaultError("vault_requests_corrupt")
    # Recover an interrupted submit. Only the encrypted store's atomic
    # replacement commits a binding. Its private receipt survives deletion.
    staged = [r for r in raw["requests"] if isinstance(r, dict) and "_binding" in r]
    if staged:
        receipts = _load_store().get("request_bindings", {})
        for item in staged:
            candidate = item.pop("_binding")
            if candidate and receipts.get(item.get("credential_request_id")) == candidate:
                item.update(status="submitted", submitted_credential_id=candidate)
            else:
                item.update(status="pending", submitted_credential_id="")
        # Persist on the next write. Even during a ledger outage a committed
        # receipt must remain visible for reads and idempotent retries.
    return raw


def _save_requests(ledger: dict[str, Any]) -> None:
    path = _requests_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if not safe_write_json(path, ledger, keep_bak=False):
        raise VaultError("vault_store_write_failed")


def _request_public(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "credential_request_id": item.get("credential_request_id"),
        "label": item.get("label") or "",
        "kind": item.get("kind") or "password",
        "site_name": item.get("site_name") or "",
        "url": item.get("url") or "",
        "username": item.get("username") or "",
        "notes": item.get("notes") or "",
        "sandbox_task_id": item.get("sandbox_task_id") or "",
        "status": item.get("status") or "pending",
        "created_at": item.get("created_at"),
        "expires_at": item.get("expires_at"),
        "submitted_credential_id": item.get("submitted_credential_id") or "",
    }


def _expired(item: dict[str, Any], now: float) -> bool:
    try:
        expiry = float(item.get("expires_at") or 0)
    except (TypeError, ValueError, OverflowError):
        return True
    return not math.isfinite(expiry) or expiry <= now


def _expire_stale(ledger: dict[str, Any]) -> bool:
    now = time.time()
    changed = False
    for item in ledger.get("requests") or []:
        if (
            isinstance(item, dict)
            and item.get("status") == "pending"
            and _expired(item, now)
        ):
            item["status"] = "expired"
            changed = True
    return changed


def create_request(
    *,
    label: str,
    url: str = "",
    username: str = "",
    notes: str = "",
    kind: str = "password",
    site_name: str = "",
    sandbox_task_id: str = "",
) -> dict[str, Any]:
    label = str(label or "").strip()
    if not label:
        raise VaultError("credential_label_required")
    kind = _validate_kind(kind)
    now = time.time()
    item = {
        "credential_request_id": "creq_" + uuid.uuid4().hex[:16],
        "label": label,
        "kind": kind,
        "site_name": str(site_name or ""),
        "url": str(url or ""),
        "username": str(username or ""),
        "notes": str(notes or ""),
        "sandbox_task_id": str(sandbox_task_id or ""),
        "status": "pending",
        "created_at": now,
        "expires_at": now + REQUEST_TTL_S,
        "submitted_credential_id": "",
    }
    with _transaction():
        ledger = _load_requests()
        _expire_stale(ledger)
        ledger["requests"].append(item)
        _save_requests(ledger)
    return _request_public(item)


def _find_request(ledger: dict[str, Any], request_id: str) -> dict[str, Any] | None:
    for item in ledger.get("requests") or []:
        if isinstance(item, dict) and item.get("credential_request_id") == request_id:
            return item
    return None


def get_request(request_id: str) -> dict[str, Any] | None:
    with _transaction():
        ledger = _load_requests()
        if _expire_stale(ledger):
            _save_requests(ledger)
        item = _find_request(ledger, str(request_id or ""))
    return _request_public(item) if item is not None else None


def list_pending_requests() -> list[dict[str, Any]]:
    with _transaction():
        ledger = _load_requests()
        if _expire_stale(ledger):
            _save_requests(ledger)
        items = [
            _request_public(item)
            for item in ledger.get("requests") or []
            if isinstance(item, dict) and item.get("status") == "pending"
        ]
    return items


def cancel_request(request_id: str) -> dict[str, Any]:
    with _transaction():
        ledger = _load_requests()
        _expire_stale(ledger)
        item = _find_request(ledger, str(request_id or ""))
        if item is None:
            raise VaultError("credential_request_not_found")
        if item.get("status") != "pending":
            raise VaultError("credential_request_not_pending")
        item["status"] = "cancelled"
        _save_requests(ledger)
    return _request_public(item)


def _check_target(request: dict[str, Any], fields: dict[str, Any]) -> None:
    # Omitted prefilled data is supported by older clients. A caller may
    # complete missing fields, not re-target a submitted task.
    for key in ("label", "kind", "url", "site_name", "username"):
        expected = str(request.get(key) or "")
        if expected and fields.setdefault(key, expected) != expected:
            raise VaultError("request_conflict")
    fields.setdefault("notes", request.get("notes") or "")


def submit_request(
    request_id: str, **fields: Any,
) -> tuple[dict[str, Any], dict[str, Any], bool]:
    """Return (metadata, public request, newly committed) under one lock."""
    with _transaction():
        ledger = _load_requests()
        request = _find_request(ledger, request_id)
        if request is None:
            raise VaultError("credential_request_not_found")
        if _expire_stale(ledger):
            _save_requests(ledger)
        if request.get("status") not in ("pending", "submitted"):
            raise VaultError("credential_request_not_pending")
        _check_target(request, fields)
        store = _load_store()
        if request["status"] == "submitted":
            item = _find(store, request.get("submitted_credential_id"))
            if not item or any(item.get(k) != v for k, v in fields.items() if k != "secret_value"):
                raise VaultError("request_conflict")
            if not hmac.compare_digest(
                _decrypt(item["secret_ciphertext"]).encode(), fields["secret_value"].encode()
            ):
                raise VaultError("request_conflict")
            return _metadata(item), _request_public(request), False

        receipts = store.setdefault("request_bindings", {})
        if request_id in receipts:
            raise VaultError("request_conflict")
        item = _new_record(**fields)
        credential_id = item["credential_id"]
        request.update(status="submitting", _binding=credential_id)
        _save_requests(ledger)
        if _expired(request, time.time()):
            raise VaultError("credential_request_not_pending")
        receipts[request_id] = credential_id
        store["credentials"].append(item)
        _save_store(store)
        request.pop("_binding")
        request.update(status="submitted", submitted_credential_id=credential_id)
        try:
            _save_requests(ledger)
        except (VaultError, OSError):
            # Acknowledgement failed after commit; _load_requests repairs it.
            logger.warning("vault request acknowledgement deferred")
        return _metadata(item), _request_public(request), True


# ── Owner notifications (signals + channel broadcast; metadata only) ────────

def _sandbox_task_scope(sandbox_task_id: str) -> tuple[str, str] | None:
    """Locate a sandbox task record's (uid, char_id) without importing the
    task layer at module import time."""
    if not sandbox_task_id:
        return None
    try:
        from core.agent_runtime import sandbox_store

        for record in sandbox_store.iter_all_records(limit=500):
            if record.get("task_id") == sandbox_task_id:
                return str(record.get("uid") or ""), str(record.get("char_id") or "")
    except Exception:
        logger.warning("vault sandbox scope lookup failed", exc_info=True)
    return None


def emit_request_signal(request: dict[str, Any], event: str) -> None:
    """Wake/notify the main brain through the existing Autonomy signal queue.

    Used when a request tied to a sandbox task is submitted or cancelled:
    the main brain decides whether to call reply_sandbox_task (submission)
    or re-dispatch (cancellation).  Evidence carries metadata only.
    """
    sandbox_task_id = str(request.get("sandbox_task_id") or "")
    scope = _sandbox_task_scope(sandbox_task_id)
    if scope is None:
        return
    uid, char_id = scope
    try:
        from core.autonomy.models import ActionMode, Signal
        from core.autonomy.store import enqueue_signal

        signal = Signal(
            source=f"credential_request_{event}",
            reason=(
                "A credential fill-in request linked to a sandbox task was "
                f"{event}; the supervisor may need to resume or re-dispatch it."
            ),
            evidence=[{
                "fact": f"credential_request_{event}",
                "credential_request_id": request.get("credential_request_id"),
                "sandbox_task_id": sandbox_task_id,
                "submitted_credential_id": request.get("submitted_credential_id") or "",
                "source_ref": f"credential-request:{request.get('credential_request_id')}",
                "read_tool": "reply_sandbox_task",
            }],
            expiry=time.time() + 3600,
            priority=0.7,
            action_mode=ActionMode.TALK.value,
        )
        enqueue_signal(
            uid, char_id, signal,
            dedupe_key=f"credential-request:{request.get('credential_request_id')}:{event}",
        )
    except Exception:
        logger.warning("credential request signal failed", exc_info=True)


async def broadcast_credential_request(
    request: dict[str, Any], *, uid: str = "", char_id: str = ""
) -> dict[str, bool]:
    """Fan a fill-in request out over the existing owner channels.

    Desktop: WS ``credential_request`` event.  Mobile: the durable poll
    queue + relay socket path in channels/mobile.py.  The admin panel reads
    the same ledger via GET /vault/requests/pending.  Payload is prefill
    metadata only — never a secret.
    """
    payload = {
        "credential_request_id": request.get("credential_request_id"),
        "label": request.get("label") or "",
        "kind": request.get("kind") or "password",
        "site_name": request.get("site_name") or "",
        "url": request.get("url") or "",
        "username": request.get("username") or "",
        "notes": request.get("notes") or "",
        "sandbox_task_id": request.get("sandbox_task_id") or "",
        "expires_at": request.get("expires_at"),
    }
    delivered: dict[str, bool] = {}
    try:
        from channels import desktop_ws

        delivered["desktop"] = bool(await desktop_ws.push_credential_request(payload))
    except Exception:
        delivered["desktop"] = False
    try:
        from channels import registry as channel_registry

        channel = channel_registry.get("mobile")
        enqueue = getattr(channel, "enqueue_event", None)
        if enqueue is not None:
            await enqueue(
                "credential_request", payload,
                user_id=str(uid or ""), char_id=str(char_id or ""),
            )
            delivered["mobile"] = True
        else:
            delivered["mobile"] = False
    except Exception:
        delivered["mobile"] = False
    return delivered


def observability_snapshot() -> dict[str, Any]:
    """Counts only: no labels, no usernames, no secrets."""
    try:
        credentials = list_credentials()
    except VaultError:
        credentials = []
    try:
        pending = list_pending_requests()
    except VaultError:
        pending = []
    return {
        "key_configured": bool(key_source()),
        "key_source": key_source(),
        "credentials": len(credentials),
        "enabled": sum(1 for item in credentials if item.get("enabled")),
        "pending_requests": len(pending),
    }
