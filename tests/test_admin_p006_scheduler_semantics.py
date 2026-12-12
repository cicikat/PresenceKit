"""P0-06 pre-fix isolation: never start the background loop, send or invoke a real model."""
import asyncio
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest
import yaml

from core import config_loader
from core.no_outbound import recovery_no_outbound
from core.autonomy import effective_state, runner, signal_adapters, store
from core.autonomy.models import Job, Run
from core.scheduler.triggers import time_based
from tests.fixtures.public_assets import TEST_CHAR_ID as ROLE, install_public_character_cards
from tests.test_admin_persistence_receipts import admin_client  # noqa: F401
from tests.test_inner_diary_write import diary_run  # noqa: F401

UID = "synthetic_owner"
ROUTINES = "/scheduler/config"
AUTONOMY = "/admin/autonomy/config"
WINDOW = ["08:30", "17:30"]
BASE = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def isolated():
    with recovery_no_outbound() as guard:
        yield
    assert not guard.attempts


@pytest.fixture
def panel(admin_client, sandbox):
    install_public_character_cards(sandbox)
    cfg = {"admin": {"unified_owner_auth": False}, "character": {"default": ROLE},
           "scheduler": {"owner_id": UID}, "self_management": {"enabled": False}}
    config_loader.get_config_path().write_text(yaml.safe_dump(cfg), encoding="utf-8")
    config_loader.reload_config()
    assert admin_client.get(AUTONOMY).status_code == 200
    return admin_client


def _proposal(monkeypatch):
    now = datetime(2026, 5, 23, 23, 30)
    monkeypatch.setattr("core.scheduler.rhythm.triggered_on_logical_day", lambda *a, **k: False)
    monkeypatch.setattr("core.scheduler.rhythm.quiet_floor_elapsed", lambda *a, **k: True)
    return time_based.propose_daily_journal({"now_dt": now, "now_ts": now.timestamp(), "char_id": ROLE})


def _set(panel, **fields):
    assert panel.put(ROUTINES, json=fields).status_code == 200
    persisted = yaml.safe_load(config_loader.get_config_path().read_text("utf-8"))["scheduler"]
    returned = panel.get(ROUTINES).json()
    for key, value in fields.items():
        assert persisted[key] == returned[key] == value


def test_omitted_and_explicit_daily_switch(panel, monkeypatch):
    assert effective_state.scheduler_enabled()
    assert effective_state.scheduler_source_enabled("daily_journal")
    assert _proposal(monkeypatch) is not None
    _set(panel, night_reminder=False)
    assert effective_state.scheduler_enabled()
    assert not effective_state.scheduler_source_enabled("night_reminder")
    assert effective_state.scheduler_source_enabled("daily_journal")
    _set(panel, daily_journal=False)
    assert not effective_state.scheduler_source_enabled("daily_journal")
    assert _proposal(monkeypatch) is None


@pytest.mark.parametrize("switch", ["daily_journal", "enabled"])
def test_winner_loses_permission_before_enqueue(panel, monkeypatch, switch):
    proposal = _proposal(monkeypatch)
    assert proposal and proposal.trigger_name == "daily_journal"
    _set(panel, **{switch: False})
    accepted, _ = signal_adapters.emit_scheduler_proposal_signal(UID, ROLE, proposal)
    pending = store.load(UID, ROLE)["pending_signals"]
    assert (accepted, len(pending)) == (False, 0)


def _consume_in_isolation():
    claimed = []

    async def record(job):
        claimed.append(job.source)
        return Run(uid=UID, char_id=ROLE, source=job.source, job_id=job.id)

    from unittest.mock import patch
    with patch.object(runner, "run_job", record):
        asyncio.run(runner.tick(UID, ROLE))
    return (len(claimed), len(store.load(UID, ROLE)["pending_signals"]))


@pytest.mark.parametrize("restart,enabled", [(False, True), (False, False), (True, True), (True, False)])
def test_durable_daily_signal_checked_before_run(panel, monkeypatch, restart, enabled):
    assert panel.patch(AUTONOMY, json={"enabled": True, "talk_enabled": False}).status_code == 200
    _set(panel, daily_journal=True)
    ok, _ = signal_adapters.emit_scheduler_proposal_signal(UID, ROLE, _proposal(monkeypatch))
    assert ok and len(store.load(UID, ROLE)["pending_signals"]) == 1
    if not enabled:
        _set(panel, daily_journal=False)
    if restart:
        # Separate interpreter reopens the same explicit test scope and synthetic YAML only.
        script = """
from pathlib import Path
import json
import core.sandbox as sandbox
from tests.test_admin_p006_scheduler_semantics import _consume_in_isolation, store, UID, ROLE
sandbox._instance = sandbox.DataPaths(mode='test', test_session_id='reopen', project_root=Path.cwd())
sandbox._instance._base = Path.cwd()
assert len(store.load(UID, ROLE)['pending_signals']) == 1
from core.no_outbound import recovery_no_outbound
with recovery_no_outbound() as guard:
    print(json.dumps(_consume_in_isolation()))
    assert not guard.attempts
"""
        env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "TEMP", "TMP", "WINDIR") if k in os.environ}
        env.update(PYTHONPATH=str(BASE), PRESENCEKIT_CONFIG_PATH=str(config_loader.get_config_path()),
                   PYTHONIOENCODING="utf-8")
        output = subprocess.run([sys.executable, "-B", "-c", script], cwd=Path.cwd(), env=env,
                                capture_output=True, timeout=60, encoding="utf-8")
        assert output.returncode == 0, output.stderr[-350:]
        result = tuple(json.loads(output.stdout.splitlines()[-1]))
    else:
        result = _consume_in_isolation()
    assert result == (int(enabled), 0)


@pytest.mark.asyncio
async def test_disabled_speech_preserves_silent_diary(diary_run, sandbox, monkeypatch):
    task, marks, _ = diary_run
    monkeypatch.setattr(config_loader, "get_config", lambda: {
        "scheduler": {"enabled": True, "daily_journal": False},
        "diary": {"characters": [ROLE]},
    })
    await task._check_inner_diary_write()
    assert marks == ["inner_diary_write"]
    assert (sandbox.character_inner_diary(char_id=ROLE) / "2026-05-25.md").is_file()


@pytest.mark.parametrize("partial", [["08:30"], ["", "17:30"], ["08:30", ""]])
def test_schedule_partial_window_cannot_remove_restriction(panel, partial):
    def change(window):
        return panel.patch(AUTONOMY, json={"schedule": {"window": window}})
    assert change(WINDOW).status_code == 200
    assert change(partial).status_code == 422
    assert panel.get(AUTONOMY).json()["schedule"]["window"] == WINDOW
    assert change([]).status_code == 200
    assert panel.get(AUTONOMY).json()["schedule"]["window"] == []


@pytest.mark.parametrize("budget,write_limit,expected", [
    (0, 0, []),
    (2, 0, ["get_time", "get_profile"]),
    (2, 1, ["get_time", "backfill_diary"]),
    (None, 1, ["get_time", "backfill_diary", "get_profile", "list_tool_result_pins"]),
])
def test_tool_budget_reaches_executor(panel, monkeypatch, budget, write_limit, expected):
    edits = {"enabled": True, "talk_enabled": False, "max_write_tools": write_limit}
    if budget is not None:
        edits["max_tools"] = budget
    assert panel.patch(AUTONOMY, json=edits).status_code == 200
    state = store.load(UID, ROLE)
    if budget is None:
        # Old saved state lacked the key entirely.
        del state["config"]["max_tools"]
        assert store.save(UID, ROLE, state)
        state = store.load(UID, ROLE)
    assert state["config"]["max_tools"] == (4 if budget is None else budget)
    offered = ["get_time", "backfill_diary", "get_profile", "list_tool_result_pins",
               "get_memory_consolidation_status"]
    invoked, batches = [], []

    async def model(messages, schemas, **kwargs):
        allowed = {(schema.get("function") or schema)["name"] for schema in schemas}
        batch = [] if batches else [
            {"id": str(index), "name": name,
             "arguments": {"date": "2026-05-25"} if name == "backfill_diary" else {}}
            for index, name in enumerate(offered) if name in allowed
        ]
        batches.append(batch)
        return SimpleNamespace(tool_calls=batch, continuation_items=[], assistant_message={})

    async def execute(name, *_args, **_kwargs):
        invoked.append(name)
        return "done", "ok"

    monkeypatch.setattr("core.llm_client.chat_turn", model)
    monkeypatch.setattr(runner, "_execute_tool", execute)
    job = Job(uid=UID, char_id=ROLE, source="manual")
    run = asyncio.run(runner._run_locked(job, state, Run(uid=UID, char_id=ROLE, source="manual", job_id=job.id)))
    assert invoked == expected
    assert run.tool_names == expected


def test_candidate_becoming_disabled_cannot_win_competition(panel, monkeypatch):
    from core.scheduler import gating
    from core.scheduler.state_machine import TriggerState

    winner = _proposal(monkeypatch)
    monkeypatch.setattr(gating, "get_current_state", lambda _: TriggerState.QUIET)
    monkeypatch.setattr(gating, "is_trigger_ready", lambda *a, **k: True)
    assert gating.collect_and_decide(UID, [winner]) is not None
    _set(panel, daily_journal=False)
    assert gating.collect_and_decide(UID, [winner]) is None


@pytest.mark.parametrize("enabled", [True, False])
def test_preexisting_opportunity_cannot_reopen_after_disable(panel, monkeypatch, enabled):
    from tests.test_scheduler_autonomy_effective_state import _admission_ready

    _admission_ready(monkeypatch)
    assert panel.patch(AUTONOMY, json={"enabled": True, "talk_enabled": False}).status_code == 200
    _set(panel, daily_journal=True)
    assert signal_adapters.emit_scheduler_proposal_signal(UID, ROLE, _proposal(monkeypatch))[0]
    signals = store.drain_pending_signals(UID, ROLE)
    # Actual v1 winner format had trigger but no routine_key. Preserve that old queue contract.
    signals[0].evidence[:] = [{"fact": "scheduler_proposal_winner", "trigger": "daily_journal"}]
    assert store.enqueue_opportunity(UID, ROLE, signals)[0] is not None
    if not enabled:
        _set(panel, daily_journal=False)
    entered = []

    async def evaluate(job, state, run):
        entered.append(job.source)
        return run

    monkeypatch.setattr(runner, "_run_locked", evaluate)
    asyncio.run(runner.tick(UID, ROLE))
    assert len(entered) == int(enabled)


def test_mixed_queue_keeps_another_enabled_source(panel, monkeypatch):
    assert panel.patch(AUTONOMY, json={"enabled": True, "talk_enabled": False}).status_code == 200
    _set(panel, daily_journal=True, morning_greeting=True)
    assert signal_adapters.emit_scheduler_proposal_signal(UID, ROLE, _proposal(monkeypatch))[0]
    assert signal_adapters.emit_trigger_signal(UID, ROLE, "morning_greeting")[0]
    _set(panel, daily_journal=False)
    observed = []

    async def observe(job):
        for signal in job.opportunity["signals"]:
            for fact in signal["evidence"]:
                observed.append(fact.get("routine_key") or fact.get("trigger"))
        return Run(uid=UID, char_id=ROLE, source=job.source, job_id=job.id)

    monkeypatch.setattr(runner, "run_job", observe)
    asyncio.run(runner.tick(UID, ROLE))
    assert observed == ["morning_greeting"]

@pytest.fixture
def scheduler_page(panel):
    from fastapi.testclient import TestClient
    from playwright.sync_api import sync_playwright, expect
    from urllib.parse import urlsplit

    origin = "https://admin.example.org"
    service = TestClient(panel.app, base_url=origin, raise_server_exceptions=False)
    writes, outside = [], []

    def route(item):
        req = item.request
        url = urlsplit(req.url)
        if url.scheme + "://" + url.netloc != origin:
            outside.append(url.hostname)
            return item.abort()
        if req.method not in ("GET", "HEAD") and url.path not in (ROUTINES, AUTONOMY):
            return item.abort()
        with recovery_no_outbound() as guard:
            res = service.request(req.method, req.url, content=req.post_data_buffer,
                                  headers=req.headers, follow_redirects=False)
            assert not guard.attempts
        if req.method in ("PUT", "PATCH"):
            writes.append((req.method, url.path, req.post_data_json, res.status_code))
        item.fulfill(status=res.status_code, body=res.content,
                     content_type=res.headers.get("content-type", "text/plain"))

    assert panel.patch(AUTONOMY, json={"schedule": {"window": WINDOW}}).status_code == 200
    with sync_playwright() as engine:
        browser = engine.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 960})
            page.set_default_timeout(10000)
            page.route("**/*", route)
            page.goto(origin + "/")
            key = page.locator("#key-input")
            key.fill(panel.headers["authorization"].split(" ", 1)[1])
            page.locator('[data-action="doLogin"]').click()
            expect(page.locator("#auth-overlay")).not_to_be_visible()
            page.locator('a[data-page="module-workbench"]').click()
            page.locator('[data-i18n="mod.workbench.cta"]').click()
            page.locator(".ia-drawer-row", has_text="例行候选与后台维护").click()
            expect(page.locator("#autonomy-window-start")).to_have_value(WINDOW[0])
            expect(page.locator("[data-sc-bool=daily_journal]")).to_be_attached()
            writes.clear()
            yield page, writes
            assert not outside
        finally:
            browser.close()
            service.close()


@pytest.mark.browser
def test_old_scheduler_form_preserves_unedited_defaults(panel, scheduler_page):
    page, writes = scheduler_page
    field = page.locator("[data-sc-bool=period_reminder]")
    assert effective_state.scheduler_enabled()
    assert effective_state.scheduler_source_enabled("daily_journal")
    field.click()
    value = field.is_checked()
    with page.expect_response(lambda r: r.url.endswith(ROUTINES) and r.request.method == "PUT"):
        page.locator('[data-action="saveSchedulerConfig"]').click()
    actual = panel.get(ROUTINES).json()
    assert actual["period_reminder"] == value
    assert writes and writes[-1][-1] == 200
    assert yaml.safe_load(config_loader.get_config_path().read_text("utf-8"))["scheduler"]["period_reminder"] == value
    assert (effective_state.scheduler_enabled(),
            effective_state.scheduler_source_enabled("daily_journal"),
            effective_state.scheduler_source_enabled("morning_greeting")) == (True, True, True), sorted(writes[-1][2])
    assert writes == [("PUT", ROUTINES, {"period_reminder": value}, 200)]


@pytest.mark.browser
def test_partial_window_rejected_in_original_form(panel, scheduler_page):
    page, writes = scheduler_page
    card = page.locator('[data-autonomy-card=schedule]')
    card.locator('details > summary').click()
    page.locator("#autonomy-window-end").fill("")
    save = card.locator('[data-action="saveAutonomyCard"]')
    if save.is_enabled():
        save.click()
    # Wait for browser task/microtasks and any outgoing form requests, not a fixed sleep.
    page.wait_for_load_state("networkidle")
    assert panel.get(AUTONOMY).json()["schedule"]["window"] == WINDOW, [(x[2]["schedule"]["window"], x[3]) for x in writes if x[1] == AUTONOMY]
    assert not any(code == 200 for _, path, _, code in writes if path == AUTONOMY)
    assert page.locator("#autonomy-window-start").input_value() == WINDOW[0]
    page.locator("#autonomy-window-start").fill("")
    with page.expect_response(lambda r: r.url.endswith(AUTONOMY) and r.request.method == "PATCH"):
        save.click()
    assert panel.get(AUTONOMY).json()["schedule"]["window"] == []
