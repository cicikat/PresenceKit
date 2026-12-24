"""Nocturnal cross-day rumination worker pass (P3).

Runs strictly on the nocturnal consolidation chain during night window / long
idle or explicit admin trigger. Reads 7d life_events, active dossiers, open
storyline arcs, reality_timeline, and visible non-isolated events to reconcile
contradictions, promote recurring crumbs, emit <= 3 gentle follow-up cues, and
optionally promote high-priority verified deadlines/anomalies to self_wake.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from typing import Any

from core.agent_runtime.models import TaskPrincipal
from core.memory.scope import MemoryScope

logger = logging.getLogger(__name__)
RUMINATION_PROMPT_REVISION = "memory-rumination-prompt.v2"


def collect_rumination_inputs(scope: MemoryScope, *, now: float | None = None) -> dict[str, Any]:
    """Read-only 7-day snapshot across life_events, dossiers, storylines, timeline, and events."""
    from core.memory import dossiers, event_query, life_events, reality_timeline, storyline

    ts = time.time() if now is None else float(now)
    since = ts - 7 * 86400
    recent_life_events = [
        {
            "event_id": ev["event_id"],
            "category": ev["category"],
            "summary": ev["summary"],
            "importance": ev["importance"],
            "confidence_status": ev["confidence_status"],
            "occurred_at": ev["occurred_at"],
            "evidence_refs": ev.get("evidence_refs") or [],
        }
        for ev in life_events.list_life_events(scope, limit=30)
        if float(ev.get("occurred_at") or 0) >= since
    ]
    active_dossiers = [
        {
            "dossier_id": d["dossier_id"],
            "title": d["title"],
            "revision": d["revision"],
            "summary": str(d.get("summary") or "")[:240],
        }
        for d in dossiers.search(scope, "", limit=15)
    ]
    try:
        arcs = [
            {
                "arc_id": a.get("arc_id", ""),
                "title": str(a.get("title") or "")[:80],
                "status": a.get("status", "active"),
            }
            for a in storyline.list_recallable_arcs(scope.uid, char_id=scope.character_id or "")[:8]
        ]
    except Exception:
        arcs = []
    timeline = reality_timeline.build_reality_timeline(scope, now=ts, max_chars=350)
    recent_events: list[dict[str, Any]] = []
    try:
        page = event_query.search(
            scope, text="", actor="user", kind="user_message", source="",
            occurred_after=since, occurred_before=ts, cursor="", limit=25, order="desc", busy_timeout_ms=80,
        )
        for row in page.get("items") or []:
            text = " ".join(str(row.get("memory_text") or row.get("visible_text") or "").split())[:160]
            if text:
                recent_events.append({
                    "event_id": row["event_id"],
                    "occurred_at": row["occurred_at"],
                    "text": text,
                })
    except Exception:
        recent_events = []

    return {
        "now": ts,
        "timeline": timeline,
        "life_events": recent_life_events,
        "dossiers": active_dossiers,
        "storylines": arcs,
        "recent_events": recent_events,
    }


def _build_prompt(identity: str, inputs: dict[str, Any]) -> str:
    payload = {
        "timeline": inputs.get("timeline") or "",
        "life_events": inputs.get("life_events") or [],
        "dossiers": inputs.get("dossiers") or [],
        "storylines": inputs.get("storylines") or [],
        "recent_events": inputs.get("recent_events") or [],
    }
    return (
        "You are performing silent nocturnal memory rumination across the past 7 days. "
        "Synthesize cross-day threads, resolve stale/contradicted life events, promote recurring "
        "crumbs into existing dossiers (using supplied dossier_id and expected_revision), and optionally "
        "emit at most 3 gentle, non-intrusive follow-up cues (\"rumination_cues\") when warranted.\n"
        "A cue may be an original subjective angle grounded in one to three supplied reality events. "
        "Keep a recognizable topic from the evidence, use short concrete topic words for trigger_hint, "
        "and never invent activities, searches or user preferences. Such angles are never self-wake candidates. "
        "Return a single JSON object with keys:\n"
        "- \"supersede_life_events\": [{\"event_id\": \"<le_id>\", \"reason\": \"...\"}]\n"
        "- \"event_edges\": [{\"from_event_id\": \"<event_id>\", \"to_event_id\": \"<event_id>\", "
        "\"relation_type\": <follows_up|same_topic|possible_cause|contradicts|supports>, \"reason\": \"...\", \"confidence\": 0.0..1.0}]\n"
        "- \"dossier_operations\": [<valid update_memory_dossier ops>]\n"
        "- \"rumination_cues\": [{\"text\": \"<=80 chars natural gentle cue\", \"trigger_hint\": \"when to mention\", "
        "\"evidence_refs\": [\"<event_id>\"], \"ttl_hours\": 48..72, \"priority\": \"normal\"|\"high\", "
        "\"self_wake_candidate\": false|true, \"wake_after_hours\": <optional 2..48>}]\n"
        "Rules: Only cite supplied event_id values. Set self_wake_candidate=true and priority=\"high\" ONLY for "
        "explicit user deadlines/commitments or multi-day physical anomalies. Leave empty arrays when nothing warrants action.\n"
        f"Character context (frozen): {identity}\n"
        f"Past 7 days context: {json.dumps(payload, ensure_ascii=False, separators=(',', ':'))}"
    )


def _parse_response(raw: str) -> dict[str, list[dict[str, Any]]]:
    cleaned = str(raw or "").strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    data = json.loads(cleaned)
    if not isinstance(data, dict):
        raise ValueError("invalid_rumination_patch")
    out: dict[str, list[dict[str, Any]]] = {}
    for key, cap in (
        ("supersede_life_events", 20),
        ("event_edges", 20),
        ("dossier_operations", 20),
        ("rumination_cues", 3),
    ):
        val = data.get(key) or []
        if not isinstance(val, list) or any(not isinstance(x, dict) for x in val):
            raise ValueError("invalid_rumination_patch")
        out[key] = list(val[:cap])
    return out


def _maybe_schedule_self_wake(
    principal: TaskPrincipal,
    cues: list[dict[str, Any]],
    cfg: dict[str, Any],
    *,
    run_id: str,
    now: float,
) -> list[dict[str, Any]]:
    if not cfg.get("rumination_self_wake_enabled"):
        return []
    from core.agent_runtime import self_wake
    from core.memory import rumination

    if not self_wake.self_wakeup_enabled(principal.char_id):
        return []
    cap = max(0, int(cfg.get("rumination_self_wake_daily_cap", 1)))
    if cap <= 0:
        return []
    used_today = rumination.count_self_wake_pins_today(principal.uid, principal.char_id, now=now)
    remaining = max(0, cap - used_today)
    if remaining <= 0:
        return []

    created: list[dict[str, Any]] = []
    for idx, raw_cue in enumerate(cues):
        if len(created) >= remaining:
            break
        if str(raw_cue.get("priority") or "").lower() != "high" or not raw_cue.get("self_wake_candidate"):
            continue
        refs = [str(r).strip() for r in (raw_cue.get("evidence_refs") or []) if str(r).strip()]
        if not refs:
            continue
        try:
            wake_hours = float(raw_cue.get("wake_after_hours") or 8.0)
        except (TypeError, ValueError):
            wake_hours = 8.0
        wake_hours = min(48.0, max(0.5, wake_hours))
        wake_at = max(now + float(self_wake.MIN_WAKE_LEAD_SECONDS) + 60.0, now + wake_hours * 3600.0)
        title = str(raw_cue.get("text") or "").strip()[: int(self_wake.MAX_TITLE_CHARS)]
        if not title:
            continue
        try:
            pin = self_wake.create_pin(
                principal.uid,
                principal.char_id,
                title=title,
                wake_at=wake_at,
                prefer_silent=True,
                handoff={
                    "origin": "rumination",
                    "run_id": run_id,
                    "cue_id": str(raw_cue.get("cue_id") or ""),
                    "evidence_refs": refs[:5],
                    "note": str(raw_cue.get("trigger_hint") or title)[: int(self_wake.MAX_NOTE_CHARS)],
                },
                idempotency_key=f"rumination:{run_id}:{idx}",
                now=now,
            )
            created.append(pin)
        except self_wake.SelfWakeError as exc:
            logger.debug("[rumination.self_wake] pin skipped: %s", exc.code)
    return created


async def run_rumination_pass(
    principal: TaskPrincipal,
    cfg: dict[str, Any],
    *,
    now: float | None = None,
    operator_pass: bool = False,
) -> dict[str, Any]:
    """Execute one bounded nocturnal rumination pass without blocking foreground chat."""
    from core import llm_client
    from core.agent_runtime import task_manager, work_sessions
    from core.memory import consolidation_worker as cw, dossiers, event_store, rumination
    from core.model_registry import resolve_category_info

    ts = time.time() if now is None else float(now)
    if cfg.get("paused"):
        return {"status": "paused", "cues_written": 0, "self_wake_pins": 0}
    if not operator_pass and not cfg.get("rumination_enabled"):
        return {"status": "disabled", "cues_written": 0, "self_wake_pins": 0}
    if cw._backoff_active():
        return {"status": "backoff", "cues_written": 0, "self_wake_pins": 0}
    if not cw._global_budget_allows(cfg):
        return {"status": "budget_exhausted", "cues_written": 0, "self_wake_pins": 0}
    if cw._foreground_active(principal.uid, cfg, now=ts):
        return {"status": "foreground_active", "cues_written": 0, "self_wake_pins": 0}

    scope = MemoryScope.reality_scope(principal.uid, principal.char_id)
    _, day_start = cw._day_bounds()
    scope_budget = dossiers.maintenance_budget(scope, since=day_start)
    max_tokens = min(int(cfg.get("rumination_max_tokens_per_call") or 900), int(cfg["max_tokens_per_call"]))
    if (
        int(scope_budget["calls"]) >= int(cfg["per_scope_daily_calls"])
        or int(scope_budget["tokens"]) + max_tokens > int(cfg["per_scope_daily_tokens"])
    ):
        return {"status": "scope_budget_exhausted", "cues_written": 0, "self_wake_pins": 0}

    inputs = collect_rumination_inputs(scope, now=ts)
    if not (inputs["life_events"] or inputs["dossiers"] or inputs["recent_events"] or inputs["timeline"]):
        return {"status": "no_work", "cues_written": 0, "self_wake_pins": 0}

    identity, identity_revision = cw._identity_context(principal.char_id)
    prompt = _build_prompt(identity, inputs)
    model_info = resolve_category_info("consolidation", char_id=principal.char_id)
    preset = cfg["background_preset"] or str(model_info.get("effective_preset") or "")
    model = str(model_info.get("model") or "")
    run_id = uuid.uuid4().hex
    task_id = uuid.uuid4().hex
    work_session_id = uuid.uuid4().hex

    dossiers.begin_maintenance_run(
        scope,
        run_id=run_id,
        task_id=task_id,
        work_session_id=work_session_id,
        input_count=len(inputs["life_events"]) + len(inputs["recent_events"]),
        input_chars=len(prompt),
        token_budget=max_tokens,
        model=model,
        preset=preset,
        identity_revision=identity_revision,
        prompt_revision=RUMINATION_PROMPT_REVISION,
        now=ts,
    )
    cw._reserve_global_budget(cfg)
    started = time.monotonic()
    try:
        raw = await asyncio.wait_for(
            llm_client.chat(
                cw._request_messages(prompt),
                max_tokens_override=max_tokens,
                call_category="consolidation",
                char_id=principal.char_id,
                preset_name=cfg["background_preset"] or None,
            ),
            timeout=float(cfg["call_timeout_seconds"]),
        )
        parsed = _parse_response(raw)
    except Exception as exc:
        elapsed = time.monotonic() - started
        code = "provider_limited" if "429" in str(exc) or "rate" in str(exc).lower() else "model_error"
        dossiers.finish_maintenance_run(scope, run_id, status="failed", error_code=code, wall_seconds=elapsed, now=ts)
        cw._record_wall(elapsed, error=code, backoff_seconds=int(cfg["retry_backoff_seconds"]))
        return {"status": "failed", "error_code": code, "run_id": run_id, "cues_written": 0, "self_wake_pins": 0}

    elapsed = time.monotonic() - started
    cw._record_wall(elapsed)

    # Apply dossier & supersede mutations inside shared maintenance capability
    ops: list[dict[str, Any]] = []
    for sup in parsed.get("supersede_life_events") or []:
        ev_id = str(sup.get("event_id") or "").strip()
        if ev_id:
            ops.append({"action": "supersede_life_event", "event_id": ev_id})
    for dop in parsed.get("dossier_operations") or []:
        if isinstance(dop, dict) and dop.get("action") != "propose_event_edge":
            ops.append(dop)
    if ops:
        try:
            dossiers.apply_operations(
                scope,
                ops,
                operation_id=uuid.uuid4().hex,
                actor=f"character:{principal.char_id}",
                chain="maintenance",
                maintenance_run_id=run_id,
                now=ts,
            )
        except Exception as exc:
            logger.warning("[rumination] dossier_operations skipped: %s", exc)

    edges_written = 0
    for edge in parsed.get("event_edges") or []:
        try:
            if event_store.append_edge_proposal(scope, {
                "from_event_id": edge.get("from_event_id"),
                "to_event_id": edge.get("to_event_id"),
                "relation_type": edge.get("relation_type"),
                "reason": edge.get("reason") or "nocturnal rumination",
                "confidence": edge.get("confidence", 0.75),
                "model": model,
                "preset": preset,
                "prompt_hash": run_id[:16],
                "created_at": ts,
            }):
                edges_written += 1
        except Exception:
            continue

    raw_cues = parsed.get("rumination_cues") or []
    recorded_cues = rumination.record_rumination_cues(scope, raw_cues, run_id=run_id, now=ts)
    # Match generated cue_ids back to raw candidate flags for optional gated self_wake
    enriched_for_wake: list[dict[str, Any]] = []
    for raw_c in raw_cues:
        matched = next((rc for rc in recorded_cues if rc["text"] in str(raw_c.get("text") or "") or str(raw_c.get("text") or "")[:20] in rc["text"]), None)
        merged = dict(raw_c)
        if matched:
            merged["cue_id"] = matched["cue_id"]
            merged["evidence_refs"] = matched["evidence_refs"]
        enriched_for_wake.append(merged)
    wake_pins = _maybe_schedule_self_wake(principal, enriched_for_wake, cfg, run_id=run_id, now=ts)

    dossiers.finish_maintenance_run(scope, run_id, status="committed", wall_seconds=elapsed, now=ts)
    return {
        "status": "succeeded",
        "run_id": run_id,
        "cues_written": len(recorded_cues),
        "edges_written": edges_written,
        "self_wake_pins": len(wake_pins),
        "ops_count": len(ops),
    }
