import asyncio
import json
from dataclasses import replace
from time import perf_counter

import pytest

from core import message_queue, qq_adapter
from core.autonomy.runner_cycle import social_idle_cycle
from core.social_attention import Attention
from core.social_digest import Summaries
from core.social_disclosure import Disclosure, Rule, USES
from core.social_identity import Identities
from test_social_qq import ROOM, frame, setup


@pytest.mark.parametrize("choice", ["each", "summary", "owner", "later", "skip"])
async def test_multigroup_replay(sandbox, monkeypatch, choice):
    from core.proactive import dnd

    monkeypatch.setattr(dnd, "_dnd_expire", {})
    monkeypatch.setattr("core.config_loader.get_config", lambda: {"scheduler": {"owner_id": "22"}})
    monkeypatch.setattr(qq_adapter, "_blacklist", [])
    monkeypatch.setattr(qq_adapter, "_message_callback", pytest.fail)
    monkeypatch.setattr(message_queue, "_queues", {})
    monkeypatch.setattr(message_queue, "_tasks", {})
    delays = []

    async def private(message):
        delays.append(round((perf_counter() - message["start"]) * 1000, 3))

    monkeypatch.setattr(message_queue, "_handler", private)
    env, runtime = setup()
    api = runtime.channels
    clock = [100]
    api.box.clock = lambda: clock[0]
    attention = Attention(Identities(api, onebot_account="11"), Disclosure(api, lambda: "alpha"))
    rooms = [replace(ROOM, place=str(i)) for i in range(33, 36)]
    for room in rooms:
        runtime.configure(replace(runtime.subs[ROOM], room=room, version=2, summarize=True))
    model_chars, role_chars, shown = [], [], []
    started_batches = []
    presented = {}

    async def summarize(messages):
        started_batches.append(len(delays))
        model_chars.append(sum(len(m["content"]) for m in messages))
        ids = [m["id"] for m in json.loads(messages[1]["content"])]
        return [dict(title="画展", gist="商量周末看展", question="", ids=ids)]

    def display(items):
        role_chars.append(len(json.dumps(items, ensure_ascii=False)))
        shown.extend(items)
        return True

    def present(message):
        assert "MARK_" not in message["content"]
        menu = json.loads(message["content"])
        assert {m["group"] for m in menu} == {r.place for r in rooms}
        assert all(m["owner"] == 2 and m["count"] == 60 for m in menu)
        presented.update({m["handle"]: m for m in menu})
        return list(presented)

    summaries = Summaries(attention, summarize)
    for n in range(60):
        for room in rooms:
            raw = dict(frame(int(room.place)*100+n, f"周末看展 MARK_{room.place}_{n}"),
                       group_id=int(room.place), user_id=22 if n in (3, 51) else 44)
            await qq_adapter._handle_raw_message(json.dumps(raw), social=runtime, connection=env.session)
            seq = await runtime.drain_one()
            assert seq
            attention.policy.authorize(room, seq, Rule(USES, (), 9999))

    handles = social_idle_cycle("22", "alpha", attention, present, available=True)
    assert len(handles) == 3
    for handle in handles:
        room = next(r for r in rooms if r.place == presented[handle]["group"])
        owner_shown = presented[handle]["owner"]
        start = perf_counter()
        await message_queue.enqueue({"user_id": "22", "start": start})
        if choice == "each":
            for i in range(60):
                if i:
                    current, = [m for m in attention.menu(browse=True) if m["group"] == room.place]
                    handle = current["handle"]
                assert attention.decide(handle, "recent", limit=1, display=display)
                await asyncio.sleep(0)
        elif choice == "summary":
            key = await summaries.request(handle)
            assert summaries.show(key, display)
        else:
            assert attention.decide(handle, choice, delay=60, display=display)
        await message_queue._tasks["user_22"]
        originals = len(api.box.evidence(room))
        remaining = api.box.snapshot(room).unread
        assert originals == {"each": 60, "owner": 2}.get(choice, 0)
        assert remaining == {"each": 0, "summary": 0, "owner": 58}.get(choice, 60)
        print(json.dumps(dict(role=room.character, group=room.place, choice=choice,
                              owner_shown=owner_shown, deferred_s=60 if choice == "later" else 0,
                              model_batches=len(model_chars), model_chars=sum(model_chars),
                              role_batches=len(role_chars), role_chars=sum(role_chars),
                              originals=originals, unread=remaining, private_ms=delays[-1],
                              elapsed_ms=round((perf_counter()-start)*1000, 2))))
        model_chars.clear()
        role_chars.clear()
    assert len(delays) == 3
    if choice == "owner":
        assert {m["text"] for m in shown} == {f"周末看展 MARK_{r.place}_{n}" for r in rooms for n in (3, 51)}
    elif choice == "summary":
        assert started_batches == [1, 1, 2, 2, 3, 3]
        assert summaries.calls == 6 and "MARK_" not in str(shown)
    elif choice in ("later", "skip"):
        assert not attention.menu() and not shown
        clock[0] += 60
        assert len(attention.menu()) == (3 if choice == "later" else 0)
