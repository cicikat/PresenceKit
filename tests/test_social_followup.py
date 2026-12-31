import json

import pytest

from core.social_delivery import PublicView, SilentDelivery
from core.social_disclosure import Rule, USES
from core.social_participation import Participation, Situation
from test_social_topics import ROOM, conversation


@pytest.mark.parametrize("branch", ["reply", "withdraw", "restrict", "private", "silent"])
def test_followup_material_and_target(conversation, branch):
    topics, add, now = conversation
    parent = add("first", "painter", "水彩用哪种纸？", mentions=("bot",))
    if branch == "private":
        topics.policy.authorize(ROOM, parent, Rule(frozenset({"read"}), ("painter",), 1800))
    add("other", "peer", "学校几号开学？", mentions=("friend",))
    current = add("next", "painter", "那油画呢？")
    role = Participation(topics)
    delivery = SilentDelivery(role, lambda: "reply_only")
    delivery.configure(ROOM, PublicView("speaker"), "continue")
    seen = []
    action = "silent" if branch == "silent" else "reply"
    handle = role.choose(ROOM, current, Situation("art", "friend", "quiet", "normal"), lambda _: action)
    if branch == "silent":
        assert not handle and not delivery.frames
        return

    def model(messages):
        seen.extend(json.loads(messages[1]["content"]))
        return {"text": "我会选上过底的画布。"}

    key = delivery.generate(handle, model)
    assert key
    assert [entry["text"] for entry in seen] == (
        ["那油画呢？"] if branch == "private" else ["水彩用哪种纸？", "那油画呢？"])
    if branch != "private":
        assert seen[0]["speaker"] == seen[1]["speaker"]
    if branch == "withdraw":
        add("first", "painter", "", withdrawn=True)
    if branch == "restrict":
        topics.policy.authorize(ROOM, parent, Rule(frozenset({"read"}), ("painter",), 1800))
    if branch in ("withdraw", "restrict"):
        assert not delivery.simulate(key) and not delivery.frames
    else:
        assert delivery.simulate(key) == "confirmed"
        assert delivery.frames == [(ROOM, "next", None, "我会选上过底的画布。")]
        assert not delivery.simulate(key)


def test_reread_partial_answer_before_deciding_and_generating(conversation):
    topics, add, _ = conversation
    current = add("ask", "painter", "画布和底料怎么选？", mentions=("bot",))
    role = Participation(topics)
    delivery = SilentDelivery(role, lambda: "reply_only")
    delivery.configure(ROOM, PublicView("speaker"), "mentions")
    state = Situation("art", "friend", "quiet", "normal")
    waiting = role.choose(ROOM, current, state, lambda _: "wait")
    answer = add("answer", "peer", "我通常用亚麻布。", reply_to="ask", read=False)
    add("unrelated", "other", "下周开学", topic="school")
    assert role.state(waiting) == "updated"
    topics.api.contact(ROOM, answer)

    def decide(data):
        assert [item["text"] for item in data["messages"]] == ["画布和底料怎么选？", "我通常用亚麻布。"]
        assert data["reply_index"] == 0
        assert data["messages"][0]["speaker"] != data["messages"][1]["speaker"]
        assert "painter" not in str(data["messages"])
        return "reply"

    def generate(messages):
        assert [item["text"] for item in json.loads(messages[1]["content"])] == ["画布和底料怎么选？", "我通常用亚麻布。"]
        pair = json.loads(messages[1]["content"])
        assert pair[0]["speaker"] != pair[1]["speaker"]
        assert "painter" not in messages[1]["content"]
        assert json.loads(messages[2]["content"])["reply_index"] == 0
        return {"text": "底料我用丙烯底料。"}

    ready = role.reconsider(waiting, state, decide)
    draft = delivery.generate(ready, generate)
    assert delivery.simulate(draft) == "confirmed"
    assert delivery.frames == [(ROOM, "ask", None, "底料我用丙烯底料。")]
