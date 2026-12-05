from admin_static_assets import assert_admin_fragment_version_consistent
from admin_static_assets import assert_versioned_admin_asset
from pathlib import Path
import json


ROOT = Path(__file__).resolve().parents[1]


def _ia_data():
    source = (ROOT / "admin/static/js/admin-ia-data.js").read_text(encoding="utf-8")
    return json.loads(source[source.index("{"):source.rindex("}") + 1])


def test_memory_consolidation_page_is_registered_and_cache_busted():
    index = (ROOT / "admin/static/index.html").read_text(encoding="utf-8")
    core = (ROOT / "admin/static/js/core.js").read_text(encoding="utf-8")
    script = (ROOT / "admin/static/js/observe-memory-consolidation.js").read_text(encoding="utf-8")
    page = (ROOT / "admin/static/pages/data-management.html").read_text(encoding="utf-8")

    # V3.5 IA: data-management is a persona-group page. The shell only
    # carries module landings as data-page targets; the page container stays
    # in the shell, and the page is reached from the persona landing through
    # the persona-data drawer area, whose entries land on declared sections
    # of the page (memory-consolidation among them).
    assert 'data-page="module-persona"' in index
    assert 'id="page-module-persona"' in index
    assert 'id="page-data-management"' in index
    ia = _ia_data()
    assert ia["pages"]["data-management"] == ["persona", "nav.page.data-management"]
    assert ia["groups"]["persona"][2] == "module-persona"
    landing = (ROOT / "admin/static/pages/module-persona.html").read_text(encoding="utf-8")
    assert 'data-action="openAreaDrawer"' in landing
    assert 'data-action-args=\'["persona-data"]\'' in landing
    assert 'data-i18n="nav.page.data-management"' in landing
    area_entries = ia["areas"]["persona-data"][2]
    assert area_entries and all(
        entry_page == "data-management"
        for _label, _zh, entry_page, _section, _focus in area_entries
    )
    assert any(section == "memory-consolidation"
               for _label, _zh, _page, section, _focus in area_entries)
    assert "memory-consolidation" in [row[0] for row in ia["sections"]["data-management"]]
    assert 'data-layout-key="memory-consolidation"' in page
    assert_admin_fragment_version_consistent()
    assert_versioned_admin_asset('js/core.js', index)
    assert_versioned_admin_asset('js/observe-memory-consolidation.js', index)
    assert "loadMemoryConsolidationStatus" in script
    assert "/observability/memory-consolidation" in script
    assert "/settings/memory-consolidation" in script
    assert "/memory-consolidation/control" in script
    assert "/memory/dossiers" in script
    assert "/observability/memory-history-reconciliation" in script
    assert "/memory/history-source-items" in script
    assert "loadMemoryHistoryReconciliation" in script
    assert "last_closeout" in script
    assert 'data-action="controlMemoryConsolidation"' in page
    assert "onclick=" not in page


def test_memory_consolidation_page_has_required_status_and_controls():
    page = (ROOT / "admin/static/pages/data-management.html").read_text(encoding="utf-8")
    for marker in (
        "memory-consolidation-status", "memory-consolidation-enabled",
        "memory-consolidation-start", "memory-consolidation-end",
        "memory-consolidation-calls", "memory-consolidation-daily-tokens",
        "memory-consolidation-wall", "recover_unknown", "revoke",
        "memory-consolidation-dossiers", "memory-consolidation-detail",
        "memory-history-status", "memory-history-items",
        "controlMemoryHistoryReconciliation", "searchMemoryHistorySourceItems",
        "createMemoryHistoryManifest", "history_calibrate", "history_admit",
        "memory-history-go-live", "memory-history-timezone",
    ):
        assert marker in page
