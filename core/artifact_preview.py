"""Versioned rendering hint shared by chat and studio; never authorizes reads."""

from pathlib import PurePosixPath


_IMAGE = frozenset({".png", ".jpg", ".jpeg", ".webp"})
_TEXT = frozenset({
    ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".log", ".css",
    ".xml", ".ini", ".cfg", ".conf", ".py", ".js", ".ts", ".sh", ".c",
    ".h", ".cpp", ".hpp", ".rs", ".go", ".java", ".rb", ".php", ".sql",
    ".r", ".lua", ".tsv", ".mjs", ".tsx", ".jsx", ".jsonl", ".ps1", ".rst",
})


def preview_descriptor(filename: str, *, text_only: bool = False) -> dict[str, int | str]:
    ext = PurePosixPath(filename).suffix.lower()
    if ext in {".html", ".htm"}:
        kind = "html"
    elif ext in {".md", ".markdown"}:
        kind = "markdown"
    elif ext in _TEXT:
        kind = "text"
    elif not text_only and ext in _IMAGE:
        kind = "image"
    elif not text_only and ext == ".pdf":
        kind = "pdf"
    elif not text_only and ext in {".glb", ".gltf"}:
        kind = "model"
    else:
        kind = "download"
    return {"version": 1, "kind": kind}
