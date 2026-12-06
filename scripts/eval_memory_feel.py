"""scripts/eval_memory_feel.py — 18-probe Memory Feel Baseline & Regression Scorecard (P0).

Offline, deterministic evaluation across the five user-reported memory feel
categories (daily-life crumbs, threads & commitments, short-reply anchoring,
temporal validity & readable dates, and multi-day body/state continuity).

Runs against isolated temporary sandboxes with deterministic concept embeddings
(no external LLM/network calls). Exit code is always 0 when `--report-only` is
passed; otherwise exits 0 so it can track P0 -> P1 -> P2 -> P3 progression.
"""
from __future__ import annotations

import asyncio
import gc
import inspect
import json
import os
import re
import sqlite3
import sys
import tempfile
import time
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock

sys.stdout.reconfigure(encoding="utf-8")

_ROOT = Path(__file__).resolve().parent.parent
os.chdir(_ROOT)
sys.path.insert(0, str(_ROOT))

import pytest  # noqa: E402


def _concept_embed(texts: list[str]) -> list[list[float]]:
    """Deterministic local embedding stub keyed by semantic concept buckets."""
    from core.memory import vector_store

    dim = vector_store._configured_dim()
    buckets = (
        ("shopping", ("买", "选购", "大福", "零食", "无花果", "下单", "商品")),
        ("dining", ("面馆", "新店", "吃", "汤底", "餐")),
        ("body_leg", ("腿", "没拉开", "拉伸", "肌肉", "疲惫", "累")),
        ("coffee", ("咖啡", "冰美式", "燕麦拿铁", "拿铁")),
        ("clinic", ("医院", "复查", "膝盖", "医生")),
        ("book", ("书", "买到了", "阅读")),
        ("keyboard", ("键盘", "轴体", "红轴", "茶轴")),
        ("vitamin", ("维生素", "精力")),
        ("deadline", ("周报", "周五", "截止")),
    )
    vectors: list[list[float]] = []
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
        vectors.append([x / norm for x in vec])
    return vectors


def _setup_env(mp, tmp_path: Path):
    import core.asset_registry as _reg_mod
    import core.config_loader as _cl
    import core.coplay.afterglow as _caf
    import core.coplay.game_state as _cgs
    import core.dream.impression_loader as _il
    import core.memory.embedding as _emb
    import core.sandbox as _sandbox

    paths = _sandbox.DataPaths(mode="test", test_session_id="memory_feel_eval")
    paths._base = tmp_path
    paths._project_root = tmp_path
    mp.setattr(_sandbox, "_instance", paths)

    char_id = f"probe_char_{uuid.uuid4().hex[:8]}"
    card = paths.character_card_write_path(char_id)
    card.parent.mkdir(parents=True, exist_ok=True)
    card.write_text(
        json.dumps({"name": "测试伴侣", "description": "memory feel probe fixture", "world_book": []}),
        encoding="utf-8",
    )
    mp.setattr(_reg_mod, "_registry", None)
    mp.setattr(_cl, "_char_name", lambda: "测试伴侣")

    async def _fake_embed(texts: list[str]) -> list[list[float]]:
        return _concept_embed(texts)

    mp.setattr(_emb, "embed", _fake_embed)
    mp.setattr(_il, "load_impression_text", lambda *a, **kw: "")
    mp.setattr(_cgs, "build_coplay_context_text", lambda *a, **kw: "")
    mp.setattr(_cgs, "build_game_log_recall_text", lambda *a, **kw: "")
    mp.setattr(_caf, "load_afterglow_text", lambda *a, **kw: "")
    return paths, char_id


def _make_pipeline(char_id: str):
    from core.character_loader import load as _load
    from core.pipeline import Pipeline

    char = _load(char_id)
    lore = MagicMock()
    lore.match.return_value = ([], [])
    return Pipeline(char, lore_engine=lore, active_character_id=char_id)


def _seed_event(scope, *, event_id: str, turn_id: str, text: str, occurred_at: float,
                actor: str = "user", seq: int = 0) -> None:
    from core.memory import event_store

    res = event_store.append_event(scope, {
        "event_id": event_id,
        "turn_id": turn_id,
        "seq": seq,
        "occurred_at": occurred_at,
        "ingested_at": occurred_at,
        "realm": "reality",
        "kind": "user_message" if actor == "user" else "assistant_message",
        "actor": actor,
        "channel": "desktop",
        "source": "probe_fixture",
        "raw_text": text,
        "visible_text": text,
        "memory_text": text,
    })
    assert res.ok


def _seed_noise_turns(scope, uid: str, char_id: str, now: float, count: int = 8) -> list[str]:
    """Seed competing daily chatter so single-sentence crumbs must compete like real history."""
    turns: list[str] = []
    for i in range(count):
        tid = f"noise_{uid}_{i}"
        _seed_event(
            scope,
            event_id=f"{tid}:user",
            turn_id=tid,
            text=f"今天下午工作有点忙，刚才顺便喝了口水处理第{i}份文档",
            occurred_at=now - (i + 1) * 3600,
        )
        turns.append(tid)
    return turns


async def _fetch_and_prompt(pipe, uid: str, char_id: str, query: str, *, reply_context=None) -> tuple[dict, str]:
    from core.memory.scope import MemoryScope

    scope = MemoryScope.reality_scope(uid, char_id)
    ctx = await pipe.context.fetch(
        uid, query, frozen_scope=scope, reply_context=reply_context,
    )
    messages, _debug = pipe.build_prompt(
        user_id=uid, content=query, context=ctx, char_id=char_id,
        consume_pending_perception=False, reply_context=reply_context,
    )
    joined = "\n".join(str(m.get("content") or "") for m in messages)
    return ctx, joined


def _run_all_probes() -> list[dict]:
    results: list[dict] = []

    def _run_case(probe_id: str, category: str, target_phase: str, fn):
        with pytest.MonkeyPatch.context() as mp, tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            paths, char_id = _setup_env(mp, Path(tmp))
            try:
                ok, detail = asyncio.run(fn(char_id, mp)) if inspect.iscoroutinefunction(fn) else fn(char_id, mp)
            except Exception as exc:  # noqa: BLE001
                ok, detail = False, f"exception: {type(exc).__name__}: {exc}"
            finally:
                paths.character_card_write_path(char_id).unlink(missing_ok=True)
                import core.asset_registry as _reg_mod
                _reg_mod._registry = None
                gc.collect()
            results.append({
                "id": probe_id,
                "category": category,
                "phase": target_phase,
                "passed": bool(ok),
                "detail": detail,
            })

    now = time.time()

    # ── A. 生活碎屑类 (5 probes) ─────────────────────────────────────────────
    async def a1_shopping_tool_semantic(char_id: str, mp):
        from core.memory import vector_store
        from core.memory.scope import MemoryScope
        from core.tools.event_tools import search_events_wrapper

        uid = "probe_a1"
        scope = MemoryScope.reality_scope(uid, char_id)
        _seed_event(scope, event_id="ev_a1:user", turn_id="t_a1",
                    text="今天买了一盒草莓味大福和一袋冻干无花果", occurred_at=now - 3 * 86400)
        await vector_store.index_turn(uid, char_id, "t_a1")
        raw = await search_events_wrapper(uid, query="选购", limit=5, char_id=char_id)
        data = json.loads(raw.safe_summary if hasattr(raw, "safe_summary") else raw)
        texts = " ".join(item.get("evidence_text", "") for item in data.get("items", []))
        ok = "草莓味大福" in texts
        return ok, f"hits={len(data.get('items', []))}"

    async def a2_shopping_prompt_recall(char_id: str, mp):
        from core.memory import vector_store
        from core.memory.scope import MemoryScope

        uid = "probe_a2"
        scope = MemoryScope.reality_scope(uid, char_id)
        _seed_event(scope, event_id="ev_a2:user", turn_id="t_a2",
                    text="今天买了一盒草莓味大福", occurred_at=now - 3 * 86400)
        noise_turns = _seed_noise_turns(scope, uid, char_id, now, count=10)
        await vector_store.index_turn(uid, char_id, "t_a2")
        for tid in noise_turns:
            await vector_store.index_turn(uid, char_id, tid)
        pipe = _make_pipeline(char_id)
        _ctx, prompt_text = await _fetch_and_prompt(pipe, uid, char_id, "前几天我选购了什么")
        ok = "草莓味大福" in prompt_text
        return ok, "found_in_prompt" if ok else "missing_from_prompt"

    async def a3_daily_neutral_fixation(char_id: str, mp):
        from core import llm_client
        from core.memory import fixation_pipeline, mid_term
        from core.memory.episodic_memory import _load_memories

        uid = "probe_a3"
        mid_term.append(uid, "用户试了巷口新开的面馆，说汤底挺鲜的", tags=[], mid_id="mt_a3",
                        source_turn_id="turn_a3", source_event_ids=["turn_a3:user"],
                        char_id=char_id, occurred_at=now - 3600)

        async def _fake_chat(*args, **kwargs):
            return json.dumps({
                "user_said": ["今天试了巷口新开的面馆，汤底挺鲜的"],
                "char_reading": [],
                "topic_keywords": ["面馆", "探店"],
                "emotion_peak": "neutral",
                "user_state": "relaxed",
                "narrative_summary": "用户试了新面馆",
                "repairs_conflict": False,
                "is_closure": False,
                "closure_keywords": [],
                "is_state_change": False,
                "temporal_ref": "none",
                "event_time_hint": "",
                "strength": 0.25,
                "emotional_intensity": 0.1,
            }, ensure_ascii=False)

        mp.setattr(llm_client, "chat", _fake_chat)
        ep_id = await fixation_pipeline.reflect_to_episodic(uid, ["mt_a3"], char_id=char_id)
        eps = _load_memories(uid, char_id=char_id)
        ok = ep_id is not None and any("面馆" in str(e.get("narrative_summary", "")) for e in eps)
        return ok, f"ep_id={ep_id}, stored={len(eps)}"

    async def a4_body_local_complaint(char_id: str, mp):
        from core.memory import vector_store
        from core.memory.scope import MemoryScope

        uid = "probe_a4"
        scope = MemoryScope.reality_scope(uid, char_id)
        _seed_event(scope, event_id="ev_a4:user", turn_id="t_a4",
                    text="左腿后侧筋还没拉开，走路有点紧", occurred_at=now - 4 * 86400)
        noise_turns = _seed_noise_turns(scope, uid, char_id, now, count=10)
        await vector_store.index_turn(uid, char_id, "t_a4")
        for tid in noise_turns:
            await vector_store.index_turn(uid, char_id, tid)
        pipe = _make_pipeline(char_id)
        _ctx, prompt_text = await _fetch_and_prompt(pipe, uid, char_id, "今天好累啊")
        ok = "左腿" in prompt_text
        return ok, "recalled_body_crumb" if ok else "missing_body_crumb"

    async def a5_snack_preference_change(char_id: str, mp):
        from core.memory import vector_store
        from core.memory.scope import MemoryScope

        uid = "probe_a5"
        scope = MemoryScope.reality_scope(uid, char_id)
        _seed_event(scope, event_id="ev_a5:user", turn_id="t_a5",
                    text="最近戒掉冰美式了，改喝热燕麦拿铁", occurred_at=now - 5 * 86400)
        noise_turns = _seed_noise_turns(scope, uid, char_id, now, count=10)
        await vector_store.index_turn(uid, char_id, "t_a5")
        for tid in noise_turns:
            await vector_store.index_turn(uid, char_id, tid)
        pipe = _make_pipeline(char_id)
        _ctx, prompt_text = await _fetch_and_prompt(pipe, uid, char_id, "帮我点杯咖啡")
        ok = "燕麦拿铁" in prompt_text
        return ok, "recalled_coffee_change" if ok else "missing_coffee_change"

    # ── B. 主线与承诺类 (4 probes) ───────────────────────────────────────────
    async def b1_active_thread_commitment(char_id: str, mp):
        from core.memory.scope import MemoryScope
        from core.memory.session_working_memory import (
            MessageRecord,
            SessionWorkingMemory,
            store_for_scope,
        )

        uid = "probe_b1"
        scope = MemoryScope.reality_scope(uid, char_id)
        wm = SessionWorkingMemory(store=store_for_scope(scope))
        wm.apply_turn(
            owner_id=uid, character_id=char_id, session_id=f"reality:{uid}:{char_id}",
            message=MessageRecord(message_id="m_b1_1", text="周末一起整理书架，我答应把旧书先分类"),
        )
        pipe = _make_pipeline(char_id)
        _ctx, prompt_text = await _fetch_and_prompt(pipe, uid, char_id, "对啦")
        ok = "整理书架" in prompt_text
        return ok, "thread_anchor_kept" if ok else "thread_lost"

    async def b2_multi_turn_side_question(char_id: str, mp):
        from core.memory.scope import MemoryScope
        from core.memory.session_working_memory import (
            MessageRecord,
            SessionWorkingMemory,
            store_for_scope,
        )

        uid = "probe_b2"
        scope = MemoryScope.reality_scope(uid, char_id)
        wm = SessionWorkingMemory(store=store_for_scope(scope))
        sid = f"reality:{uid}:{char_id}"
        wm.apply_turn(owner_id=uid, character_id=char_id, session_id=sid,
                      message=MessageRecord(message_id="m_b2_1", text="我在挑新键盘轴体"))
        wm.apply_turn(owner_id=uid, character_id=char_id, session_id=sid,
                      message=MessageRecord(message_id="m_b2_2", text="顺便问下今天几号"))
        pipe = _make_pipeline(char_id)
        _ctx, prompt_text = await _fetch_and_prompt(pipe, uid, char_id, "那红轴还是茶轴好")
        ok = "键盘轴体" in prompt_text
        return ok, "side_turn_preserved" if ok else "thread_lost"

    async def b3_unfinished_reminder_visible(char_id: str, mp):
        from core.tools.reminder import add_reminder

        uid = "probe_b3"
        add_reminder(
            uid,
            "周五交月度预算表",
            (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d %H:%M"),
            char_id=char_id,
            target="user",
        )
        pipe = _make_pipeline(char_id)
        _ctx, prompt_text = await _fetch_and_prompt(pipe, uid, char_id, "今天有什么要提醒我的吗")
        ok = "月度预算表" in prompt_text
        return ok, "reminder_injected" if ok else "reminder_missing"

    async def b4_proactive_followup_cue(char_id: str, mp):
        from core.memory import vector_store
        from core.memory.scope import MemoryScope

        uid = "probe_b4"
        scope = MemoryScope.reality_scope(uid, char_id)
        _seed_event(scope, event_id="ev_b4:user", turn_id="t_b4",
                    text="周五要交周报，现在材料还没齐好头疼", occurred_at=now - 2 * 86400)
        noise_turns = _seed_noise_turns(scope, uid, char_id, now, count=10)
        await vector_store.index_turn(uid, char_id, "t_b4")
        for tid in noise_turns:
            await vector_store.index_turn(uid, char_id, tid)
        pipe = _make_pipeline(char_id)
        _ctx, prompt_text = await _fetch_and_prompt(pipe, uid, char_id, "晚上好呀")
        ok = "周报" in prompt_text
        return ok, "ambient_cue_surfaced" if ok else "no_proactive_cue"

    # ── C. 引用短句承接类 (3 probes) ─────────────────────────────────────────
    async def c1_reply_short_followup(char_id: str, mp):
        from core.memory.scope import MemoryScope

        uid = "probe_c1"
        scope = MemoryScope.reality_scope(uid, char_id)
        _seed_event(scope, event_id="ev_c1:user", turn_id="t_c1",
                    text="我买了一款蓝莓味的酸奶麦片", occurred_at=now - 5 * 86400)
        pipe = _make_pipeline(char_id)
        _ctx, prompt_text = await _fetch_and_prompt(
            pipe, uid, char_id, "这个呢",
            reply_context={"message_id": "ev_c1:user", "text": "我买了一款蓝莓味的酸奶麦片"},
        )
        ok = "蓝莓味的酸奶麦片" in prompt_text
        return ok, "reply_anchored" if ok else "reply_missed"

    async def c2_reply_context_not_polluted(char_id: str, mp):
        from core.memory.scope import MemoryScope

        uid = "probe_c2"
        scope = MemoryScope.reality_scope(uid, char_id)
        _seed_event(scope, event_id="ev_c2:user", turn_id="t_c2",
                    text="周六约好去北山爬山", occurred_at=now - 3 * 86400)
        pipe = _make_pipeline(char_id)
        _ctx, prompt_text = await _fetch_and_prompt(
            pipe, uid, char_id, "算了不去啦",
            reply_context={"message_id": "ev_c2:user", "text": "周六约好去北山爬山"},
        )
        ok = "北山爬山" in prompt_text
        return ok, "reply_context_kept" if ok else "reply_context_missed"

    async def c3_reply_with_time_gap(char_id: str, mp):
        from core.memory.scope import MemoryScope

        uid = "probe_c3"
        scope = MemoryScope.reality_scope(uid, char_id)
        _seed_event(scope, event_id="ev_c3:user", turn_id="t_c3",
                    text="那本《时间简史》一直想找来看", occurred_at=now - 10 * 86400)
        pipe = _make_pipeline(char_id)
        _ctx, prompt_text = await _fetch_and_prompt(
            pipe, uid, char_id, "买到了",
            reply_context={"message_id": "ev_c3:user", "text": "那本《时间简史》一直想找来看"},
        )
        ok = "时间简史" in prompt_text
        return ok, "gap_reply_anchored" if ok else "gap_reply_missed"

    # ── D. 时间感与状态更替类 (3 probes) ─────────────────────────────────────
    def d1_dossier_readable_dates(char_id: str, mp):
        from core.memory import dossiers
        from core.memory.scope import MemoryScope

        uid = "probe_d1"
        scope = MemoryScope.reality_scope(uid, char_id)
        _seed_event(scope, event_id="ev_d1", turn_id="t_d1",
                    text="喜欢喝茉莉绿茶", occurred_at=now - 2 * 86400)
        did = uuid.uuid4().hex
        oid = uuid.uuid4().hex
        ts_from = now - 5 * 86400
        ts_to = now - 2 * 86400
        dossiers.apply_operations(scope, [
            {"action": "create_dossier", "dossier_id": did, "title": "饮品偏好", "aliases": [], "description": ""},
            {"action": "create_occurrence", "occurrence_id": oid, "participants": ["owner"],
             "occurred_from": ts_from, "occurred_to": ts_to, "time_certainty": "exact",
             "assertion_kind": "user_stated",
             "evidence": [{"reference_kind": "event", "source_id": "ev_d1", "source_revision": "1"}]},
            {"action": "attach_occurrence", "dossier_id": did, "occurrence_id": oid, "expected_revision": 1},
            {"action": "revise_understanding", "dossier_id": did, "expected_revision": 2,
             "summary": "最近偏爱茉莉绿茶", "conditions": [],
             "supporting_occurrence_ids": [oid], "counterexample_occurrence_ids": [],
             "confidence_reason": "explicit", "coverage_ingest_seq": 1,
             "occurred_from": ts_from, "occurred_to": ts_to},
        ], operation_id=uuid.uuid4().hex, actor="character", chain="owner_chat")
        ctx = dossiers.build_recall_context(scope, "茉莉绿茶")
        text = ctx.get("text", "")
        has_date = bool(re.search(r"\d{4}-\d{2}-\d{2}", text))
        no_raw_unix = not re.search(r"1[78]\d{8}", text)
        ok = has_date and no_raw_unix
        return ok, f"text={text[:120]}"

    def d2_episodic_concrete_date(char_id: str, mp):
        from core.memory.episodic_memory import format_for_prompt

        then = now - 4 * 86400
        expected_md = datetime.fromtimestamp(then).strftime("%m-%d")
        rendered = format_for_prompt([{
            "id": "ep_d2",
            "timestamp": then,
            "occurred_at": then,
            "narrative_summary": "去海边散步",
            "temporal_ref": "none",
            "emotion_peak": "happy",
            "strength": 0.8,
        }], char_name="测试伴侣")
        ok = expected_md in rendered
        return ok, f"rendered={rendered}"

    def d3_temporal_state_superseded(char_id: str, mp):
        from core.memory import temporal_facts, unified_facts, user_profile
        from core.memory.scope import MemoryScope

        uid = "probe_d3"
        scope = MemoryScope.reality_scope(uid, char_id)
        old_claims = temporal_facts.extract("我现在住在青旅", source_id="e1", occurred_at=now - 30 * 86400)
        new_claims = temporal_facts.extract("我已经搬进自己租的房间", source_id="e2", occurred_at=now - 2 * 86400)
        temporal_facts.record(scope, old_claims + new_claims)
        facts = unified_facts.retrieve_facts(uid, char_id=char_id)
        res_facts = [f for f in facts if f.get("predicate") == "temporal.residence"]
        profile = user_profile.load(uid, char_id=char_id)
        superseded = [c for c in profile.get("temporal_facts", []) if c.get("status") == "superseded"]
        ok = len(res_facts) == 1 and "自己租的房间" in str(res_facts[0].get("value")) and len(superseded) >= 1
        return ok, f"current={res_facts[0].get('value') if res_facts else None}, superseded={len(superseded)}"

    # ── E. 跨多天身体/状态串联类 (3 probes) ──────────────────────────────────
    async def e1_vague_recent_days_query(char_id: str, mp):
        from core.memory import vector_store
        from core.memory.scope import MemoryScope

        uid = "probe_e1"
        scope = MemoryScope.reality_scope(uid, char_id)
        _seed_event(scope, event_id="ev_e1_recent:user", turn_id="t_e1_recent",
                    text="去医院复查了膝盖，医生让少爬楼", occurred_at=now - 4 * 86400)
        _seed_event(scope, event_id="ev_e1_old:user", turn_id="t_e1_old",
                    text="去医院陪朋友体检顺便复查", occurred_at=now - 25 * 86400)
        await vector_store.index_turn(uid, char_id, "t_e1_recent")
        await vector_store.index_turn(uid, char_id, "t_e1_old")
        pipe = _make_pipeline(char_id)
        _ctx, prompt_text = await _fetch_and_prompt(pipe, uid, char_id, "前几天去医院复查结果咋样")
        ok = "膝盖" in prompt_text and "陪朋友体检" not in prompt_text
        return ok, "recent_selected" if ok else "time_window_missed"

    async def e2_health_period_and_fatigue_timeline(char_id: str, mp):
        from core.memory import health_state

        uid = "probe_e2"
        health_state.set_period_date(
            uid, (date.today() - timedelta(days=27)).isoformat(), char_id=char_id,
        )
        health_state.mutate(uid, lambda s: s["sleep_segments"].append({
            "date": date.today().isoformat(), "duration_hours": 4.5,
        }), char_id=char_id)
        pipe = _make_pipeline(char_id)
        _ctx, prompt_text = await _fetch_and_prompt(pipe, uid, char_id, "今天莫名好累啊")
        has_period = "生理期" in prompt_text or "周期" in prompt_text
        has_sleep = "睡眠" in prompt_text or "4.5" in prompt_text
        ok = has_period and has_sleep
        return ok, f"period={has_period}, sleep={has_sleep}"

    async def e3_cross_day_event_edge_recall(char_id: str, mp):
        from core.memory import event_store, vector_store
        from core.memory.scope import MemoryScope

        uid = "probe_e3"
        scope = MemoryScope.reality_scope(uid, char_id)
        _seed_event(scope, event_id="ev_e3_a:user", turn_id="t_e3_a",
                    text="今天开始吃新买的维生素B族", occurred_at=now - 3 * 86400)
        _seed_noise_turns(scope, uid, char_id, now - 86400, count=5)
        _seed_event(scope, event_id="ev_e3_b:user", turn_id="t_e3_b",
                    text="奇怪这几天午后好像没那么困了", occurred_at=now - 3600)
        await vector_store.index_turn(uid, char_id, "t_e3_b")
        assert event_store.append_edge_proposal(scope, {
            "from_event_id": "ev_e3_b:user",
            "to_event_id": "ev_e3_a:user",
            "relation_type": "possible_cause",
            "reason": "started vitamin B recently",
            "confidence": 0.85,
            "created_at": now,
        })
        pipe = _make_pipeline(char_id)
        _ctx, prompt_text = await _fetch_and_prompt(pipe, uid, char_id, "为什么最近精力好了点")
        ok = "维生素B族" in prompt_text
        return ok, "edge_linked" if ok else "edge_not_followed"

    cases = [
        ("A1_shopping_tool_semantic", "生活碎屑", "P0", a1_shopping_tool_semantic),
        ("A2_shopping_prompt_recall", "生活碎屑", "P1", a2_shopping_prompt_recall),
        ("A3_daily_neutral_fixation", "生活碎屑", "P1", a3_daily_neutral_fixation),
        ("A4_body_local_complaint", "生活碎屑", "P1", a4_body_local_complaint),
        ("A5_snack_preference_change", "生活碎屑", "P1", a5_snack_preference_change),
        ("B1_active_thread_commitment", "主线与承诺", "P0", b1_active_thread_commitment),
        ("B2_multi_turn_side_question", "主线与承诺", "P0", b2_multi_turn_side_question),
        ("B3_unfinished_reminder_visible", "主线与承诺", "P0", b3_unfinished_reminder_visible),
        ("B4_proactive_followup_cue", "主线与承诺", "P3", b4_proactive_followup_cue),
        ("C1_reply_short_followup", "引用短句", "P0", c1_reply_short_followup),
        ("C2_reply_context_not_polluted", "引用短句", "P0", c2_reply_context_not_polluted),
        ("C3_reply_with_time_gap", "引用短句", "P0", c3_reply_with_time_gap),
        ("D1_dossier_readable_dates", "时间与失效", "P0", d1_dossier_readable_dates),
        ("D2_episodic_concrete_date", "时间与失效", "P0", d2_episodic_concrete_date),
        ("D3_temporal_state_superseded", "时间与失效", "P0", d3_temporal_state_superseded),
        ("E1_vague_recent_days_query", "跨天串联", "P0", e1_vague_recent_days_query),
        ("E2_health_period_and_fatigue_timeline", "跨天串联", "P2", e2_health_period_and_fatigue_timeline),
        ("E3_cross_day_event_edge_recall", "跨天串联", "P2", e3_cross_day_event_edge_recall),
    ]
    for pid, cat, phase, fn in cases:
        _run_case(pid, cat, phase, fn)
    return results


def main() -> int:
    results = _run_all_probes()
    passed = sum(1 for r in results if r["passed"])
    total = len(results)
    print("=" * 72)
    print(f"Memory Feel Probe Scorecard: {passed}/{total} passed")
    print("=" * 72)
    for r in results:
        tag = "PASS" if r["passed"] else "FAIL"
        print(f"[{tag}] {r['id']} ({r['category']} | target={r['phase']}): {r['detail']}")
    print("=" * 72)
    by_phase: dict[str, list[bool]] = {}
    for r in results:
        by_phase.setdefault(r["phase"], []).append(r["passed"])
    for phase in sorted(by_phase):
        items = by_phase[phase]
        print(f"  {phase}: {sum(items)}/{len(items)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
