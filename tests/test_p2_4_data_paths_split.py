"""Data-path extraction regression: compatibility imports and sandbox boundary."""

from pathlib import Path

import pytest

from core.data_paths import (
    CharacterIdError,
    DataPaths,
    character_id_collision_key,
    safe_character_id,
    safe_user_id,
)
from core.sandbox import get_paths


def test_data_paths_facade_line_count_does_not_regress():
    """The compatibility facade and each domain accessor stay below the cap."""
    modules = (
        "core.data_paths",
        "core.data_paths_authored",
        "core.data_paths_dream",
        "core.data_paths_reality",
        "core.data_paths_reality_extra",
    )
    for module_name in modules:
        module = __import__(module_name, fromlist=["__file"])
        source = Path(module.__file__)
        assert len(source.read_text(encoding="utf-8").splitlines()) <= 550, module_name


def test_extracted_primitives_and_facade_preserve_real_path_behavior(tmp_path):
    """Legacy imports remain live and production/test accessors retain isolation."""
    assert safe_user_id(123) == "123"
    assert safe_character_id("Míra") == "Míra"
    assert character_id_collision_key("ＡBC") == "abc"

    paths = DataPaths(mode="test", test_session_id="p24_regression", project_root=tmp_path)
    assert paths.history(char_id="Míra") == (
        tmp_path / "data" / "test_sandbox" / "p24_regression" / "chars" / "Míra" / "history"
    )
    assert paths.dream_state_path("123", char_id="Míra") == (
        tmp_path / "data" / "test_sandbox" / "p24_regression" / "runtime" / "dreams"
        / "Míra" / "state" / "123" / "dream_state.json"
    )
    with pytest.raises(ValueError, match="unsafe data path part"):
        paths._p("../outside")
    with pytest.raises(CharacterIdError):
        safe_character_id("_stage")


def test_sandbox_get_paths_keeps_test_session_root(monkeypatch, tmp_path):
    """The established sandbox singleton entry point must not route to production data."""
    monkeypatch.setenv("PRESENCEKIT_CONFIG_PATH", str(tmp_path / "missing.yaml"))
    from core import sandbox

    previous = sandbox._instance
    try:
        sandbox._instance = None
        paths = sandbox.init_paths(mode="test", test_session_id="p24_get_paths")
        assert get_paths() is paths
        assert paths.root_dir() == Path("data") / "test_sandbox" / "p24_get_paths"
    finally:
        sandbox._instance = previous


def test_domain_accessors_preserve_real_dream_and_authored_paths(tmp_path):
    """All three composed accessors preserve established production path shapes."""
    paths = DataPaths(mode="production", project_root=tmp_path)
    assert paths.history(char_id="Míra") == tmp_path / "data/chars/Míra/history"
    assert paths.dream_state_path("123", char_id="Míra") == Path(
        tmp_path / "data/runtime/dreams/Míra/state/123/dream_state.json"
    )
    assert paths.user_authored_character_dir(char_id="Míra") == (
        tmp_path / "userdata/characters/authored/Míra"
    )
    assert paths.dream_world_write_dir("world-one") == (
        tmp_path / "userdata/characters/dream/worlds/world-one"
    )


def test_compatibility_imports_and_test_mode_domain_boundaries(tmp_path):
    """Legacy helper exports remain available; authored writers isolate in test mode."""
    from core.data_paths import checked_character_path
    from core.data_path_primitives import checked_character_path as primitive_checked_path

    assert checked_character_path is primitive_checked_path
    paths = DataPaths(mode="test", test_session_id="domain_boundary", project_root=tmp_path)
    assert paths.reality_lorebook_write_dir() == (
        tmp_path / "data/test_sandbox/domain_boundary/reality/lorebooks"
    )
    assert paths.dream_world_write_dir("world-one") == (
        tmp_path / "data/test_sandbox/domain_boundary/dream_worlds/world-one"
    )
    assert paths.user_authored_character_dir(char_id="Míra") == (
        tmp_path / "userdata/characters/authored/Míra"
    )
