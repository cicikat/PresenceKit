"""P1 Memory Curator tests: life_events ledger, incremental digest, rollback, and recall."""
from __future__ import annotations

import asyncio
import json
import sqlite3
import time
import uuid
from datetime import datetime
from unittest.mock import MagicMock

import pytest

from tests.fixtures.public_assets import TEST_CHAR_ID, TEST_PEER_CHAR_ID


def _scope(uid: str = "life-owner", char_id: str = TEST_CHAR_ID):
    from core.memory.scope import MemoryScope

    return MemoryScope.reality_scope(uid, char_id)


def _principal(uid: str = "life-owner", char_id: str = TEST_CHAR_ID):
    from core.agent_runtime.models import TaskPrincipal

    return TaskPrincipal.reality(uid, char_id)


def _seed_event(scope, event_id: str, text: str, *, turn_id: str | None = None,
                occurred_at: float | None = None, source: str = "desktop"):
    from core.memory.event_store import append_event

    ts = float(occurred_at if occurred_at is not None else time.time())
    tid = turn_id or event_id
    res = append_event(scope, {
        "event_id": event_id,
        "turn_id": tid,
        "seq": 1,
        "occurred_at": ts,
        "ingested_at": ts,
        "uid": scope.uid,
        "char_id": scope.character_id,
        "realm": "reality",
        "kind": "user_message",
        "actor": "user",
        "channel": "desktop",
        "source": source,
        "raw_text": text,
        "visible_text": text,
        "memory_text": text,
        "redaction_state": "scrubbed",
    })
    assert res.ok
    return event_id


def _concept_embed(texts: list[str]) -> list[list[float]]:
    from core.memory import vector_store

    dim = vector_store._configured_dim()
    buckets = (
        ("shopping", ("买", "选购", "大福", "无花果", "护手霜", "下单")),
        ("dining", ("面馆", "尝", "新店", "汤底", "烧麦", "吃")),
        ("body", ("腿", "没拉开", "肩膀", "酸", "胃", "累")),
        ("coffee", ("咖啡", "冰美式", "燕麦拿铁", "热美式")),
        ("outing", ("周六", "展览", "美术馆", "地铁", "出行")),
        ("commit", ("寄", "快递", "周五", "带", "记得")),
    )
    out = []
    for text in texts:
        vec = [0.0] * dim
        low = str(text or "").lower()
        hit = False
        for idx, (_name, cues) in enumerate(buckets):
            score = sum(1.0 for cue in cues if cue in low)
            if score > 0 and idx < dim:
                vec[idx] = score
                hit = True
        if not hit and dim > 0:
            vec[dim - 1] = 0.01
        norm = sum(x * x for x in vec) ** 0.5 or 1.0
        out.append([x / norm for x in vec])
    return out


def test_v5_dossier_db_upgrades_to_v6_with_life_events(sandbox):
    from core.memory import dossiers
    from core.memory.path_resolver import resolve_path

    scope = _scope(uid="v5-upgrade")
    path = resolve_path(scope, "memory_dossiers")
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE dossiers (
              dossier_id TEXT PRIMARY KEY, title TEXT NOT NULL, aliases_json TEXT NOT NULL,
              description TEXT NOT NULL, status TEXT NOT NULL,
              redirect_dossier_id TEXT, revision INTEGER NOT NULL,
              active_understanding_id TEXT, needs_recompute INTEGER NOT NULL DEFAULT 0,
              created_at REAL NOT NULL, updated_at REAL NOT NULL
            );
            CREATE TABLE source_items (
              store_kind TEXT NOT NULL, source_id TEXT NOT NULL, source_revision TEXT NOT NULL,
              ingest_sequence INTEGER NOT NULL, status TEXT NOT NULL, semantic_outcomes_json TEXT NOT NULL,
              attempt INTEGER NOT NULL DEFAULT 0, operation_id TEXT, input_digest TEXT NOT NULL,
              last_error TEXT NOT NULL, revisit_condition TEXT NOT NULL, updated_at REAL NOT NULL,
              rule_version TEXT NOT NULL DEFAULT '', target_revision TEXT NOT NULL DEFAULT '',
              lease_until REAL NOT NULL DEFAULT 0, task_id TEXT NOT NULL DEFAULT '',
              priority_class TEXT NOT NULL DEFAULT 'remaining',
              PRIMARY KEY(store_kind, source_id, source_revision)
            );
            PRAGMA user_version=5;
            """
        )
    status = dossiers.initialize(scope)
    assert status.healthy
    assert status.schema_version == dossiers.SCHEMA_VERSION >= 6
    with sqlite3.connect(path) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"life_events", "life_event_evidence", "rumination_cues"} <= tables


def test_consolidation_worker_dual_digest_rollback_and_tombstone(sandbox, monkeypatch):
    from core.agent_runtime import task_manager
    from core.memory import consolidation_worker, dossiers, embedding, event_store, life_events, vector_store
    from core.tools.event_tools import search_events_wrapper

    uid = "digest-dual"
    scope = _scope(uid=uid)
    principal = _principal(uid=uid)
    now = time.time()

    async def fake_embed(texts):
        return _concept_embed(texts)

    monkeypatch.setattr(embedding, "embed", fake_embed)

    ev1 = _seed_event(scope, "ev_buy:user", "下午买了护手霜和一盒草莓味大福", occurred_at=now - 7200)
    ev2 = _seed_event(scope, "ev_body:user", "右肩膀有点酸，可能昨晚睡姿不太对", occurred_at=now - 3600)
    task, _ = task_manager.create_task(
        principal, capability="memory.consolidation", source="maintenance_trigger",
        idempotency_key="dual-1", ttl_seconds=3600, retry_policy="safe", max_attempts=2,
    )
    lease = task_manager.claim_next(principal, task_id=task["task_id"], capabilities={"memory.consolidation"})

    async def fake_chat(*_args, **_kwargs):
        return json.dumps({
            "dossier_operations": [],
            "life_events": [
                {
                    "category": "purchase",
                    "summary": "用户买了护手霜和草莓味大福",
                    "importance": 3,
                    "confidence_status": "confirmed",
                    "evidence_refs": [ev1],
                },
                {
                    "category": "body_note",
                    "summary": "用户提到右肩膀有点酸，可能睡姿不太对",
                    "importance": 4,
                    "confidence_status": "inferred",
                    "valid_until": now + 3 * 86400,
                    "evidence_refs": [ev2],
                },
            ],
        }, ensure_ascii=False)

    monkeypatch.setattr("core.llm_client.chat", fake_chat)
    monkeypatch.setattr("core.model_registry.resolve_category_info", lambda *_a, **_kw: {"model": "m", "effective_preset": "p"})
    monkeypatch.setattr("core.memory.consolidation_worker._identity_context", lambda _c: ('{"name":"c"}', "rev"))
    monkeypatch.setattr("core.memory.consolidation_worker._foreground_active", lambda *_a, **_kw: False)
    cfg = dict(consolidation_worker._DEFAULTS, enabled=True, call_timeout_seconds=10)
    monkeypatch.setattr("core.memory.consolidation_worker.config", lambda: cfg)

    res = asyncio.run(consolidation_worker._run_claimed(principal, lease, cfg))
    assert res["status"] == "succeeded"
    assert res["result_metadata"]["counters"]["life_events"] == 2

    all_le = life_events.list_life_events(scope)
    assert len(all_le) == 2
    run_id = all_le[0]["run_id"]
    assert run_id

    # search_events finds life_events even with source="life_event"
    raw_tool = asyncio.run(search_events_wrapper(uid, query="护手霜", source="life_event", char_id=TEST_CHAR_ID))
    tool_data = json.loads(raw_tool.safe_summary)
    assert any("护手霜" in item["evidence_text"] for item in tool_data["items"])

    # Tombstone ev2 -> corresponding life_event automatically invisible
    tb = event_store.tombstone_event(scope, ev2)
    assert tb.ok
    visible_after_tb = life_events.search_life_events(scope, query="肩膀")
    assert visible_after_tb == []

    # Rollback remaining life_events by run_id
    rb = life_events.rollback_life_events_by_run(scope, run_id)
    assert rb["rolled_back"] == 1
    assert life_events.list_life_events(scope) == []
    assert asyncio.run(vector_store.query_async(uid, TEST_CHAR_ID, _concept_embed(["护手霜"])[0], k=5, sources=["life_event"])) == []


def test_isolated_sources_cannot_enter_life_events(sandbox):
    from core.memory import dossiers, life_events

    scope = _scope(uid="iso-life")
    web_ev = _seed_event(scope, "ev_web:user", "网页搜索结果", source="web")
    with pytest.raises(dossiers.DossierError, match="evidence_not_found"):
        dossiers.apply_operations(
            scope,
            [{
                "action": "record_life_event",
                "category": "purchase",
                "summary": "不应写入的网页内容",
                "importance": 3,
                "confidence_status": "inferred",
                "evidence_refs": [web_ev],
            }],
            operation_id=uuid.uuid4().hex,
            actor="character:test",
            chain="maintenance",
        )
    assert life_events.list_life_events(scope) == []


def test_daytime_incremental_digest_threshold_trigger(sandbox, monkeypatch):
    from core.memory import consolidation_worker, dossiers

    uid = "inc-trigger"
    scope = _scope(uid=uid)
    principal = _principal(uid=uid)
    now = time.time()

    # Seed 2 turns (below default threshold of 30 turns / 50 events, and below test threshold 5)
    for i in range(2):
        _seed_event(scope, f"ev_pre_{i}:user", f"日常记录 {i}", turn_id=f"t_pre_{i}", occurred_at=now - 600 + i)

    cfg = dict(
        consolidation_worker._DEFAULTS,
        enabled=True,
        night_start_hour=23,
        night_end_hour=7,
        incremental_digest_enabled=True,
        incremental_min_turns=5,
        incremental_min_events=8,
        call_timeout_seconds=10,
    )
    monkeypatch.setattr("core.memory.consolidation_worker.config", lambda: cfg)
    monkeypatch.setattr("core.memory.consolidation_worker._night_window", lambda *_a, **_kw: False)
    monkeypatch.setattr("core.memory.consolidation_worker._backoff_active", lambda: False)
    monkeypatch.setattr("core.memory.consolidation_worker._global_budget_allows", lambda _c: True)
    monkeypatch.setattr("core.memory.consolidation_worker._foreground_active", lambda *_a, **_kw: False)
    monkeypatch.setattr("core.memory.consolidation_worker._discover_scopes", lambda: [principal])
    monkeypatch.setattr("core.model_registry.resolve_category_info", lambda *_a, **_kw: {"model": "m", "effective_preset": "p"})
    monkeypatch.setattr("core.memory.consolidation_worker._identity_context", lambda _c: ('{"name":"c"}', "rev"))

    async def fake_chat(*_a, **_kw):
        return "[]"

    monkeypatch.setattr("core.llm_client.chat", fake_chat)

    consolidation_worker._GLOBAL_SEMAPHORE = asyncio.Semaphore(1)
    below = asyncio.run(consolidation_worker.tick(now=datetime(2026, 12, 6, 14, 0)))
    assert below["status"] == "outside_window"

    # Seed 3 more turns -> reaches 5 turns threshold during daytime
    for i in range(2, 5):
        _seed_event(scope, f"ev_pre_{i}:user", f"日常记录 {i}", turn_id=f"t_pre_{i}", occurred_at=now - 500 + i)

    consolidation_worker._GLOBAL_SEMAPHORE = asyncio.Semaphore(1)
    triggered = asyncio.run(consolidation_worker.tick(now=datetime(2026, 12, 6, 14, 5)))
    assert triggered["status"] == "succeeded"
    assert triggered["model_calls"] == 1
    assert dossiers.maintenance_checkpoint(scope) >= 5


def test_stress_35_noise_turns_and_vps_like_crumbs_recall(sandbox, monkeypatch):
    from core.character_loader import load as load_char
    from core.memory import dossiers, embedding, life_events, mid_term, vector_store
    from core.pipeline import Pipeline

    assert mid_term.MAX_EVENTS >= 60

    uid = "stress-owner"
    scope = _scope(uid=uid)
    now = time.time()

    async def fake_embed(texts):
        return _concept_embed(texts)

    monkeypatch.setattr(embedding, "embed", fake_embed)

    # 5+ realistic anonymized daily crumbs across categories
    samples = [
        ("ev_vps_1", "买了一盒草莓味大福和一袋冻干无花果", "purchase", "用户买了草莓味大福和冻干无花果", 3, "confirmed", now - 4 * 86400),
        ("ev_vps_2", "试了巷口新开的面馆，鲜肉小烧麦也挺香", "food_try", "用户试了巷口新面馆和鲜肉小烧麦", 3, "confirmed", now - 3 * 86400),
        ("ev_vps_3", "左腿后侧筋还没拉开，走路有点紧", "body_note", "用户左腿后侧筋还没拉开，走路发紧", 5, "confirmed", now - 2 * 86400),
        ("ev_vps_4", "最近戒掉冰美式了，改喝热燕麦拿铁", "preference_shift", "用户改喝热燕麦拿铁，戒掉冰美式", 4, "confirmed", now - 2 * 86400),
        ("ev_vps_5", "周六下午打算去美术馆看那个版画展", "outing_schedule", "用户计划周六下午去美术馆看版画展", 4, "confirmed", now - 86400),
        ("ev_vps_6", "记得周五前把闲置快递寄出去", "small_commitment", "用户待在周五前寄出闲置快递", 5, "confirmed", now - 3600),
    ]
    ops = []
    for eid, raw_text, cat, summary, imp, conf, ts in samples:
        _seed_event(scope, f"{eid}:user", raw_text, turn_id=eid, occurred_at=ts)
        asyncio.run(vector_store.index_turn(uid, TEST_CHAR_ID, eid))
        ops.append({
            "action": "record_life_event",
            "category": cat,
            "summary": summary,
            "importance": imp,
            "confidence_status": conf,
            "occurred_at": ts,
            "evidence_refs": [f"{eid}:user"],
        })

    # Add 35 noisy daily chatter turns to compete in event_store & mid_term
    for i in range(35):
        tid = f"noise_stress_{i}"
        _seed_event(scope, f"{tid}:user", f"刚才喝了口水继续看第{i}页材料", turn_id=tid, occurred_at=now - (i + 1) * 1800)
        asyncio.run(vector_store.index_turn(uid, TEST_CHAR_ID, tid))
        mid_term.append(uid, f"闲聊第{i}句", mid_id=f"mt_noise_{i}", source_turn_id=tid, char_id=TEST_CHAR_ID)

    assert len(mid_term.load(uid, char_id=TEST_CHAR_ID)) == 35

    res = dossiers.apply_operations(
        scope, ops, operation_id=uuid.uuid4().hex, actor="character:test", chain="maintenance",
    )
    asyncio.run(life_events.index_life_events(scope, res["results"]))

    char = load_char(TEST_CHAR_ID)
    lore = MagicMock()
    lore.match.return_value = ([], [])
    pipe = Pipeline(char, lore_engine=lore, active_character_id=TEST_CHAR_ID)

    for query, expected in (
        ("前几天我选购了什么", "草莓味大福"),
        ("今天好累啊", "左腿"),
        ("帮我点杯咖啡", "燕麦拿铁"),
        ("周末去哪个展览", "美术馆"),
        ("这周还有啥快递要寄", "快递"),
    ):
        ctx = asyncio.run(pipe.context.fetch(uid, query, frozen_scope=scope))
        msgs, debug = pipe.build_prompt(user_id=uid, content=query, context=ctx, char_id=TEST_CHAR_ID, consume_pending_perception=False)
        joined = "\n".join(str(m.get("content") or "") for m in msgs)
        assert expected in joined, f"missed {expected!r} for query {query!r}"
        assert "6b_life_events" in debug.get("layers_activated", [])


def test_reflect_to_episodic_skips_if_covered_by_life_events(sandbox, monkeypatch):
    from core import llm_client
    from core.memory import dossiers, fixation_pipeline, mid_term
    from core.memory.episodic_memory import _load_memories

    uid = "covered-by-le"
    scope = _scope(uid=uid)
    now = time.time()
    ev = _seed_event(scope, "ev_cov:user", "中午去吃了楼下面馆", occurred_at=now - 1800)
    dossiers.apply_operations(
        scope,
        [{
            "action": "record_life_event",
            "category": "food_try",
            "summary": "用户中午吃了楼下面馆",
            "importance": 2,
            "confidence_status": "confirmed",
            "occurred_at": now - 1800,
            "evidence_refs": [ev],
        }],
        operation_id=uuid.uuid4().hex,
        actor="character:test",
        chain="maintenance",
    )
    mid_term.append(
        uid, "用户吃了楼下面馆", mid_id="mt_cov", source_turn_id="ev_cov",
        source_event_ids=[ev], char_id=TEST_CHAR_ID, occurred_at=now - 1800,
    )

    async def _fake_chat(*_a, **_kw):
        return json.dumps({
            "user_said": ["中午去吃了楼下面馆"],
            "char_reading": [],
            "topic_keywords": ["面馆"],
            "emotion_peak": "neutral",
            "user_state": "relaxed",
            "narrative_summary": "用户吃了楼下面馆",
            "repairs_conflict": False,
            "is_closure": False,
            "closure_keywords": [],
            "is_state_change": False,
            "temporal_ref": "none",
            "event_time_hint": "",
            "strength": 0.25,
            "emotional_intensity": 0.1,
        }, ensure_ascii=False)

    monkeypatch.setattr(llm_client, "chat", _fake_chat)
    ep_id = asyncio.run(fixation_pipeline.reflect_to_episodic(uid, ["mt_cov"], char_id=TEST_CHAR_ID))
    assert ep_id is None
    assert _load_memories(uid, char_id=TEST_CHAR_ID) == []


def test_life_events_admin_routes_and_rollback(sandbox):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from admin.auth import require_scopes
    from admin.routers.memory_consolidation import router
    from core.memory import dossiers

    uid = "admin-le"
    scope = _scope(uid=uid)
    ev = _seed_event(scope, "ev_adm:user", "买了一盏小台灯")
    run_id = uuid.uuid4().hex
    dossiers.begin_maintenance_run(
        scope, run_id=run_id, task_id=uuid.uuid4().hex, work_session_id=uuid.uuid4().hex,
        input_count=1, input_chars=10, token_budget=200, model="m", preset="p",
        identity_revision="id", prompt_revision="v3",
    )
    dossiers.apply_operations(
        scope,
        [{
            "action": "record_life_event",
            "category": "purchase",
            "summary": "用户买了一盏小台灯",
            "importance": 3,
            "confidence_status": "confirmed",
            "evidence_refs": [ev],
        }],
        operation_id=uuid.uuid4().hex,
        actor="character:test",
        chain="maintenance",
        maintenance_run_id=run_id,
    )

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_scopes] = lambda *a, **kw: object()
    for route in app.routes:
        for dep in getattr(getattr(route, "dependant", None), "dependencies", []):
            app.dependency_overrides[dep.call] = lambda: object()

    client = TestClient(app)
    obs = client.get("/observability/life-events", params={"uid": uid, "char_id": TEST_CHAR_ID})
    assert obs.status_code == 200
    assert obs.json()["counts"]["active"] == 1

    listed = client.get("/memory/life-events", params={"uid": uid, "char_id": TEST_CHAR_ID})
    assert listed.status_code == 200
    assert len(listed.json()["items"]) == 1

    rb = client.post(
        "/memory-consolidation/life-events/rollback",
        json={"uid": uid, "char_id": TEST_CHAR_ID, "run_id": run_id},
    )
    assert rb.status_code == 200
    assert rb.json()["rolled_back"] == 1

    obs_after = client.get("/observability/life-events", params={"uid": uid, "char_id": TEST_CHAR_ID})
    assert obs_after.json()["counts"]["active"] == 0
    assert obs_after.json()["counts"]["rolled_back"] == 1
