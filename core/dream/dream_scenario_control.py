from __future__ import annotations
import asyncio
import json
import logging
import re
import time
from dataclasses import replace
from typing import Any
from core.data_paths import DEFAULT_CHAR_ID
logger = logging.getLogger(__name__)

_SCENARIO_CONTROL_RE = re.compile(
    r"<scenario_control>\s*(.*?)\s*</scenario_control>",
    re.DOTALL,
)
_VALID_PROGRESS_SIGNALS: frozenset[str] = frozenset({"not_close", "approaching", "satisfied"})
_NATURAL_PROGRESS_SIGNALS = {
    "未接近": "not_close",
    "正在接近": "approaching",
    "已经满足": "satisfied",
}
_SCENARIO_CONTROL_V2 = 2



def _bucket_for_scenario(value: float) -> str:
    return ("low", "rising", "high", "critical")[int(max(0, min(3, value * 4)))]

def _scenario_bucket_rank(value: float) -> int:
    return {"low": 0, "rising": 1, "high": 2, "critical": 3}[_bucket_for_scenario(value)]

def _parse_scenario_control(reply: str) -> tuple[str, dict | None, str]:
    """
    Strip <scenario_control>…</scenario_control> from the LLM reply and parse it.

    Returns (visible_reply, parsed_control_or_None, parse_status).
    - visible_reply always has the block removed (even when parse fails).
    - parse_status is ``valid``, ``missing``, or ``invalid``.  The status is
      kept separate from the parsed payload so the state observer can explain
      why a turn did not advance.
    - Fail-soft: never raises.
    """
    match = _SCENARIO_CONTROL_RE.search(reply)
    if not match:
        return reply, None, "missing"

    # Strip the block from visible reply regardless of validity
    visible = (reply[: match.start()] + reply[match.end() :]).strip()

    raw_control = match.group(1).strip()
    try:
        data = json.loads(raw_control)
    except (json.JSONDecodeError, ValueError):
        lines = {}
        for line in raw_control.splitlines():
            if "：" in line:
                key, value = line.split("：", 1)
                lines[key.strip()] = value.strip()
        signal = _NATURAL_PROGRESS_SIGNALS.get(lines.get("进展", ""))
        if signal is None:
            logger.debug("[dream_pipeline] scenario_control natural parse failed")
            return visible, None, "invalid"

        def _items(key: str) -> list[str]:
            value = lines.get(key, "")
            if not value or value == "无":
                return []
            return [item.strip() for item in re.split(r"[；;]", value) if item.strip()]

        return visible, {
            "control_version": 1,
            "progress_signal": signal,
            "matched_exit_signs": _items("命中"),
            "blocked_events": _items("越界"),
        }, "valid"

    if not isinstance(data, dict):
        return visible, None, "invalid"

    # v2 is the only format taught by the current Scenario prompt. It reports
    # short, current-stage IDs; the model cannot submit a stage/next-stage id.
    if "hit" in data:
        hit = data.get("hit")
        blocked = data.get("blocked", [])
        if (
            not isinstance(hit, list)
            or not isinstance(blocked, list)
            or any(not isinstance(item, str) or not item.strip() for item in hit)
            or any(not isinstance(item, str) or not item.strip() for item in blocked)
        ):
            return visible, None, "invalid"
        return visible, {
            "control_version": _SCENARIO_CONTROL_V2,
            "hit": _dedupe_control_items(hit),
            "blocked": _dedupe_control_items(blocked),
        }, "valid"

    signal = data.get("progress_signal")
    if signal not in _VALID_PROGRESS_SIGNALS:
        logger.debug("[dream_pipeline] scenario_control invalid progress_signal=%r", signal)
        return visible, None, "invalid"
    # Keep the legacy JSON shape strict before whitelist normalization.
    matched_exit_signs = data.get("matched_exit_signs", [])
    blocked_events = data.get("blocked_events", [])
    if not isinstance(matched_exit_signs, list) or not isinstance(blocked_events, list):
        return visible, None, "invalid"

    return visible, {
        "control_version": 1,
        "progress_signal": signal,
        "matched_exit_signs": [str(x) for x in matched_exit_signs],
        "blocked_events": [str(x) for x in blocked_events],
    }, "valid"

def _extract_scenario_control(reply: str) -> tuple[str, dict | None]:
    """Compatibility wrapper for callers/tests that only need the old pair."""
    visible, parsed, _status = _parse_scenario_control(reply)
    if isinstance(parsed, dict) and parsed.get("control_version") == 1:
        parsed = {key: value for key, value in parsed.items() if key != "control_version"}
    return visible, parsed

def _dedupe_control_items(items: Any) -> list[str]:
    """Normalize a control list to stable, unique strings without free text."""
    if not isinstance(items, list):
        return []
    result: list[str] = []
    seen: set[str] = set()
    for item in items:
        value = str(item).strip()
        if value and value not in seen:
            result.append(value)
            seen.add(value)
    return result

def _normalize_scenario_control(
    parsed_control: dict | None,
    current_stage: dict[str, Any] | None,
    *,
    parse_status: str = "valid",
) -> dict[str, Any]:
    """Filter a parsed observation against the current stage's two whitelists.

    This is deliberately a pure, deterministic function.  It does not inspect
    visible prose, natural-language keywords, later stages, or user data.
    Unknown values are counted and discarded; their text never enters state or
    the next prompt.
    """
    if parse_status not in {"valid", "missing", "invalid"}:
        parse_status = "invalid"
    if parse_status != "valid" or not isinstance(parsed_control, dict):
        if parse_status == "valid":
            parse_status = "invalid"
        return {
            "status": parse_status,
            "control_version": None,
            "progress_signal": None,
            "matched_exit_signs": [],
            "matched_exit_ids": [],
            "blocked_events": [],
            "blocked_ids": [],
            "valid_exit_sign_count": 0,
            "unknown_exit_sign_count": 0,
            "unknown_blocked_event_count": 0,
        }

    stage = current_stage if isinstance(current_stage, dict) else {}
    exit_sign_items = stage.get("exit_signs")
    blocked_event_items = stage.get("not_yet_allowed")
    allowed_exit_signs = {
        str(item).strip()
        for item in (exit_sign_items if isinstance(exit_sign_items, list) else [])
        if str(item).strip()
    }
    allowed_blocked_events = {
        str(item).strip()
        for item in (blocked_event_items if isinstance(blocked_event_items, list) else [])
        if str(item).strip()
    }

    if parsed_control.get("control_version") == _SCENARIO_CONTROL_V2:
        exit_id_map = {
            f"E{index}": str(item).strip()
            for index, item in enumerate(exit_sign_items if isinstance(exit_sign_items, list) else [], 1)
            if isinstance(item, str) and item.strip()
        }
        blocked_id_map = {
            f"B{index}": str(item).strip()
            for index, item in enumerate(blocked_event_items if isinstance(blocked_event_items, list) else [], 1)
            if isinstance(item, str) and item.strip()
        }
        raw_hit_ids = _dedupe_control_items(parsed_control.get("hit"))
        raw_blocked_ids = _dedupe_control_items(parsed_control.get("blocked"))
        valid_hit_ids = [item for item in raw_hit_ids if item in exit_id_map]
        valid_blocked_ids = [item for item in raw_blocked_ids if item in blocked_id_map]
        return {
            "status": "valid",
            "control_version": _SCENARIO_CONTROL_V2,
            "progress_signal": "satisfied" if valid_hit_ids else "not_close",
            "matched_exit_signs": valid_hit_ids,
            "matched_exit_ids": valid_hit_ids,
            "blocked_events": valid_blocked_ids,
            "blocked_ids": valid_blocked_ids,
            "valid_exit_sign_count": len(valid_hit_ids),
            "unknown_exit_sign_count": len(raw_hit_ids) - len(valid_hit_ids),
            "unknown_blocked_event_count": len(raw_blocked_ids) - len(valid_blocked_ids),
        }

    raw_exit_signs = _dedupe_control_items(parsed_control.get("matched_exit_signs"))
    raw_blocked_events = _dedupe_control_items(parsed_control.get("blocked_events"))
    matched_exit_signs = [item for item in raw_exit_signs if item in allowed_exit_signs]
    blocked_events = [item for item in raw_blocked_events if item in allowed_blocked_events]
    signal = parsed_control.get("progress_signal")
    if signal not in _VALID_PROGRESS_SIGNALS:
        return {
            "status": "invalid",
            "control_version": parsed_control.get("control_version", 1),
            "progress_signal": None,
            "matched_exit_signs": [],
            "matched_exit_ids": [],
            "blocked_events": [],
            "blocked_ids": [],
            "valid_exit_sign_count": 0,
            "unknown_exit_sign_count": 0,
            "unknown_blocked_event_count": 0,
        }
    return {
        "status": "valid",
        "control_version": parsed_control.get("control_version", 1),
        "progress_signal": signal,
        "matched_exit_signs": matched_exit_signs,
        "matched_exit_ids": [
            f"E{index}"
            for index, item in enumerate(exit_sign_items if isinstance(exit_sign_items, list) else [], 1)
            if isinstance(item, str) and item.strip() and item.strip() in matched_exit_signs
        ],
        "blocked_events": blocked_events,
        "blocked_ids": [
            f"B{index}"
            for index, item in enumerate(blocked_event_items if isinstance(blocked_event_items, list) else [], 1)
            if isinstance(item, str) and item.strip() and item.strip() in blocked_events
        ],
        "valid_exit_sign_count": len(matched_exit_signs),
        "unknown_exit_sign_count": len(raw_exit_signs) - len(matched_exit_signs),
        "unknown_blocked_event_count": len(raw_blocked_events) - len(blocked_events),
    }

def _adjudicate_scenario_progress(
    normalized: dict[str, Any],
    *,
    current_stage: dict[str, Any] | None,
    next_stage: dict[str, Any] | None,
    ending_state: str | None,
    scenario_arc_mode: str,
    current_bucket: str,
) -> dict[str, Any]:
    """Make the deterministic stage decision for one normalized observation."""
    status = normalized.get("status")
    if status == "missing":
        return {"advance_to": None, "disposition": "control_missing", "blocked_reason": None}
    if status != "valid":
        return {"advance_to": None, "disposition": "control_invalid", "blocked_reason": None}

    if normalized.get("control_version") == _SCENARIO_CONTROL_V2 and not normalized.get("matched_exit_signs"):
        return {"advance_to": None, "disposition": "no_progress", "blocked_reason": None}

    signal = normalized.get("progress_signal")
    if signal == "approaching":
        return {"advance_to": None, "disposition": "approaching", "blocked_reason": None}
    if signal == "not_close":
        return {"advance_to": None, "disposition": "not_close", "blocked_reason": None}
    if signal != "satisfied":
        return {"advance_to": None, "disposition": "control_invalid", "blocked_reason": None}
    if not normalized.get("matched_exit_signs"):
        return {
            "advance_to": None,
            "disposition": "satisfied_without_valid_exit_sign",
            "blocked_reason": "satisfied_without_valid_exit_sign",
        }
    if ending_state == "completed":
        return {"advance_to": None, "disposition": "completed", "blocked_reason": None}

    stage = current_stage if isinstance(current_stage, dict) else {}
    target = stage.get("arc")
    rank = {"low": 0, "rising": 1, "high": 2, "critical": 3}
    if (
        scenario_arc_mode == "arc"
        and target in rank
        and rank.get(current_bucket, 0) < rank[target]
    ):
        return {
            "advance_to": None,
            "disposition": "arc_blocked",
            "blocked_reason": "arc_target_not_reached",
            "blocked_current_bucket": current_bucket,
            "blocked_target_bucket": target,
        }
    if next_stage is not None and next_stage.get("id"):
        return {
            "advance_to": str(next_stage["id"]),
            "disposition": "advanced",
            "blocked_reason": None,
        }
    return {"advance_to": None, "disposition": "completed", "blocked_reason": None}
