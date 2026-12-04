from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_dream_split_modules_stay_within_size_ceiling():
    modules = (
        "dream_pipeline.py",
        "dream_lifecycle.py",
        "dream_lifecycle_entry.py",
        "dream_lifecycle_close.py",
        "dream_scenario_control.py",
        "dream_prompt.py",
        "dream_prompt_context.py",
        "dream_prompt_scene.py",
        "dream_prompt_layers.py",
    )
    for name in modules:
        path = ROOT / "core" / "dream" / name
        assert path.is_file(), f"missing Dream module: {name}"
        assert len(path.read_text(encoding="utf-8").splitlines()) <= 550, name


def test_lifecycle_facade_keeps_legacy_exports_and_patch_resolution():
    from core.dream import dream_lifecycle, dream_pipeline

    for name in (
        "enter_dream", "force_exit_dream", "_do_close_dream",
        "_generate_summary_bg", "_should_retain", "_generate_retention_line",
    ):
        assert callable(getattr(dream_lifecycle, name))
        assert callable(getattr(dream_pipeline, name))

    assert "return getattr(dream_pipeline, name)" in (
        ROOT / "core" / "dream" / "dream_lifecycle.py"
    ).read_text(encoding="utf-8")
