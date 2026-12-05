"""Task routing policy (memory ABCD work order batch 06, section 18 / D1).

This is a thin policy layer over the EXISTING model routing: it maps
work-order task kinds to a handling mode and, where a model is needed,
to an existing ``call_category`` of ``core/model_registry.py``.  It is
not a second model router - preset resolution always goes through the
registry, and deterministic tasks (permission / idempotency / version
checks, batch 04) never touch a model at all.

Modes:
- ``rules`` / ``deterministic``: local code only, zero model calls.
- ``rules_first``: rules decide; only a genuinely ambiguous case may
  ask a small model - asynchronously, never blocking the reply, and
  never as a per-turn mandatory step (batch 01 invariant).
- ``small_model``: a lightweight registry category (intent / summary).
- ``small_or_main_validated``: small model or main model, but the
  output is only adopted after schema + fact validation here.
- ``main_model``: the chat category (complex planning).
- ``subagent``: delegated long task (sandbox_worker category).
- ``multimodal``: the modality-specific model / agent path.

Small-model output is never trusted raw: ``validate_small_model_output``
enforces JSON shape, required fields and types, and the batch-02 fact
status rule - an inferred source may not be relabelled ``confirmed``.

The async transition-hint channel (topic state machine, section 2.2 of
the work order) is fire-and-forget: ``schedule_transition_hint`` starts
a background task, validates the returned transition, and parks it in a
pending registry for the next turn to consume.  It is enabled only by
``task_routing.async_transition_hint`` (default off, admin hot-update);
with the flag off, ordinary turns make exactly zero extra model calls.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Awaitable, Callable

from core.config_loader import get_config

logger = logging.getLogger(__name__)

# task kind -> (mode, existing registry call_category or None, reason)
TASK_ROUTES: dict[str, dict[str, Any]] = {
    "identity_consolidation": {"mode": "small_or_main_validated", "call_category": "consolidation", "reason": "Preserve configured identity consolidation routing and validate attributed evidence"},
    "fact_extraction_simple": {
        "mode": "small_model", "call_category": "summary",
        "reason": "简单事实提取用轻量模型即可，产出仍须过事实校验",
    },
    "topic_transition": {
        "mode": "rules_first", "call_category": "intent",
        "reason": "话题切换规则优先；仅模糊时异步请轻量模型提示，不阻塞回复",
    },
    "fact_conflict_analysis": {
        "mode": "small_or_main_validated", "call_category": "summary",
        "reason": "事实冲突分析可用小模型或主模型，结论必须过规则校验",
    },
    "complex_planning": {
        "mode": "main_model", "call_category": "chat",
        "reason": "复杂规划用主模型",
    },
    "long_independent_task": {
        "mode": "subagent", "call_category": "sandbox_worker",
        "reason": "独立长任务委派子代理执行",
    },
    "permission_idempotency_version": {
        "mode": "deterministic", "call_category": None,
        "reason": "权限/幂等/版本检查是确定性代码（批次 04 Preflight），不经模型",
    },
    "image_understanding": {
        "mode": "multimodal", "call_category": None,
        "reason": "图片理解走视觉模型路径，引用结构见 media_resource_refs",
    },
    "audio_understanding": {
        "mode": "multimodal", "call_category": None,
        "reason": "音频理解走语音/音频分析路径",
    },
    "video_understanding": {
        "mode": "multimodal", "call_category": None,
        "reason": "视频理解走视频帧分析路径",
    },
}

_VALID_TRANSITIONS = frozenset(
    {"CONTINUE", "SIDE_TURN", "SWITCH", "RESUME", "BRANCH", "CLOSE"})


def route_task(task_kind: str) -> dict[str, Any]:
    """Return the routing decision for a work-order task kind."""
    route = TASK_ROUTES.get(str(task_kind or ""))
    if route is None:
        raise ValueError(f"unknown task kind: {task_kind!r}")
    return {"task": task_kind, **route}


def production_call_category(category: str) -> str:
    """Apply task policy before actual model selection; specialized categories
    remain owned by the existing registry (vision/audio use separate clients).
    Explicit preset overrides are passed through by the caller unchanged.
    """
    task = {"chat": "complex_planning", "summary": "fact_extraction_simple",
            "intent": "topic_transition", "consolidation": "identity_consolidation"}.get(category)
    if not task:
        return category
    return str(route_task(task).get("call_category") or category)


def resolve_task_preset(task_kind: str, *, char_id: str | None = None) -> str | None:
    """Resolve the effective preset for a task via the existing registry.

    Deterministic and multimodal tasks return None (no chat preset is
    resolved for them here); every other task delegates to
    ``model_registry.resolve_category_info`` so profile/fallback
    semantics stay single-sourced.
    """
    route = route_task(task_kind)
    category = route.get("call_category")
    if not category:
        return None
    from core.model_registry import resolve_category_info
    info = resolve_category_info(category, char_id=char_id)
    return info.get("effective_preset") or None


# ── small-model output validation ───────────────────────────────────

def validate_small_model_output(raw, *, required_fields: dict | None = None,
                                source_status: str | None = None):
    """Validate a small-model result before anyone may adopt it.

    Returns ``(ok, parsed, reason)``.  ``raw`` may be a dict or a JSON
    string (code fences tolerated).  Checks: JSON parses to an object,
    every required field is present with the declared type, and the
    fact-status guard - when the source is only ``inferred``, the
    output may not claim ``confirmed`` (batch 02 unified_facts rule:
    inference never poses as a user-asserted fact).
    """
    data = raw
    if isinstance(raw, str):
        text = raw.strip()
        if text.startswith("```"):
            text = text.strip("`").lstrip("json").strip()
        try:
            data = json.loads(text)
        except Exception:
            return False, None, "output is not valid json"
    if not isinstance(data, dict):
        return False, None, "output is not a json object"
    for field_name, expected in (required_fields or {}).items():
        if field_name not in data:
            return False, None, f"missing required field: {field_name}"
        if expected is not None and not isinstance(data[field_name], expected):
            return False, None, f"field {field_name} has wrong type"
    if source_status == "inferred" and data.get("status") == "confirmed":
        return False, None, "inferred source may not be labelled confirmed"
    return True, data, ""


# ── async topic-transition hint channel ─────────────────────────────

_pending_hints: dict[str, dict[str, Any]] = {}


def async_hint_enabled(config: dict | None = None) -> bool:
    cfg = config if config is not None else get_config()
    section = cfg.get("task_routing") or {}
    return section.get("async_transition_hint") is True


def schedule_transition_hint(classifier: Callable[[], Awaitable[str]], *,
                             key: str, timeout_s: float = 5.0):
    """Fire-and-forget: run ``classifier`` in the background.

    The classifier is an async callable returning a transition name.
    The result is validated against the state-machine vocabulary and
    parked for ``pop_pending_hint``; invalid results, timeouts and
    provider failures are dropped silently (the rules decision already
    made stands).  Never awaits the model, never raises.  Returns the
    asyncio Task, or None when there is no running loop.
    """
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return None

    async def _run() -> None:
        try:
            result = await asyncio.wait_for(classifier(), timeout=timeout_s)
        except Exception:
            return
        if isinstance(result, str) and result in _VALID_TRANSITIONS:
            _pending_hints[key] = {"transition": result}

    return loop.create_task(_run())


def pop_pending_hint(key: str) -> dict | None:
    """Consume a parked hint for ``key`` (next-turn surface), if any."""
    return _pending_hints.pop(key, None)


def build_transition_classifier(*, char_id: str | None = None,
                                message_text: str = "",
                                active_topic: str = "",
                                suspended_topics: list | None = None):
    """Build the production async classifier over the intent category.

    Returns an async callable, or None when the channel is disabled.
    The callable uses the existing registry client for the ``intent``
    category and parses through ``validate_small_model_output``;
    any provider/protocol failure raises inside the callable and is
    dropped by ``schedule_transition_hint``.
    """
    if not async_hint_enabled():
        return None

    async def _classify() -> str:
        from core.model_registry import get_model_client
        mc = get_model_client("intent", char_id=char_id)
        suspended = "、".join(suspended_topics or []) or "（无）"
        prompt = (
            "判断用户这句话与当前话题主线的关系，只输出 JSON："
            "{\"transition\": \"CONTINUE|SIDE_TURN|SWITCH|RESUME|BRANCH|CLOSE\"}\n"
            f"当前主线：{active_topic or '（无）'}\n挂起话题：{suspended}\n"
            f"用户这句话：{message_text}"
        )
        response = await mc.client.chat.completions.create(
            model=mc.model,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=40, temperature=0,
        )
        text = response.choices[0].message.content or ""
        ok, parsed, _reason = validate_small_model_output(
            text, required_fields={"transition": str})
        if not ok or parsed["transition"] not in _VALID_TRANSITIONS:
            raise ValueError("transition hint failed validation")
        return parsed["transition"]

    return _classify
