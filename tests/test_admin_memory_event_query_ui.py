from admin_static_assets import assert_admin_fragment_version_consistent
from admin_static_assets import assert_versioned_admin_asset
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_memory_event_query_page_is_registered_and_cache_busted():
    index = (ROOT / "admin/static/index.html").read_text(encoding="utf-8")
    core = (ROOT / "admin/static/js/core.js").read_text(encoding="utf-8")
    script = (ROOT / "admin/static/js/observability.js").read_text(encoding="utf-8")
    fragment = (ROOT / "admin/static/pages/observe-memory-events.html").read_text(encoding="utf-8")

    assert 'data-page="observe-memory-events"' in index
    assert 'id="page-observe-memory-events"' in index
    assert_admin_fragment_version_consistent()
    assert_versioned_admin_asset('js/core.js', index)
    assert_versioned_admin_asset('js/observability.js', index)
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
    assert_versioned_admin_asset('js/settings.js', index)
    assert_versioned_admin_asset('js/runtime-config.js', index)
    assert_versioned_admin_asset('js/memory-event-control.js', index)
    assert "effective_state" in control
    assert "未运行" in control
    assert "memory-event-edge-proposals" in control
    assert 'id="mr-event-proposer-route-status"' in routing
    assert "raw_text" not in control and "seed_event_ids" not in control
