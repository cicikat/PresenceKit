"""PR-D 回归：角色自唤醒 Pin（self_wake）全链路。

能抓住的回归：
- CRUD/CAS/幂等/最小间隔/活跃上限任一失效 → 角色刷爆 Pin 或改错版本；
- 到期执行不注入 handoff_note / self_paths 快照 / 沙盒状态 → 交接断链；
- 静默语义被破坏（没调 talk_owner 却发了消息）→ 半夜打扰主人；
- Dream Guard / conversation_lock 占用时 Pin 被丢弃而不是延后；
- feature flag 关闭后仍能创建/触发；
- observability 泄露 handoff 全文或绝对路径；
- origin 白名单缺 self_wakeup → 执行器工具全灭。
"""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

import pytest

from core.agent_runtime import self_wake
from core.agent_runtime.self_wake import SelfWakeError

UID = "wake-owner"
CHAR = "fixture_character"
NOW = 1_800_000_000.0


def _pin(**kwargs):
    kwargs.setdefault("title", "继续完善圣诞网页排版")
    kwargs.setdefault("wake_at", NOW + 3600)
    kwargs.setdefault("now", NOW)
    return self_wake.create_pin(UID, CHAR, **kwargs)


# ── CRUD / CAS / 幂等 / 配额 ─────────────────────────────────────────────

def test_create_list_and_fields(sandbox):
    pin = _pin(handoff={"note": "先看 plan 再动手", "self_paths": ["studio/plan.md"]})
    assert len(pin["pin_id"]) == 32
    assert pin["status"] == "scheduled" and pin["revision"] == 1
    assert pin["prefer_silent"] is True
    assert pin["handoff"]["note"] == "先看 plan 再动手"
    assert pin["wake_at_local"]
    listed = self_wake.list_pins(UID, CHAR)
    assert [p["pin_id"] for p in listed] == [pin["pin_id"]]


def test_create_rejects_too_soon_and_bad_repeat(sandbox):
    with pytest.raises(SelfWakeError) as exc:
        _pin(wake_at=NOW + 30)
    assert exc.value.code == "wake_too_soon"
    with pytest.raises(SelfWakeError) as exc:
        _pin(repeat_seconds=30)
    assert exc.value.code == "invalid_repeat"


def test_create_idempotency_key_returns_same_pin(sandbox):
    first = _pin(idempotency_key="turn-42-pin")
    second = _pin(idempotency_key="turn-42-pin")
    assert first["pin_id"] == second["pin_id"]
    assert len(self_wake.list_pins(UID, CHAR)) == 1


def test_active_pin_quota(sandbox, monkeypatch):
    monkeypatch.setattr(self_wake, "_cfg", lambda: {"enabled": True, "max_active_pins": 2})
    _pin(title="一")
    _pin(title="二")
    with pytest.raises(SelfWakeError) as exc:
        _pin(title="三")
    assert exc.value.code == "self_wakeup_quota_exceeded"


def test_update_cas_and_cancel(sandbox):
    pin = _pin()
    with pytest.raises(SelfWakeError) as exc:
        self_wake.update_pin(UID, CHAR, pin["pin_id"], expected_revision=99,
                             changes={"title": "改名"}, now=NOW)
    assert exc.value.code == "revision_conflict"
    updated = self_wake.update_pin(
        UID, CHAR, pin["pin_id"], expected_revision=1,
        changes={"title": "改名", "wake_at": NOW + 7200}, now=NOW)
    assert updated["title"] == "改名" and updated["revision"] == 2
    assert updated["wake_at"] == NOW + 7200
    cancelled = self_wake.cancel_pin(
        UID, CHAR, pin["pin_id"], expected_revision=2, now=NOW)
    assert cancelled["status"] == "cancelled"
    assert self_wake.list_pins(UID, CHAR) == []
    assert len(self_wake.list_pins(UID, CHAR, include_completed=True)) == 1


def test_handoff_note_is_redacted_before_storage(sandbox):
    secret = "<redacted>"
    pin = _pin(handoff={"note": f"站点密码 password={secret} 记好"})
    stored = self_wake._load_store(UID, CHAR)
    raw = json.dumps(stored, ensure_ascii=False)
    assert secret not in raw
    assert secret not in pin["handoff"]["note"]


def test_parse_wake_at_formats():
    base = self_wake.parse_wake_at("+30m", now=NOW)
    assert base == NOW + 1800
    assert self_wake.parse_wake_at("+2h", now=NOW) == NOW + 7200
    full = self_wake.parse_wake_at("2027-01-02 03:04", now=NOW)
    local = time.localtime(full)
    assert (local.tm_year, local.tm_mon, local.tm_mday, local.tm_hour, local.tm_min) == (2027, 1, 2, 3, 4)
    with pytest.raises(SelfWakeError):
        self_wake.parse_wake_at("明天下午吧", now=NOW)


# ── 到期执行：上下文注入 + 静默语义 ─────────────────────────────────────

def _turn(*calls, content=""):
    return SimpleNamespace(
        content=content, tool_calls=list(calls),
        assistant_message={"role": "assistant", "content": content},
        continuation_items=None,
    )


def _call(call_id, name, **arguments):
    return {"id": call_id, "name": name, "arguments": arguments}


class _FakeLLM:
    def __init__(self, turns):
        self._turns = list(turns)
        self.seen_messages = []

    async def __call__(self, messages, tools, *, char_id=None):
        self.seen_messages.append(list(messages))
        if self._turns:
            return self._turns.pop(0)
        return _turn(content="done")


@pytest.fixture()
def _wake_seams(monkeypatch):
    sends = []

    async def fake_send(uid, char_id, text, **kwargs):
        sends.append(text)
        return True, "ok"

    monkeypatch.setattr("core.autonomy.talk_gate.send", fake_send)
    yield sends
    self_wake.set_chat_turn_override(None)


async def test_due_run_injects_handoff_and_completes_silently(sandbox, _wake_seams, monkeypatch):
    from core import character_self

    created = character_self.create_self(
        "studio/plan.md", "PLAN-MARKER-把标题改大", user_id=UID, char_id=CHAR)
    assert created.get("ok"), created
    monkeypatch.setattr(
        "core.agent_runtime.sandbox_tasks.get_sandbox_task",
        lambda principal, task_id, **kw: {"status": "running", "steps_used": 3, "max_steps": 10},
    )
    pin = _pin(handoff={
        "note": "HANDOFF-MARKER-先检查沙盒",
        "self_paths": ["studio/plan.md"],
        "sandbox_task_ids": ["a" * 32],
    })
    llm = _FakeLLM([
        _turn(_call("c1", "list_self_wakeups")),
        _turn(content="都看过了，安静收工。"),
    ])
    self_wake.set_chat_turn_override(llm)
    stats = await self_wake.run_due_self_wakeups(scopes=[(UID, CHAR)], now=NOW + 3700)
    assert stats["ran"] == 1
    assert _wake_seams == []  # 零消息发往用户通道
    first_messages = llm.seen_messages[0]
    blob = "\n".join(str(m.get("content") or "") for m in first_messages)
    assert "HANDOFF-MARKER-先检查沙盒" in blob
    assert "PLAN-MARKER-把标题改大" in blob
    assert "studio/plan.md" in blob
    assert '"status": "running"' in blob  # 沙盒状态快照
    assert "不是用户消息" in blob
    done = self_wake.list_pins(UID, CHAR, include_completed=True)
    assert done[0]["status"] == "completed"
    assert done[0]["last_run"]["outcome"] == "silent_completed"
    assert done[0]["last_run"]["talk_sent"] is False


async def test_due_run_talk_owner_sends_once(sandbox, _wake_seams):
    _pin()
    llm = _FakeLLM([_turn(_call("c1", "talk_owner", text="做好啦", reason="current observation"))])
    self_wake.set_chat_turn_override(llm)
    stats = await self_wake.run_due_self_wakeups(scopes=[(UID, CHAR)], now=NOW + 3700)
    assert stats["ran"] == 1
    assert _wake_seams == ["做好啦"]
    done = self_wake.list_pins(UID, CHAR, include_completed=True)
    assert done[0]["last_run"]["outcome"] == "talk_sent"
    assert done[0]["last_run"]["talk_sent"] is True


async def test_due_scan_rechecks_changed_pins_before_claim(sandbox, _wake_seams):
    """Finishing one turn may reschedule or cancel the next items in the same scan."""
    _pin()
    later = _pin(title="later")
    cancelled = _pin(title="cancel")
    calls = []

    async def model(messages, tools, *, char_id):
        calls.append(char_id)
        if len(calls) == 1:
            self_wake.update_pin(UID, CHAR, later["pin_id"], expected_revision=later["revision"],
                                 changes={"wake_at": NOW + 8000}, now=NOW + 3700)
            self_wake.cancel_pin(UID, CHAR, cancelled["pin_id"],
                                 expected_revision=cancelled["revision"], now=NOW + 3700)
        return _turn(content="ok")

    self_wake.set_chat_turn_override(model)
    stats = await self_wake.run_due_self_wakeups(scopes=[(UID, CHAR)], now=NOW + 3700)
    assert calls == [CHAR]
    assert stats["ran"] == 1 and stats["skipped"] == 2
    [pending] = self_wake.list_pins(UID, CHAR)
    assert pending["wake_at"] == NOW + 8000 and pending["last_run"] is None
    await self_wake.run_due_self_wakeups(scopes=[(UID, CHAR)], now=NOW + 8001)
    assert calls == [CHAR, CHAR]


async def test_character_can_opt_in_over_disabled_default(sandbox, monkeypatch, _wake_seams):
    """The scheduler must use the same effective switch as pin creation."""
    from core.config_loader import get_config
    cfg = {**get_config(), "self_wakeup": {"enabled": False},
           "feature_flag_overrides": {CHAR: {"self_wakeup": True}}}
    monkeypatch.setattr("core.config_loader.get_config", lambda: cfg)
    _pin()
    model = _FakeLLM([_turn(content="ok")])
    self_wake.set_chat_turn_override(model)
    stats = await self_wake.run_due_self_wakeups(scopes=[(UID, CHAR), (UID, "peer")], now=NOW + 3700)
    assert stats["ran"] == 1 and len(model.seen_messages) == 1
    assert stats["skipped"] == 1 and not self_wake.list_pins(UID, CHAR)


async def test_repeat_pin_advances_instead_of_completing(sandbox, _wake_seams):
    _pin(repeat_seconds=3600)
    self_wake.set_chat_turn_override(_FakeLLM([_turn(content="ok")]))
    await self_wake.run_due_self_wakeups(scopes=[(UID, CHAR)], now=NOW + 3700)
    pins = self_wake.list_pins(UID, CHAR)
    assert len(pins) == 1 and pins[0]["status"] == "scheduled"
    assert pins[0]["wake_at"] > NOW + 3700


# ── 延后语义：Dream Guard / 对话锁 ──────────────────────────────────────

async def test_dream_guard_defers_without_dropping(sandbox, _wake_seams, monkeypatch):
    from core.dream.dream_state import DreamGuardStatus

    _pin()
    monkeypatch.setattr(
        "core.dream.dream_state.get_reality_guard_status",
        lambda uid: DreamGuardStatus.BLOCK,
    )
    stats = await self_wake.run_due_self_wakeups(scopes=[(UID, CHAR)], now=NOW + 3700)
    assert stats == {"ran": 0, "deferred": 1, "skipped": 0}
    pins = self_wake.list_pins(UID, CHAR)
    assert len(pins) == 1 and pins[0]["status"] == "scheduled"


async def test_conversation_lock_defers_without_dropping(sandbox, _wake_seams):
    from core.conversation_gate import conversation_lock

    _pin()
    lock = conversation_lock(UID)
    await lock.acquire()
    try:
        stats = await self_wake.run_due_self_wakeups(scopes=[(UID, CHAR)], now=NOW + 3700)
    finally:
        lock.release()
    assert stats["ran"] == 0 and stats["deferred"] == 1
    assert self_wake.list_pins(UID, CHAR)[0]["status"] == "scheduled"
    # 锁释放后下一周期立即接续
    self_wake.set_chat_turn_override(_FakeLLM([_turn(content="ok")]))
    stats = await self_wake.run_due_self_wakeups(scopes=[(UID, CHAR)], now=NOW + 3700)
    assert stats["ran"] == 1


# ── Feature flag ────────────────────────────────────────────────────────

def test_flag_off_blocks_create(sandbox, monkeypatch):
    monkeypatch.setattr(self_wake, "_cfg", lambda: {"enabled": False})
    with pytest.raises(SelfWakeError) as exc:
        _pin()
    assert exc.value.code == "self_wakeup_disabled"


async def test_flag_off_blocks_trigger(sandbox, monkeypatch):
    _pin()
    monkeypatch.setattr(self_wake, "_cfg", lambda: {"enabled": False})
    stats = await self_wake.run_due_self_wakeups(scopes=[(UID, CHAR)], now=NOW + 3700)
    assert stats["ran"] == 0
    assert self_wake.list_pins(UID, CHAR)[0]["status"] == "scheduled"


# ── 工具面 / origin / 权限投影 ──────────────────────────────────────────

def test_origin_whitelist_includes_self_wakeup():
    from core.tool_runtime.policy import _EXECUTE_ALLOWED_ORIGINS

    assert "self_wakeup" in _EXECUTE_ALLOWED_ORIGINS


def _enable_sandbox_config(monkeypatch):
    from core.config_loader import get_config

    cfg = dict(get_config() or {})
    cfg["sandbox"] = {
        **(cfg.get("sandbox") or {}),
        "enabled": True,
        "provider": "remote_http",
        "endpoint": "https://node.example.test:8710",
    }
    monkeypatch.setattr("core.config_loader.get_config", lambda: cfg)


def test_wake_tool_surface_includes_required_tools(sandbox, monkeypatch):
    _enable_sandbox_config(monkeypatch)
    schemas = self_wake.self_wake_tool_schemas(UID, CHAR)
    names = {str((s.get("function") or {}).get("name") or "") for s in schemas}
    for expected in (
        "pin_self_wakeup", "list_self_wakeups", "update_self_wakeup",
        "cancel_self_wakeup", "list_sandbox_tasks", "inspect_image",
        "list_artifacts", "read_artifact", "web_search", "self_read",
    ):
        assert expected in names, expected
    from core.tool_dispatcher import _TOOL_REGISTRY
    for name in names:
        spec = _TOOL_REGISTRY.get(name, {})
        assert not spec.get("live_owner_only"), name
        assert not spec.get("self_management"), name


def test_self_management_projection_for_new_tools(sandbox, monkeypatch):
    """§5.2：新工具与沙盒/产物工具走同一 tool.use 投影，默认不被卡死、用户可锁。"""
    _enable_sandbox_config(monkeypatch)
    from core.self_management import registry as capability_registry
    from core.self_management.policy import tool_allowed

    for name in (
        "start_sandbox_task", "get_sandbox_task", "list_sandbox_tasks",
        "reply_sandbox_task", "cancel_sandbox_task",
        "pin_self_wakeup", "list_self_wakeups", "update_self_wakeup",
        "cancel_self_wakeup", "inspect_image",
        "list_artifacts", "read_artifact", "write_artifact", "update_artifact",
    ):
        capability_id = capability_registry.capability_for_tool(name)
        assert capability_id == f"tool.use:{name}", name
        spec = capability_registry.resolve(capability_id)
        assert spec is not None and spec.user_lockable is True, name
        assert tool_allowed(UID, CHAR, name) is True, name


def test_prompt_hint_lists_active_pins(sandbox):
    _pin()
    hint = self_wake.format_self_wake_hint(UID, CHAR)
    assert "继续完善圣诞网页排版" in hint and len(hint.splitlines()) <= 3


# ── Observability 端点脱敏 ──────────────────────────────────────────────

def test_observability_endpoint_counts_redacted(sandbox, monkeypatch):
    admin_secret = "test-admin" + "-secret"
    monkeypatch.setattr("admin.auth.get_admin_secret", lambda: admin_secret)
    from fastapi.testclient import TestClient

    from admin.admin_server import app

    pin = _pin(handoff={"note": "PRIVATE-HANDOFF-TEXT"})
    from core.agent_runtime import goal_loop
    goal = goal_loop.create_goal(UID, CHAR, description="PRIVATE-GOAL-TEXT", source="test", auth_scope="existing",
                                steps=[{"title": "PRIVATE-STEP-TEXT"}])
    client = TestClient(app, raise_server_exceptions=False)
    assert client.get("/observability/self-wakeups").status_code == 401
    resp = client.get(
        "/observability/self-wakeups",
        headers={"Authorization": f"Bearer {admin_secret}"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1 and body["enabled"] is True
    scope = next(s for s in body["scopes"] if s["char_id"] == CHAR)
    assert scope["active"] == 1
    raw = json.dumps(body, ensure_ascii=False)
    assert "PRIVATE-HANDOFF-TEXT" not in raw
    assert pin["title"] not in raw
    assert goal["goal_id"] in raw
    assert "PRIVATE-GOAL-TEXT" not in raw and "PRIVATE-STEP-TEXT" not in raw
    assert str(sandbox.root_dir()) not in raw
