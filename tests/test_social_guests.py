import json
from types import SimpleNamespace

import pytest

from core import qq_admission, qq_adapter
from core.social_channels import Channels, Grant, Interaction, actor_key
from core.social_delivery import PublicView, SilentDelivery
from core.social_disclosure import Disclosure, Rule, USES
from core.social_guests import Guests
from core.social_inbox import Inbox, Room, TextEvent
from core.social_participation import Participation, Situation
from core.social_qq import QQInbox, Connection
from core.social_topics import Topics

GROUP = Room("alpha", "onebot", "11", "33")
VIEW = PublicView("public")
NOW = Situation("", "", "", "")


@pytest.fixture
def letters(sandbox, monkeypatch):
    cfg = {"scheduler": {"owner_id": "99"}, "qq": {"allow_other_users": True, "group_enabled": False}}
    monkeypatch.setattr(qq_admission, "get_config", lambda: cfg)
    monkeypatch.setattr(qq_adapter, "_self_id", "11")
    monkeypatch.setattr(qq_adapter, "_blacklist", [])
    owner = []
    async def callback(message):
        owner.append(message)

    monkeypatch.setattr(qq_adapter, "_message_callback", callback)
    now = [100]
    conn = Connection("onebot", "11", 1, frozenset({"private"}), True, True)
    api = Channels(Inbox("alpha", clock=lambda: now[0]))
    policy = Disclosure(api, lambda: "alpha")
    runtime = QQInbox(api, policy.active_character, lambda: conn)
    delivery = SilentDelivery(Participation(Topics(policy)), lambda: "reply_only")
    guests = runtime.guests = Guests(delivery, lambda: conn)

    async def send(**kw):
        raw = dict(post_type="message", message_type="private", sub_type="friend", self_id=11,
                   user_id=22, message_id=7, message="PRIVATE_MARKER", time=100)
        await qq_adapter._handle_raw_message(json.dumps({**raw, **kw}), social=runtime, connection=conn)

    return SimpleNamespace(send=send, api=api, policy=policy, guests=guests, owner=owner, now=now, cfg=cfg)


async def test_owner_does_not_share_guest_inbox(letters):
    g = letters.guests
    room = g.allow("22", "confirmed", 1, 500, VIEW, reply=True)
    await letters.send(user_id=99, sender={"user_id": 22})
    await letters.send(user_id=99, sub_type="group", group_id=33)
    await letters.send(user_id=99, message="owner")
    await letters.send(self_id=12)
    await letters.send(sub_type="group", group_id=33)
    await letters.send(sub_type="other")
    assert len(letters.owner) == 1 and letters.owner[0]["content"] == "owner"
    assert not g.listing(room)
    await letters.send()
    (seq, state, kind), = g.listing(room)
    assert state == "new" and kind == "confirmed"
    assert g.act(room, seq, "later") and not letters.api.box.evidence(room)
    assert not g.draft(room, seq, NOW, pytest.fail, pytest.fail)
    assert g.act(room, seq, "read") == "PRIVATE_MARKER"
    assert g.act(room, seq, "declined") and not g.listing(room)
    assert not g.delivery.frames


async def test_shared_name_without_private_leak(letters):
    g, api = letters.guests, letters.api
    room = g.allow("22", "confirmed", 1, 500, VIEW, reply=True)
    api.configure(GROUP, Grant(1, "members", 500, frozenset({"text"})))
    event = TextEvent(GROUP, "1", "22", "GROUP_RAW")
    seq = api.receive(Interaction(event, "text", "members"))
    letters.policy.authorize(GROUP, seq, Rule(USES, ("22",), 400))
    api.contact(GROUP, seq)
    assert api.remember(GROUP, seq, "name", "public-name", allow_in=room)
    assert api.remember(GROUP, seq, "impression", "allowed-project", allow_in=room)
    await letters.send()
    private = g.listing(room)[0][0]
    assert g.act(room, private, "read")
    inputs = []
    key = g.draft(room, private, NOW, lambda _: "clarify",
                  lambda m: inputs.extend(m) or {"address": "public-name", "text": "which?"})
    assert "allowed-project" in str(inputs) and "GROUP_RAW" not in str(inputs)
    assert "PRIVATE_MARKER" in str(inputs)
    assert g.simulate(key) == "confirmed"
    assert g.delivery.frames == [(room, "7", None, "public-name，which?")]
    assert not api.remember(room, private, "impression", "PRIVATE_MARKER", allow_in=GROUP)
    assert not api.visible(GROUP, actor_key(GROUP, "22"))
    assert not letters.owner


@pytest.mark.parametrize("change", ["recall", "expire", "disabled", "block", "blacklist"])
async def test_recheck_after_generation(letters, change, monkeypatch):
    g = letters.guests
    room = g.allow("22", "temporary", 1, 500, VIEW, reply=True, group="33")
    await letters.send(sub_type="group", group_id=44)
    assert not g.listing(room)
    await letters.send(sub_type="group", group_id=33)
    seq = g.listing(room)[0][0]
    g.act(room, seq, "read")
    key = g.draft(room, seq, NOW, lambda _: "reply", lambda _: {"text": "hello"})
    assert key
    if change == "recall":
        await letters.send(post_type="notice", notice_type="friend_recall")
    elif change == "expire":
        letters.now[0] += 121
    elif change == "disabled":
        letters.cfg["qq"]["allow_other_users"] = False
    elif change == "blacklist":
        monkeypatch.setattr(qq_adapter, "_blacklist", ["22"])
    else:
        g.act(room, seq, "block")
    assert not g.simulate(key) and not g.delivery.frames


async def test_linked_refusal_and_read_only(letters):
    g = letters.guests
    room = g.allow("22", "confirmed", 1, 500, VIEW)
    await letters.send()
    seq = g.listing(room)[0][0]
    assert g.act(room, seq, "read")
    assert not g.draft(room, seq, NOW, pytest.fail, pytest.fail)
    mail = actor_key(Room("alpha", "mail", "account", "thread"), "peer")
    letters.api.link([actor_key(room, "22"), mail], "manual")
    assert g.act(room, seq, "stop_contact")
    api = Channels(Inbox("alpha", clock=lambda: 110))
    assert not api.contact_allowed(mail)
    assert not api.contact_allowed(actor_key(GROUP, "22"))
    assert api.contact_allowed(actor_key(GROUP, "44"))


async def test_stranger_has_no_confirmed_name_or_proactive_path(letters):
    g = letters.guests
    room = g.allow("22", "stranger", 1, 500, VIEW, reply=True)
    await letters.send(sub_type="other")
    seq = g.listing(room)[0][0]
    assert not letters.owner and not g.delivery.frames
    assert g.act(room, seq, "read")
    assert not g.draft(room, seq, NOW, lambda _: "silent", pytest.fail)
    assert not g.delivery.frames
    assert not letters.api.live(room).initiate
    letters.cfg["qq"]["allow_other_users"] = False
    assert not g.listing(room)
