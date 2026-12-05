from admin_static_assets import assert_admin_fragment_version_consistent
from admin_static_assets import assert_versioned_admin_asset
from pathlib import Path
import json


ROOT = Path(__file__).resolve().parents[1]


def _ia_data():
    source = (ROOT / "admin/static/js/admin-ia-data.js").read_text(encoding="utf-8")
    return json.loads(source[source.index("{"):source.rindex("}") + 1])


def test_memory_event_query_page_is_registered_and_cache_busted():
    index = (ROOT / "admin/static/index.html").read_text(encoding="utf-8")
    core = (ROOT / "admin/static/js/core.js").read_text(encoding="utf-8")
    script = (ROOT / "admin/static/js/observe-memory.js").read_text(encoding="utf-8")
    fragment = (ROOT / "admin/static/pages/observe-vector.html").read_text(encoding="utf-8")

    # V3.5 IA: observe-vector is a memory-group page. The shell only carries
    # module landings as data-page targets; the page container stays in the
    # shell, the IA table owns the page -> group mapping, and the page is
    # reachable from the memory landing (goto card) and through the
    # memory-index drawer area, whose observe-memory-events entry lands on
    # the declared section of the page fragment.
    assert 'data-page="module-memory"' in index
    assert 'id="page-module-memory"' in index
    assert 'id="page-observe-vector"' in index
    ia = _ia_data()
    assert ia["pages"]["observe-vector"] == ["memory", "nav.page.observe-vector"]
    assert ia["groups"]["memory"][2] == "module-memory"
    landing = (ROOT / "admin/static/pages/module-memory.html").read_text(encoding="utf-8")
    assert 'data-action="goto"' in landing
    assert 'data-action-args=\'["observe-vector"]\'' in landing
    assert 'data-i18n="nav.page.observe-vector"' in landing
    area_entries = ia["areas"]["memory-index"][2]
    assert any(page == "observe-vector" and section == "observe-memory-events"
               for _label, _zh, page, section, _focus in area_entries)
    assert "observe-memory-events" in [row[0] for row in ia["sections"]["observe-vector"]]
    assert 'data-layout-key="observe-memory-events"' in fragment
    assert_admin_fragment_version_consistent()
    assert_versioned_admin_asset('js/core.js', index)
    assert_versioned_admin_asset('js/observe-memory.js', index)
    assert_versioned_admin_asset('i18n.js', index)
    assert "loadMemoryEventSearch" in script
    assert "/memory-events/query-trace" in script
    assert "tombstoneMemoryEvent" in script
    assert "/observability/memory-event-migration" in script
    assert 'id="event-query-result"' in fragment
    assert 'id="event-proposer-observability"' in fragment


def test_memory_event_control_ui_has_effective_route_and_redacted_metrics():
    index = (ROOT / "admin/static/index.html").read_text(encoding="utf-8")
    control = (ROOT / "admin/static/js/memory-event-control.js").read_text(encoding="utf-8")
    routing = (ROOT / "admin/static/pages/model-routing.html").read_text(encoding="utf-8")

    assert_admin_fragment_version_consistent()
    assert_versioned_admin_asset('js/settings-auth-network.js', index)
    assert_versioned_admin_asset('js/runtime-config.js', index)
    assert_versioned_admin_asset('js/memory-event-control.js', index)
    assert "effective_state" in control
    assert "未运行" in control
    assert "memory-event-edge-proposals" in control
    assert 'id="mr-event-proposer-route-status"' in routing
    assert "raw_text" not in control and "seed_event_ids" not in control
