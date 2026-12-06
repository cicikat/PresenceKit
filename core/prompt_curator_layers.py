"""Prompt curator layers (P1 life_events, P2 reality_timeline, P3 rumination_cues)."""
from __future__ import annotations


def _pt(value: str) -> str:
    from core import prompt_builder as _facade

    return _facade._pt(value)


def build_curator_layers(state) -> None:
    ctx = state.ctx
    messages = state.messages
    curator = ctx.curator_context if isinstance(ctx.curator_context, dict) else {}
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
