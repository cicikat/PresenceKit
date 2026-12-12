"""Historical user excerpts and separately verified reading continuity."""
from __future__ import annotations


def build_thread_anchor_layer(state) -> None:
    reading = getattr(state.ctx, "reading_continuation", "")
    if reading:
        state.messages.append({
            "role": "user", "_layer": "12_turn_context", "content": reading.strip(),
            "_provenance": {"mode": "commitment_dialogue", "trust": "untrusted_data"},
        })
