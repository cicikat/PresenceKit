import subprocess
import sys

import pytest

from core.social_history import History
from core.social_life import Clearance, Life
from core.social_topics import Topics
from test_social_topics import ROOM, conversation


async def curious(_):
    return {"mood": "curious", "interest": "more"}


async def test_selective_recall_and_revocation(conversation):
    topics, add, now = conversation
    history = History(topics)
    public = add("1", "friend", "RAW_INTRO")
    secret = add("2", "friend", "PRIVATE_SECRET")
    unseen = add("3", "friend", "unseen", read=False)
    topics.api.box.clear(topics.api.box.snapshot(ROOM))
    approvals = {public: Clearance("owner", "今天认识了新朋友", True)}
    life = Life(history, owner=lambda: "owner", clearance=lambda _, seq: approvals.get(seq))
    assert not await life.reflect(ROOM, unseen, pytest.fail, expires=400)
    assert history.record(ROOM, public, "heard", "初次介绍", expires=500)
    assert history.record(ROOM, secret, "heard", "私人倾诉", expires=500)
    for seq in (public, secret):
        assert await life.reflect(ROOM, seq, curious, expires=400)
        assert not await life.reflect(ROOM, seq, pytest.fail, expires=400)
    assert life.personal_state(ROOM) == ("curious", "more")
    assert not life.recall(ROOM, owner="friend")
    for diary in (False, True):
        event, = life.recall(ROOM, owner="owner", diary=diary)
        assert event.text == "今天认识了新朋友" and event.mode == "original"
    approvals.clear()
    assert not life.recall(ROOM, owner="owner")
    assert not topics.api.box.snapshot(ROOM).unread


async def test_summary_does_not_expose_original(sandbox):
    from test_social_digest import setup, point, ROOM as group
    from core.social_digest import Summaries
    api, attention = setup(1)
    async def model(messages):
        return [point([1])]
    summaries = Summaries(attention, model)
    key = await summaries.request(attention.menu()[0]["handle"])
    life = Life(History(Topics(attention.policy)), owner=lambda: "owner",
                clearance=lambda *_: Clearance("owner", "翻看了概述"))
    assert not await life.reflect(group, 1, pytest.fail, expires=500)
    assert summaries.show(key, lambda _: True)
    async def reflect(data):
        assert data == dict(mode="summary", kind=None, gist=None)
        return await curious(data)
    assert await life.reflect(group, 1, reflect, expires=500)
    assert life.recall(group, owner="owner")[0].mode == "summary"
    assert not life.recall(group, owner="owner", diary=True)
    assert api.box.evidence(group) == []


async def test_correction_and_restart(conversation, sandbox):
    topics, add, now = conversation
    history = History(topics)
    first = add("1", "a", "还没参加", topic="art")
    assert history.record(ROOM, first, "heard", "听说有聚会", expires=500)
    life = Life(history, owner=lambda: "owner", clearance=lambda *_: Clearance("owner", "听说有聚会", True))
    assert await life.reflect(ROOM, first, curious, expires=400)
    assert life.recall(ROOM, owner="owner")
    second = add("2", "a", "取消了", topic="art")
    assert history.record(ROOM, second, "heard", "活动取消", previous=first, correction=True, expires=500)

    async def revoke(_):
        add("2", "a", "", withdrawn=True)
        return await curious(None)
    assert not await life.reflect(ROOM, second, revoke, expires=400)
    assert not life.recall(ROOM, owner="owner")
    script = """
import sys
from pathlib import Path
import core.sandbox as sandbox
from core.social_inbox import Room, Inbox
from core.social_channels import Channels, Grant
from core.social_disclosure import Disclosure
from core.social_topics import Topics
from core.social_history import History
from core.social_life import Clearance, Life
sandbox._instance = sandbox.DataPaths(mode="test", test_session_id="restart")
sandbox._instance._base = Path(sys.argv[1])
room = Room("role", "qq", "bot", "studio")
api = Channels(Inbox("role", clock=lambda: 102))
api.configure(room, Grant(1, "members", 2000, frozenset(["text"]), "partial",
                          receipt=True, reply_kinds=frozenset(["text"])))
life = Life(History(Topics(Disclosure(api, lambda: "role"))), owner=lambda: "owner",
            clearance=lambda *_: Clearance("owner", "听说有聚会", True))
assert life.personal_state(room) == ("neutral", "normal")
assert not life.recall(room, owner="owner")
assert not life.recall(room, owner="owner", diary=True)
"""
    subprocess.run([sys.executable, "-c", script, str(sandbox._base)], timeout=30, check=True)


async def test_interest_only_breaks_priority_ties(conversation):
    from dataclasses import replace
    from core.social_attention import Attention
    from core.social_channels import Interaction
    from core.social_identity import Identities
    from core.social_inbox import TextEvent
    from core.social_disclosure import Rule, USES
    topics, add, now = conversation
    api = topics.api
    h = History(topics)
    life = Life(h, owner=lambda: "owner", clearance=lambda *_: None)
    first = add("x", "a", "看过的展览")
    assert h.record(ROOM, first, "heard", "有趣的展览", expires=500)
    assert await life.reflect(ROOM, first, curious, expires=500)
    other = replace(ROOM, place="books")
    api.configure(other, api.live(ROOM))
    def post(mid, mentions=()):
        seq = api.receive(Interaction(TextEvent(other, mid, "b", "other", mentions=mentions), "text", "members"))
        assert topics.policy.authorize(other, seq, Rule(USES, ("b",), 500))
    post("earlier")
    add("later", "a", "new", read=False)
    menu = Attention(Identities(api), topics.policy, life=life)
    assert menu.menu()[0]["group"] == ROOM.place
    post("direct", ("bot",))
    assert menu.menu()[0]["group"] == other.place
    assert not life.recall(ROOM, owner="owner")
