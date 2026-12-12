"""批次 07（收官）兼容性五维验证：旧数据 / 旧会话 / 旧 Space / 旧工具 /
关开关回基线。全部用夹具证明，不靠口头口径。

五维对应工单批次 07 兼容要求：
① 旧用户数据：批次02 统一事实契约下，旧形态的四路来源（user_facts /
   temporal claims / profile / identity）都能被适配器读成契约事实，
   过期的旧动态事实不进 current。
② 旧聊天记录：批次01 Working Memory 面对「无 thread 字段的旧会话状态」
   （落盘状态缺顶层集合字段 / 缺 version / 线程缺字段）不得抛错，
   协调层要能继续工作而不是靠 fetch 层 fail-open  silently 失效。
③ 旧 Space 数据：character_self_db 中迁移前就存在的用户自建表，
   经迁移引擎 dry-run / run / verify 后数据完好、可读、未被误当迁移源。
④ 旧工具调用：未声明任何 Preflight 钩子的存量工具走默认路径，
   行为与批次04 之前一致（正常执行、无幂等拦截、无验证改写）。
⑤ 关闭新开关回基线：session_working_memory / 说话人边界层有关闭态
   测试；tool_preflight / goal_loop / async_transition_hint 的关闭态
   分别由批次04/05/06 测试锁定（见 PROGRESS 批次07 交付）。
"""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

import pytest

from core.memory.session_working_memory import (
    MessageRecord,
    SessionWorkingMemory,
    WorkingMemoryStore,
    _scope_key,
    session_working_memory_settings,
)


def rec(mid, text, *, ts=0.0):
    return MessageRecord(message_id=mid, text=text, ts=ts)


def _full_thread(**over):
    thread = {
        "thread_id": "th-legacy-1",
        "topic": "记忆系统架构",
        "summary": "正在讨论 Session Working Memory 设计",
        "goal": "解决召回漂移",
        "decisions": ["采用多通道召回"],
        "open_questions": ["RRF 权重如何定"],
        "commitments": ["今晚给出测试结果"],
        "evidence_refs": ["m-arch-1"],
        "status": "active",
        "last_active_at": 1000.0,
    }
    thread.update(over)
    return thread


def _inject_legacy_state(store: WorkingMemoryStore, state: dict):
    key = _scope_key(state["owner_id"], state["character_id"],
                     state["session_id"], state.get("space_id"))
    store._data[key] = state
    return state


# ── ② 旧会话：Working Memory 对残缺旧状态不炸 ─────────────────────────

def test_wm_legacy_state_missing_collections_survives_open_thread():
    """旧状态只有 active_thread + version，缺 suspended/closed/index 三个
    顶层集合字段：open_thread 的挂起路径不得 KeyError，且补齐后可保存。"""
    store = WorkingMemoryStore()
    _inject_legacy_state(store, {
        "owner_id": "u1", "character_id": "c1", "session_id": "s-old",
        "active_thread": _full_thread(), "version": 3,
    })
    mem = SessionWorkingMemory(store=store)
    state = mem.open_thread(owner_id="u1", character_id="c1",
                            session_id="s-old", topic="新话题",
                            evidence_refs=["m-new-1"])
    assert state["active_thread"]["topic"] == "新话题"
    assert any(t["topic"] == "记忆系统架构"
               for t in state["suspended_threads"])
    assert state["message_thread_index"]["m-new-1"] == \
        state["active_thread"]["thread_id"]
    assert state["version"] == 4


def test_wm_legacy_state_missing_version_and_thread_fields_survives_turn():
    """旧状态连 version 都没有、线程只有 topic 一个字段：apply_turn
    不得 KeyError，轮次处理后状态被规范化补齐并成功落盘。"""
    store = WorkingMemoryStore()
    _inject_legacy_state(store, {
        "owner_id": "u1", "character_id": "c1", "session_id": "s-old2",
        "active_thread": {"topic": "旧话题"},
    })
    mem = SessionWorkingMemory(store=store)
    out = mem.apply_turn(
        owner_id="u1", character_id="c1", session_id="s-old2",
        message=rec("m-x-1", "旧话题接着说，这个先这样定了吧"),
        recent=[rec("m-x-1", "旧话题接着说，这个先这样定了吧")],
    )
    assert out["diagnostics"]["transition"]
    state = mem.load_state(owner_id="u1", character_id="c1",
                           session_id="s-old2")
    assert state["version"] >= 1
    assert isinstance(state["suspended_threads"], list)
    assert isinstance(state["message_thread_index"], dict)
    anchor = mem.build_thread_anchor(owner_id="u1", character_id="c1",
                                     session_id="s-old2")
    assert not anchor  # legacy thread and new message both lack a source timestamp


def test_wm_no_prior_state_behaves_as_fresh_session():
    """旧会话在 WM 引入前没有任何状态文件：load_state 给出空状态，
    第一轮正常开启线程（与批次01 新会话口径一致）。"""
    mem = SessionWorkingMemory(store=WorkingMemoryStore())
    state = mem.load_state(owner_id="u9", character_id="c9",
                           session_id="s-pre-wm")
    assert state["active_thread"] is None
    assert state["version"] == 0
    out = mem.apply_turn(
        owner_id="u9", character_id="c9", session_id="s-pre-wm",
        message=rec("m-1", "我们来讨论一下记忆系统的架构设计"),
        recent=[rec("m-1", "我们来讨论一下记忆系统的架构设计")],
    )
    assert out["state"]["active_thread"] is not None


# ── ① 旧用户数据：旧形态事实经统一契约可读 ────────────────────────────

def test_legacy_fact_sources_adapt_to_unified_contract():
    from core.memory.unified_facts import (
        adapt_identity_dict,
        adapt_profile_dict,
        adapt_temporal_claims,
        adapt_user_facts_dict,
        current_facts,
    )

    facts = []
    facts += adapt_user_facts_dict(
        {"diet": "不吃辣", "city": "上海"}, uid="u1", char_id="c1")
    facts += adapt_temporal_claims([
        {"topic": "location", "value": "出差在深圳", "status": "valid",
         "source_id": "m-t-1", "valid_to": time.time() - 10},
        {"topic": "project", "value": "在做记忆系统", "status": "valid",
         "source_id": "m-t-2"},
    ], char_id="c1")
    facts += adapt_profile_dict(
        {"name": "小主", "important_facts": [
            {"text": "家里没有冰箱", "category": "stable"}]},
        uid="u1", char_id="c1")
    facts += adapt_identity_dict(
        {"speaking_style": {"text": "说话简短直接", "confidence": 0.7}},
        uid="u1", char_id="c1")

    assert facts, "四路旧来源至少应各产出契约事实"
    for fact in facts:
        assert fact["fact_id"] and fact["status"] and fact["subject"]
    current = current_facts(facts)
    values = {f["value"] for f in current}
    assert "在做记忆系统" in values
    # 已过期的旧动态事实不得作为当前事实（§6 验收 4 的契约级证明）
    assert "出差在深圳" not in values
    # 身份推导如实标 inferred，不得冒充 confirmed
    identity = [f for f in facts if f["predicate"].startswith("identity.")]
    assert identity and identity[0]["status"] == "inferred"


# ── ③ 旧 Space 数据：迁移前自建表在迁移后完好 ────────────────────────

def test_preexisting_self_db_data_survives_domain_migration(sandbox):
    from core import character_self_db as self_db
    from scripts import migrate_domain_stores as dm
    from tests.fixtures.public_assets import TEST_CHAR_ID

    uid, char = "owner-b07", TEST_CHAR_ID
    kw = {"user_id": uid, "char_id": char}
    cols = [{"name": "name", "type": "text"},
            {"name": "quantity", "type": "number"}]
    created = json.loads(self_db.db_create_table(
        "legacy_notes", cols, "迁移前就存在的旧表", **kw))
    assert created["ok"]
    assert json.loads(self_db.db_insert(
        "legacy_notes", [{"name": "旧记录", "quantity": 7}], **kw)
    )["rows_affected"] == 1

    # dry-run 不得把旧自建表当成迁移源，也不得写任何东西
    stats = dm.dry_run(uid, char)
    assert "legacy_notes" not in json.dumps(stats, ensure_ascii=False)
    rows = json.loads(self_db.db_query("legacy_notes", None, **kw))["rows"]
    assert rows and rows[0]["quantity"] == 7

    # 真跑迁移（本夹具无旧领域数据时应为零迁移 + verify 通过），旧表完好
    result = dm.run_migration(uid, char)
    assert result["verification"]["ok"], result["verification"]
    rows = json.loads(self_db.db_query("legacy_notes", None, **kw))["rows"]
    assert rows and rows[0]["name"] == "旧记录" and rows[0]["quantity"] == 7


# ── ④ 旧工具调用：未声明钩子的工具走默认路径 ──────────────────────────

@pytest.fixture(autouse=True)
def _gate_env(monkeypatch):
    """与批次04 测试同口径的确定性闸门环境。"""
    from core import config_loader
    from core.self_management import policy as self_policy
    from core.tool_runtime import idempotency

    monkeypatch.setattr(config_loader, "get_config",
                        lambda: {"scheduler": {"owner_id": "u1"}})
    monkeypatch.setattr(self_policy, "tool_allowed", lambda *args: True)
    idempotency.clear()
    yield
    idempotency.clear()


class _SessionState:
    WAITING_CONFIRM = "waiting_confirm"
    status = "idle"


async def test_tool_without_preflight_hooks_uses_default_path(sandbox,
                                                              monkeypatch):
    """存量工具未声明 availability/version/idempotency/verify/timeout
    任一钩子：Preflight 全开时也只是正常执行，结果不被改写；
    同参数重复调用照常再次执行（未声明幂等键就没有拦截，
    与批次04 之前的行为一致）。"""
    from core.tool_dispatcher import _TOOL_REGISTRY, execute_structured

    calls = {"n": 0}

    async def func(item=None, **kwargs):
        calls["n"] += 1
        return f"已处理 {item}"

    monkeypatch.setitem(_TOOL_REGISTRY, "b07_plain_tool", {
        "category": "info", "func": func, "effect": "write",
        "parameters": {"type": "object",
                       "properties": {"item": {"type": "string"}},
                       "required": ["item"]},
    })

    async def _call():
        return await execute_structured(
            "b07_plain_tool", {"item": "x"}, "u1", "u1", False,
            _SessionState(), origin="user_live", char_id="c1")

    out = await _call()
    assert out.status == "tool_executed"
    assert out.failure_code is None
    out2 = await _call()
    assert out2.status == "tool_executed"
    assert out2.failure_code is None  # 不是 duplicate_submission
    assert calls["n"] == 2


# ── ⑤ 关闭新开关回基线 ────────────────────────────────────────────────

def test_session_working_memory_settings_flag_off():
    """session_working_memory.enabled=false 被设置层如实读出；
    reality_context 以此为闸门整段跳过协调（fetch 层接线见批次01）。"""
    off = session_working_memory_settings(
        {"session_working_memory": {"enabled": False}})
    assert off["enabled"] is False
    default = session_working_memory_settings({})
    assert default["enabled"] is True
    anchor_off = session_working_memory_settings(
        {"session_working_memory": {"anchor_enabled": False}})
    assert anchor_off["anchor_enabled"] is False


def test_speaker_boundary_layer_config_off(monkeypatch):
    """prompt_assembly.speaker_boundary_layer=false 时，即使本轮是
    转述/引用轮也不注入边界层；开关打开时同一输入正常注入。"""
    from core import config_loader
    from core.memory.turn_interpretation import interpret_turn
    from core.prompt_assembly import build_speaker_boundary_layer

    transcript = ("小明：帮我把这份文件发给财务\n"
                  "小红：好的，我下午发\n"
                  "小明：记得抄送给老板")
    turn = interpret_turn(transcript)
    state = SimpleNamespace(
        ctx=SimpleNamespace(turn_interpretation=turn), messages=[])

    monkeypatch.setattr(
        config_loader, "get_config",
        lambda: {"prompt_assembly": {"speaker_boundary_layer": False}})
    build_speaker_boundary_layer(state)
    assert state.messages == []

    monkeypatch.setattr(config_loader, "get_config", lambda: {})
    build_speaker_boundary_layer(state)
    assert any(m.get("_layer") == "1.6_speaker_boundary"
               for m in state.messages)
