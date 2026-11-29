"""Explicit composition for tests which install a runtime with CharacterSession.

Production HTTP dependencies are bound by main; these tests bypass startup.
Keep this adapter in tests and pass it explicitly at the tested entry point.
"""


def read_registered_character():
    from core.pipeline_registry import get
    instance = get()
    if instance is None:
        return None
    return instance.character_state.context_snapshot()


def bind_character_http(app):
    from admin.character_dependencies import require_character_reader
    app.dependency_overrides[require_character_reader] = lambda: read_registered_character
