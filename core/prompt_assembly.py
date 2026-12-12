"""Prompt context assembly taxonomy + explainability (batch 06, D2).

Work order section 19: every prompt input belongs to one of seven
classes, and each class carries a source, a budget and an expiry
policy.  This module is the single place that classification lives,
plus the assembly record that makes a built prompt explainable: for
every message that entered the prompt it records the layer, its
class, where it came from (the layer's ``_provenance``), why it is
there, and its estimated tokens; candidates that did not enter are
listed with their rejection reason.  The record rides on the existing
``debug_info`` of the build result and on the recall trace written by
reality_context - there is no second trace system.

Also here: the conservative cross-layer fact dedupe (the same fact
line must not be injected by two fact layers at once) and the speaker
boundary layer that closes the batch-02 leftover - the turn
interpretation's boundary hint becomes its own prompt layer instead of
only living in context/trace.
"""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


def isolate_context_data(messages):
    """One final boundary for external data, before budgeting/provider export."""
    import json
    data_layers = {"10_tool_result", "10.5_action_trace", "10.8_recent_tool_results", "10.9_pinned_tool_results"}
    result = []
    for message in messages:
        layer = message.get("_layer") or ""
        category = category_of(layer)
        if message.get("role") == "system" and (category in {
                "user_facts", "working_thread", "task_data", "recalled_events"} or layer in data_layers):
            message = {**message, "role": "user",
                "_provenance": {**(message.get("_provenance") or {}), "trust": "untrusted_data"}}
        result.append(message)
    return result

# The seven work-order classes (section 19 items 1-7).
CATEGORIES = (
    "persona_rules",      # 1 role definition and system rules
    "user_facts",         # 2 stable user facts and hard constraints
    "working_thread",     # 3 current Session Working Thread
    "task_data",          # 4 current task's Space / project / business data
    "current_message",    # 5 current message and quoted context
    "recalled_events",    # 6 multi-channel recalled events
    "tools_constraints",  # 7 allowed tools and execution constraints
)

LAYER_CATEGORIES: dict[str, str] = {
    # persona / system rules
    "0_jailbreak": "persona_rules",
    "1_system_prompt": "persona_rules",
    "1.5_fact_boundary": "persona_rules",
    "2_char_desc": "persona_rules",
    "2_jailbreak": "persona_rules",
    "7_mes_example_item": "persona_rules",
    "11_author_note": "persona_rules",
    "11_jailbreak": "persona_rules",
    "11.5_post_history": "persona_rules",
    # stable user facts / hard constraints (incl. health & sensor state)
    "2.56_relationship_span": "user_facts",
    "3_relation": "user_facts",
    "3.5_period": "user_facts",
    "3.6_watch": "user_facts",
    "3.7_sensor": "user_facts",
    "3.75_heart_rate": "user_facts",
    "5_profile": "user_facts",
    "5_profile_pref": "user_facts",
    "5.1_user_facts": "user_facts",
    "5.2_reminders": "user_facts",
    "6a_user_identity": "user_facts",
    "11.7_pinned_facts": "user_facts",
    # session working thread
    "thread_anchor": "working_thread",
    "6i_self_agent_md": "working_thread",
    # current task's space / project / business data
    "1.4_perception": "task_data",
    "2.2_stage_presence": "task_data",
    "3.8_activity": "task_data",
    "3.9_screen_awareness": "task_data",
    "4_group_context": "task_data",
    "4.2_stage_transcript": "task_data",
    "5.5_lore": "task_data",
    "6i_character_reference_notes": "task_data",
    "10.6_pending_material": "task_data",
    "10.7_recent_material": "task_data",
    "coplay_context": "task_data",
    "coplay_residue_soft_hint": "task_data",
    "coplay_recall": "task_data",
    # current message & quoted context (incl. dialogue history)
    "1.6_speaker_boundary": "current_message",
    "2.5_time": "current_message",
    "2.55_last_seen": "current_message",
    "9_history": "current_message",
    "9_anti_repeat": "current_message",
    "12_time_hint": "current_message",
    "12_turn_context": "current_message",
    "12_user_message": "current_message",
    # recalled events
    "6b_event_search": "recalled_events",
    "6b_life_events": "recalled_events",
    "6b_reality_timeline": "recalled_events",
    "6b_memory_dossiers": "recalled_events",
    "6c_episodic": "recalled_events",
    "mid_term": "recalled_events",
    "6d_diary_context": "recalled_events",
    "6e_inner_diary": "recalled_events",
    "web_recall": "recalled_events",
    "6f_dream_afterglow": "recalled_events",
    "dream_afterglow_soft_hint": "recalled_events",
    "6g_dream_impression": "recalled_events",
    "6h_rumination_cues": "recalled_events",
    "9.5_episodic_top": "recalled_events",
    # tools & execution constraints
    "10_tool_result": "tools_constraints",
    "10.5_action_trace": "tools_constraints",
    "10.6_hardware_jobs": "tools_constraints",
    "10.8_recent_tool_results": "tools_constraints",
    "10.9_pinned_tool_results": "tools_constraints",
    "11_tool_grounding": "tools_constraints",
    "anti_collapse_hint": "tools_constraints",
    "stream_collapse_hint": "tools_constraints",
}

# Layers whose lines are user-fact statements; the same statement line
# must not be injected by two of them in one prompt (section 19 ban).
FACT_LAYERS = (
    "5_profile", "5_profile_pref", "5.1_user_facts",
    "6a_user_identity", "11.7_pinned_facts",
)


def category_of(layer: str | None) -> str | None:
    return LAYER_CATEGORIES.get(str(layer or ""))


def _entry_reason(provenance: dict) -> str:
    mode = str(provenance.get("mode") or "")
    source = str(provenance.get("source") or "")
    if mode and source:
        return f"provenance mode={mode} source={source}"
    if mode:
        return f"provenance mode={mode}"
    if source:
        return f"provenance source={source}"
    return "registered layer (always-on selection)"


def explain_assembly(messages: list[dict], *,
                     rejected: list | None = None,
                     deduped: list | None = None) -> dict[str, Any]:
    """Build the explainable assembly record for a finished prompt.

    ``rejected`` entries are ``{"id": ..., "reason": ...}`` dicts for
    candidates that were considered but not injected (their reasons
    come from the recall merge / suppression diagnostics upstream).
    """
    entries: list[dict[str, Any]] = []
    totals: dict[str, dict[str, Any]] = {}
    total_tokens = 0.0
    for message in messages or []:
        layer = str(message.get("_report_layer")
                    or message.get("_layer") or "unknown")
        provenance = message.get("_provenance")
        if not isinstance(provenance, dict):
            provenance = {}
        content = message.get("content") or ""
        tokens = message.get("_estimated_tokens")
        if tokens is None:
            tokens = round(len(content) / 1.7, 1)
        tokens = float(tokens)
        category = category_of(layer) or "unclassified"
        entries.append({
            "layer": layer,
            "category": category,
            "source": str(provenance.get("source") or ""),
            "mode": str(provenance.get("mode") or ""),
            "reason": _entry_reason(provenance),
            "chars": len(content),
            "estimated_tokens": tokens,
            "trust": provenance.get("trust", "data" if message.get("role") != "system" else "system_rule"),
            "priority": message.get("_drop_priority"),
            "budget_chars": message.get("_max_chars", len(content)),
            "typed_refs": [item["ref"] for item in message.get("_typed_evidence") or []
                           if item.get("text") and item["text"] in content],
        })
        bucket = totals.setdefault(
            category, {"entries": 0, "chars": 0, "estimated_tokens": 0.0})
        bucket["entries"] += 1
        bucket["chars"] += len(content)
        bucket["estimated_tokens"] = round(
            bucket["estimated_tokens"] + tokens, 1)
        total_tokens += tokens
    return {
        "entries": entries,
        "total_entries": len(entries),
        "totals_by_category": totals,
        "total_estimated_tokens": round(total_tokens, 1),
        "rejected": [
            {"id": str(r.get("id") or ""), "reason": str(r.get("reason") or "")}
            for r in (rejected or []) if isinstance(r, dict)
        ],
        "deduped_fact_lines": [{"layer": row.get("layer"),
                                "chars": len(str(row.get("line") or ""))}
                               for row in (deduped or [])],
    }


def dedupe_fact_lines(messages: list[dict],
                      fact_layers: tuple = FACT_LAYERS):
    """Remove fact lines already injected by an earlier fact layer.

    Conservative by design: only whole lines (stripped) of at least 4
    characters, only across FACT_LAYERS messages, first occurrence
    wins, wrapper/tag lines are untouched, and no line is ever
    rewritten - duplicates are dropped, nothing is paraphrased.
    Returns ``(messages, removed)`` where removed records
    ``{"layer", "line"}`` for the assembly record.
    """
    seen: dict[str, str] = {}
    removed: list[dict[str, str]] = []
    out: list[dict] = []
    for message in messages or []:
        layer = str(message.get("_layer") or "")
        content = message.get("content")
        if layer not in fact_layers or not isinstance(content, str):
            out.append(message)
            continue
        kept_lines: list[str] = []
        changed = False
        for line in content.split("\n"):
            key = line.strip()
            if len(key) >= 4 and not key.startswith("<") and key in seen:
                removed.append({"layer": layer, "line": key})
                changed = True
                continue
            if len(key) >= 4 and not key.startswith("<"):
                seen.setdefault(key, layer)
            kept_lines.append(line)
        if changed:
            message = {**message, "content": "\n".join(kept_lines)}
        out.append(message)
    return out, removed


def build_speaker_boundary_layer(state) -> None:
    """Batch-02 leftover, closed here: the turn interpretation's
    speaker boundary hint becomes its own prompt layer.

    Only fires when the current turn actually contains quoted /
    reported segments (format_boundary_hint returns "" otherwise), so
    ordinary turns gain no layer and no tokens.
    """
    ctx = state.ctx
    turn = getattr(ctx, "turn_interpretation", None)
    if not isinstance(turn, dict) or not turn:
        return
    try:
        from core.config_loader import get_config
        section = (get_config() or {}).get("prompt_assembly") or {}
        if section.get("speaker_boundary_layer") is False:
            return
    except Exception:
        pass
    try:
        from core.memory.turn_interpretation import format_boundary_hint
        hint = format_boundary_hint(turn)
    except Exception:
        logger.debug("[prompt_assembly] boundary hint skip", exc_info=True)
        return
    if not hint:
        return
    state.messages.append({
        "role": "system",
        "content": hint,
        "_layer": "1.6_speaker_boundary",
        "_provenance": {"mode": "turn_interpretation",
                         "source": "current_message_segments"},
    })
