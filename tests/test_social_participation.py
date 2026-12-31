import pytest
from core.social_participation import Participation, Situation
from test_social_topics import conversation

STATE = Situation("interested", "close", "casual", "normal")


@pytest.mark.parametrize("action", ["listen", "remember", "leave", "silent", "wait"])
def test_owner_mention_is_optional(conversation, action):
    topics, add, _ = conversation
    room = next(iter(topics.api.grants))
    seq = add("1", "owner", "绘画？", mentions=("bot",), read=False)
    role = Participation(topics)
    assert role.choose(room, seq, STATE, pytest.fail) is None
    topics.api.contact(room, seq)
    key = role.choose(room, seq, STATE, lambda _: action)
    assert not topics.api.targets
    assert bool(role.memory) == (action == "remember")
    if action == "wait":
        assert role.state(key) == "waiting"
        key = role.reconsider(key, STATE, lambda _: "reply")
        assert role.take(key).action == "reply"
        assert not role.take(key)
    else:
        assert not key and not role.pending


@pytest.mark.parametrize("answer", ["complete", "partial"])
def test_generation_interrupted_only_by_relevant_update(conversation, answer):
    topics, add, _ = conversation
    room = next(iter(topics.api.grants))
    seq = add("1", "owner", "怎么画？", mentions=("bot",), topic="paint")
    role = Participation(topics)
    key = role.choose(room, seq, STATE, lambda _: "reply")
    add("2", "peer", "school", topic="school", read=False)
    assert role.state(key) == "ready"
    later = add("3", "peer", "answer", reply_to="1", read=False)
    assert role.state(key) == "updated"
    assert topics.api.box.evidence(room) == [("1", 1)]
    topics.api.contact(room, later)
    state = Situation("interested", "close", "casual", "normal", answer)
    updated = role.reconsider(key, state, lambda c: "silent" if c["situation"].answer == "complete" else "join")
    assert not role.take(key)
    if answer == "complete":
        assert not updated
    else:
        assert role.take(updated).action == "join"
        followup = role.choose(room, later, STATE, lambda _: "join")
        assert role.take(followup).seq == later


def test_wait_reassessment_and_recall(conversation):
    topics, add, now = conversation
    room = next(iter(topics.api.grants))
    seq = add("1", "owner", "test")
    role = Participation(topics)
    key = role.choose(room, seq, STATE, lambda _: "wait")
    key = role.reconsider(key, STATE, lambda _: "wait")
    key = role.reconsider(key, STATE, lambda _: "wait")
    now[0] += 121
    assert role.state(key) == "waiting"
    assert role.take(role.reconsider(key, STATE, lambda _: "reply")).seq == seq
    key = role.choose(room, seq, STATE, lambda _: "decline")
    add("1", "owner", "", withdrawn=True)
    assert not role.take(key)
