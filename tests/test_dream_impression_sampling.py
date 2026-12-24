"""D3: close real synthetic dreams and inspect the two model boundaries."""
import asyncio
import json
import time
from unittest.mock import AsyncMock

import pytest

from core.dream import closeout, dream_log, dream_pipeline, dream_state, impression_store
from core.dream.impression_loader import load_impression_text
from tests.fixtures.public_assets import TEST_CHAR_ID as CID

UID = "station-owner"


@pytest.mark.asyncio
@pytest.mark.parametrize("rounds,size", [(1, 0), (1, 6000), (12, 300)])
async def test_close_keeps_dialogue_evidence(sandbox, monkeypatch, rounds, size):
    """Long replies must not lose the last exchange or reverse its speakers."""
    did = "station_test"
    monkeypatch.setattr("core.config_loader.get_config", lambda: {"scheduler": {"owner_id": UID}})
    monkeypatch.setattr("core.dream.invariants.observe", AsyncMock(return_value=True))
    monkeypatch.setattr("core.dream.postcard.generate_postcard", AsyncMock(return_value=True))
    dream_state.write_state(UID, {"status": "DREAM_ACTIVE", "dream_mode": "sandbox",
                                 "dream_id": did, "char_id": CID, "frozen_world": "station"})
    for i in range(rounds):
        question = ("车站开门" if i == 0 else "") + ("钟楼报时" if i == rounds // 2 else "")
        answer = "我把蓝色车票给你" if i == rounds - 1 else "请等一等"
        dream_log.append_turn(UID, did, "user", question + "风" * size + "下一班呢", char_id=CID)
        dream_log.append_turn(UID, did, "assistant", "雪" * size + answer, char_id=CID)

    requests = []

    async def chat(*, messages, char_id, **kwargs):
        sample = messages[1]["content"]
        requests.append((char_id, sample))
        if "vivid_lines" not in messages[0]["content"]:
            return json.dumps({"summary": "依依不舍"})
        if "我把蓝色车票给你" not in sample:
            return json.dumps({"impression_text": ""})
        return json.dumps({"plot": "车站告别", "impression_text": "我好像在梦里听见银铃",
                           "vivid_lines": [{"role": "user", "text": "我把蓝色车票给你"},
                                           {"role": "assistant", "text": "我把蓝色车票给你"}]})

    monkeypatch.setattr("core.llm_client.chat", chat)
    tasks = []
    spawn = asyncio.create_task
    with monkeypatch.context() as m:
        m.setattr(asyncio, "create_task", lambda coro: tasks.append(spawn(coro)))
        start = time.perf_counter()
        assert (await dream_pipeline.force_exit_dream(UID))["exited"]
        elapsed = time.perf_counter() - start
    await asyncio.gather(*tasks)
    assert not await closeout.recover_pending()
    print(rounds, size, [len(s) for _, s in requests], elapsed * 1000)
    assert len(requests) == 2
    for (cid, sample), budget in zip(requests, (2000, 1500)):
        assert cid == CID and len(sample) <= budget + len("梦境对话：\n")
        assert all(word in sample for word in ("车站开门", "钟楼报时", "下一班呢", "我把蓝色车票给你"))
        assert ("省略" in sample) == bool(size)

    now = time.time()
    impression_store.append_impression(UID, {"dream_id": "key", "plot": "车站告别，交付钥匙",
                                            "weight": .3, "ts": now, "decay_after": now + 86400}, char_id=CID)

    def recall(query):
        return load_impression_text(UID, char_id=CID, forced_rounds_left=0, user_text=query)

    text = recall("车站的蓝色车票")
    assert "角色原话" in text and "用户原话" not in text and "钥匙" not in text
    assert "蓝色车票" in recall("银铃")
    assert not recall("我好像在梦里看见什么")
    assert not recall("午餐吃什么")
    assert not impression_store.get_active_impressions(UID, now=now + 20 * 86400, char_id=CID)


@pytest.mark.asyncio
@pytest.mark.parametrize("injected", [False, True])
async def test_commit_uses_frozen_prompt_not_late_distillation(sandbox, monkeypatch, injected):
    """Neither a late impression nor a later role switch may change turn provenance."""
    from starlette.background import BackgroundTasks
    from core.memory.scope import MemoryScope
    from core.post_process import memory_outbox, slow_queue
    from core.turn_sink import record_assistant_turn, TurnSource
    from core.write_envelope import stamp_user_chat
    from tests.test_tool_loop import _make_pipeline

    monkeypatch.setattr(slow_queue, "_queue", asyncio.Queue())
    monkeypatch.setattr("core.config_loader.get_config", lambda: {"scheduler": {"owner_id": UID}})
    dream_state.write_state(UID, {"status": "REALITY_CHAT", "char_id": CID,
                                 "last_dream_id": "recent", "forced_impression_rounds_left": 3})
    if not injected:
        now = time.time()
        impression_store.append_impression(UID, {"dream_id": "recent", "plot": "车站",
                                                "ts": now, "weight": .4, "decay_after": now + 86400},
                                           char_id=CID)
    tasks = BackgroundTasks()
    await record_assistant_turn(
        uid=UID, source=TurnSource.USER_CHAT, assistant_text="车站", user_text="你好",
        effects=_make_pipeline().effects, envelope=stamp_user_chat(), fanout=[],
        frozen_scope=MemoryScope.reality_scope(UID, CID), background_tasks=tasks,
        dream_injected=injected, forced_dream_id="recent",
    )
    assert dream_state.read_state(UID)["forced_impression_rounds_left"] == 2
    dream_state.write_state(UID, {"status": "REALITY_CHAT", "char_id": "other",
                                 "last_dream_id": "next", "forced_impression_rounds_left": 3})
    await tasks()
    assert dream_state.read_state(UID)["forced_impression_rounds_left"] == 3
    assert bool(memory_outbox.claim()["payload"].get("dream_echo")) is injected
