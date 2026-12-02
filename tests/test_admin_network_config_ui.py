from admin_static_assets import assert_admin_fragment_version_consistent
from admin_static_assets import assert_versioned_admin_asset
from pathlib import Path


ROOT = Path(__file__).parents[1]


def test_network_config_exposes_model_connection_mode():
    page = (ROOT / "admin" / "static" / "pages" / "setup.html").read_text(encoding="utf-8")
    settings = (ROOT / "admin" / "static" / "js" / "settings-auth-network.js").read_text(encoding="utf-8")
    index = (ROOT / "admin" / "static" / "index.html").read_text(encoding="utf-8")
    core = (ROOT / "admin" / "static" / "js" / "core.js").read_text(encoding="utf-8")

    assert 'id="proxy-model-mode"' in page
    assert 'option value="follow_global"' in page
    assert 'option value="auto"' in page
    assert 'option value="direct"' in page
    assert 'option value="proxy"' in page
    assert 'id="proxy-model-hint"' in page
    assert "model_connection_mode" in settings
    assert "status.proxy.model_need_url" in settings
    assert_admin_fragment_version_consistent()
    assert_versioned_admin_asset('js/core.js', index)
    assert_versioned_admin_asset('js/settings-auth-network.js', index)
    assert_versioned_admin_asset('i18n.js', index)
    assert_versioned_admin_asset('js/status-users.js', index)


def test_status_summary_links_to_network_config_and_shows_model_mode():
    status = (ROOT / "admin" / "static" / "pages" / "status.html").read_text(encoding="utf-8")
    script = (ROOT / "admin" / "static" / "js" / "status-users.js").read_text(encoding="utf-8")
    assert 'id="s-proxy-model-mode"' in status
    assert 'data-action-args=\'["network-config"]\'' in status
    assert "status.open_network_config" in status
    assert "d.model_connection_mode" in script
