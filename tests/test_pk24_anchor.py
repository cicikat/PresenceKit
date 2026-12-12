"""PK-24: invented examples only. Never persist provider or user transcripts."""
from types import SimpleNamespace

import pytest

from core.memory.session_working_memory import MessageRecord, SessionWorkingMemory, WorkingMemoryStore
from core.prompt_thread_anchor import build_thread_anchor_layer
from tests.test_fetch_context_lowinfo_gate import chars_tree, registry

SCOPE = dict(owner_id="tester", character_id="finch", session_id="reality:tester:finch")
STAMP = 1797062400
CASES = [
    ("goal", "哇，风筝计划太有意思啦！"),
    ("decisions", "邻桌说他们决定带风筝。"),
    ("commitments", "假如能飞，我会赶上风筝。"),
    ("commitments", "每次风筝断线我会难过很久。"),
    ("open_questions", "那只风筝是紫色的吗？"),
]


def memory():
    return SessionWorkingMemory(WorkingMemoryStore(), config={})


def receive(mem, text, key="m", ts=STAMP, scope=SCOPE):
    return mem.apply_turn(**scope, message=MessageRecord(key, text, ts))["state"]["active_thread"]


def layer(anchor, messages=None, current="继续"):
    state = SimpleNamespace(ctx=SimpleNamespace(thread_anchor_text=anchor, user_message=current),
                            messages=list(messages or []))
    build_thread_anchor_layer(state)
    return [m for m in state.messages if m["_layer"] == "thread_anchor"]


@pytest.mark.parametrize("field,text", CASES)
def test_no_pseudo_record(field, text):
    mem = memory()
    record = receive(mem, text)
    assert not record.get(field)
    assert field not in record
    assert not any(title in mem.build_thread_anchor(**SCOPE)
                   for title in ("目标：", "已确认决定：", "未完成问题：", "待办承诺："))


def test_sentence_boundary_and_unknown_date():
    mem = memory()
    receive(mem, "风筝是蓝色的。" + "风" * 300 + "。")
    anchor = mem.build_thread_anchor(**SCOPE)
    assert "风筝是蓝色的。" in anchor and "风风" not in anchor
    for stamp in (0, None, float("nan"), float("inf"), True):
        mem = memory()
        receive(mem, "旧的风筝没有日期。", ts=stamp)
        assert not mem.build_thread_anchor(**SCOPE)


def test_legacy_without_evidence_never_uses_last_active():
    mem = memory()
    mem.open_thread(**SCOPE, topic="旧话题", summary="无来源的旧句。")
    assert not mem.build_thread_anchor(**SCOPE)


def test_old_serialized_rows_are_not_a_source():
    assert not layer("目标：旧目标\n待办承诺：旧承诺")


def test_projection_measurement():
    mem = memory()
    for i, (_, text) in enumerate(CASES):
        receive(mem, text, f"fixture-{i}", STAMP + i)
    rows = layer(mem.build_thread_anchor(**SCOPE))
    from core.owner_chat.prompt_projection import project
    from core.turn_evidence import References
    for pk21 in (False, True):
        refs = References("tester", "finch")
        refs.pk21 = pk21
        projected = project(rows, refs)[0]
        for variant, data in (("common", rows), ("projected", projected)):
            size = sum(len(row["content"]) for row in data)
            assert 0 < size < (250 if variant == "common" else 188)
            print("pk21", pk21, variant, size, round(size / 1.7, 1))


@pytest.mark.parametrize("what", ["9_history", "mid_term", "6b_event_search", "6c_episodic"])
def test_normalized_coverage_and_own_text(what):
    mem = memory()
    receive(mem, "书架放在窗边。")
    anchor = mem.build_thread_anchor(**SCOPE)
    assert not layer(anchor, [dict(_layer=what, content="[2026-12-12] 书架 放在窗边！")])
    assert not layer(anchor, current="我说过书架放在窗边。")
    assert not mem.build_thread_anchor(**SCOPE, covered_ids={"m"})
    assert not layer(anchor, [dict(_layer="mid_term", content="另一个说法", _summary_rows=[("改写", ["m"])])])
    assert not layer(anchor, [dict(_layer="6b_event_search", content="改写",
                                   _typed_evidence=[{"ref": {"source_type": "event", "source_id": "m"}}])])


def test_provenance_and_whole_quotes_under_real_projection():
    from core.owner_chat.prompt_projection import project
    from core.turn_evidence import References

    mem = memory()
    for n in range(24):
        receive(mem, f"继续画蓝色风筝，第{n}轮。", f"source-{n}", STAMP+n)
    text = mem.build_thread_anchor(**SCOPE)
    assert text.count("用户消息") == 2 and "第22轮。" in text and "第23轮。" in text
    assert "第21轮" not in text and "日期不详" not in text
    for pk21 in (False, True):
        refs = References("tester", "finch")
        refs.pk21 = pk21
        result, _ = project(layer(text), refs)
        row, = result
        assert row["role"] == "user" and row["_provenance"]["trust"] == "untrusted_data"
        assert all(t in row["content"] for t in ("历史话题", "非当前任务", "2026-", "第22轮。", "第23轮。"))
        assert "source-" not in str(result) and "{" not in row["content"]


def test_side_turn_never_routes_legacy_task_fields_or_old_thread_seeds():
    mem = memory()
    receive(mem, "遇到长队我会有点烦。")
    state = mem.load_state(**SCOPE)
    state["active_thread"].update(goal="无根据的目标", commitments=["假设"], open_questions=["问句"])
    assert mem.save_state(state, expected_version=state["version"])
    msg = MessageRecord("other", "新买的蓝色马克杯到了。", STAMP+4)
    decision = mem.apply_turn(**SCOPE, message=msg)
    assert decision["transition"] == "SIDE_TURN"
    result = mem.recall(**SCOPE, message=msg, transition=decision["transition"])
    channels = result["diagnostics"]["channels"]
    assert "Q5_open_items" not in channels and not channels["Q3_thread"]["ids"]


def test_new_topic_does_not_reuse_old_unknown_or_cross_role_quotes():
    mem = memory()
    receive(mem, "想种白色的花。")
    assert not mem.build_thread_anchor(**{**SCOPE, "character_id": "jay"})
    assert not mem.build_thread_anchor(**{**SCOPE, "space_id": "studio"})
    receive(mem, "换个话题，今天吃什么？", "new", STAMP+8)
    text = mem.build_thread_anchor(**SCOPE)
    assert "今天吃什么" in text and "白色" not in text
    receive(mem, "话题结束。", "end", STAMP+9)
    assert not mem.build_thread_anchor(**SCOPE)


def test_independent_verified_reading_survives_anchor_off():
    ctx = SimpleNamespace(thread_anchor_text="", reading_continuation="待续话题（用户原话）：续读第六章。")
    state = SimpleNamespace(ctx=ctx, messages=[])
    build_thread_anchor_layer(state)
    only, = state.messages
    assert only["role"] == "user" and only["_layer"] == "12_turn_context"
    assert only["_provenance"]["mode"] == "commitment_dialogue" and "第六章" in only["content"]


@pytest.mark.asyncio
async def test_real_capture_to_context_prompt_and_withdrawal(sandbox, registry, monkeypatch):
    from unittest.mock import AsyncMock
    from core.memory.event_store import tombstone_event
    from core.memory.fixation_capture import capture_turn
    from core.memory.scope import MemoryScope
    from core.write_envelope import stamp_user_chat
    from tests.fixtures.public_assets import TEST_CHAR_ID
    from tests.test_fetch_context_lowinfo_gate import _make_pipeline, _write_active, _apply_base_stubs

    pipeline = _make_pipeline(TEST_CHAR_ID, registry)
    _write_active(sandbox, TEST_CHAR_ID)
    old = "上周排队我会心烦。"
    turn = capture_turn("u1", old, "听见了。", char_id=TEST_CHAR_ID,
                        envelope=stamp_user_chat(), require_evidence=True)
    _apply_base_stubs(monkeypatch)
    monkeypatch.setattr("core.memory.short_term.load_for_prompt", lambda *a, **kw: [])
    monkeypatch.setattr("core.memory.embedding.embed", AsyncMock(return_value=[[0.0]*1024]))

    async def prompt(question):
        ctx = await pipeline.context.fetch("u1", question, recall_policy="none")
        assert not ctx.get("working_memory_diag", {}).get("recall_error_type")
        rows = pipeline.build_prompt("u1", question, ctx, char_id=TEST_CHAR_ID)[0]
        return [m["content"] for m in rows if m["_layer"] == "thread_anchor"]

    assert not await prompt("今天新买的马克杯到了。")
    answer, = await prompt("继续讲排队。")
    assert old in answer and "非当前任务" in answer and "承诺" not in answer
    tombstone_event(MemoryScope.reality_scope("u1", TEST_CHAR_ID), f"{turn}:user")
    assert not await prompt("继续讲排队。")


def test_character_override_without_restarting_or_changing_other_roles():
    from core.feature_flag_scope import CONSUMER_WIRED, OVERRIDES_KEY
    assert {"session_working_memory", "session_working_memory_anchor"} <= CONSUMER_WIRED
    cfg = {"session_working_memory": {"anchor_enabled": False},
           OVERRIDES_KEY: {"finch": {"session_working_memory_anchor": True}}}
    mem = SessionWorkingMemory(WorkingMemoryStore(), config=cfg)
    other = dict(SCOPE, character_id="jay")
    receive(mem, "山上有棵树。")
    receive(mem, "海里有条鱼。", scope=other)
    assert "山上" in mem.build_thread_anchor(**SCOPE)
    assert not mem.build_thread_anchor(**other)
    cfg[OVERRIDES_KEY]["finch"]["session_working_memory"] = False
    cfg["session_working_memory"]["anchor_enabled"] = True
    assert not mem.build_thread_anchor(**SCOPE)
    assert "海里" in mem.build_thread_anchor(**other)
