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
import math
from typing import Any, Awaitable, Callable

from core.config_loader import get_config

logger = logging.getLogger(__name__)

# Reuse Reality's one embedding request, batching these public anchors only
# on a provider/model change. No chat classifier and no extra request per turn.
_FACT_ROUTE_ANCHORS = (
    ("food", "推荐几种晚餐，我想吃点东西，今天怎么解决一顿饭"),
    ("food", "冰箱里没有东西，我家没有冰箱，食材储存和厨房饮食限制"),
    ("food", "饮食禁忌、过敏、口味偏好，帮我规划早餐午餐晚饭"),
    ("health", "身体状况、生病发烧头疼、吃药就医与健康恢复"),
    ("health", "睡眠作息、慢性症状、体检指标与身体不适护理"),
    ("code", "开发代码项目，修复报错，运行测试，仓库与开发环境"),
    ("code", "实现程序功能，排查函数和脚本，项目进度和技术约束"),
    ("relationship", "我们的关系，认识以来的经历，对彼此的认识"),
    ("schedule", "安排日程和提醒，当前行程与时间约束"),
    ("general", "随便聊聊天，今天心情如何，你正在做什么"),
    ("general", "阅读小说，听音乐，画画，讨论新闻和天气"),
)
_fact_route_cache = {}


def fact_embedding_plan(query: str):
    """Return the existing embedding batch plus a provider-specific cache key."""
    cfg = get_config().get("embedding") or {}
    key = tuple(str(cfg.get(k) or "") for k in ("provider_kind", "base_url", "model"))
    return [query] + ([] if key in _fact_route_cache else [text for _, text in _FACT_ROUTE_ANCHORS]), key


def fact_route_from_embedding(vectors, key, *, task_context=None):
    """Select a fact task from trusted context or shared semantic geometry.

    Ambiguous/unavailable embeddings select no task-specific facts. Thresholds
    are internal admission limits, not operational feature switches.
    """
    explicit = (task_context or {}).get("task_category")
    if explicit in {"food", "code", "schedule", "relationship", "health"}:
        return {"task_category": explicit, "source": "task_context"}
    if len(vectors) == len(_FACT_ROUTE_ANCHORS) + 1:
        _fact_route_cache[key] = vectors[1:]
    anchors = _fact_route_cache.get(key, [])
    if not vectors or len(anchors) != len(_FACT_ROUTE_ANCHORS):
        return {"task_category": None, "source": "unavailable"}
    query = vectors[0]
    def cosine(vector):
        if len(query) != len(vector):
            return -1.0
        norm = math.sqrt(sum(x*x for x in query) * sum(x*x for x in vector))
        return sum(x*y for x, y in zip(query, vector)) / norm if norm else -1.0
    scores = {}
    for (category, _), vector in zip(_FACT_ROUTE_ANCHORS, anchors):
        scores[category] = max(scores.get(category, -1.0), cosine(vector))
    ranked = sorted(scores, key=scores.get, reverse=True)
    winner = ranked[0]
    accepted = (winner != "general" and scores[winner] >= 0.45
                and scores[winner] - scores[ranked[1]] >= 0.06)
    return {"task_category": winner if accepted else None,
            "source": "shared_embedding", "ambiguous": not accepted}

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
