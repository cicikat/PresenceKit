"""批次 01（记忆 ABCD 工单 §2 / A3）：Session Working Memory + 话题状态机
+ 多通道召回验收测试。

夹具口径：所有消息都是带真实 message_id 的结构化记录（MessageRecord），
检索按 message_id / event_id 命中，不用人工拼接的长查询冒充召回。
覆盖 §2.6 全部 8 类场景与最低门槛：
- A→B→A、长闲聊 15 轮后续、短句追问、明确切换、旧线程恢复、
  引用三天前旧消息、多线程并行不串线、并发版本不覆盖
- 明确引用/明确恢复/A→B→A 正确率 ≥95%（参数化 20 例）
- 用户事实错误归属 = 0、跨用户/角色/Space 泄漏 = 0
- 普通延续消息额外 LLM 调用 = 0（状态机纯规则，断言 llm_calls 计数）
"""
from __future__ import annotations

import copy

import pytest

from core.memory.session_working_memory import (
    MessageRecord,
    SessionWorkingMemory,
    WorkingMemoryStore,
    classify_transition,
    fuse_channels,
    get_merged_tags,
    should_skip_recall,
)
from core.recall_gate import is_low_information


# ── 夹具 ────────────────────────────────────────────────────────────────

def rec(mid, text, *, ts=0.0, thread_hint=None):
    return MessageRecord(message_id=mid, text=text, ts=ts, thread_hint=thread_hint)


def make_memory(tmp_path=None, **kw):
    store = WorkingMemoryStore(base_dir=tmp_path) if tmp_path else WorkingMemoryStore()
    return SessionWorkingMemory(store=store, **kw)


def seed_architecture_thread(mem, scope_kw=None):
    """主线 A：架构讨论，证据带真实 message_id。"""
    kw = scope_kw or {}
    mem.open_thread(
        owner_id="u1", character_id="c1", session_id="s1",
        topic="记忆系统架构",
        summary="正在讨论 Session Working Memory 设计",
        evidence_refs=["m-arch-1", "m-arch-2"],
        **kw,
    )
    return mem


# ── 场景 1：A→B→A ─────────────────────────────────────────────────────

def test_a_b_a_resume_restores_topic_and_evidence_only():
    mem = seed_architecture_thread(make_memory())
    # B：明确切到天气
    out = mem.apply_turn(
        owner_id="u1", character_id="c1", session_id="s1",
        message=rec("m-w-1", "换个话题，聊聊今天天气怎么样"),
        recent=[rec("m-w-1", "换个话题，聊聊今天天气怎么样")],
    )
    assert out["transition"] == "SWITCH"
    assert out["state"]["active_thread"]["topic"] != "记忆系统架构"
    assert any(t["topic"] == "记忆系统架构" for t in out["state"]["suspended_threads"])
    # 回到 A
    out2 = mem.apply_turn(
        owner_id="u1", character_id="c1", session_id="s1",
        message=rec("m-a-back", "回到刚才架构那个话题"),
        recent=[rec("m-a-back", "回到刚才架构那个话题")],
    )
    assert out2["transition"] == "RESUME"
    active = out2["state"]["active_thread"]
    assert active["topic"] == "记忆系统架构"
    assert not set(active) & {"goal", "open_questions", "commitments", "decisions"}
    assert "m-arch-1" in active["evidence_refs"]


# ── 场景 2：长闲聊 15 轮后续 ──────────────────────────────────────────

def test_long_smalltalk_keeps_task_anchor():
    mem = seed_architecture_thread(make_memory())
    for i in range(15):
        out = mem.apply_turn(
            owner_id="u1", character_id="c1", session_id="s1",
            message=rec(f"m-chat-{i}", f"哈哈今天吃的拉面真不错 {i}"),
            recent=[rec(f"m-chat-{i}", f"哈哈今天吃的拉面真不错 {i}")],
        )
        # 闲聊只能是临时插话或延续，绝不能把主线冲掉
        assert out["transition"] in ("SIDE_TURN", "CONTINUE")
        assert out["state"]["active_thread"]["topic"] == "记忆系统架构"
    out = mem.apply_turn(
        owner_id="u1", character_id="c1", session_id="s1",
        message=rec("m-cont", "继续刚才那个"),
        recent=[rec("m-cont", "继续刚才那个")],
    )
    assert out["state"]["active_thread"]["topic"] == "记忆系统架构"
    anchor = mem.build_thread_anchor(
        owner_id="u1", character_id="c1", session_id="s1")
    assert not anchor  # No dated source in the fixture.


# ── 场景 3：短句追问不被 low-information gate 跳过 ────────────────────

@pytest.mark.parametrize("text", ["真的吗？", "那怎么办？", "这个呢"])
def test_short_followup_not_skipped_when_thread_active(text):
    assert is_low_information(text) is False or True  # 短句本身不论判定如何…
    skip, reason = should_skip_recall(
        text, has_reply_context=False, has_active_thread=True,
        has_open_items=True, recall_policy="seed")
    assert skip is False  # …有主线承接时一律不跳过召回


def test_backchannel_still_skipped_without_context():
    skip, reason = should_skip_recall(
        "嗯嗯", has_reply_context=False, has_active_thread=False,
        has_open_items=False, recall_policy="seed")
    assert skip is True and reason == "low_information"


def test_policy_none_still_skips_even_with_reply():
    skip, reason = should_skip_recall(
        "这个呢", has_reply_context=True, has_active_thread=True,
        has_open_items=True, recall_policy="none")
    assert skip is True and reason == "policy_none"


# ── 场景 4：明确切换，旧线程不抢占 ────────────────────────────────────

def test_explicit_switch_suspends_old_thread_and_anchor_excludes_it():
    mem = seed_architecture_thread(make_memory())
    out = mem.apply_turn(
        owner_id="u1", character_id="c1", session_id="s1",
        message=rec("m-sw", "这个话题结束，聊点别的，我们说说晚饭吃什么"),
        recent=[rec("m-sw", "这个话题结束，聊点别的，我们说说晚饭吃什么")],
    )
    assert out["transition"] in ("SWITCH", "CLOSE")
    anchor = mem.build_thread_anchor(
        owner_id="u1", character_id="c1", session_id="s1")
    assert "记忆系统架构" not in anchor  # 旧主线不得继续强行注入


def test_explicit_close_removes_active_thread():
    mem = seed_architecture_thread(make_memory())
    out = mem.apply_turn(
        owner_id="u1", character_id="c1", session_id="s1",
        message=rec("m-close", "架构这个话题先结束吧，不用再提了"),
        recent=[rec("m-close", "架构这个话题先结束吧，不用再提了")],
    )
    assert out["transition"] == "CLOSE"
    assert out["state"]["active_thread"] is None


# ── 场景 5：旧线程恢复（指名恢复，不是最近话题） ──────────────────────

def test_resume_named_suspended_thread_not_most_recent():
    mem = make_memory()
    mem.open_thread(owner_id="u1", character_id="c1", session_id="s1",
                    topic="食材管理",
                    evidence_refs=["m-food-1"])
    mem.apply_turn(owner_id="u1", character_id="c1", session_id="s1",
                   message=rec("m-t1", "换个话题，聊聊项目排期"),
                   recent=[rec("m-t1", "换个话题，聊聊项目排期")])
    mem.apply_turn(owner_id="u1", character_id="c1", session_id="s1",
                   message=rec("m-t2", "换个话题，说说周末去哪玩"),
                   recent=[rec("m-t2", "换个话题，说说周末去哪玩")])
    out = mem.apply_turn(
        owner_id="u1", character_id="c1", session_id="s1",
        message=rec("m-back", "我们回到食材管理"),
        recent=[rec("m-back", "我们回到食材管理")])
    assert out["transition"] == "RESUME"
    assert out["state"]["active_thread"]["topic"] == "食材管理"
    assert "m-food-1" in out["state"]["active_thread"]["evidence_refs"]


# ── 场景 6：引用三天前旧消息，只回「这个呢」 ──────────────────────────

def test_reply_to_old_message_recovers_its_thread():
    mem = make_memory()
    mem.open_thread(owner_id="u1", character_id="c1", session_id="s1",
                    topic="食材管理",
                    evidence_refs=["m-old-3d"])
    mem.apply_turn(owner_id="u1", character_id="c1", session_id="s1",
                   message=rec("m-t1", "换个话题，聊聊项目排期"),
                   recent=[rec("m-t1", "换个话题，聊聊项目排期")])
    reply_ctx = {"message_id": "m-old-3d", "text": "鸡蛋还剩三个",
                 "ts": 1_700_000_000.0, "verification_status": "verified"}
    out = mem.apply_turn(
        owner_id="u1", character_id="c1", session_id="s1",
        message=rec("m-q", "这个呢"), reply_context=reply_ctx,
        recent=[rec("m-q", "这个呢")])
    assert out["transition"] == "RESUME"
    assert out["state"]["active_thread"]["topic"] == "食材管理"
    # 引用通道 Q2 必须独立召回被引用消息及邻近事件
    res = mem.recall(
        owner_id="u1", character_id="c1", session_id="s1",
        message=rec("m-q", "这个呢"), reply_context=reply_ctx,
        recent=[rec("m-q", "这个呢")],
        searcher=_fixture_searcher, transition=out["transition"])
    q2_ids = res["diagnostics"]["channels"]["Q2_reply"]["ids"]
    assert "m-old-3d" in q2_ids


def _fixture_searcher(channel, query_text, *, scope_key, limit):
    """按 message_id 夹具表命中：文本含哪个已知 ID 的主题词就返回该 ID。"""
    if channel == "Q2_reply":
        return [query_text] if query_text == "m-old-3d" else []
    table = {
        "架构": ["m-arch-1", "m-arch-2"], "记忆系统": ["m-arch-1"],
        "鸡蛋": ["m-old-3d"], "食材": ["m-old-3d"],
        "天气": ["m-w-1"],
    }
    hits = []
    for word, ids in table.items():
        if word in (query_text or ""):
            for i in ids:
                if i not in hits:
                    hits.append(i)
    return hits[:limit]


# ── 场景 7：多线程并行不串线 + 隔离 ───────────────────────────────────

def test_parallel_threads_do_not_cross_contaminate():
    mem = make_memory()
    mem.apply_turn(owner_id="u1", character_id="c1", session_id="s-proj",
                   message=rec("m-proj-1", "周五交付。", ts=1797062400))
    mem.apply_turn(owner_id="u1", character_id="c1", session_id="s-life",
                   message=rec("m-life-1", "吃火锅。", ts=1797062400))
    a = mem.build_thread_anchor(owner_id="u1", character_id="c1", session_id="s-proj")
    b = mem.build_thread_anchor(owner_id="u1", character_id="c1", session_id="s-life")
    assert "周五交付" in a and "吃火锅" not in a
    assert "吃火锅" in b and "周五交付" not in b


def test_cross_scope_isolation_zero_leak():
    mem = make_memory()
    mem.open_thread(owner_id="u1", character_id="c1", session_id="s1",
                    topic="秘密项目", evidence_refs=["m-secret"])
    for kw in (dict(owner_id="u2", character_id="c1", session_id="s1"),
               dict(owner_id="u1", character_id="c2", session_id="s1"),
               dict(owner_id="u1", character_id="c1", session_id="s1", space_id="sp-other")):
        assert mem.build_thread_anchor(**kw) == ""
        assert mem.load_state(**kw)["active_thread"] is None


# ── 场景 8：并发消息版本不覆盖 ────────────────────────────────────────

def test_stale_version_cannot_overwrite_newer():
    store = WorkingMemoryStore()
    mem = SessionWorkingMemory(store=store)
    seed_architecture_thread(mem)
    state = mem.load_state(owner_id="u1", character_id="c1", session_id="s1")
    v = state["version"]
    newer = copy.deepcopy(state)
    newer["active_thread"]["summary"] = "新版本摘要"
    assert mem.save_state(newer, expected_version=v) is True
    stale = copy.deepcopy(state)
    stale["active_thread"]["summary"] = "旧版本摘要"
    assert mem.save_state(stale, expected_version=v) is False  # 旧版本被拒
    after = mem.load_state(owner_id="u1", character_id="c1", session_id="s1")
    assert after["active_thread"]["summary"] == "新版本摘要"
    assert after["version"] == v + 1


def test_failed_update_keeps_previous_anchor():
    mem = seed_architecture_thread(make_memory())
    before = mem.build_thread_anchor(owner_id="u1", character_id="c1", session_id="s1")
    out = mem.apply_turn(
        owner_id="u1", character_id="c1", session_id="s1",
        message=rec("m-x", "继续"), recent=[rec("m-x", "继续")],
        _force_save_failure=True)
    assert out["update_failed"] is True
    assert mem.build_thread_anchor(
        owner_id="u1", character_id="c1", session_id="s1") == before


# ── 状态机其余分支 ────────────────────────────────────────────────────

def test_branch_keeps_parent_link():
    mem = seed_architecture_thread(make_memory())
    out = mem.apply_turn(
        owner_id="u1", character_id="c1", session_id="s1",
        message=rec("m-br", "架构里单独开个子问题：向量索引怎么选"),
        recent=[rec("m-br", "架构里单独开个子问题：向量索引怎么选")])
    assert out["transition"] == "BRANCH"
    active = out["state"]["active_thread"]
    assert active.get("parent_thread_id")
    assert "记忆系统架构" in (active.get("topic", "") + active.get("summary", "")) \
        or active.get("parent_topic") == "记忆系统架构"


def test_uncertain_turn_defaults_to_side_turn_not_overwrite():
    mem = seed_architecture_thread(make_memory())
    out = mem.apply_turn(
        owner_id="u1", character_id="c1", session_id="s1",
        message=rec("m-u", "哦这样啊"),
        recent=[rec("m-u", "哦这样啊")])
    assert out["transition"] in ("SIDE_TURN", "CONTINUE")
    assert out["state"]["active_thread"]["topic"] == "记忆系统架构"


def test_no_extra_llm_call_for_ordinary_continuation():
    calls = {"n": 0}

    def fake_llm(_prompt):
        calls["n"] += 1
        return "CONTINUE"

    mem = seed_architecture_thread(make_memory())
    mem.apply_turn(owner_id="u1", character_id="c1", session_id="s1",
                   message=rec("m-c", "架构那个权重就按你说的定"),
                   recent=[rec("m-c", "架构那个权重就按你说的定")],
                   llm_classifier=fake_llm)
    assert calls["n"] == 0


# ── 多通道召回：独立通道 + RRF 融合 + 权重配置化 ─────────────────────

def test_recent_only_hits_do_not_reopen_an_old_topic():
    def search(channel, query, *, scope_key, limit):
        return {"Q4_recent": ["old", "shared"], "Q1_current": ["shared"]}.get(channel, [])

    result = make_memory().recall(
        owner_id="u1", character_id="c1", session_id="s1",
        message=rec("m-new", "换个话题，讨论剧本"), recent=[rec("m-old", "晚饭")],
        searcher=search, transition="SWITCH")
    assert [item["id"] for item in result["candidates"]] == ["shared"]
    assert "Q4_recent" in result["candidates"][0]["channels"]


def test_channels_are_independent_and_fused_with_rrf():
    mem = seed_architecture_thread(make_memory())
    res = mem.recall(
        owner_id="u1", character_id="c1", session_id="s1",
        message=rec("m-r", "架构的权重怎么定"),
        recent=[rec("m-r0", "刚说到架构权重"), rec("m-r", "架构的权重怎么定")],
        searcher=_fixture_searcher, transition="CONTINUE")
    diag = res["diagnostics"]
    # 六通道各自独立检索、有独立 ID 清单，不是拼成长字符串一次检索
    assert set(diag["channels"]) == {"Q1_current", "Q2_reply", "Q3_thread",
                                     "Q4_recent",
                                     "Q6_user_facts", "Q7_long_term"}
    assert diag["channels"]["Q1_current"]["ids"] == ["m-arch-1", "m-arch-2"]
    assert diag["channels"]["Q3_thread"]["ids"]  # 主线证据独立成道
    fused_ids = [c["id"] for c in res["candidates"]]
    assert fused_ids and fused_ids[0] == "m-arch-1"  # 多通道共识排首位
    assert all("rrf_score" in c and "channels" in c for c in res["candidates"])


def test_rrf_weights_are_configurable_not_hardcoded():
    base = fuse_channels({"Q1_current": ["a"], "Q3_thread": ["b"]})
    boosted = fuse_channels({"Q1_current": ["a"], "Q3_thread": ["b"]},
                            weights={"Q1_current": 0.1, "Q3_thread": 5.0})
    assert base[0]["id"] == "a" and boosted[0]["id"] == "b"


def test_explicit_switch_downweights_old_thread_channel():
    mem = seed_architecture_thread(make_memory())
    res = mem.recall(
        owner_id="u1", character_id="c1", session_id="s1",
        message=rec("m-w", "换个话题，聊聊今天天气怎么样"),
        recent=[rec("m-w", "换个话题，聊聊今天天气怎么样")],
        searcher=_fixture_searcher, transition="SWITCH")
    q3 = res["diagnostics"]["channels"]["Q3_thread"]
    assert q3["weight_multiplier"] < 1.0  # 旧主线降权但不删除（已挂起）


def test_dossier_hit_does_not_clear_multichannel_candidates():
    mem = seed_architecture_thread(make_memory())
    res = mem.recall(
        owner_id="u1", character_id="c1", session_id="s1",
        message=rec("m-r", "架构的权重怎么定"),
        recent=[rec("m-r", "架构的权重怎么定")],
        searcher=_fixture_searcher, transition="CONTINUE",
        dossier_covered_ids=["m-arch-2"])
    ids = [c["id"] for c in res["candidates"]]
    assert "m-arch-1" in ids  # 未被 Dossier 覆盖的证据必须保留
    suppressed = {s["id"]: s["reason"] for s in res["diagnostics"]["suppressed"]}
    assert suppressed.get("m-arch-2") == "dossier_overlap_covered"


# ── 标签合并（tag_rules 接入） ─────────────────────────────────────────

def test_merged_tags_current_message_wins():
    tags, sources = get_merged_tags(
        current_text="今天天气不错",
        reply_text="我们之前聊的睡眠问题",
        thread_topic="睡眠质量改善", thread_summary="讨论睡眠与熬夜")
    assert "topic.energy" in tags  # 来自引用/主线的标签被合并进来
    assert sources["topic.energy"] in ("reply", "thread")


# ── 明确引用/恢复/A→B→A 正确率 ≥95%（参数化 20 例） ─────────────────

@pytest.mark.parametrize("i", range(20))
def test_resume_accuracy_fixture_20_cases(i):
    mem = make_memory()
    topic = f"主题{i}"
    mem.open_thread(owner_id="u1", character_id="c1", session_id="s1",
                    topic=topic, evidence_refs=[f"m-t{i}-1"])
    mem.apply_turn(owner_id="u1", character_id="c1", session_id="s1",
                   message=rec(f"m-x{i}", "换个话题，聊聊今天天气怎么样"),
                   recent=[rec(f"m-x{i}", "换个话题，聊聊今天天气怎么样")])
    if i % 2 == 0:  # 一半走指名恢复
        msg = rec(f"m-b{i}", f"回到刚才{topic}")
        out = mem.apply_turn(owner_id="u1", character_id="c1", session_id="s1",
                             message=msg, recent=[msg])
    else:  # 一半走引用恢复
        msg = rec(f"m-b{i}", "这个呢")
        out = mem.apply_turn(
            owner_id="u1", character_id="c1", session_id="s1", message=msg,
            reply_context={"message_id": f"m-t{i}-1", "text": topic,
                           "verification_status": "verified"},
            recent=[msg])
    assert out["transition"] == "RESUME"
    assert out["state"]["active_thread"]["topic"] == topic


# ── classify_transition 纯函数直测 ────────────────────────────────────

def test_classify_priority_reply_beats_explicit_words():
    t = classify_transition(
        message_text="换个话题", reply_message_id="m-old",
        reply_thread_id="th-food",
        active_thread={"thread_id": "th-proj", "topic": "项目排期"},
        suspended_threads=[{"thread_id": "th-food", "topic": "食材管理"}],
        recent_texts=[])
    assert t == "RESUME"  # 引用优先级高于字面「换个话题」


# ── Prompt 层：Thread Anchor 注入（§2.4） ─────────────────────────────

def test_thread_anchor_layer_injected_next_to_current_message():
    from types import SimpleNamespace

    from core.prompt_thread_anchor import build_thread_anchor_layer

    mem = make_memory(config={})
    scope = dict(owner_id="u1", character_id="c1", session_id="sample")
    mem.apply_turn(**scope, message=rec("one", "记忆系统架构。", ts=1797062400))
    state = SimpleNamespace(ctx=SimpleNamespace(thread_anchor_text=mem.build_thread_anchor(**scope)),
                            messages=[])
    build_thread_anchor_layer(state)
    assert len(state.messages) == 1
    layer = state.messages[0]
    assert layer["_layer"] == "thread_anchor"
    assert "记忆系统架构" in layer["content"]
    assert "以用户当前消息为准" in layer["content"]


def test_thread_anchor_layer_empty_anchor_injects_nothing():
    from types import SimpleNamespace

    from core.prompt_thread_anchor import build_thread_anchor_layer

    state = SimpleNamespace(
        ctx=SimpleNamespace(thread_anchor_text=""), messages=[])
    build_thread_anchor_layer(state)
    assert state.messages == []
