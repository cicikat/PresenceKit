from __future__ import annotations

from types import SimpleNamespace
import pytest


def _schema(name: str) -> dict:
    return {"type": "function", "function": {"name": name, "parameters": {}}}


def test_path_a_is_channel_neutral_and_can_use_explicit_tool_allowlist(monkeypatch):
    from core import tool_exposure

    monkeypatch.setattr(
        "core.config_loader.get_config",
        lambda: {
            "tool_exposure": {
                "path_a": {
                    "categories": ["info", "fs"],
                    "tools": ["get_time", "fs_list"],
                    "exclude_tools": ["fs_list"],
                },
            },
        },
    )

    exposure = tool_exposure.resolve("path_a")
    assert exposure.categories == ("info", "fs")
    assert exposure.tools == frozenset({"get_time", "fs_list"})
    assert [item["function"]["name"] for item in tool_exposure.filter_schemas(
        [_schema("get_time"), _schema("fs_list"), _schema("weather")], exposure,
    )] == ["get_time"]


def test_character_can_override_each_path_without_changing_other_channels(monkeypatch):
    from core import tool_exposure

    monkeypatch.setattr("core.config_loader.get_config", lambda: {"tool_exposure": {"path_c": {"categories": ["info", "memory"]}}})
    monkeypatch.setattr(
        "core.character_loader.load",
        lambda _char_id: SimpleNamespace(presence_ext={
            "tool_categories_path_a": ["fs"],
            "tool_tools_path_a": ["fs_read"],
            "tool_categories_path_c": ["mcp"],
        }),
    )

    path_a = tool_exposure.resolve("path_a", char_id="char")
    path_c = tool_exposure.resolve("path_c", char_id="char")

    assert path_a.categories == ("fs",)
    assert path_a.tools == frozenset({"fs_read"})
    assert path_a.source == "presence_ext.tool_tools_a"
    assert path_c.categories == ("mcp",)
    assert path_c.source == "presence_ext.tool_categories_path_c"


@pytest.mark.parametrize("cfg", [
    {"tool_loop": {"categories": ["info"]}},
    {"tool_loop": {"exclude_tools": []}},
    {"tool_exposure": None},
    {"tool_exposure": {"path_c": {"categories": "info"}}},
    {"tool_exposure": {"path_c": {"categories": [7]}}},
    {"tool_exposure": {"path_c": {"tools": [""]}}},
    {"tool_exposure": {"path_d": {}}},
])
def test_invalid_config_cannot_expose_tools(monkeypatch, cfg):
    """Malformed or retired policy must raise rather than expose defaults."""
    from core.tool_exposure import resolve, ToolExposureConfigError
    monkeypatch.setattr("core.config_loader.get_config", lambda: cfg)
    with pytest.raises(ToolExposureConfigError):
        resolve("path_c")


@pytest.mark.parametrize("ext", [
    {"tool_categories": ["info"]},
    {"tool_categories_path_c": "info"},
    {"tool_exclude_path_a": None},
    {"tool_categories_path_x": ["info"]},
])
def test_invalid_character_policy_never_falls_back_to_global(monkeypatch, ext):
    """Loading errors for policy are security errors even on ordinary chat."""
    from core.tool_exposure import resolve, ToolExposureConfigError
    monkeypatch.setattr("core.config_loader.get_config", lambda: {})
    monkeypatch.setattr("core.character_loader.load", lambda _: SimpleNamespace(presence_ext=ext))
    with pytest.raises(ToolExposureConfigError):
        resolve("path_c", char_id="char")


def test_migration_preserves_effective_categories_and_excludes():
    """The one-time conversion preserves old precedence and the union of denies."""
    from scripts.migrate_tool_exposure import convert
    from core.tool_exposure import global_exposure
    before = {"tool_loop": {"categories": ["fs"], "exclude_tools": ["fs_write"]},
              "tool_exposure": {"path_c": {"categories": ["info"], "tools": ["get_time"], "exclude_tools": ["get_time"]}}}
    after = convert(before, "config")
    block = global_exposure(after, "path_c")
    assert set(block["categories"]) == {"info", "self", "schedule", "life", "qzone"}
    assert set(block["exclude_tools"]) == {"fs_write", "get_time"}
    assert block["tools"] == ["get_time"]
    assert after["tool_loop"] == {}
    card = {"presence_ext": {"tool_categories": ["fs"], "tool_categories_path_c": ["info"], "tool_exclude_path_c": ["get_time"]}}
    migrated = convert(card, "card")
    assert "tool_categories" not in migrated["presence_ext"]
    assert migrated["presence_ext"]["tool_categories_path_c"] == ["info", "self", "schedule", "life", "qzone"]
    assert migrated["presence_ext"]["tool_exclude_path_c"] == ["get_time"]
    assert convert(after, "config") == after


def test_cli_migration_hash_guard_and_backup(tmp_path):
    """A T5 card edit invalidates the manifest; apply preserves the exact original."""
    import json
    import subprocess
    import sys
    from pathlib import Path
    script = Path(__file__).resolve().parents[1] / "scripts/migrate_tool_exposure.py"
    card = tmp_path / "card.json"
    raw = b'{"presence_ext":{"tool_categories":["info"]}}'
    card.write_bytes(raw)
    manifest = tmp_path / "manifest.json"
    args = [sys.executable, str(script), "--card", str(card), "--manifest", str(manifest)]
    subprocess.run(args, check=True, capture_output=True)
    card.write_bytes(raw + b" ")
    backup = tmp_path / "backup"
    rejected = subprocess.run(args + ["--apply", "--backup-dir", str(backup)], capture_output=True)
    assert rejected.returncode != 0
    assert not backup.exists()
    assert card.read_bytes() == raw + b" "
    card.write_bytes(raw)
    subprocess.run(args + ["--apply", "--backup-dir", str(backup)], check=True, capture_output=True)
    assert (backup / "0").read_bytes() == raw
    assert json.loads(card.read_bytes())["presence_ext"]["tool_categories_path_c"] == ["info", "self", "schedule", "life", "qzone"]
    # Explicit offline rollback restores the whole original, including authored fields.
    card.write_bytes((backup / "0").read_bytes())
    assert card.read_bytes() == raw
