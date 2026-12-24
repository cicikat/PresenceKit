"""Private, append-only execution receipts; never injected into a prompt by default."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import time
import uuid
from datetime import datetime, timedelta, timezone

from core.safe_write import safe_append_jsonl
from core.sandbox import get_paths

logger = logging.getLogger(__name__)
_SAFE_ARG_KEYS = frozenset({
    "action", "capability_id", "expected_revision", "action_id", "category",
    "date_from", "date_to", "offset", "record_id", "time_range", "status",
})


def _scalar(value):
    if isinstance(value, (bool, int)) or value is None:
        return value
    if isinstance(value, str) and len(value) <= 128 and not any(
        marker in value.lower() for marker in ("://", "bearer ", "token", "secret", "password", "api_key", "header")
    ):
        return value
    return "<redacted>"


def record(uid: str, char_id: str, *, tool: str, args: dict, origin: str, outcome, effect: str = "") -> None:
    """Record one dispatcher call without raw arguments, results or credentials."""
    try:
        now = datetime.now(timezone.utc)
        from core.tool_activity import current_call
        activity = current_call() or {}
        from core.tools.dream_recall import NAMES, blocks
        if tool in NAMES or blocks(tool):
            args = {}
        safe_args = {key: _scalar(value) for key, value in args.items()
                     if key in _SAFE_ARG_KEYS} if isinstance(args, dict) else {}
        fingerprint = hashlib.sha256(json.dumps(args, sort_keys=True, ensure_ascii=False,
                                                 default=str).encode("utf-8")).hexdigest()[:16]
        status = "success" if outcome.status == "tool_executed" else (
            "unknown" if outcome.status == "outcome_unknown" else
            "pending" if outcome.status == "confirmation_required" else "failed"
        )
        receipt = {
            "time": now.isoformat(), "timestamp": now.timestamp(),
            "tool": str(tool) if re.fullmatch(r'[A-Za-z0-9_.-]{1,128}', str(tool)) else '<invalid-tool-name>', "origin": str(origin)[:64],
            "key_params": safe_args, "arguments_fingerprint": fingerprint,
            "status": status, "error_code": None if status == "success" else (getattr(outcome, 'failure_code', None) or outcome.status),
            "before": None, "after": None,
            "effect": effect if effect in {"read", "write"} else "",
            "request_id": str(activity.get("event_id") or uuid.uuid4().hex)[:128],
        }
        if status == 'failed':
            from core.tool_runtime.outcome import safe_failure_reason
            receipt['failure_reason'] = safe_failure_reason(getattr(outcome, 'failure_reason', None) or '调用未完成。')
            receipt['suggestions'] = list(getattr(outcome, 'suggestions', ()) or ())[:3]
        from core.input_provenance import current
        provenance = current()
        receipt["input_source"] = provenance.source if provenance else "unknown"
        receipt["human_authorship"] = "unverified"
        if tool.startswith("device_file_") or tool in {"device_workspace_list", "web_search", "start_agent_task", "start_sandbox_task"}:
            # Retain correlation and business state, never raw arguments or result text.
            try:
                text = str(outcome.result or "")
                # The execution boundary prepends its display receipt/result
                # handle. Decode the original bounded JSON object, not that
                # wrapper. A malformed/truncated object remains unverified.
                result = json.loads(text[text.index("{"):])
            except (ValueError, TypeError):
                result = {}
            if not isinstance(result, dict):
                result = {}
            task_id = result.get("task_id")
            if isinstance(task_id, str) and re.fullmatch(r"[0-9a-f]{32}", task_id):
                receipt["task_id"] = task_id
            task_status = result.get("task_status", result.get("status"))
            if task_status in {"queued", "running", "paused", "waiting_user", "failed", "succeeded", "canceled", "expired", "outcome_unknown", "empty"}:
                receipt["business_status"] = task_status
                if task_status in {"queued", "running", "paused", "waiting_user"}:
                    receipt["status"] = "pending"
            code = result.get("code") or (outcome.result if outcome.result == "device_file_denied" else "")
            if isinstance(code, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", code):
                receipt["business_code"] = code
                if status != "success":
                    receipt["error_code"] = code
            receipt["request_status"] = result.get("request_status", outcome.status)
        if tool in {"self_create", "self_update"} and status == "success":
            text = str(outcome.result or "")
            try:
                result = json.loads(text[text.index("{"):])
                if (result["ok"] is True and result["principal"] == {"uid": uid, "char_id": char_id, "realm": "reality"}
                        and result["path"] == args["path"] and result["operation"] == tool.removeprefix("self_")
                        and type(result["revision"]) is int and result["revision"] > 0):
                    receipt["after"] = result["revision"]
                    receipt["before"] = safe_args.get("expected_revision")
            except (KeyError, ValueError, TypeError):
                pass
            if not receipt["after"]:
                receipt.update(status="unknown", error_code="file_receipt_unverified")
        if tool == "manage_self_capability" and isinstance(args, dict):
            from core.self_management.store import read_audit
            action_id = args.get("action_id")
            matching = next((item for item in reversed(read_audit(uid, char_id, limit=200))
                             if item.get("actor") == "agent" and item.get("action_id") == action_id), None)
            if matching:
                receipt["status"] = "success" if matching.get("result") in {"applied", "idempotent", "unchanged"} else "failed"
                receipt["error_code"] = None if receipt["status"] == "success" else matching.get("result")
                receipt["before"] = _scalar(matching.get("old_effective_value"))
                receipt["after"] = _scalar(matching.get("new_effective_value"))
                receipt["key_params"]["requested_value"] = _scalar(matching.get("requested_value"))
        safe_append_jsonl(get_paths().tool_audit(uid, char_id=char_id, day=now.date().isoformat()), receipt)
    except Exception as exc:
        logger.warning("[tool_audit] record failed: %s", exc)


def query(uid: str, char_id: str, *, time_range: str = "24h", tool: str = "",
          status: str = "", limit: int = 50) -> list[dict]:
    seconds = {"24h": 86400, "7d": 604800, "30d": 2592000}.get(time_range, 86400)
    cutoff = time.time() - seconds
    today = datetime.now(timezone.utc).date()
    rows = []
    for days_ago in range((seconds // 86400) + 2):
        day = (today - timedelta(days=days_ago)).isoformat()
        try:
            path = get_paths().tool_audit(uid, char_id=char_id, day=day)
            with path.open(encoding="utf-8") as stream:
                for line in stream:
                    item = json.loads(line)
                    if not isinstance(item, dict) or float(item.get("timestamp") or 0) < cutoff:
                        continue
                    if tool and item.get("tool") != tool:
                        continue
                    if status and item.get("status") != status:
                        continue
                    rows.append(item)
        except FileNotFoundError:
            continue
        except Exception as exc:
            logger.warning("[tool_audit] query failed: %s", exc)
    rows.sort(key=lambda item: float(item.get("timestamp") or 0), reverse=True)
    return rows[:max(1, min(int(limit), 100))]


def is_recap_request(message: str) -> bool:
    text = str(message or "").lower()
    past = any(word in text for word in ("昨天", "昨晚", "今早", "早上", "刚才", "之前", "最近", "上次", "yesterday", "last night", "earlier", "previously"))
    action = any(word in text for word in ("做了", "干了", "调用", "工具", "失败", "改了", "修改", "能力", "权限", "did you", "changed", "failed", "tools"))
    return past and action
