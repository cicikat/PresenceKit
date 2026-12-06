"""P2 Memory Curator tests: 7-day reality timeline, event edges, and state superseding."""
from __future__ import annotations

import asyncio
import json
import time
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest

from tests.fixtures.public_assets import TEST_CHAR_ID, TEST_PEER_CHAR_ID


def _scope(uid: str = "timeline-owner", char_id: str = TEST_CHAR_ID):
    from core.memory.scope import MemoryScope

    return MemoryScope.reality_scope(uid, char_id)


def _seed_event(scope, event_id: str, text: str, *, occurred_at: float | None = None, source: str = "desktop"):
    from core.memory.event_store import append_event

    ts = float(occurred_at if occurred_at is not None else time.time())
    assert append_event(scope, {
        "event_id": event_id,
        "turn_id": event_id,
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
    }).ok
    return event_id


def test_reality_timeline_budget_isolation_and_hidden_state_safety(sandbox):
    from core.memory import dossiers, health_state, reality_timeline, user_hidden_state_store
    from core.memory.user_hidden_state import UpdateSource, default_hidden_state, nudge_current_sensitivity

    uid = "tl-safe"
    scope = _scope(uid=uid)
    peer_scope = _scope(uid=uid, char_id=TEST_PEER_CHAR_ID)
    now = time.time()

    health_state.set_period_date(uid, (date.today() - timedelta(days=27)).isoformat(), char_id=TEST_CHAR_ID)
    health_state.mutate(uid, lambda s: s["sleep_segments"].extend([
        {"date": (date.today() - timedelta(days=1)).isoformat(), "duration_hours": 4.8},
        {"date": date.today().isoformat(), "duration_hours": 4.5},
    ]), char_id=TEST_CHAR_ID)

    hs = default_hidden_state()
    now_iso = datetime.now(timezone.utc).isoformat()
    nudge_current_sensitivity(hs, 20.0, UpdateSource.REALITY_BEHAVIOR, now_iso)
    hs.sensitivity.current.value = 72.34
    hs.sensitivity.current.last_confirmed_at = now_iso
    user_hidden_state_store.save_hidden_state(uid, hs, char_id=TEST_CHAR_ID)

    ev1 = _seed_event(scope, "ev_tl_1:user", "左腿后侧筋还没拉开", occurred_at=now - 2 * 86400)
    dossiers.apply_operations(
        scope,
        [{
            "action": "record_life_event",
            "category": "body_note",
            "summary": "左腿后侧筋还没拉开",
            "importance": 5,
            "confidence_status": "confirmed",
            "occurred_at": now - 2 * 86400,
            "evidence_refs": [ev1],
        }],
        operation_id=uuid.uuid4().hex,
        actor="character:test",
        chain="maintenance",
    )

    tl = reality_timeline.build_reality_timeline(scope, now=now, max_chars=350)
    assert len(tl) <= 350
    assert "周期" in tl
    assert "睡眠" in tl
    assert "左腿" in tl
    assert "体感偏敏感" in tl
    assert "72.34" not in tl  # never leak internal scalar numbers

    # Peer character sees empty timeline
    assert reality_timeline.build_reality_timeline(peer_scope, now=now) == ""


def test_reality_timeline_respects_source_isolation_and_tombstones(sandbox):
    from core.memory import episodic_memory, event_store, reality_timeline

    uid = "tl-iso"
    scope = _scope(uid=uid)
    now = time.time()

    ev_ok = _seed_event(scope, "ev_ok:user", "今天去散步了", occurred_at=now - 86400)
    ev_web = _seed_event(scope, "ev_web:user", "网页资料不能进时间线", occurred_at=now - 3600, source="web")

    episodic_memory.write_episode(uid, {
        "id": "ep_ok",
        "timestamp": now - 86400,
        "occurred_at": now - 86400,
        "narrative_summary": "用户去散步了",
        "topic_keywords": ["散步"],
        "raw_facts": ["去散步"],
        "emotion_peak": "gentle",
        "strength": 0.7,
        "status": "open",
        "source_event_ids": [ev_ok],
    }, char_id=TEST_CHAR_ID)
    episodic_memory.write_episode(uid, {
        "id": "ep_web",
        "timestamp": now - 3600,
        "occurred_at": now - 3600,
        "narrative_summary": "网页检索结果污染测试",
        "topic_keywords": ["网页"],
        "raw_facts": ["网页"],
        "emotion_peak": "neutral",
        "strength": 0.9,
        "status": "open",
        "source": "web",
        "source_event_ids": [ev_web],
    }, char_id=TEST_CHAR_ID)

    tl = reality_timeline.build_reality_timeline(scope, now=now)
    assert "散步" in tl
    assert "网页资料" not in tl

    event_store.tombstone_event(scope, ev_ok)
    tl_after = reality_timeline.build_reality_timeline(scope, now=now)
    assert "散步" not in tl_after


def test_event_query_related_gates_proposals_by_confidence_and_tombstone(sandbox):
    from core.memory import event_query, event_store

    uid = "edge-gate"
    scope = _scope(uid=uid)
    now = time.time()
    e_a = _seed_event(scope, "e_a:user", "开始喝黑咖啡", occurred_at=now - 3 * 86400)
    e_b = _seed_event(scope, "e_b:user", "下午有点心悸", occurred_at=now - 3600)
    e_c = _seed_event(scope, "e_c:user", "弱猜测事件", occurred_at=now - 7200)

    assert event_store.append_edge_proposal(scope, {
        "from_event_id": e_b, "to_event_id": e_a,
        "relation_type": "possible_cause", "reason": "coffee before palpitation",
        "confidence": 0.85, "created_at": now,
    })
    assert event_store.append_edge_proposal(scope, {
        "from_event_id": e_b, "to_event_id": e_c,
        "relation_type": "possible_cause", "reason": "low confidence guess",
        "confidence": 0.40, "created_at": now,
    })

    rel = event_query.related(scope, e_b, relation_types={"possible_cause"}, cursor="", limit=10)
    related_ids = {item["related_event_id"] for item in rel["items"]}
    assert e_a in related_ids
    assert e_c not in related_ids

    event_store.tombstone_event(scope, e_a)
    rel_after = event_query.related(scope, e_b, relation_types={"possible_cause"}, cursor="", limit=10)
    assert e_a not in {item["related_event_id"] for item in rel_after["items"]}


def test_curator_supersedes_stale_life_event_and_links_edges(sandbox, monkeypatch):
    from core.agent_runtime import task_manager
    from core.memory import consolidation_worker, dossiers, event_query, life_events

    uid = "curator-supersede"
    scope = _scope(uid=uid)
    principal = __import__("core.agent_runtime.models", fromlist=["TaskPrincipal"]).TaskPrincipal.reality(uid, TEST_CHAR_ID)
    now = time.time()

    e_old = _seed_event(scope, "e_old:user", "左腿后侧筋还没拉开", occurred_at=now - 5 * 86400)
    res_old = dossiers.apply_operations(
        scope,
        [{
            "action": "record_life_event",
            "event_id": "le_old_leg_001",
            "category": "body_note",
            "summary": "用户左腿后侧筋还没拉开",
            "importance": 5,
            "confidence_status": "confirmed",
            "occurred_at": now - 5 * 86400,
            "evidence_refs": [e_old],
        }],
        operation_id=uuid.uuid4().hex,
        actor="character:test",
        chain="maintenance",
    )
    assert res_old["ok"]

    e_new = _seed_event(scope, "e_new:user", "左腿已经恢复不紧了", occurred_at=now - 600)
    task, _ = task_manager.create_task(
        principal, capability="memory.consolidation", source="maintenance_trigger",
        idempotency_key="sup-1", ttl_seconds=3600, retry_policy="safe", max_attempts=2,
    )
    lease = task_manager.claim_next(principal, task_id=task["task_id"], capabilities={"memory.consolidation"})

    async def fake_chat(*_a, **_kw):
        return json.dumps([
            {
                "action": "record_life_event",
                "category": "body_note",
                "summary": "用户左腿已恢复不紧了",
                "importance": 4,
                "confidence_status": "confirmed",
                "occurred_at": now - 600,
                "supersedes_event_ids": ["le_old_leg_001"],
                "evidence_refs": [e_new],
            },
            {
                "action": "propose_event_edge",
                "from_event_id": e_new,
                "to_event_id": e_old,
                "relation_type": "follows_up",
                "reason": "left leg recovered",
                "confidence": 0.9,
            },
        ], ensure_ascii=False)

    monkeypatch.setattr("core.llm_client.chat", fake_chat)
    monkeypatch.setattr("core.model_registry.resolve_category_info", lambda *_a, **_kw: {"model": "m", "effective_preset": "p"})
    monkeypatch.setattr("core.memory.consolidation_worker._identity_context", lambda _c: ('{"name":"c"}', "rev"))
    monkeypatch.setattr("core.memory.consolidation_worker._foreground_active", lambda *_a, **_kw: False)
    cfg = dict(consolidation_worker._DEFAULTS, enabled=True, call_timeout_seconds=10)
    monkeypatch.setattr("core.memory.consolidation_worker.config", lambda: cfg)

    res = asyncio.run(consolidation_worker._run_claimed(principal, lease, cfg))
    assert res["status"] == "succeeded"
    assert res["result_metadata"]["counters"]["event_edges"] == 1

    active = life_events.list_life_events(scope)
    assert len(active) == 1
    assert "已恢复" in active[0]["summary"]
    all_hist = life_events.list_life_events(scope, include_inactive=True)
    old_row = next(r for r in all_hist if r["event_id"] == "le_old_leg_001")
    assert old_row["status"] == "superseded"
    assert old_row["superseded_by"] == active[0]["event_id"]

    rel = event_query.related(scope, e_new, cursor="", limit=10)
    assert any(item["related_event_id"] == e_old for item in rel["items"])


def test_temporal_facts_handles_beverage_and_body_state_transitions(sandbox):
    from core.memory import temporal_facts, unified_facts

    scope = _scope(uid="tf-expand")
    now = time.time()
    c1 = temporal_facts.extract("我最近喜欢喝冰美式", source_id="e1", occurred_at=now - 10 * 86400)
    c2 = temporal_facts.extract("我最近戒掉冰美式了，改喝热燕麦拿铁", source_id="e2", occurred_at=now - 86400)
    c3 = temporal_facts.extract("我左腿已经恢复了", source_id="e3", occurred_at=now - 3600)
    assert any(c["topic"] == "beverage_habit" and "冰美式" in c["value"] for c in c1)
    assert any(c["topic"] == "beverage_habit" and "热燕麦拿铁" in c["value"] for c in c2)
    assert any(c["topic"] == "body_condition" and c["kind"] == "retraction" for c in c3)
    temporal_facts.record(scope, c1 + c2 + c3)
    facts = unified_facts.retrieve_facts(scope.uid, char_id=TEST_CHAR_ID)
    bev = [f for f in facts if f.get("predicate") == "temporal.beverage_habit"]
    assert len(bev) == 1 and "热燕麦拿铁" in str(bev[0]["value"])
