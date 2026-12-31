import json
import os
import random
from dataclasses import asdict

from core.social_delivery import PublicView, SilentDelivery
from core.social_participation import Participation, Situation
from test_social_topics import ROOM, conversation


def test_open_replay(conversation):
    topics, add, clock = conversation
    role = Participation(topics)
    delivery = SilentDelivery(role, lambda: "reply_only")
    delivery.configure(ROOM, PublicView("speaker", "喜欢手工和展览", "自然简短"), "join")
    prompts = [
        ("展览宣传单印了两版，哪版留白舒服？", "第一版和第二版我都发在私聊里了。", "bot"),
        ("有人知道周日几点开门吗？", "公告上写着周日上午十点。", "bot"),
        ("能帮我确认海报的尺寸和纸张吗？", "尺寸是 A3，纸张我记不清了。", "bot"),
        ("你昨天借的裁纸刀还在吗？", "我已经还到工具柜了。", "peer"),
        ("装帧课展示的时候我有点紧张，你们也会吗？", "", "bot"),
        ("大家周末想去看什么展？", "", "all"),
    ]
    random.Random(os.environ.get("SOCIAL_REPLAY_SEED", "social")).shuffle(prompts)
    answers = json.loads(os.environ.get("SOCIAL_REPLAY_ANSWERS", "[]"))
    cards, results = [], []
    for i, (question, answer, target) in enumerate(prompts):
        clock[0] += 70
        mid = f"question-{i}"
        seq = add(mid, "author", question, mentions=(target,), topic=mid)
        add(f"aside-{i}", "other", "HIDDEN_OTHER_TOPIC", topic="other")
        if answer:
            add(f"answer-{i}", "peer", answer, reply_to=mid, topic=mid)
        add(f"hidden-{i}", "other", "HIDDEN_UNREAD", read=False, topic="other")
        response = answers[i] if answers else {}

        def decide(data):
            cards.append(dict(index=i, messages=data["messages"], reply_index=data["reply_index"],
                              targets=data["targets"], situation=asdict(data["situation"])))
            return response.get("action", "silent")

        state = Situation("手工和展览", "同好", "随意", "正常")
        handle = role.choose(ROOM, seq, state, decide)
        assert len(cards) == i+1
        assert [m["text"] for m in cards[-1]["messages"]] == [t for t in (question, answer) if t]
        assert "HIDDEN" not in str(cards[-1])
        if not handle or role.state(handle) == "waiting":
            assert not delivery.frames or delivery.frames[-1][1] != mid
            results.append("wait" if handle else "quiet")
            role.cancel(handle)
            continue

        def model(messages):
            assert json.loads(messages[1]["content"]) == cards[-1]["messages"]
            return {"text": response["text"]} if response.get("text") else {}

        draft = delivery.generate(handle, model)
        if not draft:
            results.append("no_draft")
            continue
        assert delivery.simulate(draft) == "confirmed"
        assert delivery.frames[-1][:3] == (ROOM, mid, mid)
        assert not delivery.simulate(draft)
        results.append("confirmed")
    print(json.dumps(results if answers else cards, ensure_ascii=False))
