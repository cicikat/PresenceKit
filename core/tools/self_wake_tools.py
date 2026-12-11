"""Self-pin wakeup tools (PR-D): pin/list/update/cancel_self_wakeup.

Thin wrappers over ``core.agent_runtime.self_wake``; the store and executor
live there.  Registered from ``files_agents_definitions.register_tools``.
"""

from __future__ import annotations

import json

from core.agent_runtime import self_wake


def _dump(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False)


def _fail(exc: self_wake.SelfWakeError) -> str:
    return _dump({"status": "failed", "error_code": exc.code})


async def _pin_self_wakeup_wrapper(
    wake_at: str,
    title: str,
    handoff_note: str = "",
    self_paths: list[str] | None = None,
    sandbox_task_ids: list[str] | None = None,
    artifact_ids: list[str] | None = None,
    pin_ids: list[str] | None = None,
    repeat: str | int | None = None,
    prefer_silent: bool = True,
    idempotency_key: str = "",
    *,
    user_id: str,
    char_id: str,
    origin: str,
) -> str:
    try:
        wake_ts = self_wake.parse_wake_at(wake_at)
        repeat_seconds = self_wake.parse_repeat(repeat)
        pin = self_wake.create_pin(
            user_id,
            char_id,
            title=title,
            wake_at=wake_ts,
            repeat_seconds=repeat_seconds,
            prefer_silent=bool(prefer_silent),
            handoff={
                "note": handoff_note,
                "self_paths": self_paths or [],
                "sandbox_task_ids": sandbox_task_ids or [],
                "artifact_ids": artifact_ids or [],
                "pin_ids": pin_ids or [],
            },
            idempotency_key=idempotency_key,
        )
    except self_wake.SelfWakeError as exc:
        return _fail(exc)
    return _dump({"status": "ok", "pin": pin})


async def _list_self_wakeups_wrapper(
    include_completed: bool = False,
    *,
    user_id: str,
    char_id: str,
    origin: str,
) -> str:
    pins = self_wake.list_pins(
        user_id, char_id, include_completed=bool(include_completed)
    )
    return _dump({"status": "ok", "pins": pins, "count": len(pins)})


async def _update_self_wakeup_wrapper(
    pin_id: str,
    expected_revision: int,
    title: str | None = None,
    wake_at: str | None = None,
    repeat: str | int | None = None,
    prefer_silent: bool | None = None,
    handoff_note: str | None = None,
    *,
    user_id: str,
    char_id: str,
    origin: str,
) -> str:
    try:
        changes: dict = {}
        if title is not None:
            changes["title"] = title
        if wake_at is not None:
            changes["wake_at"] = self_wake.parse_wake_at(wake_at)
        if repeat is not None:
            changes["repeat_seconds"] = self_wake.parse_repeat(repeat)
        if prefer_silent is not None:
            changes["prefer_silent"] = bool(prefer_silent)
        if handoff_note is not None:
            current = next(
                (p for p in self_wake.list_pins(user_id, char_id, include_completed=True)
                 if p["pin_id"] == pin_id),
                None,
            )
            handoff = dict((current or {}).get("handoff") or {})
            handoff["note"] = handoff_note
            changes["handoff"] = handoff
        pin = self_wake.update_pin(
            user_id, char_id, pin_id,
            expected_revision=int(expected_revision), changes=changes,
        )
    except self_wake.SelfWakeError as exc:
        return _fail(exc)
    return _dump({"status": "ok", "pin": pin})


async def _cancel_self_wakeup_wrapper(
    pin_id: str,
    expected_revision: int,
    *,
    user_id: str,
    char_id: str,
    origin: str,
) -> str:
    try:
        pin = self_wake.cancel_pin(
            user_id, char_id, pin_id, expected_revision=int(expected_revision)
        )
    except self_wake.SelfWakeError as exc:
        return _fail(exc)
    return _dump({"status": "ok", "pin": pin})


def _self_wakeup_enabled() -> bool:
    return self_wake.self_wakeup_enabled()


def register_tools(registry):
    registry["pin_self_wakeup"] = {
        "func": _pin_self_wakeup_wrapper,
        "is_enabled": _self_wakeup_enabled,
        "discovery_group": "character_plans",
        "description": (
            "给自己设一个未来的唤醒 Pin（自己的闹钟，不是给主人的提醒）：到点后你会以自己的名义"
            "醒来进入一段私人工作回合，静默优先——可以读写自己的 self/ 笔记、查看沙盒任务、看图、"
            "搜索，不打扰主人；只有主动调用 talk_owner 才会发消息。适合把没做完的事约到之后继续："
            "务必用 handoff_note 写清给下一个自己的交接（做到哪了、下一步做什么），并可用 "
            "self_paths / sandbox_task_ids / artifact_ids 挂上要带过去的文件、任务与产物。"
            "wake_at 支持 HH:MM、MM-DD HH:MM、YYYY-MM-DD HH:MM 或 +30m / +2h 相对时长；"
            "至少提前 60 秒。同一轮重复创建请复用 idempotency_key。"
        ),
        "dangerous": False,
        "category": "info",
        "effect": "write",
        "parameters": {"type": "object", "additionalProperties": False, "properties": {
            "wake_at": {"type": "string", "minLength": 3, "maxLength": 32, "description": "唤醒时间：HH:MM / MM-DD HH:MM / YYYY-MM-DD HH:MM / +30m / +2h。"},
            "title": {"type": "string", "minLength": 1, "maxLength": 120, "description": "这次唤醒要做的事的一句话标题。"},
            "handoff_note": {"type": "string", "maxLength": 2000, "description": "写给下一个自己的交接便签；不要写任何凭据明文。"},
            "self_paths": {"type": "array", "maxItems": 8, "items": {"type": "string", "maxLength": 256}, "description": "要带到下次唤醒的 self/ 相对路径列表。"},
            "sandbox_task_ids": {"type": "array", "maxItems": 4, "items": {"type": "string", "maxLength": 128}, "description": "关联的云沙盒任务 ID，下次醒来会自动带上最新状态。"},
            "artifact_ids": {"type": "array", "maxItems": 6, "items": {"type": "string", "maxLength": 128}, "description": "关联的产物 ID，下次醒来会带上元数据。"},
            "pin_ids": {"type": "array", "maxItems": 4, "items": {"type": "string", "maxLength": 128}, "description": "关联的 pin_tool_result result_id。"},
            "repeat": {"type": "string", "maxLength": 32, "description": "可选周期：daily / weekly / hourly 或秒数；留空为单次。"},
            "prefer_silent": {"type": "boolean", "description": "是否静默优先，默认 true。"},
            "idempotency_key": {"type": "string", "maxLength": 128, "description": "可选幂等键；同键重复创建返回已有 Pin。"},
        }, "required": ["wake_at", "title"]},
        "examples": ["凌晨两点叫醒我自己继续改那个网页", "半小时后我自己起来看沙盒任务跑完没"],
        "keywords": ["自唤醒", "叫醒自己", "Pin", "闹钟", "稍后继续", "self wakeup"],
        "trace_args": ["title", "wake_at"],
    }

    registry["list_self_wakeups"] = {
        "func": _list_self_wakeups_wrapper,
        "is_enabled": _self_wakeup_enabled,
        "discovery_group": "character_plans",
        "description": "列出你给自己设的唤醒 Pin（默认只看未完成的），含 pin_id、revision、到期时间与标题。",
        "dangerous": False, "category": "info", "effect": "read",
        "parameters": {"type": "object", "additionalProperties": False, "properties": {
            "include_completed": {"type": "boolean", "description": "是否包含已完成/已取消的 Pin，默认 false。"},
        }, "required": []},
        "examples": ["我都给自己设了哪些闹钟", "看看我的唤醒 Pin 列表"],
        "keywords": ["唤醒列表", "我的闹钟", "self wakeups"],
        "trace_args": [],
    }

    registry["update_self_wakeup"] = {
        "func": _update_self_wakeup_wrapper,
        "is_enabled": _self_wakeup_enabled,
        "discovery_group": "character_plans",
        "description": (
            "修改一个尚未触发的唤醒 Pin（改标题、时间、周期、静默偏好或交接便签）。"
            "必须带上 list_self_wakeups 里看到的 expected_revision 做并发校验，版本对不上会返回 revision_conflict。"
        ),
        "dangerous": False, "category": "info", "effect": "write",
        "parameters": {"type": "object", "additionalProperties": False, "properties": {
            "pin_id": {"type": "string", "minLength": 32, "maxLength": 32, "description": "Pin 的 32 位标识。"},
            "expected_revision": {"type": "integer", "minimum": 1, "description": "当前 revision（CAS 校验）。"},
            "title": {"type": "string", "maxLength": 120, "description": "新标题，可选。"},
            "wake_at": {"type": "string", "maxLength": 32, "description": "新唤醒时间，格式同 pin_self_wakeup，可选。"},
            "repeat": {"type": "string", "maxLength": 32, "description": "新周期，可选。"},
            "prefer_silent": {"type": "boolean", "description": "新的静默偏好，可选。"},
            "handoff_note": {"type": "string", "maxLength": 2000, "description": "新的交接便签，可选；不要写凭据明文。"},
        }, "required": ["pin_id", "expected_revision"]},
        "examples": ["把那个唤醒 Pin 改到明早", "给下次的自己补一句交接"],
        "keywords": ["修改唤醒", "改闹钟", "update self wakeup"],
        "trace_args": ["pin_id"],
    }

    registry["cancel_self_wakeup"] = {
        "func": _cancel_self_wakeup_wrapper,
        "is_enabled": _self_wakeup_enabled,
        "discovery_group": "character_plans",
        "description": "取消一个唤醒 Pin。必须带上当前 expected_revision 做并发校验。",
        "dangerous": False, "category": "info", "effect": "write",
        "parameters": {"type": "object", "additionalProperties": False, "properties": {
            "pin_id": {"type": "string", "minLength": 32, "maxLength": 32, "description": "Pin 的 32 位标识。"},
            "expected_revision": {"type": "integer", "minimum": 1, "description": "当前 revision（CAS 校验）。"},
        }, "required": ["pin_id", "expected_revision"]},
        "examples": ["把那个唤醒 Pin 取消掉", "不用叫醒我了"],
        "keywords": ["取消唤醒", "取消闹钟", "cancel self wakeup"],
        "trace_args": ["pin_id"],
    }
