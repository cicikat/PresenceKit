"""Executable regression of migrated controls and stale response handling."""
from admin_static_assets import assert_versioned_admin_asset
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_creation_assets_are_split_setting_rows():
    page = (ROOT / "admin/static/pages/data-management.html").read_text(encoding="utf-8")
    source = (ROOT / "admin/static/js/settings-feature-center.js").read_text(encoding="utf-8")
    index = (ROOT / "admin/static/index.html").read_text(encoding="utf-8")
    assert 'id="data-reality-assets"' in page
    assert 'behavior-section-body' in page
    assert not (ROOT / "admin/static/pages/creation-center.html").exists()
    assert 'id="creation-assets"' in page
    assert "function creationAssetRow" in source
    assert "admin-setting-row" in source
    assert "id=\"creation-avatar\"" in source
    assert "data-action=\"saveCreationAssets\"" in source
    assert "data-action=\"uploadCreationAvatar\"" in source
    assert "PATCH','/settings/prompt-assets'" in source
    assert_versioned_admin_asset('js/settings-feature-center.js', index)


def test_thinking_controls_live_on_model_routing_not_conversation_page():
    routing = (ROOT / "admin/static/pages/model-routing.html").read_text(encoding="utf-8")
    conversation = (ROOT / "admin/static/pages/character-behavior.html").read_text(encoding="utf-8")
    source = (ROOT / "admin/static/js/settings-conversation-thinking.js").read_text(encoding="utf-8")
    settings = (ROOT / "admin/static/js/settings-llm-routing.js").read_text(encoding="utf-8")
    assert 'id="mr-thinking-card"' in routing
    assert 'data-action="saveThinkingSettings"' in routing
    assert 'data-action="saveThinkingSettings"' not in conversation
    assert "conversation-thinking-jump" in source
    assert "thinking_moved" in source
    assert "function loadThinkingSettings()" in source
    assert "function saveThinkingSettings()" in source
    assert "function showThinkingRouteStatus" in source
    assert "jumpToMonologueCategory" in source
    assert 'id="mr-thinking-route"' in routing
    assert "routing.thinking.live_profile" not in source
    assert "routing.thinking.last_status" not in source
    assert "未配置直接回落 chat" not in routing
    assert "if (typeof loadThinkingSettings === 'function') loadThinkingSettings();" in settings
    assert "['enabled'" in source
    assert "['mode'" in source
    assert 'class="admin-toolbar"' in source
    assert 'class="checkbox-row"' in source
    assert 'type === \'boolean\'' in source or 'type === "boolean"' in source


def test_feature_center_groups_category_switches():
    page = (ROOT / "admin/static/pages/feature-center.html").read_text(encoding="utf-8")
    source = (ROOT / "admin/static/js/settings-feature-center.js").read_text(encoding="utf-8")
    device = (ROOT / "admin/static/pages/character-behavior.html").read_text(encoding="utf-8")
    assert "CENTER_GROUPED_FLAGS" in source
    assert "screen_peek" in source
    assert "/system/meta-mode" not in source
    routes = (ROOT / "admin/static/js/settings-feature-save.js").read_text(encoding="utf-8")
    assert "PUT','/settings/agent-runtime-browser'" in routes
    assert "PUT','/sticker-config'" in routes
    assert "settings_center.perception_and_computer_actions" in source
    assert "settings_center.output_and_interaction" in source
    assert "settings_center.external_capabilities" in source
    # Switches retain their state and actions without explanatory copy.
    assert "data-center-state" in source
    assert "flag.self_management_hint" not in source
    assert 'id="metamode-ttl"' not in device
    assert "status.dangermode.ttl" not in device
    assert 'data-action-args=\'["output-settings"]\'' not in page
    assert 'id="feature-center-list"' in page


def test_settings_center_control_contracts():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for the admin JavaScript regression")
    result = subprocess.run([node, "tests/settings_center_ui.cjs"], cwd=ROOT,
                            capture_output=True, text=True, encoding="utf-8")
    assert result.returncode == 0, result.stdout + result.stderr
