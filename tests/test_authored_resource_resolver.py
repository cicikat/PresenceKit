"""Fresh canonical Dream resources remain discoverable."""

from __future__ import annotations

from pathlib import Path

from core.data_paths import DataPaths


def _production_paths(tmp_path, monkeypatch) -> DataPaths:
    import core.sandbox as sandbox

    monkeypatch.chdir(tmp_path)
    paths = DataPaths(mode="production")
    monkeypatch.setattr(sandbox, "_instance", paths)
    return paths


def _write(path: Path, content: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_fresh_user_only_resources_remain_visible_without_legacy(tmp_path, monkeypatch):
    _production_paths(tmp_path, monkeypatch)
    _write(tmp_path / "userdata" / "characters" / "dream" / "worlds" / "fresh" / "ruleset.md", "fresh")

    from core.dream.world_loader import discover_worlds, load_world

    assert discover_worlds() == ["fresh"]
    assert load_world("fresh").ruleset == "fresh"
