"""Admin 12: actual mounted app and original browser cards, no live jobs."""
from datetime import datetime

import re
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
    now = datetime(2026, 12, 13, 23, 30).timestamp()
    monkeypatch.setattr(effective_state, "time", types.SimpleNamespace(time=lambda: now))
    cfg = {"enabled": True, "time": "01:10", "timezone": "local", "weekdays": [0], "window": ["23:00", "02:00"]}
    assert panel.patch(AUTONOMY, json={"enabled": True, "schedule": cfg}).status_code == 200
    assert panel.put(ROUTINES, json={"enabled": False}).status_code == 200
    state = panel.get(STATE).json()
    assert state["char_id"] == ROLE
    assert state["talk"]["effective_value"] is False
    assert state["proactive"]["can_evaluate"] is False
    assert state["schedule_preview"]["reason"] == "scheduler_disabled"
    assert panel.put(ROUTINES, json={"enabled": True}).status_code == 200
    preview = panel.get(STATE).json()["schedule_preview"]
    next_at = datetime(2026, 12, 14, 1, 10).timestamp()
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

@pytest.mark.browser
def test_slow_save_retry_and_reload_do_not_move_or_drop_drafts(panel, scheduler_page, monkeypatch):
    from playwright.sync_api import expect
    page, writes = scheduler_page
    control = page.locator("[data-autonomy-card=control]")
    interval = page.locator("[data-autonomy-card=interval]")
    save_interval = interval.locator("[data-action=saveAutonomyCard]")
    save_control = control.locator("[data-action=saveAutonomyCard]")
    talk = page.locator("#autonomy-talk")
    seconds = page.locator("#autonomy-interval")
    limits = page.locator("#autonomy-daily")
    talk.click()
    seconds.fill("650")
    held = []

    def delay_once(route):
        req = route.request
        assert req.method == "PATCH" and req.post_data_json == {"interval": {"seconds": 650}}
        res = panel.patch(AUTONOMY, json=req.post_data_json, headers={"If-Match": req.headers["if-match"]})
        assert res.status_code == 200
        held.append((route, res))

    page.route("**" + AUTONOMY, delay_once, times=1)
    with page.expect_request(lambda r: r.url.endswith(AUTONOMY) and r.method == "PATCH"):
        save_interval.click()
    seconds.fill("701")
    page.locator("[data-sc-bool=timenode]").click()
    expect(save_interval).to_have_attribute("aria-busy", "true")
    assert len(held) == 1
    with monkeypatch.context() as mp:
        mp.setattr(store, "replace_config", lambda *a, **kw: False)
        with page.expect_response(lambda r: r.url.endswith(AUTONOMY) and r.status == 503):
            save_control.click()
    assert panel.get(AUTONOMY).json()["talk_enabled"]
    expect(control.locator(".autonomy-dirty")).to_be_visible()
    limits.fill("48")
    with page.expect_response(lambda r: r.url.endswith(AUTONOMY) and r.request.method == "PATCH"):
        save_control.click()
    expect(control.locator(".autonomy-dirty")).to_be_hidden()
    assert writes[-1][2] == {"daily_evaluation_budget": 48, "talk_enabled": False}
    held[0][0].fulfill(status=200, json=held[0][1].json(), headers={"etag": held[0][1].headers["etag"]})
    expect(save_interval).not_to_have_attribute("aria-busy", "true")
    expect(talk).not_to_be_checked()
    expect(seconds).to_have_value("701")
    expect(interval.locator(".autonomy-dirty")).to_be_visible()
    page.reload()
    page.wait_for_load_state("networkidle")
    if not page.locator("#page-autonomy-settings").is_visible():
        page.keyboard.press("Control+k")
        page.locator("#admin-command-input").fill("autonomy-settings")
        page.locator("#admin-command-results button").first.click()
    expect(page.locator("#autonomy-live-status")).to_contain_text(ROLE)
    expect(seconds).to_have_value("701")
    expect(talk).not_to_be_checked()
    expect(interval.locator(".autonomy-dirty")).to_be_visible()
    assert panel.get(AUTONOMY).json()["interval"]["seconds"] == 650
    expect(page.locator("[data-sc-bool=timenode]")).not_to_be_checked()
    assert effective_state.scheduler_source_enabled("timenode") is True
    with page.expect_response(lambda r: r.url.endswith(AUTONOMY) and r.request.method == "PATCH"):
        save_interval.click()
    expect(interval.locator(".autonomy-dirty")).to_be_hidden()
    assert panel.get(AUTONOMY).json()["interval"]["seconds"] == 701
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.browser
def test_source_entry_calendar_and_role_change(panel, scheduler_page, monkeypatch):
    from playwright.sync_api import expect
    page, writes = scheduler_page
    expect(page.locator("#autonomy-live-status")).to_contain_text(ROLE)
    expect(page.locator("#autonomy-next-slot")).to_contain_text("未开启定时唤醒")
    assert not page.locator("[data-sc-bool=sensor_aware]").is_checked()
    assert not page.locator("[data-sc-bool=diary_reminder]").count()
    page.locator("[data-sc-bool=festival]").click()
    with page.expect_response(lambda r: r.url.endswith(ROUTINES) and r.request.method == "PUT"):
        page.locator("[data-action=saveSchedulerConfig]").click()
    assert writes[-1][2] == {"festival": False}
    assert not effective_state.scheduler_source_enabled("festival")
    page.locator("#autonomy-schedule-enabled").click()
    with page.expect_response(lambda r: r.url.endswith(AUTONOMY) and r.request.method == "PATCH"):
        page.locator("[data-autonomy-card=schedule] [data-action=saveAutonomyCard]").click()
    expect(page.locator("#autonomy-next-slot")).to_contain_text("自主活动已关闭")
    page.locator("#autonomy-enabled").click()
    with page.expect_response(lambda r: r.url.endswith(AUTONOMY) and r.request.method == "PATCH"):
        page.locator("[data-autonomy-card=control] [data-action=saveAutonomyCard]").click()
    expect(page.locator("#autonomy-next-slot")).to_have_text(re.compile(r".*\d{4}.*"))
    no_target = store.load(UID, "another")["config"]
    page.locator("#autonomy-talk").click()
    monkeypatch.setattr("core.character_context.selected_character_id_or_none", lambda: "another")
    with page.expect_response(lambda r: r.url.endswith(AUTONOMY) and r.status == 412):
        page.locator("[data-autonomy-card=control] [data-action=saveAutonomyCard]").click()
    expect(page.locator("[data-autonomy-card=control] .autonomy-dirty")).to_be_visible()
    assert no_target == store.load(UID, "another")["config"]
    assert store.load(UID, ROLE)["config"]["talk_enabled"]
    page.reload()
    page.wait_for_load_state("networkidle")
    if not page.locator("#page-autonomy-settings").is_visible():
        page.keyboard.press("Control+k")
        page.locator("#admin-command-input").fill("autonomy-settings")
        page.locator("#admin-command-results button").first.click()
    expect(page.locator("#autonomy-live-status")).to_contain_text("another")
    expect(page.locator("#autonomy-talk")).to_be_checked()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

@pytest.mark.parametrize("talk,channels,blocked,expected", [
    (True, 1, False, "ok"), (True, 0, False, "no_delivery_channel"),
    (False, 1, False, "talk_disabled"), (True, 1, True, "suppressed_proactive_off"),
])
def test_role_gates_and_status_are_consistent(panel, monkeypatch, talk, channels, blocked, expected):
    from core.autonomy import runtime_ports
    from tests.test_scheduler_autonomy_effective_state import _admission_ready

    _admission_ready(monkeypatch)
    monkeypatch.setattr("core.character_loader.is_proactive_disabled", lambda: blocked)
    monkeypatch.setattr("core.autonomy.talk_gate.check", lambda _uid: ("allow", "ok"))
    monkeypatch.setattr(runtime_ports, "_ports", runtime_ports.AutonomyRuntimePorts(
        scheduler_runtime_reader=lambda: {"available": True, "task_state": "running"},
        loaded_role_reader=lambda: ROLE,
        delivery_channel_reader=lambda: channels,
    ))
    assert panel.patch(AUTONOMY, json={"enabled": True, "talk_enabled": talk}).status_code == 200
    state = panel.get(STATE).json()
    assert state["proactive"]["can_evaluate"] is (not blocked)
    assert state["talk"]["reason"] == expected
    assert state["talk"]["effective_value"] is (expected == "ok")
    status = panel.get("/admin/autonomy/status").json()
    assert status["talk"]["available"] is state["talk"]["effective_value"]
    assert status["talk"]["reason"] == expected
    assert status["next_due_at"] is None
    assert not store.load(UID, ROLE)["jobs"]


@pytest.mark.parametrize("policy,weekdays,expected", [
    ("catch_up_once", [0], "scheduled"), ("skip", [0], "outside_window"), ("skip", [], "no_weekdays"),
])
def test_preview_reuses_calendar_window_and_miss_policy(policy, weekdays, expected):
    from core.autonomy.schedule_preview import next_slot

    now = datetime(2026, 12, 14, 10, 30).timestamp()
    cfg = {"enabled": True, "time": "12:00", "weekdays": weekdays, "timezone": "local",
           "window": ["12:40", "13:00"], "restart_miss_policy": policy}
    slot = next_slot(cfg, now=now, last=0, scheduler_enabled=True, autonomy_enabled=True)
    assert slot["reason"] == expected
    if expected == "scheduled":
        assert slot["next_at"] == datetime(2026, 12, 14, 12, 40).timestamp()
        assert runner._schedule_due(cfg, slot["next_at"], 0)
    else:
        assert slot["next_at"] is None


@pytest.mark.parametrize("field,month,day", [
    ("timenode", 12, 14), ("festival", 10, 31), ("holiday_boost", 5, 2), ("overflow_trigger", 5, 2),
])
def test_accepted_setting_reaches_registered_proposer_before_execution(panel, monkeypatch, field, month, day):
    from core.scheduler.triggers import festival, overflow, timenode

    producer = {"timenode": timenode.propose, "festival": festival.propose_festival,
                "holiday_boost": festival.propose_holiday_boost, "overflow_trigger": overflow.propose}[field]
    ctx = {"uid": UID, "char_id": ROLE, "now_dt": datetime(2026, month, day, 16)}
    signals = overflow.OverflowSignals(1, 1, 1, 1, 1)
    monkeypatch.setattr(overflow, "compute_signals", lambda *a, **kw: signals)
    assert producer(ctx) is not None
    assert panel.put(ROUTINES, json={field: False}).status_code == 200
    assert producer(ctx) is None
    assert panel.put(ROUTINES, json={field: True}).status_code == 200
    assert producer(ctx) is not None
    assert not store.load(UID, ROLE)["jobs"]


def test_sensor_switch_controls_tick_not_device_permissions(panel, monkeypatch):
    import asyncio
    from core.scheduler import loop
    from core.scheduler.triggers import sensor_aware
    hits = []

    async def offline_tick():
        hits.append("tick")

    monkeypatch.setattr(sensor_aware, "handle_tick", offline_tick)
    monkeypatch.setattr("core.scheduler.state_machine.feed_sensor_tick", lambda *a: None)
    monkeypatch.setattr(loop, "_last_sensor_aware_tick", 0.0)
    for switch, expected in [(None, []), (True, ["tick"]), (False, ["tick"])]:
        if switch is not None:
            assert panel.put(ROUTINES, json={"sensor_aware": {"enabled": switch}}).status_code == 200
        loop._last_sensor_aware_tick = 0.0
        asyncio.run(loop._check_sensor_aware())
        assert hits == expected
    assert not store.load(UID, ROLE)["config"]["phone_ambient"]["enabled"]


@pytest.mark.browser
def test_circuit_limits_reach_the_selected_role_only(panel, scheduler_page):
    from playwright.sync_api import expect
    from core.autonomy.models import Job, Run

    page, writes = scheduler_page
    control = page.locator("[data-autonomy-card=control]")
    control.locator("details", has=page.locator("#autonomy-max-tools")).locator("summary").click()
    assert page.locator("#autonomy-circuit-failures").count() == 1
    page.locator("#autonomy-circuit-failures").fill("1")
    page.locator("#autonomy-circuit-wait").fill("120")
    with page.expect_response(lambda req: req.url.endswith(AUTONOMY) and req.request.method == "PATCH"):
        control.locator("[data-action=saveAutonomyCard]").click()
    expect(control.locator(".autonomy-dirty")).to_be_hidden()
    assert writes[-1][2] == {"circuit_failure_threshold": 1, "circuit_cooldown_seconds": 120}
    state = store.load(UID, ROLE)
    assert state["config"]["circuit_cooldown_seconds"] == 120
    job = Job(uid=UID, char_id=ROLE, source="interval")
    failure = Run(uid=UID, char_id=ROLE, source="interval", job_id=job.id, disposition="timeout")
    store._update_finish_counters(state, job, failure)
    assert store.circuit_open(state)
    assert not store.circuit_open(store.load(UID, "another"))
    assert store.load(UID, "another")["config"]["circuit_failure_threshold"] == 3
