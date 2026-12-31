import asyncio

import pytest

from core.social_channels import actor_key
from core.social_disclosure import Rule, USES
from core.social_relations import Relations
from test_social_topics import conversation, ROOM


def model(note, form="observed", **changes):
    async def infer(messages):
        assert "text" in messages[1]["content"]
        return {"note": note, "form": form, "changes": changes}
    return infer


async def test_help_breach_apology_and_rebuild(conversation):
    topics, add, now = conversation
    api = topics.api
    rel = Relations(topics.policy, boundaries=lambda *_: {"joking": -1, "device": 1})
    actor = actor_key(ROOM, "a")
    for i in range(8):
        add(str(i), "a", "刷屏")
    assert rel.rebuild(ROOM, actor) == ((), {})
    help_id = add("help", "a", "帮你修好啦")
    good = model("帮忙", liking=1, respect=1)
    assert await rel.extract(ROOM, help_id, good)
    assert not await rel.extract(ROOM, help_id, pytest.fail)
    breach = add("breach", "a", "发给他们了")
    assert await rel.extract(ROOM, breach, model("泄露隐私", trust=-1, caution=1))
    sorry = add("sorry", "a", "对不起")
    assert await rel.extract(ROOM, sorry, model("道歉", "statement", conflict=-1))
    facts, values = rel.rebuild(ROOM, actor)
    assert len(facts) == 3 and values["liking"] == 1 and values["trust"] == -1
    assert values["joking"] == -1 and "device" not in values
    kept = add("kept", "a", "我先征求许可")
    assert await rel.extract(ROOM, kept, model("改正", trust=1))
    assert rel.rebuild(ROOM, actor)[1]["trust"] == 0
    assert rel.forget(ROOM, kept)
    assert not await rel.extract(ROOM, kept, pytest.fail)
    assert Relations(topics.policy).rebuild(ROOM, actor)[1]["trust"] == -1
    add("breach", "a", "", withdrawn=True)
    assert "trust" not in rel.rebuild(ROOM, actor)[1]
    now[0] = 1801
    assert rel.rebuild(ROOM, actor) == ((), {})


async def test_report_correction_and_uncertain_directions(conversation):
    topics, add, now = conversation
    rel = Relations(topics.policy)
    actor = actor_key(ROOM, "a")
    subject = add("a", "a", "早")
    other = add("b", "b", "听说她要退学")
    assert await rel.extract(ROOM, other, model("退学", "statement", trust=-1), subject=subject)
    facts, axes = rel.rebuild(ROOM, actor)
    assert facts[0].form == "report" and facts[0].uncertain and not axes
    denial = add("3", "a", "没有这回事")
    assert await rel.extract(ROOM, denial, model("继续读书", "correction"), replaces=other)
    for direction in ["inferred_back", "between"]:
        seq = add(direction, "a", "我觉得还不错")
        assert await rel.extract(ROOM, seq, model("印象", liking=1), direction=direction,
                                 other=other if direction == "between" else None)
    facts, axes = rel.rebuild(ROOM, actor)
    assert [f.note for f in facts] == ["继续读书", "印象", "印象"]
    assert facts[0].replaces == other and all(f.uncertain for f in facts[1:]) and not axes
    assert facts[-1].other == actor_key(ROOM, "b")
    rel.forget(ROOM, denial)
    assert "退学" not in [f.note for f in rel.rebuild(ROOM, actor)[0]]


async def test_unseen_and_concurrent_revoke(conversation):
    topics, add, now = conversation
    rel = Relations(topics.policy)
    from dataclasses import replace
    topics.api.configure(ROOM, replace(topics.api.live(ROOM), version=2, summarize=True))
    seq = add("x", "a", "私事", read=False)
    rel.box.clear(rel.box.snapshot(ROOM))
    assert not await rel.extract(ROOM, seq, pytest.fail)
    assert topics.api.summary_input(ROOM, [seq]) == ["私事"]
    topics.api.contact(ROOM, seq, "summary")
    assert not await rel.extract(ROOM, seq, pytest.fail)
    topics.api.contact(ROOM, seq)
    entered, finish = asyncio.Event(), asyncio.Event()

    async def paused(messages):
        entered.set()
        await finish.wait()
        return dict(form="statement", note="old")

    task = asyncio.create_task(rel.extract(ROOM, seq, paused))
    await asyncio.wait_for(entered.wait(), 3)
    assert not await rel.extract(ROOM, seq, pytest.fail)
    topics.policy.authorize(ROOM, seq, Rule(USES, ("a",), 1400))
    finish.set()
    assert not await task
    assert not rel.rebuild(ROOM, actor_key(ROOM, "a"))[0]


async def test_memory_intent_and_same_text_repetition(conversation):
    from core.social_participation import Participation, Situation
    topics, add, now = conversation
    rel = Relations(topics.policy)
    role = Participation(topics, relations=rel)
    situation = Situation("", "", "", "")
    first = add("one", "a", "帮忙")
    assert not await role.remember_impression(ROOM, first, pytest.fail)
    role.choose(ROOM, first, situation, lambda _: "remember")
    assert await role.remember_impression(ROOM, first, model("帮忙", respect=1))
    assert not await role.remember_impression(ROOM, first, pytest.fail)
    second = add("two", "a", "帮忙")
    inputs = []
    role.choose(ROOM, second, situation, lambda data: inputs.append(data) or "remember")
    assert inputs[0]["relationship_axes"] == {"respect": 1}
    assert await role.remember_impression(ROOM, second, model("再次提起", form="report", respect=1))
    assert len(rel.rebuild(ROOM, actor_key(ROOM, "a"))[0]) == 2
    assert rel.rebuild(ROOM, actor_key(ROOM, "a"))[1] == {"respect": 1}
    assert not role.pending
