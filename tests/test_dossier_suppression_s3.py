"""工单 S3：dossier 抑制模式（global / overlap）与注入开关。"""
from __future__ import annotations

import asyncio

import pytest

from tests.fixtures.public_assets import TEST_CHAR_ID
from tests.test_fetch_context_lowinfo_gate import (  # noqa: F401  (fixtures)
    _apply_base_stubs, _make_pipeline, _write_active, chars_tree, registry,
)


def _ep(eid, event_ids, text, *, age_s=3600):
    import time
    ts = time.time() - age_s
    return {"id": eid, "narrative_summary": text, "raw_facts": [text],
            "topic_keywords": ["coffee"], "timestamp": ts, "occurred_at": ts,
            "source_event_ids": event_ids, "strength": 0.8}


def _setup(monkeypatch, sandbox, registry, cfg):
    import core.config_loader as _cl
    import core.memory.dossiers as _dos
    import core.memory.episodic_memory as _ep_mod
    import core.memory.event_store as _es
    from core.memory.scope import MemoryScope

    pipeline = _make_pipeline(TEST_CHAR_ID, registry)
    _write_active(sandbox, TEST_CHAR_ID)
    _apply_base_stubs(monkeypatch)
    scope = MemoryScope.reality_scope("u1", TEST_CHAR_ID)
    for eid, body in (("ev-1", "coffee overlap evidence"), ("ev-9", "coffee kept evidence")):
        assert _es.append_event(scope, {
            "event_id": eid, "turn_id": eid, "occurred_at": 1000,
            "actor": "user", "kind": "user_message", "memory_text": body,
        }).ok
    real = _cl.get_config
    monkeypatch.setattr(_cl, "get_config", lambda *a, **kw: {**dict(real(*a, **kw) or {}), **cfg})
    monkeypatch.setattr(_dos, "build_recall_context", lambda *a, **kw: {
        "text": "[coffee] understanding", "dossier_ids": ["d1"], "truncated": False,
        "unreviewed": False, "event_ids": ["ev-1"]})
    episodes = [
        _ep("a", ["ev-1"], "overlap-episode", age_s=3600),
        _ep("b", ["ev-9"], "kept-episode", age_s=10 * 86400),
    ]
    _ep_mod._save_memories("u1", episodes, char_id=TEST_CHAR_ID)
    return pipeline


def _run(pipeline):
    return asyncio.run(pipeline.context.fetch(user_id="u1", content="tell me about coffee please"))


def test_global_mode_clears_all(monkeypatch, sandbox, registry, chars_tree):
    # 批次 02（工单 §6）契约更新：global 全局抑制已退役，legacy 配置值
    # 按 overlap 执行——只抑制被 Dossier 证据覆盖的条目，未覆盖的保留。
    # 原 S3 断言（global 清空全部）随功能退役一并更新。
    ctx = _run(_setup(monkeypatch, sandbox, registry, {"memory_dossiers": {"suppression": "global"}}))
    assert ctx["memory_dossier_context"]
    assert "kept-episode" in ctx["episodic_result"]
    assert "overlap-episode" not in ctx["episodic_result"]
    assert "coffee kept evidence" in ctx["event_search_result"]
    assert "coffee overlap evidence" not in ctx["event_search_result"]


def test_overlap_mode_keeps_non_overlapping(monkeypatch, sandbox, registry, chars_tree):
    ctx = _run(_setup(monkeypatch, sandbox, registry, {"memory_dossiers": {"suppression": "overlap"}}))
    assert ctx["memory_dossier_context"]
    assert "kept-episode" in ctx["episodic_result"]
    assert "overlap-episode" not in ctx["episodic_result"]
    assert "coffee kept evidence" in ctx["event_search_result"]
    assert "coffee overlap evidence" not in ctx["event_search_result"]


def test_prompt_injection_false_disables_layer_and_suppression(monkeypatch, sandbox, registry, chars_tree):
    ctx = _run(_setup(monkeypatch, sandbox, registry,
                      {"memory_dossiers": {"prompt_injection": False, "suppression": "global"}}))
    assert ctx["memory_dossier_context"] == ""
    assert "overlap-episode" in ctx["episodic_result"]
    assert "kept-episode" in ctx["episodic_result"]
