"""Prompt curator layers (P1 life_events, P2 reality_timeline, P3 rumination_cues)."""
from __future__ import annotations


def _pt(value: str) -> str:
    from core import prompt_builder as _facade

    return _facade._pt(value)


def build_curator_layers(state) -> None:
    ctx = state.ctx
    messages = state.messages
    curator = ctx.curator_context if isinstance(ctx.curator_context, dict) else {}
    timeline_text = str(curator.get("reality_timeline_text") or "").strip()
    if timeline_text:
        messages.append({
            "role": "system",
            "content": (
                _pt("<近期现实时间线>\n【近7天客观状态与事件线索（跨天关联参考）】\n")
                + timeline_text
                + _pt("\n</近期现实时间线>")
            ),
            "_layer": "6b_reality_timeline",
            "_drop_priority": 55,
            "_provenance": {"mode": "always", "source": "reality_timeline"},
        })
    life_events_text = str(curator.get("life_events_text") or "").strip()
    if life_events_text:
        messages.append({
            "role": "system",
            "content": (
                _pt("<生活事件账本>\n【近期生活点滴（客观记录，标注推测的条目未经本人明确确认）】\n")
                + life_events_text
                + _pt("\n</生活事件账本>")
            ),
            "_layer": "6b_life_events",
            "_drop_priority": 45,
            "_provenance": {"mode": "scored", "source": "life_events"},
        })
    rumination_text = str(curator.get("rumination_cues_text") or "").strip()
    if rumination_text:
        messages.append({
            "role": "system",
            "content": (
                _pt("<反刍轻提示>\n")
                + rumination_text
                + _pt("\n</反刍轻提示>")
            ),
            "_layer": "6h_rumination_cues",
            "_drop_priority": 68,
            "_provenance": {"mode": "soft_hint", "source": "rumination"},
        })
