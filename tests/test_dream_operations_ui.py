"""Admin Dream operations page is wired into the versioned static shell."""
from pathlib import Path

from admin_static_assets import assert_versioned_admin_asset


ROOT = Path(__file__).parents[1]


def test_admin_dream_operations_static_wiring():
    index = (ROOT / "admin/static/index.html").read_text(encoding="utf-8")
    registry = (ROOT / "admin/static/js/admin-page-registry.js").read_text(encoding="utf-8")
    i18n = (ROOT / "admin/static/i18n.js").read_text(encoding="utf-8")
    assert "observe-dream" in index
    assert "dream-operations" in index
    assert_versioned_admin_asset("js/dream-operations.js", index)
    assert "observe-dream" in registry
    assert "dream_ops.title" in i18n
    assert "dream_ops.scenario_progress" in i18n
    assert "dream_ops.title" in (ROOT / "admin/static/pages/observe-dream.html").read_text(encoding="utf-8")
    page = (ROOT / "admin/static/pages/observe-dream.html").read_text(encoding="utf-8")
    script = (ROOT / "admin/static/js/dream-operations.js").read_text(encoding="utf-8")
    assert "dream-ops-scenario-progress" in page
    assert "dream-ops-scenario-reconciliation" in page
    assert "scenario_progress" in script
    assert "scenario_reconciliation" in script
