"""Compatibility facade for the shared do-not-disturb state."""
from core.proactive.dnd import (
    _DND_DURATION, _DND_KEYWORDS, clear_dnd, detect_and_set, is_dnd, set_dnd,
)
