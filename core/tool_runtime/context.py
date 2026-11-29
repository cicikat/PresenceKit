"""Trusted active-character fallback for legacy direct tool callers.

Execution always binds the explicit per-invocation character instead.
"""

def _active_char_id() -> str:
    try:
        from core.pipeline_registry import get as _get_pipeline
        from core.data_paths import DEFAULT_CHAR_ID
        runtime = _get_pipeline()
        return str(runtime.character_state.current_character_id() if runtime else DEFAULT_CHAR_ID)
    except Exception:
        from core.data_paths import DEFAULT_CHAR_ID
        return DEFAULT_CHAR_ID
