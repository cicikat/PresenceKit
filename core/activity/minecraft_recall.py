"""Compatibility surface for callers of the original game-specific recall API."""

from core.gaming.catalog import ACTIVITIES
from core.gaming.recall import bind, prompt_references, render_records, source_for

__all__ = ["bind", "recalled", "prompt_reference", "render_records"]


def recalled(uid, char_id):
    return source_for(uid, char_id) == ACTIVITIES["minecraft"].echo


def prompt_reference(uid, char_id):
    return dict(prompt_references(uid, char_id)).get("minecraft", "")
