"""Compatibility facade for shared read-only overflow signals."""
from core.proactive.overflow import (
    OVERFLOW_JITTER, OVERFLOW_THRESHOLD, W_EPISODIC, W_GARDEN, W_HIDDEN_NEED,
    W_MOOD, W_TIME_GAP, OverflowSignals, _SIGNAL_WEIGHTS, _clamp_score,
    _pick_top_signal, compute_signals,
)
