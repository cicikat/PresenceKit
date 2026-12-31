import pytest

from core.social_channels import Channels, Grant, Interaction
from core.social_disclosure import Disclosure, Rule, USES
from core.social_inbox import Inbox, Room, TextEvent
from core.social_topics import Topics

ROOM = Room("role", "qq", "bot", "studio")


@pytest.fixture
def conversation(sandbox):
    now = [100]
    api = Channels(Inbox("role", clock=lambda: now[0]))
    api.configure(ROOM, Grant(1, "members", 2000, frozenset(["text"]), "partial",
                              receipt=True, reply_kinds=frozenset(["text"])))
    policy = Disclosure(api, lambda: "role")

    def add(mid, author, body, *, read=True, **kw):
        event = TextEvent(ROOM, mid, author, body, name="same", **kw)
        seq = api.receive(Interaction(event, "text", "members"))
        if seq:
            policy.authorize(ROOM, seq, Rule(USES, (author,), 1800))
            if read:
                api.contact(ROOM, seq)
        return seq

    return Topics(policy), add, now


def test_parallel_topics_and_followup(conversation):
    topics, add, now = conversation
    a = add("1", "a", "学校开学了吗？", mentions=("b",))
    b = add("2", "b", "下周", reply_to="1")
    c = add("3", "c", "水彩怎么画？", mentions=("bot",))
    d = add("4", "a", "那周一呢？", reply_to="2")
    e = add("5", "c", "那油画呢？")
    threads, turns = topics.snapshot(ROOM, lambda text: {"answered": text == "下周"})
    assert turns[c].thread == turns[e].thread != turns[d].thread
    assert turns[e].targets == ("bot",) and turns[d].targets == ("b",)
    assert threads[turns[a].thread].ids == [a, b, d]
    assert threads[turns[a].thread].unanswered == {d}
    assert len(threads[turns[a].thread].participants) == 2
    revision = topics.revision(ROOM, threads[turns[c].thread])
    add("6", "b", "another topic", reply_to="4", read=False)
    assert revision == topics.revision(ROOM, threads[turns[c].thread])
    add("7", "d", "answer", reply_to="5", read=False)
    assert revision != topics.revision(ROOM, threads[turns[c].thread])
    now[0] += 500
    f = add("8", "c", "那素描呢？")
    assert not topics.snapshot(ROOM)[1][f].targets


def test_missing_and_unauthorized_context(conversation):
    topics, add, _ = conversation
    add("1", "a", "private-1", mentions=("bot",))
    add("1", "a", "", withdrawn=True)
    b = add("2", "b", "你呢？", reply_to="1")
    c = add("3", "c", "bot 说过这话", forwarded_author="bot")
    d = add("4", "d", "有人提到 bot")
    add("5", "e", "private-2", read=False)
    denied = add("6", "e", "private-3")
    topics.policy.authorize(ROOM, denied, Rule(frozenset(), (), 200))
    seen = []

    def model(text):
        seen.append(text)
        return {"discussed": ["bot"]}

    _, turns = topics.snapshot(ROOM, model)
    assert turns[b].missing_parent and not turns[b].targets
    assert turns[c].forwarded_author == "bot" and not turns[c].targets
    assert turns[d].discussed == ("bot",) and not turns[d].targets
    assert "private" not in str(seen)
