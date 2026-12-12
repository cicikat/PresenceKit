"""Run explicitly with pytest; reuse the G1-04 same-origin fixture and real settings handlers."""
import pytest
import yaml

from core import config_loader
from tests.admin_p0_04_browser import A, B, FLAGS, _search, editor, panel, pw  # noqa: F401
from tests.test_admin_p005_flag_consumers import CONSUMERS, DORMANT


@pytest.mark.parametrize("panel", [1440, 480, 360], indirect=True)
def test_wired_controls_and_retired_values(panel, editor):
    data = editor.read()
    data["feature_flag_overrides_version"] = 1
    data["feature_flag_overrides"] = {A: dict.fromkeys(DORMANT, False)}
    data["feature_flag_overrides"][A]["private_exchange"] = True
    config_loader.get_config_path().write_text(yaml.safe_dump(data), encoding="utf-8")
    _search(panel, "feature-center")
    picker = panel.locator("#feature-flag-context")
    root = panel.locator("#feature-center-list")
    experiment = root.locator('[data-center-name="event_edge_proposer"]')
    picker.wait_for()
    assert not experiment.count()
    picker.select_option(A)
    pw.expect(experiment).to_be_disabled()
    enabled = root.locator('[data-center-source="flag"]:enabled')
    assert set(enabled.evaluate_all("inputs=>inputs.map(input=>input.dataset.centerName)")) == set(CONSUMERS)
    for name in DORMANT:
        assert root.locator(f'[data-center-name="{name}"]').is_disabled()
    assert editor.read() == data
    for name in ["private_exchange", "event_edge_proposer"]:
        row = root.locator(f'[data-feature-row]:has([data-center-name="{name}"])')
        pw.expect(row).to_contain_text("旧覆盖为开" if name == "private_exchange" else "旧覆盖为关")
        with panel.expect_response(lambda r: r.url.endswith(FLAGS) and r.request.method == "PUT") as saved:
            row.locator('button[data-action="clearFlagOverride"]').click()
        assert saved.value.status == 200 and saved.value.request.headers.get("if-match")
        assert saved.value.request.post_data_json == {"char_id": A, "clear_overrides": [name], "flags": {}}
        del data["feature_flag_overrides"][A][name]
        assert editor.read() == data
        if name == "private_exchange":
            pw.expect(row).not_to_contain_text("旧覆盖")
            assert row.locator("input").is_disabled()
    pw.expect(experiment).to_have_count(0)
    picker.select_option(B)
    pw.expect(root.locator('[data-center-name="studio_spaces"]')).to_have_attribute("data-center-char", B)
    assert root.locator('[data-action="clearFlagOverride"]').count() == 0
    picker.select_option("")
    pw.expect(root.locator('[data-center-name="private_exchange"]')).to_be_enabled()
    assert not experiment.count()
    assert editor.read() == data
