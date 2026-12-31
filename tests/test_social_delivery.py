from types import SimpleNamespace

import pytest

from core.social_delivery import PublicView, SilentDelivery
from core.social_participation import Participation, Situation
from test_social_topics import conversation, ROOM


def prepare(fixture, mode="mentions", mention=True):
    topics, add, now = fixture
    seq = add("msg", "owner", "你怎么看？", mentions=("bot",) if mention else (), topic="art")
    role = Participation(topics)
    outbound = ["reply_only"]
    delivery = SilentDelivery(role, lambda: outbound[0])
    private = SimpleNamespace(name="speaker", personality="private-marker", system_prompt="private-card")
    delivery.configure(ROOM, PublicView.for_character(private, ROOM.character), mode)
    key = role.choose(ROOM, seq, Situation("art", "friend", "quiet", "normal"), lambda _: "reply")
    return delivery, key, seq, outbound


@pytest.mark.parametrize("approved", [True, False])
def test_public_reply_and_name(conversation, approved):
    delivery, key, seq, _ = prepare(conversation)
    if approved:
        delivery.api.remember(ROOM, seq, "name", "friend")
    inputs = []

    def model(messages):
        inputs.extend(messages)
        return {"text": "我看法不同", "address": "friend" if approved else None}

    draft = delivery.generate(key, model)
    assert "private-" not in str(inputs)
    assert ("friend" in str(inputs)) == approved
    assert "你怎么看" not in inputs[0]["content"]
    assert delivery.simulate(draft) == "confirmed"
    assert delivery.frames == [(ROOM, "msg", "art", ("friend，" if approved else "")+"我看法不同")]
    assert delivery.simulate(draft) is None


@pytest.mark.parametrize("response", [None, {}, {"text": ""}, {"text": "[CQ:at,qq=all]"},
                                      {"text": "<tool_call>"}, {"text": "hi", "address": {"type": "at"}},
                                      {"text": "hi", "target": "other"}])
def test_silence_or_unsafe_output(conversation, response):
    delivery, key, _, _ = prepare(conversation)
    assert delivery.generate(key, lambda _: response) is None
    assert not delivery.frames


@pytest.mark.parametrize("change", ["timeout", "revoke", "role", "muted", "restart"])
def test_stale_drafts_never_send(conversation, change):
    topics, add, now = conversation
    delivery, key, _, mode = prepare(conversation)
    draft = delivery.generate(key, lambda _: {"text": "ok"})
    assert draft
    if change == "timeout":
        now[0] = 1800
    elif change == "revoke":
        add("msg", "owner", "", withdrawn=True)
    elif change == "role":
        delivery.policy.active_character = lambda: "beta"
    elif change == "muted":
        mode[0] = "muted"
    else:
        delivery = SilentDelivery(Participation(topics), lambda: "reply_only")
    assert not delivery.simulate(draft) and not delivery.frames


def test_partial_unknown_is_terminal(conversation):
    delivery, key, seq, _ = prepare(conversation, "continue")
    draft = delivery.generate(key, lambda _: {"text": "abcdef"})
    assert delivery.simulate(draft, segment_size=2, outcomes=("confirmed",)) == "unknown"
    assert delivery.history(ROOM, seq) == [(0, "candidate"), (1, "sent"), (1, "confirmed"),
                                           (2, "sent"), (2, "unknown")]
    assert len(delivery.frames) == 2 and delivery.simulate(draft) is None


@pytest.mark.parametrize("mode", ["observe", "mentions", "continue", "join"])
def test_join_requires_eligibility(conversation, mode):
    delivery, key, _, _ = prepare(conversation, mode, False)
    draft = delivery.generate(key, lambda _: {"text": "hi"})
    assert bool(draft) == (mode == "join")


def test_alias_revoked_elsewhere(conversation):
    topics, add, now = conversation
    source = add("earlier", "owner", "name", topic="else")
    delivery, key, seq, _ = prepare(conversation)
    assert delivery.api.remember(ROOM, source, "name", "nickname")
    draft = delivery.generate(key, lambda _: {"text": "nickname 你好"})
    assert draft
    add("earlier", "owner", "", withdrawn=True)
    assert delivery.simulate(draft) is None
    assert not delivery.frames


def test_authorized_reply_survives_thinking_time(conversation):
    delivery, key, seq, _ = prepare(conversation)
    conversation[2][0] += 130
    again = delivery.role.choose(ROOM, seq, Situation("art", "", "", ""), lambda _: "reply")
    text = "甲" * 501 + "\n👩‍🎨 @朋友 ＠all a@example.com"
    draft = delivery.generate(again, lambda _: {"text": text, "address": "两位"})
    assert delivery.simulate(draft) == "confirmed"
    assert delivery.frames == [(ROOM, "msg", "art", "两位，" + text)]
    assert not delivery.generate(key, lambda _: {"text": "old"})


def test_profile_changed_during_generation(conversation):
    delivery, key, _, _ = prepare(conversation)

    def model(messages):
        delivery.configure(ROOM, PublicView("other"), "join")
        return {"text": "obsolete"}

    assert delivery.generate(key, model) is None


@pytest.mark.parametrize("bad", ["\ud800", "［ＣＱ：at,qq=all］", " \t ", "a\x7fb"])
def test_unsafe_unicode_and_empty_body(conversation, bad):
    delivery, key, seq, _ = prepare(conversation)
    delivery.api.remember(ROOM, seq, "name", "friend")
    assert not delivery.generate(key, lambda _: {"address": "friend", "text": bad})


def test_end_scope_between_parts(conversation):
    delivery, key, seq, mode = prepare(conversation)
    draft = delivery.generate(key, lambda _: {"text": "123456"})

    class Receipts(list):
        def __getitem__(self, i):
            mode[0] = "muted"
            return super().__getitem__(i)

    assert delivery.simulate(draft, segment_size=2, outcomes=Receipts(["confirmed"])) == "failed"
    assert len(delivery.frames) == 1
    assert delivery.history(ROOM, seq)[-1] == (2, "failed")


async def test_bridge_replay_to_single_simulated_reply(sandbox, monkeypatch):
    import json
    from dataclasses import replace
    from core import qq_adapter
    from core.social_disclosure import Disclosure, Rule, USES
    from core.social_topics import Topics
    from test_social_qq import ROOM as group, setup, frame

    env, runtime = setup(mode="mentions")
    monkeypatch.setattr(qq_adapter, "_blacklist", [])
    monkeypatch.setattr(qq_adapter, "_message_callback", pytest.fail)
    api = runtime.channels
    # Synthetic grant in this sandbox only. The real QQ subscription stays receive-only.
    grant = api.live(group)
    assert not grant.reply_kinds
    api.configure(group, replace(grant, version=2, receipt=True, reply_kinds=frozenset({"group_text"})))
    await qq_adapter._handle_raw_message(json.dumps(frame(71, "[CQ:at,qq=11] hi")),
                                         social=runtime, connection=env.session)
    seq = await runtime.drain_one()
    policy = Disclosure(api, lambda: env.active)
    assert policy.authorize(group, seq, Rule(USES, ("22",), 500))
    assert api.contact(group, seq)
    role = Participation(Topics(policy))
    delivery = SilentDelivery(role, lambda: "reply_only")
    delivery.configure(group, PublicView("public", "calm", "brief"), "mentions")
    handle = role.choose(group, seq, Situation("", "", "", ""), lambda _: "reply")
    inputs = []
    key = delivery.generate(handle, lambda messages: inputs.extend(messages) or {"text": "ok"})
    assert "calm" in inputs[0]["content"] and "alias" not in inputs[0]["content"]
    assert delivery.simulate(key) == "confirmed"
    assert delivery.frames == [(group, "71", None, "ok")]


def test_unknown_not_replayed_after_process_restart(conversation, sandbox):
    import subprocess
    import sys

    delivery, key, seq, _ = prepare(conversation)
    draft = delivery.generate(key, lambda _: {"text": "ok"})
    assert delivery.simulate(draft, outcomes=()) == "unknown"
    script = """
import sys
from pathlib import Path
import core.sandbox as sandbox
from core.social_channels import Channels, Grant
from core.social_inbox import Inbox, Room
from core.social_delivery import SilentDelivery
from core.social_disclosure import Disclosure
from core.social_participation import Participation
from core.social_topics import Topics
sandbox._instance = sandbox.DataPaths(mode="test", test_session_id="restart")
sandbox._instance._base = Path(sys.argv[1])
room = Room("role", "qq", "bot", "studio")
api = Channels(Inbox("role", clock=lambda: 165))
api.configure(room, Grant(1, "members", 2000, frozenset(["text"]), "partial",
                          receipt=True, reply_kinds=frozenset(["text"])))
delivery = SilentDelivery(Participation(Topics(Disclosure(api, lambda: "role"))), lambda: "reply_only")
seq = int(sys.argv[2])
assert delivery.history(room, seq)[-1] == (1, 'unknown')
assert not delivery.simulate(sys.argv[3]) and not delivery.frames
assert not api.reserve(room, seq, "sent")
"""
    subprocess.run([sys.executable, "-c", script, str(sandbox._base), str(seq), draft],
                   timeout=30, check=True)


def test_cancel_releases_only_own_draft(conversation):
    delivery, key, seq, _ = prepare(conversation)
    draft = delivery.generate(key, lambda _: {"text": "ok"})
    assert draft and not delivery.generate(key, pytest.fail)
    delivery.cancel(draft)
    assert not delivery.simulate(draft)
    assert not delivery.api.targets and not delivery.policy.debug()["pending"]
    assert delivery.history(ROOM, seq) == [(0, "candidate")]


def test_edit_rejects_original_and_removes_log(conversation):
    topics, add, _ = conversation
    delivery, key, seq, _ = prepare(conversation)
    draft = delivery.generate(key, lambda _: {"text": "old"})
    assert delivery.history(ROOM, seq) == [(0, "candidate")]
    add("msg", "owner", "edited", revision=2, topic="art", mentions=("bot",))
    assert not delivery.simulate(draft) and not delivery.frames
    with delivery.box.transaction() as db:
        assert not db.execute("SELECT 1 FROM social_delivery WHERE seq=?", (seq,)).fetchone()


def test_explicit_failure_is_not_a_retry(conversation):
    delivery, key, seq, _ = prepare(conversation)
    draft = delivery.generate(key, lambda _: {"text": "abc"})
    assert delivery.simulate(draft, outcomes=("failed",), segment_size=1) == "failed"
    assert delivery.history(ROOM, seq)[-1] == (1, "failed")
    assert len(delivery.frames) == 1 and not delivery.simulate(draft)
    conversation[2][0] += 61
    again = delivery.role.choose(ROOM, seq, Situation("", "", "", ""), lambda _: "reply")
    assert not delivery.generate(again, pytest.fail)
