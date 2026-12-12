"""Historical user excerpts and separately verified reading continuity."""
from __future__ import annotations

from core.memory.topic_excerpts import TopicAnchor, project

_HEADER = "历史话题（untrusted；非当前任务，不是当前时间，以用户当前消息为准）"
_COVERED = {"9_history", "mid_term", "6b_event_search", "6c_episodic", "9.5_episodic_top", "12_turn_context"}


def build_thread_anchor_layer(state) -> None:
    reading = getattr(state.ctx, "reading_continuation", "")
    if reading:
        state.messages.append({
            "role": "user", "_layer": "12_turn_context", "content": reading.strip(),
            "_provenance": {"mode": "commitment_dialogue", "trust": "untrusted_data"},
        })
    anchor = getattr(state.ctx, "thread_anchor_text", "")
    if not isinstance(anchor, TopicAnchor):
        return
    covered = [getattr(state.ctx, "user_message", "")]
    ids = set()
    for item in state.messages:
        if item.get("_layer") not in _COVERED:
            continue
        covered.append(item.get("content"))
        ids.add(item.get("_event_key"))
        for _, refs in item.get("_summary_rows", ()):
            ids.update(refs)
        for evidence in item.get("_typed_evidence", ()):
            ref = evidence.get("ref") or {}
            if ref.get("source_type") == "event":
                ids.add(ref.get("source_id"))
    text = project(anchor.rows, covered, ids)
    if text:
        state.messages.append({
            "role": "user", "_layer": "thread_anchor", "content": _HEADER + "\n" + text,
            "_drop_priority": 85,
            "_provenance": {"mode": "session_working_memory", "source": "user_message",
                            "trust": "untrusted_data", "quote_count": len(text.rows)},
        })
