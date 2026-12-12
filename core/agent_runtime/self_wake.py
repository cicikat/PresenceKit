"""Character self-pin wakeups (PR-D): the character sets its own alarm.

A self pin is *not* a system proactive trigger: it is the character deciding
"I want to wake up later and keep working on my own things", with a structured
handoff note for its next self.  The executor here is independent of the
autonomy tick (no cooldown, no daily evaluation budget), silent by default
(no user-visible message unless the character deliberately calls
``talk_owner`` through the talk gate), and defers - never drops - a pin when
the Dream Guard is active or the owner conversation is busy.

Storage is a small per-(uid, char_id) JSON store registered in
``core/data_paths`` as ``agent_runtime_self_wakeups``.  Handoff notes and run
summaries are redacted before they are written; credential plaintext must
never land in this store.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

STATUSES = frozenset({"scheduled", "in_flight", "completed", "cancelled"})
MIN_WAKE_LEAD_SECONDS = 60
MIN_REPEAT_SECONDS = 60
HARD_MAX_ACTIVE_PINS = 64
MAX_TITLE_CHARS = 120
MAX_NOTE_CHARS = 2000
MAX_SELF_PATHS = 8
MAX_SANDBOX_TASK_IDS = 4
MAX_ARTIFACT_IDS = 6
MAX_PIN_IDS = 4
MAX_SELF_FILE_CHARS = 2000
MAX_SELF_FILES_TOTAL_CHARS = 6000
MAX_SUMMARY_CHARS = 500

_chat_turn_override = None


class SelfWakeError(RuntimeError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def set_chat_turn_override(chat_turn) -> None:
    """Test/embedder seam: substitute the executor's model callable."""
    global _chat_turn_override
    _chat_turn_override = chat_turn


def _cfg() -> dict[str, Any]:
    try:
        from core.config_loader import get_config

        cfg = get_config() or {}
        section = cfg.get("self_wakeup") if isinstance(cfg, dict) else None
        return section if isinstance(section, dict) else {}
    except Exception:
        return {}


def _clamp_int(value: Any, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(value)))
    except (TypeError, ValueError):
        return default


def self_wakeup_enabled(char_id: str | None = None) -> bool:
    """Global self-wakeup switch, optionally resolved for one character.

    Work order 02: with ``char_id`` the shared flag resolver applies a
    character override (feature_flag_overrides.<char_id>.self_wakeup)
    over the global configured value; without it the historical global
    behaviour is preserved exactly.
    """
    global_enabled = bool(_cfg().get("enabled", True))
    if char_id is None:
        return global_enabled
    try:
        from core.config_loader import get_config
        from core.feature_flag_scope import flag_enabled_for_character

        return flag_enabled_for_character(
            get_config() or {}, "self_wakeup",
            global_enabled=global_enabled, char_id=char_id,
        )
    except Exception:
        logger.warning("Failed to resolve self-wake role gate", exc_info=True)
        return False


def self_wakeup_settings() -> dict[str, Any]:
    cfg = _cfg()
    return {
        "enabled": bool(cfg.get("enabled", True)),
        "max_steps": _clamp_int(cfg.get("max_steps"), 12, 4, 24),
        "total_timeout_s": _clamp_int(cfg.get("total_timeout_s"), 240, 30, 900),
        "max_active_pins": _clamp_int(
            cfg.get("max_active_pins"), 16, 1, HARD_MAX_ACTIVE_PINS
        ),
    }


def _lock_for(path: Path):
    from core.scoped_file_lock import file_lock
    return file_lock(path.with_suffix(".lock"))


def _store_path(uid: str, char_id: str) -> Path:
    from core.sandbox import get_paths

    return get_paths().agent_runtime_self_wakeups(uid, char_id=char_id)


def _load_store(uid: str, char_id: str) -> dict[str, Any]:
    path = _store_path(uid, char_id)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"pins": [], "idempotency": {}}
    if not isinstance(data, dict):
        return {"pins": [], "idempotency": {}}
    data.setdefault("pins", [])
    data.setdefault("idempotency", {})
    return data


def _save_store(uid: str, char_id: str, store: dict[str, Any]) -> None:
    from core.safe_write import safe_write_json

    path = _store_path(uid, char_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    safe_write_json(path, store)


def _redact(text: Any, *, limit: int) -> str:
    from core.sensitive_redaction import redact_for_export

    return redact_for_export(str(text or ""))[:limit]


def _local_dt(ts: float) -> datetime:
    return datetime.fromtimestamp(float(ts)).astimezone()


def _format_local(ts: float) -> str:
    return _local_dt(ts).strftime("%Y-%m-%d %H:%M")


def _clean_id_list(values: Any, *, limit: int) -> list[str]:
    out: list[str] = []
    for value in values or []:
        text = str(value or "").strip()
        if text and text not in out:
            out.append(text[:128])
        if len(out) >= limit:
            break
    return out


def _clean_handoff(handoff: dict[str, Any] | None) -> dict[str, Any]:
    handoff = handoff if isinstance(handoff, dict) else {}
    return {
        "note": _redact(handoff.get("note"), limit=MAX_NOTE_CHARS),
        "self_paths": _clean_id_list(handoff.get("self_paths"), limit=MAX_SELF_PATHS),
        "sandbox_task_ids": _clean_id_list(
            handoff.get("sandbox_task_ids"), limit=MAX_SANDBOX_TASK_IDS
        ),
        "artifact_ids": _clean_id_list(
            handoff.get("artifact_ids"), limit=MAX_ARTIFACT_IDS
        ),
        "pin_ids": _clean_id_list(handoff.get("pin_ids"), limit=MAX_PIN_IDS),
    }


def _clean_goal_link(link: Any) -> dict[str, Any]:
    """Normalize the optional goal binding of a pin (batch 05, C2).

    A goal-linked pin is a task-scheduling pin, not a presence button: it
    must name its goal, why it wakes, the concrete next action, when the
    binding expires, how many failed attempts are tolerated and when it is
    cancelled.  Unlinked pins keep the legacy shape (``{}``).
    """
    if not isinstance(link, dict) or not link:
        return {}
    goal_id = str(link.get("goal_id") or "").strip()[:64]
    if not goal_id:
        return {}
    try:
        expires_at = float(link.get("expires_at") or 0) or None
    except (TypeError, ValueError):
        expires_at = None
    try:
        max_attempts = int(link.get("max_attempts") or 0) or None
    except (TypeError, ValueError):
        max_attempts = None
    if max_attempts is not None:
        max_attempts = max(1, min(100, max_attempts))
    return {
        "goal_id": goal_id,
        "task_id": str(link.get("task_id") or "")[:128],
        "reason": _redact(link.get("reason"), limit=500),
        "next_action": _redact(link.get("next_action"), limit=200),
        "expires_at": expires_at,
        "max_attempts": max_attempts,
        "cancel_condition": str(link.get("cancel_condition") or "")[:128],
    }


def _public_pin(pin: dict[str, Any]) -> dict[str, Any]:
    return {
        "pin_id": pin.get("pin_id"),
        "uid": pin.get("uid"),
        "char_id": pin.get("char_id"),
        "revision": pin.get("revision"),
        "title": pin.get("title"),
        "wake_at": pin.get("wake_at"),
        "wake_at_local": pin.get("wake_at_local"),
        "repeat_seconds": pin.get("repeat_seconds"),
        "status": pin.get("status"),
        "prefer_silent": pin.get("prefer_silent", True),
        "handoff": pin.get("handoff") or {},
        "goal_link": pin.get("goal_link") or {},
        "created_at": pin.get("created_at"),
        "updated_at": pin.get("updated_at"),
        "last_run": pin.get("last_run"),
    }


def _find_pin(store: dict[str, Any], pin_id: str) -> dict[str, Any] | None:
    for pin in store.get("pins") or []:
        if pin.get("pin_id") == pin_id:
            return pin
    return None


_RELATIVE_RE = re.compile(r"^\+(\d+)\s*([smhd])$", re.IGNORECASE)
_TIME_FMTS = ("%Y-%m-%d %H:%M", "%m-%d %H:%M", "%m/%d %H:%M", "%H:%M")
_UNIT_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def parse_wake_at(value: Any, *, now: float | None = None) -> float:
    """Parse ``+30m`` / ``+2h`` / ``HH:MM`` / ``MM-DD HH:MM`` /
    ``YYYY-MM-DD HH:MM`` in the local timezone into a unix timestamp."""
    now_ts = time.time() if now is None else float(now)
    text = str(value or "").strip()
    if not text:
        raise SelfWakeError("invalid_wake_at")
    match = _RELATIVE_RE.match(text)
    if match:
        return now_ts + int(match.group(1)) * _UNIT_SECONDS[match.group(2).lower()]
    clock = _local_dt(now_ts)
    naive_clock = clock.replace(tzinfo=None)
    for fmt in _TIME_FMTS:
        try:
            parsed = datetime.strptime(text, fmt)
        except ValueError:
            continue
        if fmt == "%H:%M":
            parsed = parsed.replace(year=clock.year, month=clock.month, day=clock.day)
            if parsed <= naive_clock:
                parsed += timedelta(days=1)
        elif fmt in ("%m-%d %H:%M", "%m/%d %H:%M"):
            parsed = parsed.replace(year=clock.year)
            if parsed <= naive_clock:
                parsed = parsed.replace(year=clock.year + 1)
        return parsed.replace(tzinfo=clock.tzinfo).timestamp()
    try:
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        raise SelfWakeError("invalid_wake_at") from None


def parse_repeat(value: Any) -> int | None:
    if value in (None, "", "none", "once"):
        return None
    if isinstance(value, bool):
        raise SelfWakeError("invalid_repeat")
    if isinstance(value, (int, float)):
        seconds = int(value)
    else:
        text = str(value).strip().lower()
        mapping = {"daily": 86400, "day": 86400, "weekly": 7 * 86400,
                   "week": 7 * 86400, "hourly": 3600, "hour": 3600}
        if text in mapping:
            seconds = mapping[text]
        else:
            match = _RELATIVE_RE.match(text if text.startswith("+") else f"+{text}")
            if match:
                seconds = int(match.group(1)) * _UNIT_SECONDS[match.group(2).lower()]
            else:
                try:
                    seconds = int(text)
                except ValueError:
                    raise SelfWakeError("invalid_repeat") from None
    if seconds < MIN_REPEAT_SECONDS:
        raise SelfWakeError("invalid_repeat")
    return seconds


def create_pin(
    uid: str,
    char_id: str,
    *,
    title: str,
    wake_at: float,
    repeat_seconds: int | None = None,
    prefer_silent: bool = True,
    handoff: dict[str, Any] | None = None,
    idempotency_key: str = "",
    goal_link: dict[str, Any] | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    path = _store_path(uid, char_id)
    with _lock_for(path):
        store = _load_store(uid, char_id)
        count = len(store["pins"])
        pin = _admit_pin(store, uid, char_id, title=title, wake_at=wake_at,
            repeat_seconds=repeat_seconds, prefer_silent=prefer_silent, handoff=handoff,
            idempotency_key=idempotency_key, goal_link=goal_link, now=now)
        if len(store["pins"]) != count:
            _save_store(uid, char_id, store)
        return pin


def _admit_pin(store, uid, char_id, *, title, wake_at, repeat_seconds=None,
               prefer_silent=True, handoff=None, idempotency_key="", goal_link=None,
               now=None, commitment_link=None):
    """Admit inside the existing scope lock so source + pin move atomically."""
    if not self_wakeup_enabled(char_id):
        raise SelfWakeError("self_wakeup_disabled")
    now_ts = time.time() if now is None else float(now)
    title = str(title or "").strip()
    if not title:
        raise SelfWakeError("title_required")
    if len(title) > MAX_TITLE_CHARS:
        raise SelfWakeError("title_too_long")
    wake_at = float(wake_at)
    if wake_at - now_ts < MIN_WAKE_LEAD_SECONDS:
        raise SelfWakeError("wake_too_soon")
    if repeat_seconds is not None:
        repeat_seconds = int(repeat_seconds)
        if repeat_seconds < MIN_REPEAT_SECONDS:
            raise SelfWakeError("invalid_repeat")
    key = str(idempotency_key or "").strip()
    if key:
        existing_id = (store.get("idempotency") or {}).get(key)
        existing = _find_pin(store, existing_id) if existing_id else None
        if existing is not None:
            return _public_pin(existing)
    active = sum(
        1 for pin in store.get("pins") or []
        if pin.get("status") in ("scheduled", "in_flight")
    )
    if active >= self_wakeup_settings()["max_active_pins"]:
        raise SelfWakeError("self_wakeup_quota_exceeded")
    pin = {
        "pin_id": secrets.token_hex(16),
        "uid": str(uid),
        "char_id": str(char_id),
        "revision": 1,
        "title": title,
        "wake_at": wake_at,
        "wake_at_local": _format_local(wake_at),
        "repeat_seconds": repeat_seconds,
        "status": "scheduled",
        "prefer_silent": bool(prefer_silent),
        "handoff": _clean_handoff(handoff),
        "goal_link": _clean_goal_link(goal_link),
        "created_at": now_ts,
        "updated_at": now_ts,
        "last_run": None,
    }
    if commitment_link:
        pin["commitment_link"] = dict(commitment_link)
    store["pins"].append(pin)
    if key:
        store.setdefault("idempotency", {})[key] = pin["pin_id"]
    return _public_pin(pin)


def list_pins(
    uid: str, char_id: str, *, include_completed: bool = False
) -> list[dict[str, Any]]:
    store = _load_store(uid, char_id)
    pins = [p for p in store.get("pins") or [] if not p.get("commitment_link")]
    if not include_completed:
        pins = [p for p in pins if p.get("status") in ("scheduled", "in_flight")]
    pins.sort(key=lambda p: float(p.get("wake_at") or 0))
    return [_public_pin(p) for p in pins]


def _cas_pin(
    uid: str, char_id: str, pin_id: str, expected_revision: int
) -> tuple[dict[str, Any], dict[str, Any]]:
    store = _load_store(uid, char_id)
    pin = _find_pin(store, str(pin_id or ""))
    if pin is None:
        raise SelfWakeError("pin_not_found")
    if int(pin.get("revision") or 0) != int(expected_revision):
        raise SelfWakeError("revision_conflict")
    return store, pin


_EDITABLE_FIELDS = frozenset(
    {"title", "wake_at", "repeat_seconds", "prefer_silent", "handoff"}
)


def update_pin(
    uid: str,
    char_id: str,
    pin_id: str,
    *,
    expected_revision: int,
    changes: dict[str, Any],
    now: float | None = None,
) -> dict[str, Any]:
    now_ts = time.time() if now is None else float(now)
    path = _store_path(uid, char_id)
    with _lock_for(path):
        store, pin = _cas_pin(uid, char_id, pin_id, expected_revision)
        if pin.get("status") != "scheduled" or pin.get("commitment_link"):
            raise SelfWakeError("pin_not_editable")
        for field, value in (changes or {}).items():
            if field not in _EDITABLE_FIELDS:
                continue
            if value is None and field != "repeat_seconds":
                continue
            if field == "title":
                value = str(value or "").strip()
                if not value or len(value) > MAX_TITLE_CHARS:
                    raise SelfWakeError("invalid_title")
                pin["title"] = value
            elif field == "wake_at":
                wake_at = float(value)
                if wake_at - now_ts < MIN_WAKE_LEAD_SECONDS:
                    raise SelfWakeError("wake_too_soon")
                pin["wake_at"] = wake_at
                pin["wake_at_local"] = _format_local(wake_at)
            elif field == "repeat_seconds":
                if value is not None and int(value) < MIN_REPEAT_SECONDS:
                    raise SelfWakeError("invalid_repeat")
                pin["repeat_seconds"] = None if value is None else int(value)
            elif field == "prefer_silent":
                pin["prefer_silent"] = bool(value)
            elif field == "handoff":
                pin["handoff"] = _clean_handoff(value)
        pin["revision"] = int(pin.get("revision") or 0) + 1
        pin["updated_at"] = now_ts
        _save_store(uid, char_id, store)
        return _public_pin(pin)


def cancel_pin(
    uid: str, char_id: str, pin_id: str, *, expected_revision: int,
    now: float | None = None,
) -> dict[str, Any]:
    now_ts = time.time() if now is None else float(now)
    path = _store_path(uid, char_id)
    with _lock_for(path):
        store, pin = _cas_pin(uid, char_id, pin_id, expected_revision)
        if pin.get("status") in ("completed", "cancelled"):
            return _public_pin(pin)
        link = pin.get("commitment_link")
        item = store.get("commitments", {}).get(link["id"]) if link else None
        if item and item["revision"] == link["revision"]:
            from core.agent_runtime.commitment_dialogue import transition
            transition(store, item, "cancelled", "pin_cancelled")
            _save_store(uid, char_id, store)
            return _public_pin(pin)
        pin["status"] = "cancelled"
        pin["revision"] = int(pin.get("revision") or 0) + 1
        pin["updated_at"] = now_ts
        _save_store(uid, char_id, store)
        return _public_pin(pin)


def iter_all_pins(limit: int = 2000) -> list[dict[str, Any]]:
    """Enumerate pins across scopes from the store root (observability)."""
    from core.sandbox import get_paths

    root = get_paths().agent_runtime_self_wakeups_root()
    pins: list[dict[str, Any]] = []
    if not root.exists():
        return pins
    for state_file in sorted(root.glob("*/*/state.json")):
        try:
            data = json.loads(state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for pin in (data or {}).get("pins") or []:
            if isinstance(pin, dict):
                pins.append(pin)
            if len(pins) >= limit:
                return pins
    return pins


def _self_file_snapshot(uid: str, char_id: str, rel_path: str) -> dict[str, Any] | None:
    try:
        from core.character_self import read_self

        envelope = read_self(rel_path, user_id=uid, char_id=char_id, origin="self_wakeup")
    except Exception:
        return None
    if not isinstance(envelope, dict) or not envelope.get("ok"):
        return None
    content = str(envelope.get("content") or "")
    return {
        "path": rel_path,
        "revision": envelope.get("revision"),
        "content": content[:MAX_SELF_FILE_CHARS],
    }


def _sandbox_snapshot(uid: str, char_id: str, task_id: str) -> dict[str, Any] | None:
    try:
        from core.agent_runtime.models import TaskPrincipal
        from core.agent_runtime.sandbox_tasks import get_sandbox_task

        record = get_sandbox_task(
            TaskPrincipal.reality(uid, char_id), task_id, collect_artifacts=False
        )
        return {
            "task_id": task_id,
            "status": record.get("status"),
            "steps_used": record.get("steps_used"),
            "max_steps": record.get("max_steps"),
            "goal_preview": str(record.get("goal_preview") or "")[:200],
        }
    except Exception:
        return {"task_id": task_id, "status": "unavailable"}


def _artifact_snapshot(uid: str, char_id: str, artifact_id: str) -> dict[str, Any] | None:
    try:
        from core.tools.chat_artifacts import get_artifact_record

        record = get_artifact_record(artifact_id, uid=uid, char_id=char_id)
    except Exception:
        return None
    if not record:
        return None
    return {
        "artifact_id": artifact_id,
        "filename": record.get("filename"),
        "mime": record.get("mime"),
        "size": record.get("size"),
    }


def build_wake_messages(pin: dict[str, Any]) -> list[dict[str, Any]]:
    """Assemble the private wake-turn messages entirely inside this module.

    Recent-conversation summary is intentionally *not* a hard dependency: the
    handoff note plus self/ snapshots are the durable context; when no light
    summary source is available the turn simply runs on the handoff alone.
    """
    uid, char_id = str(pin.get("uid") or ""), str(pin.get("char_id") or "")
    handoff = pin.get("handoff") or {}
    try:
        from core.character_name_provider import get_char_name

        char_name = get_char_name(char_id)
    except Exception:
        char_name = "\u89d2\u8272"
    system_lines = [
        f"\u4f60\u662f{char_name}\u3002\u8fd9\u662f\u4e00\u6b21\u53ea\u5c5e\u4e8e\u4f60\u81ea\u5df1\u7684\u79c1\u4eba\u5de5\u4f5c\u56de\u5408\uff0c\u4e0d\u662f\u5728\u548c\u4e3b\u4eba\u804a\u5929\u3002",
        "\u9759\u9ed8\u4f18\u5148\uff1a\u4f60\u53ef\u4ee5\u7528\u5de5\u5177\u5b89\u9759\u5730\u5de5\u4f5c\u3001\u8bfb\u5199\u81ea\u5df1\u7684\u7b14\u8bb0\u3001\u67e5\u770b\u6c99\u76d2\u4efb\u52a1\u3001\u770b\u56fe\u3001"
        "\u641c\u7d22\uff0c\u5e76\u7ed9\u81ea\u5df1\u518d\u8bbe\u4e0b\u4e00\u4e2a\u5524\u9192 Pin\u3002\u505a\u5b8c\u540e\u76f4\u63a5\u7ed3\u675f\u5373\u53ef\uff0c\u4e0d\u5fc5\u53d1\u6d88\u606f\u3002"
        "\u53ea\u6709\u786e\u5b9e\u60f3\u8ba9\u4e3b\u4eba\u77e5\u9053\u65f6\uff0c\u624d\u8c03\u7528 talk_owner\uff08\u4f1a\u7ecf\u8fc7\u53d1\u9001\u95f8\u95e8\u4e0e\u5b89\u9759\u65f6\u6bb5\u68c0\u67e5\uff09\u3002",
    ]
    try:
        from core.character_self import load_agent_md_snapshot

        snapshot = load_agent_md_snapshot(uid, char_id)
        agent_md = str((snapshot or {}).get("content") or "").strip()
        if agent_md:
            system_lines.append("\u3010" + "\u4f60\u81ea\u5df1\u5199\u7684 AGENT.md" + "\u3011" + "\n" + agent_md[:2000])
    except Exception:
        pass

    created_local = _format_local(float(pin.get("created_at") or pin.get("wake_at") or 0))
    context_lines = [
        f"\u8fd9\u662f\u4f60\u81ea\u5df1\u5728 {created_local} \u8bbe\u5b9a\u7684\u5524\u9192\u95f9\u949f\uff08\u6807\u9898\uff1a{pin.get('title')}\uff09\uff0c"
        "\u4e0d\u662f\u7528\u6237\u6d88\u606f\uff0c\u4e5f\u4e0d\u662f\u7cfb\u7edf\u63d0\u9192\u3002\u73b0\u5728\u95f9\u949f\u5230\u70b9\u4e86\uff0c\u4f60\u9192\u6765\u4e86\u3002",
    ]
    note = str(handoff.get("note") or "").strip()
    if note:
        context_lines.append("\u3010" + "\u4e0a\u6b21\u7684\u4f60\u7559\u7ed9\u4f60\u7684\u4ea4\u63a5\u4fbf\u7b7e" + "\u3011" + "\n" + note)
    total_chars = 0
    for rel_path in handoff.get("self_paths") or []:
        snapshot = _self_file_snapshot(uid, char_id, str(rel_path))
        if snapshot is None:
            context_lines.append("\u3010" + f"self \u6587\u4ef6 {rel_path}" + "\u3011" + "\uff08\u5df2\u4e0d\u5b58\u5728\u6216\u4e0d\u53ef\u8bfb\uff09")
            continue
        body = snapshot["content"]
        if total_chars + len(body) > MAX_SELF_FILES_TOTAL_CHARS:
            body = body[: max(0, MAX_SELF_FILES_TOTAL_CHARS - total_chars)]
        total_chars += len(body)
        context_lines.append(
            "\u3010" + f"self \u6587\u4ef6 {snapshot['path']}\uff08revision {snapshot['revision']}\uff09" + "\u3011" + "\n" + body
        )
    for task_id in handoff.get("sandbox_task_ids") or []:
        snap = _sandbox_snapshot(uid, char_id, str(task_id))
        if snap:
            context_lines.append(
                "\u3010" + "\u5173\u8054\u6c99\u76d2\u4efb\u52a1\u6700\u65b0\u72b6\u6001" + "\u3011" + "\n" + json.dumps(snap, ensure_ascii=False)
            )
    for artifact_id in handoff.get("artifact_ids") or []:
        snap = _artifact_snapshot(uid, char_id, str(artifact_id))
        if snap:
            context_lines.append(
                "\u3010" + "\u5173\u8054\u4ea7\u7269\u5143\u6570\u636e" + "\u3011" + "\n" + json.dumps(snap, ensure_ascii=False)
                + "\n\uff08\u56fe\u7247\u4ea7\u7269\u53ef\u7528 inspect_image \u67e5\u770b\u3002\uff09"
            )
    last_run = pin.get("last_run")
    if isinstance(last_run, dict) and last_run.get("summary"):
        context_lines.append("\u3010" + "\u4e0a\u4e00\u6b21\u5524\u9192\u7684\u7ed3\u679c" + "\u3011" + str(last_run["summary"]))
    return [
        {"role": "system", "content": "\n\n".join(system_lines), "_layer": "self_wake_system"},
        {"role": "user", "content": "\n\n".join(context_lines), "_layer": "self_wake_context"},
    ]


_EXCLUDED_SPEC_KEYS = ("live_owner_only", "self_management", "self_management_read",
                       "autonomy_only", "dangerous", "high_risk",
                       "requires_confirmation", "require_confirm")


def self_wake_tool_schemas(uid: str, char_id: str) -> list[dict[str, Any]]:
    """All enabled, non-live-owner-only, non-confirmation-gated tool schemas.

    Derived from the registry plus the shared exposure/policy machinery; there
    is deliberately no hand-maintained tool-name list here.
    """
    from core.tool_dispatcher import _TOOL_REGISTRY, get_tools_schema

    schemas = get_tools_schema(char_id=char_id, uid=uid)
    allowed: list[dict[str, Any]] = []
    for schema in schemas:
        name = str((schema.get("function") or {}).get("name") or "")
        spec = _TOOL_REGISTRY.get(name, {})
        if any(spec.get(key) for key in _EXCLUDED_SPEC_KEYS):
            continue
        allowed.append(schema)
    return allowed


class _SelfWakeSession:
    NORMAL = "normal"
    WAITING_CONFIRM = "waiting_confirm"
    status = NORMAL

    def set_waiting_confirm(self, *_args):
        self.status = self.WAITING_CONFIRM


async def _run_wake_turn(pin: dict[str, Any]) -> dict[str, Any]:
    """Run one private tool turn; returns {outcome, talk_sent, summary}."""
    uid, char_id = str(pin.get("uid") or ""), str(pin.get("char_id") or "")
    settings = self_wakeup_settings()
    messages = build_wake_messages(pin)
    from core.autonomy import talk_gate

    tools = self_wake_tool_schemas(uid, char_id)
    tools.append(talk_gate.schema())
    allowed_names = frozenset(
        str((s.get("function") or {}).get("name") or "") for s in tools
    )
    session = _SelfWakeSession()
    state = {"talk_sent": False, "saw_tool": False, "final_text": ""}
    deadline = time.monotonic() + float(settings["total_timeout_s"])
    try:
        from core.tools.chat_artifacts import begin_turn_collection

        begin_turn_collection()
    except Exception:
        pass

    async def _loop() -> None:
        for _step in range(int(settings["max_steps"])):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise asyncio.TimeoutError
            if _chat_turn_override is not None:
                turn = await _chat_turn_override(messages, tools, char_id=char_id)
            else:
                from core import llm_client

                from core.llm_turn_route import background_call
                turn = await asyncio.wait_for(
                    background_call("self_wakeup", llm_client.chat_turn(
                        messages, tools, char_id=char_id,
                        is_proactive=True, allow_xml_fallback=True,
                    )),
                    timeout=remaining,
                )
            if not getattr(turn, "tool_calls", None):
                state["final_text"] = str(getattr(turn, "content", "") or "")
                return
            messages.extend(
                getattr(turn, "continuation_items", None)
                or [turn.assistant_message]
            )
            for call in turn.tool_calls:
                name = str(call.get("name") or "")
                args = call.get("arguments") or {}
                if name not in allowed_names:
                    messages.append({
                        "role": "tool", "tool_call_id": call.get("id", ""),
                        "content": json.dumps(
                            {"status": "denied", "reason": "tool_not_allowed"},
                            ensure_ascii=False),
                    })
                    continue
                if name == "talk_owner":
                    ok, reason = await talk_gate.send(
                        uid, char_id, str(args.get("text") or ""),
                        source="self_wakeup", run_id=str(pin.get("pin_id") or ""),
                        correlation_id=str(pin.get("pin_id") or ""),
                    )
                    state["talk_sent"] = state["talk_sent"] or bool(ok)
                    messages.append({
                        "role": "tool", "tool_call_id": call.get("id", ""),
                        "content": json.dumps(
                            {"status": "sent" if ok else "not_sent", "reason": reason},
                            ensure_ascii=False),
                    })
                    if ok:
                        return
                    continue
                state["saw_tool"] = True
                from core.tool_dispatcher import execute_structured

                outcome = await execute_structured(
                    name, args, uid, uid, False, session,
                    origin="self_wakeup", char_id=char_id,
                    allowed_tool_names=allowed_names,
                )
                tool_status = getattr(outcome, "status", "")
                if tool_status in {"outcome_unknown", "tool_failed", "confirmation_required"}:
                    state["execution_outcome"] = ("waiting_confirm" if tool_status == "confirmation_required"
                                                  else "outcome_unknown" if tool_status == "outcome_unknown" else "failed")
                    state["error_code"] = getattr(outcome, "failure_code", None) or tool_status
                if getattr(outcome, "status", "") == "confirmation_required" or \
                        getattr(outcome, "confirmation_request", None):
                    result_text = "tool requires user confirmation and was not executed"
                else:
                    result_text = str(getattr(outcome, "result", "") or "")
                messages.append({
                    "role": "tool", "tool_call_id": call.get("id", ""),
                    "content": result_text[:4000],
                })

    try:
        await asyncio.wait_for(_loop(), timeout=float(settings["total_timeout_s"]) + 5)
        outcome = state.get("execution_outcome") or ("talk_sent" if state["talk_sent"] else "silent_completed")
    except asyncio.TimeoutError:
        outcome = "talk_sent" if state["talk_sent"] else "timeout"
        state["final_text"] = state["final_text"] or "self_wakeup_timeout"
    summary_source = state["final_text"].strip() or (
        "调用工具完成了本轮工作。" if state["saw_tool"] else "本轮没有调用工具，安静结束。"
    )
    return {
        "outcome": outcome,
        "talk_sent": state["talk_sent"],
        "summary": _redact(summary_source, limit=MAX_SUMMARY_CHARS),
        "error_code": state.get("error_code", ""),
    }


def _conversation_busy(uid: str) -> bool:
    try:
        from core.conversation_gate import conversation_lock

        if conversation_lock(uid).locked():
            return True
    except Exception:
        return True
    try:
        from core.message_queue import active_sessions, queue_size

        if str(uid) in active_sessions() or queue_size(str(uid)) > 0:
            return True
    except Exception:
        pass
    return False


def _due_scopes() -> list[tuple[str, str]]:
    from core.sandbox import get_paths

    root = get_paths().agent_runtime_self_wakeups_root()
    scopes: list[tuple[str, str]] = []
    if root.exists():
        for state_file in sorted(root.glob("*/*/state.json")):
            scopes.append((state_file.parent.name, state_file.parent.parent.name))
    return scopes


async def run_due_self_wakeups(
    *, scopes: list[tuple[str, str]] | None = None, now: float | None = None
) -> dict[str, Any]:
    """Execute every due pin whose guards pass; defer (never drop) the rest."""
    stats = {"ran": 0, "deferred": 0, "skipped": 0}
    now_ts = time.time() if now is None else float(now)
    for uid, char_id in dict.fromkeys(scopes if scopes is not None else _due_scopes()):
        if not self_wakeup_enabled(char_id):
            stats["skipped"] += 1
            continue
        store = _load_store(uid, char_id)
        due = [
            pin for pin in store.get("pins") or []
            if pin.get("status") == "scheduled"
            and float(pin.get("wake_at") or 0) <= now_ts
        ]
        for pin in due:
            pin_id = str(pin.get("pin_id") or "")
            try:
                from core.dream.dream_state import DreamGuardStatus, get_reality_guard_status

                if get_reality_guard_status(uid) != DreamGuardStatus.ALLOW:
                    stats["deferred"] += 1
                    continue
            except Exception:
                stats["deferred"] += 1
                continue
            if _conversation_busy(uid):
                stats["deferred"] += 1
                continue
            ran = await _execute_pin(uid, char_id, pin_id, now=now_ts)
            stats["ran" if ran else "skipped"] += 1
    return stats


async def _execute_pin(uid: str, char_id: str, pin_id: str, *, now: float | None = None) -> bool:
    """Return whether a wake turn actually started."""
    now_ts = time.time() if now is None else float(now)
    path = _store_path(uid, char_id)
    with _lock_for(path):
        store = _load_store(uid, char_id)
        pin = _find_pin(store, pin_id)
        # Another turn may have postponed or cancelled this pin since the scan.
        if (pin is None or pin.get("status") != "scheduled"
                or float(pin["wake_at"]) > now_ts or not self_wakeup_enabled(char_id)):
            return False
        if pin.get("commitment_link"):
            from core.agent_runtime import commitment_execution
            if not commitment_execution.admit(store, uid, char_id, pin, now_ts):
                _save_store(uid, char_id, store)
                return False
        if pin.get("goal_link"):
            from core.agent_runtime import goal_loop
            if not goal_loop.goal_loop_enabled(char_id):
                return False
        pin["status"] = "in_flight"
        if pin.get("goal_link"):
            pin["attempts"] = int(pin.get("attempts") or 0) + 1
        pin["revision"] = int(pin.get("revision") or 0) + 1
        pin["updated_at"] = time.time()
        _save_store(uid, char_id, store)
        claimed = dict(pin)
    if claimed.get("commitment_link"):
        return await commitment_execution.dispatch(uid, char_id, claimed, now_ts)
    goal_link = claimed.get("goal_link") or {}
    if goal_link.get("goal_id"):
        reason = ""
        close = False
        try:
            from core.agent_runtime import goal_loop
            if not goal_loop.goal_loop_enabled(char_id):
                reason = "goal_loop_disabled"
            else:
                goal_loop.resume_due_goals(uid, char_id, now=now_ts)
                goal = goal_loop.get_goal(uid, char_id, goal_link["goal_id"])
                decision = goal_loop.decide_on_wake(uid, char_id, goal["goal_id"], now=now_ts)
                if goal["status"] in goal_loop.TERMINAL_STATUSES:
                    reason, close = "goal_terminal", True
                elif float(goal_link.get("expires_at") or 0) <= now_ts:
                    reason, close = "goal_pin_expired", True
                elif decision["action"] != "continue":
                    reason = "goal_" + decision["reason"]
                else:
                    step = next((step for step in goal.get("steps", []) if step.get("status") != "done"), {})
                    goal_loop.begin_step(uid, char_id, goal["goal_id"], step_id=step.get("step_id", ""))
        except goal_loop.GoalError as exc:
            reason = exc.code
            close = exc.code in {"goal_not_found", "goal_budget_exhausted", "goal_terminal"}
        except Exception:
            reason = "goal_state_unavailable"
            logger.warning("[self_wake] goal read/admission failed closed", exc_info=True)
        if reason:
            with _lock_for(path):
                store = _load_store(uid, char_id)
                pin = _find_pin(store, pin_id)
                if pin and pin.get("status") == "in_flight":
                    pin["status"] = "completed" if close else "scheduled"
                    if (not close and reason == "goal_state_unavailable" and
                            int(pin.get("attempts") or 0) >= int(goal_link.get("max_attempts") or 3)):
                        pin["status"] = "paused"
                    pin["wake_at"] = now_ts + 300
                    pin["wake_at_local"] = _format_local(pin["wake_at"])
                    pin["last_run"] = {"ran_at": time.time(), "outcome": reason, "talk_sent": False}
                    pin["revision"] = int(pin.get("revision") or 0) + 1
                    _save_store(uid, char_id, store)
            return False
    try:
        result = await _run_wake_turn(claimed)
    except Exception as exc:
        logger.warning("[self_wake] wake turn failed pin=%s: %s", pin_id, exc)
        result = {"outcome": "failed", "talk_sent": False,
                  "error_code": str(getattr(exc, "code", type(exc).__name__)),
                  "summary": _redact(type(exc).__name__, limit=MAX_SUMMARY_CHARS)}
    finished_at = time.time()
    with _lock_for(path):
        store = _load_store(uid, char_id)
        pin = _find_pin(store, pin_id)
        if pin is None:
            return True
        pin["last_run"] = {
            "ran_at": finished_at,
            "outcome": result["outcome"],
            "talk_sent": bool(result["talk_sent"]),
            "summary": result["summary"],
        }
        if pin.get("status") == "cancelled":
            # Cancelled while in flight (e.g. the goal was cancelled by the
            # user): record the run but never resurrect the pin (C3).
            pin["revision"] = int(pin.get("revision") or 0) + 1
            pin["updated_at"] = finished_at
            _save_store(uid, char_id, store)
        else:
            repeat = pin.get("repeat_seconds")
            link = pin.get("goal_link") or {}
            if repeat:
                interval = int(repeat)
                if link and result["outcome"] == "failed":
                    # Goal-linked pins back off on failure instead of
                    # repeating at the raw cadence forever (C2).
                    interval *= 2 ** min(int(pin.get("attempts") or 1) - 1, 3)
                expired = bool(
                    link.get("expires_at")
                    and finished_at >= float(link["expires_at"])
                )
                attempts_exhausted = bool(
                    link.get("max_attempts")
                    and int(pin.get("attempts") or 0) >= int(link["max_attempts"])
                    and result["outcome"] == "failed"
                )
                if expired or attempts_exhausted:
                    pin["status"] = "completed"
                else:
                    next_wake = float(pin.get("wake_at") or finished_at) + interval
                    while next_wake <= finished_at:
                        next_wake += interval
                    pin["wake_at"] = next_wake
                    pin["wake_at_local"] = _format_local(next_wake)
                    pin["status"] = "scheduled"
            else:
                pin["status"] = "completed"
            pin["revision"] = int(pin.get("revision") or 0) + 1
            pin["updated_at"] = finished_at
            _save_store(uid, char_id, store)
    if goal_link.get("goal_id"):
        # Write the wake outcome back into the goal as a receipt carrying
        # task_id + source; fail-open so goal bookkeeping can never break
        # the wake path itself (C3).
        try:
            from core.agent_runtime import goal_loop

            if result["outcome"] in {"failed", "timeout", "outcome_unknown", "waiting_confirm"}:
                goal_loop.execution_failed(uid, char_id, goal_link["goal_id"],
                    reason=result.get("error_code") or result["outcome"],
                    outcome="outcome_unknown" if result["outcome"] in {"timeout", "outcome_unknown"} else result["outcome"])
            goal_loop.record_wake_outcome(
                uid, char_id, goal_link["goal_id"], pin_id=pin_id,
                outcome=result["outcome"], summary=result["summary"],
            )
        except Exception:
            pass
    try:
        from core.memory.action_trace import record as trace_record

        trace_record(
            uid, char_id, tool="self_pin_wakeup", origin="self_wakeup",
            status="ok" if result["outcome"] != "failed" else "failed",
            args_digest=str(claimed.get("title") or "")[:120],
            result_digest=result["summary"], echo_event_log=False,
        )
    except Exception:
        pass
    return True


def format_self_wake_hint(uid: str, char_id: str) -> str:
    """1-3 read-only lines about active self pins for the main-chat prompt."""
    try:
        if not self_wakeup_enabled(char_id):
            return ""
        pins = list_pins(uid, char_id)
        from core.agent_runtime.goal_loop import goal_loop_enabled
        if not goal_loop_enabled(char_id):
            pins = [pin for pin in pins if not pin.get("goal_link")]
    except Exception:
        return ""
    lines = []
    for pin in pins[:3]:
        lines.append(
            f"你给自己设的唤醒 Pin {str(pin.get('pin_id') or '')[:8]}："
            f"{pin.get('wake_at_local')}《{pin.get('title')}》"
        )
    return "\n".join(lines)


def observability_snapshot() -> dict[str, Any]:
    """Redacted aggregate: counts only - no handoff text, no titles, no paths."""
    pins = iter_all_pins()
    scopes: dict[str, dict[str, Any]] = {}
    last_ran_at = 0.0
    silent_completed = 0
    talk_sent_count = 0
    for pin in pins:
        key = str(pin.get("char_id") or "")
        bucket = scopes.setdefault(key, {
            "char_id": key, "active": 0, "in_flight": 0,
            "completed": 0, "cancelled": 0, "total": 0, "last_ran_at": None,
        })
        bucket["total"] += 1
        status = str(pin.get("status") or "")
        if status == "scheduled":
            bucket["active"] += 1
        elif status == "in_flight":
            bucket["in_flight"] += 1
        elif status == "completed":
            bucket["completed"] += 1
        elif status == "cancelled":
            bucket["cancelled"] += 1
        last_run = pin.get("last_run") or {}
        ran_at = float(last_run.get("ran_at") or 0)
        if ran_at:
            last_ran_at = max(last_ran_at, ran_at)
            if bucket["last_ran_at"] is None or ran_at > bucket["last_ran_at"]:
                bucket["last_ran_at"] = ran_at
            if last_run.get("talk_sent"):
                talk_sent_count += 1
            elif last_run.get("outcome") == "silent_completed":
                silent_completed += 1
    for key, bucket in scopes.items():
        bucket["enabled"] = self_wakeup_enabled(key)
    settings = self_wakeup_settings()
    from core.agent_runtime.goal_loop import observability_snapshot as goal_snapshot
    from core.agent_runtime.commitments import observation
    from core.owner_config import configured_owner_id
    identities = _due_scopes()
    goals = [{"char_id": char_id, **goal_snapshot(uid, char_id)} for uid, char_id in identities]
    commitments = [observation(uid, char_id) for uid, char_id in identities if uid == configured_owner_id()]
    return {
        "enabled": settings["enabled"],
        "goals": goals,
        "commitments": commitments,
        "max_steps": settings["max_steps"],
        "max_active_pins": settings["max_active_pins"],
        "total": len(pins),
        "scopes": sorted(scopes.values(), key=lambda b: b["char_id"]),
        "last_ran_at": last_ran_at or None,
        "silent_completed": silent_completed,
        "talk_sent": talk_sent_count,
    }
