"""P3 Memory Curator tests: nocturnal rumination cues, soft hints, self_wake gate, and rollback."""
from __future__ import annotations

import asyncio
import json
import time
import uuid

from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.fixtures.public_assets import TEST_CHAR_ID, TEST_PEER_CHAR_ID


def _scope(uid: str = "rumination-owner", char_id: str = TEST_CHAR_ID):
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


def test_rumination_cues_ttl_cap_and_source_tombstone_isolation(sandbox):
    from core.memory import dossiers, event_store, rumination

    uid = "rum-cap"
    scope = _scope(uid=uid)
    peer_scope = _scope(uid=uid, char_id=TEST_PEER_CHAR_ID)
    now = time.time()

    e_ok1 = _seed_event(scope, "ev_ok1:user", "周五前要准备汇报幻灯片", occurred_at=now - 86400)
    e_ok2 = _seed_event(scope, "ev_ok2:user", "膝盖这几天上下楼有点酸", occurred_at=now - 72000)
    e_ok3 = _seed_event(scope, "ev_ok3:user", "周末想去找安静咖啡馆看书", occurred_at=now - 36000)
    e_ok4 = _seed_event(scope, "ev_ok4:user", "记得给绿植换水", occurred_at=now - 18000)
    e_web = _seed_event(scope, "ev_web:user", "网页抓来的陌生信息", occurred_at=now - 10000, source="web")
    e_dream = _seed_event(scope, "ev_dream:user", "梦里去太空散步", occurred_at=now - 9000, source="dream_echo")

    recorded = rumination.record_rumination_cues(
        scope,
        [
            {"cue_id": "c_web", "text": "网页新闻提醒", "evidence_refs": [e_web]},
            {"cue_id": "c_dream", "text": "梦境余韵提示", "evidence_refs": [e_dream]},
            {"cue_id": "c1", "text": "顺口问问汇报幻灯片准备得怎么样", "evidence_refs": [e_ok1], "priority": "normal"},
            {"cue_id": "c2", "text": "关心一下膝盖上下楼还酸不酸", "evidence_refs": [e_ok2], "priority": "high"},
            {"cue_id": "c3", "text": "问问周末有没有找到安静咖啡馆看书", "evidence_refs": [e_ok3], "priority": "normal"},
            {"cue_id": "c4", "text": "顺便提一嘴给绿植换水的事" + "很长" * 40, "evidence_refs": [e_ok4], "priority": "normal", "ttl_seconds": 120},
        ],
        run_id="run_cap_01",
        now=now,
    )
    assert len(recorded) == 4
    active = rumination.list_rumination_cues(scope, now=now)
    assert len(active) <= rumination.MAX_ACTIVE_CUES == 3
    active_ids = {item["cue_id"] for item in active}
    assert "c_web" not in active_ids and "c_dream" not in active_ids
    assert "c2" in active_ids  # high priority preserved over oldest normal cue
    assert all(len(item["text"]) <= rumination.MAX_CUE_CHARS for item in active)
    assert rumination.list_rumination_cues(peer_scope, now=now) == []

    # Expiry hides c4 after ttl_seconds=120
    after_exp = {item["cue_id"] for item in rumination.list_rumination_cues(scope, now=now + 130)}
    assert "c4" not in after_exp

    # Tombstone + source invalidation hides c2 immediately
    event_store.tombstone_event(scope, e_ok2)
    dossiers.invalidate_source(scope, e_ok2, reason="user_deleted", now=now + 10)
    after_tomb = {item["cue_id"] for item in rumination.list_rumination_cues(scope, now=now + 20)}
    assert "c2" not in after_tomb


def test_rumination_cues_consumption_and_no_repeat_nagging(sandbox):
    from core.character_loader import Character
    from core.memory import rumination
    from core.prompt_builder import PromptContext, build_from_context

    uid = "rum-consume"
    scope = _scope(uid=uid)
    now = time.time()
    e1 = _seed_event(scope, "ev_c1:user", "周报材料还没整理完", occurred_at=now - 7200)
    e2 = _seed_event(scope, "ev_c2:user", "明天要去牙科复查", occurred_at=now - 3600)

    rumination.record_rumination_cues(
        scope,
        [
            {"cue_id": "cue_report", "text": "周报材料不知道凑齐没有", "trigger_hint": "周五周报", "evidence_refs": [e1], "max_surfaces": 2},
            {"cue_id": "cue_dentist", "text": "牙科复查别忘带病历", "trigger_hint": "复查", "evidence_refs": [e2], "max_surfaces": 2},
        ],
        run_id="run_con_01",
        now=now,
    )

    sel = rumination.select_prompt_cues(scope, user_text="晚上好", now=now)
    assert "周报材料" in sel["text"] and "牙科复查" in sel["text"]

    char = Character(name="测试角色", description="desc", personality="kind")
    msgs, debug = build_from_context(PromptContext(
        character=char,
        user_id=uid,
        user_message="晚上好",
        history=[],
        relation="",
        profile={},
        group_context="",
        char_id=TEST_CHAR_ID,
        curator_context={"rumination_cues_text": sel["text"], "rumination_cue_ids": sel["cue_ids"]},
    ))
    assert any(m.get("_layer") == "6h_rumination_cues" for m in msgs)
    assert any(e.get("layer") == "6h_rumination_cues" for e in (debug.get("assembly") or {}).get("entries") or [])

    # Turn 1: reply explicitly addresses周报 -> cue_report immediately consumed; cue_dentist surfaced once (surface_count=1)
    r1 = rumination.mark_turn_consumption(scope, reply_text="今晚先把周五周报材料理一理吧", user_text="晚上好", now=now + 10)
    assert r1["consumed"] == 1 and r1["surfaced"] == 1
    rem1 = {c["cue_id"]: c for c in rumination.list_rumination_cues(scope, now=now + 20)}
    assert "cue_report" not in rem1
    assert rem1["cue_dentist"]["surface_count"] == 1

    # Turn 2: reply ignores cue_dentist -> reaches max_surfaces=2 -> auto-consumed (no nagging)
    r2 = rumination.mark_turn_consumption(scope, reply_text="今天天气真不错", user_text="聊点别的", now=now + 30)
    assert r2["consumed"] == 1
    assert rumination.list_rumination_cues(scope, now=now + 40) == []


def test_nocturnal_rumination_worker_backoff_and_rollback(sandbox, monkeypatch):
    from core.agent_runtime.models import TaskPrincipal
    from core.memory import consolidation_worker, dossiers, event_query, life_events, rumination, rumination_worker

    uid = "rum-worker"
    scope = _scope(uid=uid)
    principal = TaskPrincipal.reality(uid, TEST_CHAR_ID)
    now = time.time()

    e_old = _seed_event(scope, "ev_old:user", "左腿拉伤有点疼", occurred_at=now - 4 * 86400)
    e_new = _seed_event(scope, "ev_new:user", "左腿完全恢复了，周五前还要交项目周报", occurred_at=now - 3600)
    dossiers.apply_operations(
        scope,
        [{
            "action": "record_life_event",
            "event_id": "le_stale_leg",
            "category": "body_note",
            "summary": "左腿拉伤有点疼",
            "importance": 5,
            "confidence_status": "confirmed",
            "occurred_at": now - 4 * 86400,
            "evidence_refs": [e_old],
        }],
        operation_id=uuid.uuid4().hex,
        actor=f"character:{TEST_CHAR_ID}",
        chain="maintenance",
    )

    async def fake_chat(*_a, **_kw):
        return json.dumps({
            "supersede_life_events": [{"event_id": "le_stale_leg", "reason": "recovered"}],
            "event_edges": [{
                "from_event_id": e_new,
                "to_event_id": e_old,
                "relation_type": "follows_up",
                "reason": "injury resolved",
                "confidence": 0.91,
            }],
            "dossier_operations": [],
            "rumination_cues": [{
                "text": "顺口问问项目周报写完没",
                "trigger_hint": "周五汇报",
                "evidence_refs": [e_new],
                "ttl_hours": 60,
                "priority": "normal",
            }],
        }, ensure_ascii=False)

    monkeypatch.setattr("core.llm_client.chat", fake_chat)
    monkeypatch.setattr("core.model_registry.resolve_category_info", lambda *_a, **_kw: {"model": "m", "effective_preset": "p"})
    monkeypatch.setattr("core.memory.consolidation_worker._identity_context", lambda _c: ('{"name":"c"}', "rev"))
    monkeypatch.setattr("core.memory.consolidation_worker._foreground_active", lambda *_a, **_kw: False)
    cfg = dict(consolidation_worker._DEFAULTS, enabled=True, rumination_enabled=True, call_timeout_seconds=10)
    monkeypatch.setattr("core.memory.consolidation_worker.config", lambda: cfg)

    res = asyncio.run(consolidation_worker.run_rumination_pass(principal, operator_pass=True, now=now))
    assert res["status"] == "succeeded"
    assert res["cues_written"] == 1
    assert res["edges_written"] == 1
    assert life_events.list_life_events(scope) == []  # le_stale_leg superseded
    assert any(item["related_event_id"] == e_old for item in event_query.related(scope, e_new, cursor="", limit=10)["items"])
    assert len(rumination.list_rumination_cues(scope, now=now)) == 1

    # Rollback by run_id cleans up the emitted cues
    rb = rumination.rollback_rumination_by_run(scope, res["run_id"], now=now + 5)
    assert rb["cues_rolled_back"] == 1
    assert rumination.list_rumination_cues(scope, now=now + 10) == []

    # Model rate-limit enters backoff safely without blocking
    async def fail_chat(*_a, **_kw):
        raise RuntimeError("429 rate limited")

    monkeypatch.setattr("core.llm_client.chat", fail_chat)
    res_fail = asyncio.run(rumination_worker.run_rumination_pass(principal, cfg, now=now + 20, operator_pass=True))
    assert res_fail["status"] == "failed" and res_fail["error_code"] == "provider_limited"
    assert consolidation_worker._backoff_active() is True
    consolidation_worker.reset_failure_backoff()


def test_rumination_self_wake_gate_and_daily_cap(sandbox, monkeypatch):
    from core.agent_runtime import self_wake
    from core.agent_runtime.models import TaskPrincipal
    from core.memory import consolidation_worker, rumination_worker

    uid = "rum-wake"
    scope = _scope(uid=uid)
    principal = TaskPrincipal.reality(uid, TEST_CHAR_ID)
    now = time.time()
    e1 = _seed_event(scope, "ev_w1:user", "明天上午十点前提交合同", occurred_at=now - 1800)
    e2 = _seed_event(scope, "ev_w2:user", "顺便去买支笔", occurred_at=now - 900)

    async def fake_chat(*_a, **_kw):
        return json.dumps({
            "supersede_life_events": [],
            "event_edges": [],
            "dossier_operations": [],
            "rumination_cues": [
                {"text": "合同明天十点前截止", "trigger_hint": "重要截止", "evidence_refs": [e1], "priority": "high", "self_wake_candidate": True, "wake_after_hours": 4},
                {"text": "去买支笔别忘了", "trigger_hint": "琐事", "evidence_refs": [e2], "priority": "high", "self_wake_candidate": True, "wake_after_hours": 5},
            ],
        }, ensure_ascii=False)

    monkeypatch.setattr("core.llm_client.chat", fake_chat)
    monkeypatch.setattr("core.model_registry.resolve_category_info", lambda *_a, **_kw: {"model": "m", "effective_preset": "p"})
    monkeypatch.setattr("core.memory.consolidation_worker._identity_context", lambda _c: ('{"name":"c"}', "rev"))
    monkeypatch.setattr("core.memory.consolidation_worker._foreground_active", lambda *_a, **_kw: False)
    # Exercise the real effective switch when only this character opted in.
    from core.config_loader import get_config
    flags = {**get_config(), "self_wakeup": {"enabled": False},
             "feature_flag_overrides": {TEST_CHAR_ID: {"self_wakeup": True}}}
    monkeypatch.setattr("core.config_loader.get_config", lambda: flags)

    # Default flag False: zero self_wake pins
    cfg_off = dict(consolidation_worker._DEFAULTS, enabled=True, rumination_enabled=True, rumination_self_wake_enabled=False, rumination_self_wake_daily_cap=1)
    monkeypatch.setattr("core.memory.consolidation_worker.config", lambda: cfg_off)
    res_off = asyncio.run(rumination_worker.run_rumination_pass(principal, cfg_off, now=now, operator_pass=True))
    assert res_off["self_wake_pins"] == 0
    assert self_wake.list_pins(uid, TEST_CHAR_ID, include_completed=True) == []

    # Enabled with cap=1: creates at most 1 pin even with 2 high candidates
    cfg_on = dict(cfg_off, rumination_self_wake_enabled=True, rumination_self_wake_daily_cap=1)
    monkeypatch.setattr("core.memory.consolidation_worker.config", lambda: cfg_on)
    res_on = asyncio.run(rumination_worker.run_rumination_pass(principal, cfg_on, now=now + 5, operator_pass=True))
    assert res_on["self_wake_pins"] == 1
    pins = self_wake.list_pins(uid, TEST_CHAR_ID, include_completed=True)
    assert len(pins) == 1 and "合同" in pins[0]["title"]


def test_rumination_admin_endpoints_and_kill_switch(sandbox, tmp_path, monkeypatch):
    from admin.auth import TokenInfo
    from admin.routers import memory_consolidation
    from core import config_loader
    from core.memory import rumination

    uid = "rum-admin"
    scope = _scope(uid=uid)
    now = time.time()
    e1 = _seed_event(scope, "ev_adm:user", "明天交年终总结", occurred_at=now - 3600)
    run_id = uuid.uuid4().hex
    rumination.record_rumination_cues(
        scope,
        [{"cue_id": "cue_adm_1", "text": "年终总结记得核对数据", "evidence_refs": [e1]}],
        run_id=run_id,
        now=now,
    )

    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text("memory_consolidation:\n  enabled: true\n  rumination_enabled: true\n", encoding="utf-8")
    monkeypatch.setattr(config_loader, "get_config_path", lambda: cfg_file)
    config_loader.reload_config()

    app = FastAPI()
    app.include_router(memory_consolidation.router)
    monkeypatch.setattr(
        "admin.auth.resolve_token",
        lambda token: TokenInfo("t", frozenset({
            "state.read" if token == "state" else "memory.read" if token == "mem" else "admin"
        })),
    )
    client = TestClient(app)

    assert client.get(f"/memory/rumination-cues?uid={uid}&char_id={TEST_CHAR_ID}", headers={"Authorization": "Bearer state"}).status_code == 403
    cues_resp = client.get(f"/memory/rumination-cues?uid={uid}&char_id={TEST_CHAR_ID}", headers={"Authorization": "Bearer mem"})
    assert cues_resp.status_code == 200 and len(cues_resp.json()["items"]) == 1

    obs_resp = client.get(f"/observability/rumination?uid={uid}&char_id={TEST_CHAR_ID}", headers={"Authorization": "Bearer state"})
    assert obs_resp.status_code == 200 and obs_resp.json()["active_count"] == 1

    rb_resp = client.post("/memory-consolidation/rumination/rollback", json={"uid": uid, "char_id": TEST_CHAR_ID, "run_id": run_id}, headers={"Authorization": "Bearer admin"})
    assert rb_resp.status_code == 200 and rb_resp.json()["cues_rolled_back"] == 1

    revoke_resp = client.post("/memory-consolidation/control", json={"action": "revoke"}, headers={"Authorization": "Bearer admin"})
    assert revoke_resp.status_code == 200
    assert revoke_resp.json()["settings"]["rumination_enabled"] is False
    assert revoke_resp.json()["settings"]["rumination_self_wake_enabled"] is False

async def test_attention_pair_and_committed_turn(sandbox, monkeypatch):
    """Only a surviving hint can retire evidence. A bypassed or unrelated cue must survive."""
    from core import prompt_ablation
    from core.character_loader import Character
    from core.memory import rumination
    from core.pipeline import Pipeline
    from core.turn_sink import TurnSource, record_assistant_turn
    from core.write_envelope import stamp_user_chat
    from tests.test_turn_sink import _FakePipeline

    scope = _scope("attention")
    now = time.time()
    ref = _seed_event(scope, "rain:user", "画雨时的倒影", occurred_at=now - 7200)
    other = _seed_event(scope, "book:user", "新书到了")
    rumination.record_rumination_cues(scope, [
        {"cue_id": "rain", "text": "画雨时的倒影可以留白", "trigger_hint": "下雨", "evidence_refs": [ref]},
        {"cue_id": "book", "text": "新书的封面", "evidence_refs": [other]},
    ], run_id="private-run", now=now)
    line = "窗外又下雨了"
    for text in ("下雨了先听我说完", "你说错了，下雨了", "下雨让我好难过", "下雨怎么开车", "下班啦"):
        assert not rumination.select_association(scope, text)["text"]
    assert not rumination.select_association(_scope(scope.uid, TEST_PEER_CHAR_ID), line)["text"]
    result = rumination.select_association(scope, line)
    assert result["cue_ids"] == ["rain"] and len(result["text"]) <= 200
    from unittest.mock import MagicMock
    from tests.test_n2_fetch_context_side_effects import _apply_base_stubs
    _apply_base_stubs(monkeypatch)
    lore = MagicMock()
    lore.match.return_value = ([], [])
    pipe = Pipeline(Character(name="Fixture", description="desc", personality="kind"), lore, TEST_CHAR_ID)
    quoted = await pipe.context.fetch(scope.uid, line, frozen_scope=scope, reply_context={"text": "下雨"})
    assert not quoted["curator_context"]["rumination_cue_ids"]
    context = await pipe.context.fetch(scope.uid, line, frozen_scope=scope)
    assert context["curator_context"]["rumination_cue_ids"] == ["rain"]
    for disabled in (True, False):
        monkeypatch.setattr(prompt_ablation, "get_state", lambda: {
            "disabled_layers": {"6h_rumination_cues"} if disabled else set(), "perception_block_disabled": False})
        messages, _ = pipe.build_prompt(scope.uid, line, context, char_id=TEST_CHAR_ID, consume_pending_perception=False)
        body = str([m["content"] for m in messages])
        assert ("倒影可以留白" in body) == (not disabled)
        assert "private-run" not in body and line in body
        assert context["_shown_cues"] == (() if disabled else ("rain",))
        await record_assistant_turn(assistant_text="我在听", uid=scope.uid, source=TurnSource.USER_CHAT,
                                    user_text=line, fanout=[], bypass_gate=True, frozen_scope=scope,
                                    envelope=stamp_user_chat(),
                                    effects=_FakePipeline(), shown_cues=context["_shown_cues"])
        assert bool(rumination.select_association(scope, line)["text"]) == disabled
    assert rumination.record_rumination_cues(scope, [
        {"cue_id": "rain-again", "text": "画雨时的倒影可以留白", "trigger_hint": "下雨", "evidence_refs": [ref]},
    ], run_id="next-pass", now=now + 86400) == []
    assert [row["cue_id"] for row in rumination.list_rumination_cues(scope)] == ["book"]
