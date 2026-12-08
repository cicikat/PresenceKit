"""工单 03 回归：运行趋势的自主活动取数与服务端聚合。

定义：一次自主活动 = autonomy 账本里一条实际启动的 Run（按 run id 去重）。
沙盒任务不计入；只有沙盒任务时活动为零，有自主运行而无沙盒任务时非零。

覆盖：去重/重试更新、窗口外、跨日窗口、超旧 limit（>100 条）、双角色
隔离、空数据真实零、未知角色 422、API 调用 attempts/logical 口径。
"""

import json
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient

from admin.auth import TokenInfo
from core.autonomy.trend import aggregate_api_calls, aggregate_runs
from tests.fixtures.public_assets import (
    TEST_CHAR_ID,
    TEST_PEER_CHAR_ID,
    install_public_character_cards,
)

CHAR_A = TEST_CHAR_ID
CHAR_B = TEST_PEER_CHAR_ID
HEADERS = {"Authorization": "Bearer admin"}
HOUR = 3600.0


def _run(run_id, started, *, source="interval", status="", talk=False, disposition=""):
    return {
        "id": run_id,
        "started_at": started,
        "finished_at": started + 10,
        "source": source,
        "evaluation_status": status,
        "talk_sent": talk,
        "disposition": disposition,
    }


def test_aggregate_dedupes_retries_and_buckets_by_start():
    start = 1_700_000_000.0
    runs = [
        _run("r1", start + 10, status="blocked_or_failed", disposition="llm_failed"),
        # Same run id rewritten on finish: must count once, with final outcome.
        _run("r1", start + 10, status="talk_sent", talk=True, disposition="completed_talk_sent"),
        _run("r2", start + HOUR + 5, status="evaluated_silent", disposition="completed_no_op"),
        _run("r3", start - 5, status="talk_sent", talk=True),  # before window
        _run("r4", start + 2 * HOUR, status="talk_sent", talk=True),  # at window end (excluded)
        {"started_at": start + 20, "source": "overflow", "evaluation_status": "tools_completed_no_talk", "talk_sent": False, "disposition": "completed_tools_only"},  # legacy, no id
    ]
    result = aggregate_runs(runs, window_start=start, window_end=start + 2 * HOUR)
    assert result["totals"] == {
        "total": 3, "delivered": 1, "silent": 2, "blocked_or_failed": 0, "in_progress": 0,
    }
    assert result["buckets"][0]["total"] == 2
    assert result["buckets"][1]["total"] == 1
    assert result["by_source"] == {"interval": 2, "overflow": 1}
    assert result["unique_runs"] == 5


def test_aggregate_counts_beyond_old_client_limit_and_across_midnight():
    # Window crossing a day boundary; 150 runs in one hour exceeds both the
    # old sandbox limit=100 and the autonomy runs endpoint limit.
    day = 1_700_006_400.0  # aligned to an epoch hour boundary
    start = day - 2 * HOUR  # 22:00 previous day
    runs = [
        _run(f"bulk-{i}", start + 2 * HOUR + i, status="evaluated_silent", disposition="completed_no_op")
        for i in range(150)
    ]
    runs.append(_run("late", start + 3 * HOUR + 30, status="talk_sent", talk=True))
    result = aggregate_runs(runs, window_start=start, window_end=start + 4 * HOUR)
    assert result["totals"]["total"] == 151
    assert result["buckets"][2]["total"] == 150
    assert result["buckets"][3]["delivered"] == 1


def test_aggregate_api_calls_attempts_vs_logical():
    start = 1_700_000_000.0
    rows = [
        {"ts": start + 1, "ok": False, "logical_call_id": "call-1"},
        {"ts": start + 2, "ok": True, "logical_call_id": "call-1"},  # retry of same logical call
        {"ts": start + 3, "ok": True, "logical_call_id": "call-2"},
        {"ts": start + HOUR, "ok": True},  # legacy row, own logical call; next bucket
        {"ts": start - 1, "ok": True, "logical_call_id": "outside"},
    ]
    result = aggregate_api_calls(rows, window_start=start, window_end=start + 2 * HOUR)
    assert result["attempts"] == 4
    assert result["failed"] == 1
    assert result["logical_calls"] == 3
    assert result["buckets"][0]["attempts"] == 3
    assert result["buckets"][1]["attempts"] == 1


def _write_active(sandbox, char_id):
    path = sandbox.active_prompt_assets()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"active_character": char_id}), encoding="utf-8")


def _seed_runs(uid, char_id, runs):
    from core.autonomy import store

    state = store.load(uid, char_id)
    state["runs"] = runs
    assert store.save(uid, char_id, state)


def _client(monkeypatch, sandbox):
    install_public_character_cards(sandbox)
    monkeypatch.setattr(
        "admin.auth.resolve_token",
        lambda token: TokenInfo("fixture", frozenset({token})),
    )
    from admin.routers import observability

    app = FastAPI()
    app.include_router(observability.router)
    return TestClient(app)


def test_trend_endpoint_counts_runs_not_sandbox_tasks(sandbox, monkeypatch):
    _write_active(sandbox, CHAR_A)
    now = time.time()
    _seed_runs("test_owner", CHAR_A, [
        _run("a1", now - 60, status="talk_sent", talk=True, disposition="completed_talk_sent"),
        _run("a2", now - 120, status="evaluated_silent", disposition="completed_no_op"),
        _run("a3", now - 25 * HOUR, status="talk_sent", talk=True),  # outside 24h
    ])
    _seed_runs("test_owner", CHAR_B, [
        _run("b1", now - 30, status="talk_sent", talk=True, disposition="completed_talk_sent"),
    ])
    from core import api_call_log

    api_call_log.append(caller="llm_client", purpose="chat", provider="fixture",
                        model="fixture-model", duration_ms=5, ok=True, logical_call_id="trend-1")
    api_call_log.append(caller="llm_client", purpose="chat", provider="fixture",
                        model="fixture-model", duration_ms=5, ok=True, logical_call_id="trend-1")

    with _client(monkeypatch, sandbox) as client:
        body = client.get("/observability/activity-trend", headers=HEADERS).json()
        assert body["scope"]["char_id"] == CHAR_A
        assert body["activity"]["totals"]["total"] == 2
        assert body["activity"]["totals"]["delivered"] == 1
        assert body["activity"]["totals"]["silent"] == 1
        assert sum(b["total"] for b in body["activity"]["buckets"]) == 2
        assert body["api_calls"]["attempts"] == 2
        assert body["api_calls"]["logical_calls"] == 1
        assert body["ledger"]["runs_stored"] == 3

        other = client.get(
            "/observability/activity-trend", params={"char_id": CHAR_B}, headers=HEADERS
        ).json()
        assert other["activity"]["totals"]["total"] == 1

        assert client.get(
            "/observability/activity-trend", params={"char_id": "missing_char"}, headers=HEADERS
        ).status_code == 422


def test_trend_endpoint_empty_ledger_is_real_zero(sandbox, monkeypatch):
    _write_active(sandbox, CHAR_A)
    with _client(monkeypatch, sandbox) as client:
        body = client.get("/observability/activity-trend", headers=HEADERS).json()
        assert body["activity"]["totals"]["total"] == 0
        assert body["api_calls"]["attempts"] == 0
        assert body["ledger"]["ledger_capped"] is False
