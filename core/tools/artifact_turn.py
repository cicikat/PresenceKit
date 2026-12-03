"""Turn-scoped artifact collection and path-free public card projection."""
from __future__ import annotations

from contextvars import ContextVar
from pathlib import Path

PREVIEWABLE_EXTENSIONS = frozenset({
    ".txt", ".md", ".html", ".htm", ".css", ".json", ".csv", ".xml", ".yaml", ".yml", ".toml",
    ".png", ".jpg", ".jpeg", ".webp",
})

_turn_artifacts: ContextVar[list[dict] | None] = ContextVar("chat_artifact_turn", default=None)


def begin_turn_collection() -> None:
    """Start collecting public artifact cards for the current conversation turn."""
    _turn_artifacts.set([])


def drain_turn_artifacts() -> list[dict]:
    """Return collected public cards and clear the current turn's collection."""
    items = list(_turn_artifacts.get() or [])
    _turn_artifacts.set(None)
    return items


def peek_turn_artifacts() -> list[dict]:
    """Return a copy of collected public cards without changing collection state."""
    return list(_turn_artifacts.get() or [])


def public_payload(record: dict) -> dict:
    """Build the path-free, body-free payload used by chat and turn history."""
    artifact_id = str(record.get("id") or "")
    filename = str(record.get("filename") or "")
    previewable = Path(filename).suffix.lower() in PREVIEWABLE_EXTENSIONS
    payload = {
        "id": artifact_id,
        "filename": filename,
        "mime": str(record.get("mime") or "application/octet-stream"),
        "size": int(record.get("size") or 0),
        "previewable": previewable,
        "download_url": f"/chat/artifacts/{artifact_id}",
    }
    if previewable:
        payload["preview_url"] = f"/chat/artifacts/{artifact_id}/preview"
    if record.get("kind") == "image":
        payload["kind"] = "image"
    return payload
