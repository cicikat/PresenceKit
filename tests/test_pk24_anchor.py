"""PK-24: invented examples only. Never persist provider or user transcripts."""
from types import SimpleNamespace

import pytest

from core.memory.session_working_memory import MessageRecord, SessionWorkingMemory, WorkingMemoryStore
from core.prompt_thread_anchor import build_thread_anchor_layer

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
            print("pk21", pk21, variant, size, round(size / 1.7, 1))
