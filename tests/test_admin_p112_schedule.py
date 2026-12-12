"""Admin 12: actual mounted app and original browser cards, no live jobs."""
from datetime import datetime, timezone

import pytest
import yaml

from core import client_channels, config_loader, mobile_realtime
from core.autonomy import runner, store, effective_state
from tests.test_admin_p006_scheduler_semantics import (
    AUTONOMY, ROLE, ROUTINES, UID, admin_client, isolated, panel, scheduler_page,
)

STATE = "/admin/autonomy/effective-state"


def _sources(panel):
    return {row["name"]: row for row in panel.get(STATE).json()["trigger_sources"]}


@pytest.mark.parametrize("value", [None, True, False])
def test_client_shortcuts_match_feature_center_without_mutating_config(panel, value):
    path = config_loader.get_config_path()
    if value is not None:
        assert panel.put("/settings/clients", json={"desktop": value, "mobile": value}).status_code == 200
    before = path.read_bytes()
    quick = panel.get("/settings/clients").json()
    flags = panel.get("/settings/feature-flags").json()["flags"]
    for name in ("desktop", "mobile"):
        expected = value is not False
        assert client_channels.enabled(name) is expected
        assert quick["clients"][name]["enabled"] is flags[name + "_channel"]["enabled"] is expected
    assert quick["mobile_realtime"]["effective"] is mobile_realtime.enabled()
    assert (flags["mobile_realtime"]["effective_state"] == "enabled") is mobile_realtime.enabled()
    assert path.read_bytes() == before


@pytest.mark.parametrize("name, field", [("timenode", "timenode"), ("festival", "festival"),
                                          ("holiday_boost", "holiday_boost"), ("overflow", "overflow_trigger")])
def test_scheduler_switch_reaches_canonical_signal_gate(panel, name, field):
    assert effective_state.scheduler_source_enabled(name)
    result = panel.put(ROUTINES, json={field: False})
    assert result.status_code == 200
    assert not effective_state.scheduler_source_enabled(name)
    assert yaml.safe_load(config_loader.get_config_path().read_text("utf-8"))["scheduler"] == {
        "owner_id": UID, field: False}
    assert not _sources(panel)[name]["effective_value"]
    assert panel.get(ROUTINES).json()[field] is False
    assert panel.put(ROUTINES, json={field: True, "enabled": False}).status_code == 200
    assert _sources(panel)[name]["configured_value"]
    assert not effective_state.scheduler_source_enabled(name)


@pytest.mark.parametrize("bad", [{"diary_reminder": True}, {"sensor_aware": True},
                                 {"sensor_aware": {"enabled": "false"}}, {"festival": 1}])
def test_invalid_known_source_cannot_fake_success(panel, bad):
    path = config_loader.get_config_path()
    before = path.read_bytes()
    assert panel.put(ROUTINES, json={**bad, "daily_journal": False}).status_code == 422
    assert path.read_bytes() == before


def test_sensor_switch_is_off_until_requested_and_never_starts_collection(panel):
    assert not _sources(panel)["sensor_aware"]["configured_value"]
    assert not effective_state.scheduler_source_enabled("sensor_aware")
    path = config_loader.get_config_path()
    root = yaml.safe_load(path.read_text("utf-8"))
    root["scheduler"]["sensor_aware"] = {"tick_interval_seconds": 90}
    path.write_text(yaml.safe_dump(root), "utf-8")
    config_loader.reload_config()
    for value in [True, False]:
        assert panel.put(ROUTINES, json={"sensor_aware": {"enabled": value}}).status_code == 200
        root["scheduler"]["sensor_aware"]["enabled"] = value
        assert yaml.safe_load(path.read_text("utf-8")) == root
        assert effective_state.scheduler_source_enabled("sensor_aware") is value
        assert _sources(panel)["sensor_aware"]["configured_value"] is value


def test_autonomy_write_rejects_stale_role(panel, monkeypatch):
    tag = panel.get(AUTONOMY).headers.get("etag")
    assert tag
    monkeypatch.setattr("core.character_context.selected_character_id_or_none", lambda: "another")
    response = panel.patch(AUTONOMY, headers={"If-Match": tag}, json={"talk_enabled": False})
    assert response.status_code == 412
    for role in (ROLE, "another"):
        assert store.load(UID, role)["config"]["talk_enabled"]


def test_layers_constraint_and_next_scheduled_slot(panel, monkeypatch):
    import types
    now = datetime(2026, 12, 13, 23, 30, tzinfo=timezone.utc).timestamp()
    monkeypatch.setattr(effective_state, "time", types.SimpleNamespace(time=lambda: now))
    cfg = {"enabled": True, "time": "01:10", "timezone": "UTC", "weekdays": [0], "window": ["23:00", "02:00"]}
    assert panel.patch(AUTONOMY, json={"enabled": True, "schedule": cfg}).status_code == 200
    assert panel.put(ROUTINES, json={"enabled": False}).status_code == 200
    state = panel.get(STATE).json()
    assert state["char_id"] == ROLE
    assert state["talk"]["effective_value"] is False
    assert state["proactive"]["can_evaluate"] is False
    assert state["schedule_preview"]["reason"] == "scheduler_disabled"
    assert panel.put(ROUTINES, json={"enabled": True}).status_code == 200
    preview = panel.get(STATE).json()["schedule_preview"]
    next_at = datetime(2026, 12, 14, 1, 10, tzinfo=timezone.utc).timestamp()
    assert preview["next_at"] == next_at and runner._schedule_due(cfg, next_at, 0)
    assert panel.patch(AUTONOMY, json={"schedule": {"time": "12:00"}}).status_code == 200
    assert panel.get(STATE).json()["schedule_preview"]["reason"] == "outside_window"


@pytest.mark.browser
def test_cross_card_talk_and_interval(panel, scheduler_page):
    from playwright.sync_api import expect
    page, writes = scheduler_page
    control = page.locator("[data-autonomy-card=control]")
    interval = page.locator("[data-autonomy-card=interval]")
    talk = page.locator("#autonomy-talk")
    assert talk.is_checked()
    talk.focus()
    page.keyboard.press("Space")
    expect(control.locator(".autonomy-dirty")).to_be_visible()
    page.locator("#autonomy-interval").fill("700")
    with page.expect_response(lambda r: r.url.endswith(AUTONOMY) and r.request.method == "PATCH"):
        interval.locator("button[data-action=saveAutonomyCard]").click()
    page.wait_for_load_state("networkidle")
    saved = panel.get(AUTONOMY).json()
    assert saved["talk_enabled"] and saved["interval"]["seconds"] == 700
    assert not talk.is_checked()
    expect(control.locator(".autonomy-dirty")).to_be_visible()
    assert writes == [("PATCH", AUTONOMY, {"interval": {"seconds": 700}}, 200)]
    with page.expect_response(lambda r: r.url.endswith(AUTONOMY) and r.request.method == "PATCH"):
        control.locator("button[data-action=saveAutonomyCard]").click()
    expect(control.locator(".autonomy-dirty")).to_be_hidden()
    assert writes[-1][2] == {"talk_enabled": False}
    assert not panel.get(AUTONOMY).json()["talk_enabled"]
