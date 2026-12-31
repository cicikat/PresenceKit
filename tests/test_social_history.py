from dataclasses import replace

import pytest

from core.social_channels import Interaction, actor_key
from core.social_delivery import PublicView, SilentDelivery
from core.social_disclosure import Rule, USES
from core.social_history import History
from core.social_inbox import TextEvent
from core.social_participation import Participation, Situation
from test_social_topics import conversation, ROOM


def test_culture_and_member_change(conversation):
    topics, add, now = conversation
    api = topics.api
    other = replace(ROOM, place="family")
    api.configure(other, api.live(ROOM))
    blocked = set()
    history = History(topics, allows=lambda r, a, k: a not in blocked)
    artist = actor_key(ROOM, "artist")
    first = add("1", "artist", "这里叫我A吧")
    second = api.receive(Interaction(TextEvent(other, "1", "artist", "这里叫我B吧"), "text", "members"))
    topics.policy.authorize(other, second, Rule(USES, ("artist",), 500))
    api.contact(other, second)
    assert not history.record(ROOM, first, "name", "A", expires=400)
    assert history.record(ROOM, first, "name", "A", explicit=True, expires=400)
    assert history.record(other, second, "name", "B", explicit=True, expires=400)
    assert history.name(ROOM, artist) == "A" and history.name(other, artist) == "B"
    blocked.add(artist)
    assert not history.name(ROOM, artist)
    blocked.clear()
    api.configure(ROOM, replace(api.live(ROOM), version=2, audience="new"))
    assert not history.review(ROOM)
    assert history.name(other, artist) == "B"


@pytest.mark.parametrize("outcome", ["confirmed", "failed", "unknown"])
def test_heard_invited_and_accepted(conversation, outcome):
    topics, add, now = conversation
    history = History(topics)
    heard = add("1", "a", "我们准备周末玩", topic="games")
    invite = add("2", "b", "要来吗", topic="games", mentions=("bot",))
    follow = add("3", "b", "几点到", topic="games", mentions=("bot",))
    assert history.record(ROOM, heard, "heard", "周末计划", expires=400)
    assert not history.record(ROOM, heard, "invited", "邀请", expires=400)
    assert history.record(ROOM, invite, "invited", "邀请", participants=[heard], expires=400)
    assert not history.record(ROOM, follow, "accepted", "参加", previous=invite, accepted=True, expires=400)
    role = Participation(topics)
    delivery = SilentDelivery(role, lambda: "reply_only")
    delivery.configure(ROOM, PublicView("role"), "mentions")
    handle = role.choose(ROOM, follow, Situation("", "", "", ""), lambda _: "reply")
    key = delivery.generate(handle, lambda _: {"text": "我会去"})
    assert delivery.simulate(key, outcomes=(outcome,)) == outcome
    assert not history.record(ROOM, follow, "accepted", "参加", previous=invite, expires=400)
    assert history.record(ROOM, follow, "accepted", "参加", previous=invite,
                          accepted=True, expires=400) == (outcome == "confirmed")
    scenes = history.review(ROOM)
    assert not scenes[-1].participated
    assert len(scenes[-2].participants) == 2
    assert [s.kind for s in scenes if s.participated] == (["accepted"] if outcome == "confirmed" else [])
    add("2", "b", "", withdrawn=True)
    assert [s.kind for s in history.review(ROOM)] == ["heard"]


def test_archive_survives_only_natural_expiry(conversation):
    topics, add, now = conversation
    topics.api.box.ttl = 30
    history = History(topics)
    first = add("1", "a", "不可恢复原话")
    assert history.record(ROOM, first, "heard", "仅限当前群", expires=500)
    assert not history.archive(ROOM, first, "不可恢复原话")
    assert history.archive(ROOM, first, "讨论过活动")
    now[0] += 31
    scene, = history.review(ROOM)
    assert scene.archived and scene.gist == "讨论过活动" and not history.review(ROOM, public=True)
    assert not topics.api.box.read(topics.api.box.snapshot(ROOM), first)
    add("1", "a", "", withdrawn=True)
    assert not history.review(ROOM)


def test_correction_and_reauthorization(conversation):
    topics, add, now = conversation
    h = History(topics)
    x = add("1", "a", "周六", topic="weekend")
    y = add("2", "a", "改周日", topic="weekend")
    assert h.record(ROOM, x, "heard", "周六", expires=400)
    assert h.record(ROOM, y, "heard", "周日", previous=x, correction=True, expires=400)
    assert [s.gist for s in h.review(ROOM)] == ["周日"]
    assert topics.policy.authorize(ROOM, y, Rule(USES, ("a",), 500))
    assert not h.review(ROOM)


def test_name_revoked_before_sending(conversation):
    topics, add, now = conversation
    allowed = [True]
    history = History(topics, allows=lambda *_: allowed[0])
    name = add("name", "artist", "可以叫我小星", topic="names")
    assert history.record(ROOM, name, "name", "小星", explicit=True, expires=400)
    seq = add("question", "artist", "你好", topic="art", mentions=("bot",))
    role = Participation(topics)
    delivery = SilentDelivery(role, lambda: "reply_only", history=history)
    delivery.configure(ROOM, PublicView("role"), "mentions")
    key = role.choose(ROOM, seq, Situation("", "", "", ""), lambda _: "reply")
    draft = delivery.generate(key, lambda _: {"text": "你好", "address": "小星"})
    assert draft
    allowed[0] = False
    assert not delivery.simulate(draft) and not delivery.frames
