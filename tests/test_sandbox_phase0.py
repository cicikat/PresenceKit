"""Phase 0 回归：reply_context 展示态 focus、小修门禁与 sandbox_worker 路由。

- 长动作 assistant 气泡被引用时，verified_focus 必须用展示态原文校验，
  focus 不得因脱敏剥离括号动作而被静默丢弃；_source_text_hash 仍用脱敏文本。
- sandbox_worker 路由独立于角色卡覆盖，未配置时回退 default_preset。
"""

from __future__ import annotations

import pytest

from core.memory import event_store
from core.memory.scope import MemoryScope
from core.reply_context import resolve_reply_context
from core.reply_focus import text_fingerprint


def _seed_assistant_event(visible_text: str, uid="u", char_id="c"):
    scope = MemoryScope.reality_scope(uid, char_id)
    event_store.append_event(scope, dict(
        event_id="t3:assistant", turn_id="t3", seq=1, occurred_at=1700000100.0,
        actor="assistant", kind="assistant_message", channel="desktop",
        source="assistant_chat", char_id=char_id, visible_text=visible_text))
    return scope


def test_focus_uses_visible_text_for_long_action_bubble(sandbox):
    action = "（" + "缓缓抬起手把散落的纸页一张张仔细整理好" + "）"
    dialogue = "这件事我已经核对过三遍了，结论写在最后那一页上面，你翻到末尾就能看到完整的说明和依据，包括每一处改动的来源、核对的时间以及为什么这样处理的原因，都写得清清楚楚。"
    visible = action + dialogue
    assert len(visible) > 80
    _seed_assistant_event(visible)
    focus = visible[:30]  # 客户端按真实展示气泡截出的片段，含长括号动作
    context = resolve_reply_context(
        {"message_id": "t3:assistant", "focus_text": focus},
        user_id="u", char_id="c")
    assert context["verification_status"] == "verified"
    assert context["author"] == "assistant"
    # focus 命中展示态原文（旧实现用脱敏文本校验会把这条 focus 静默丢弃）
    assert context.get("focus_text")
    assert "缓缓抬起手" in context["focus_text"]
    # _source_text_hash 仍与 short_term 的脱敏存储口径一致
    from core.memory.short_term import _sanitize_assistant_message
    from core.response_processor import strip_render_tags
    sanitized = strip_render_tags(_sanitize_assistant_message(visible, uid="u"))
    assert context["_source_text_hash"] == text_fingerprint(sanitized)
    assert context["_source_text_hash"] != text_fingerprint(visible)


def _fake_presets(monkeypatch, profiles):
    import core.model_registry as mr

    mp = {
        "default_preset": "main-preset",
        "active_routing": "default",
        "presets": {"main-preset": {}, "char-preset": {}, "worker-preset": {}},
        "routing_profiles": profiles,
    }
    monkeypatch.setattr(mr, "_get_preset_config", lambda: mp)
    monkeypatch.setattr(mr, "_active_char_model_routing", lambda: "charprof")
    return mr


def test_sandbox_worker_route_ignores_character_card_override(monkeypatch):
    mr = _fake_presets(monkeypatch, {
        "default": {"chat": "main-preset"},
        "charprof": {"chat": "char-preset"},
    })
    # chat 仍吃角色卡覆盖；sandbox_worker 不吃，回退 default_preset
    assert mr._resolve_preset_name("chat") == "char-preset"
    assert mr._resolve_preset_name("sandbox_worker") == "main-preset"


def test_sandbox_worker_route_uses_configured_category(monkeypatch):
    mr = _fake_presets(monkeypatch, {
        "default": {"chat": "main-preset", "sandbox_worker": "worker-preset"},
        "charprof": {"chat": "char-preset"},
    })
    assert mr._resolve_preset_name("sandbox_worker") == "worker-preset"


def test_sandbox_worker_timeouts_are_wider_than_chat():
    from core.llm_failover import category_timeout, total_wall

    assert category_timeout("sandbox_worker") >= category_timeout("chat")
    assert total_wall("sandbox_worker") > total_wall("chat")


def test_work_session_manifest_registers_sandbox_capability():
    from core.agent_runtime.work_sessions import CAPABILITY_MANIFESTS

    assert CAPABILITY_MANIFESTS["sandbox_exec"] == frozenset({"sandbox_artifact"})


def test_sandbox_contracts_quota_clamps_and_result_status():
    from core.agent_runtime.sandbox_contracts import (
        SandboxTaskResult,
        quota_from_config,
    )

    quota = quota_from_config({"max_steps": 99999, "memory_mb": 64})
    assert quota.max_steps == 200
    assert quota.memory_mb == 128
    with pytest.raises(ValueError):
        SandboxTaskResult(task_id="t", status="waiting_user_confirm")
    ok = SandboxTaskResult(task_id="t", status="completed", summary="done")
    assert ok.to_dict()["status"] == "completed"


def test_sandbox_config_fail_closed_and_snapshot_redacted(monkeypatch):
    from core.agent_runtime import sandbox_contracts as sc

    assert sc.sandbox_enabled({}) is False
    assert sc.sandbox_configured({}) is False
    assert sc.sandbox_configured({"sandbox": {"provider": "remote_http"}}) is False
    assert sc.sandbox_configured(
        {"sandbox": {"provider": "remote_http", "endpoint": "https://node.example.test:8710"}}
    ) is True
    assert sc.sandbox_configured({"sandbox": {"provider": "local_docker"}}) is False
    assert sc.sandbox_configured(
        {"sandbox": {"provider": "local_docker", "local_docker_enabled": True}}
    ) is True
    monkeypatch.setenv("PRESENCEKIT_SANDBOX_API_KEY", "unit-test-secret-value")
    cfg = {"sandbox": {"provider": "remote_http", "endpoint": "https://node.example.test:8710",
                       "api_key_env": "PRESENCEKIT_SANDBOX_API_KEY"}}
    snap = sc.sandbox_config_snapshot(cfg)
    assert "unit-test-secret-value" not in str(snap)
    assert sc.sandbox_api_key(cfg) == "unit-test-secret-value"
