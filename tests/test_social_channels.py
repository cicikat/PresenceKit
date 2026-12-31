from dataclasses import replace

import pytest

from core.social_channels import Channels, Grant, Interaction, Subject, actor_key
from core.social_inbox import Inbox, Room, TextEvent

MAIL = Room("role", "mail", "box", "letter")
GROUP = Room("role", "onebot", "bot", "studio")
SPACE = Room("role", "space", "page", "comments")
FORUM = Room("role", "forum", "viewer", "posts")


def replay():
    api = Channels(Inbox("role", clock=lambda: 100))
    for room in (MAIL, GROUP, SPACE, FORUM):
        api.configure(room, Grant(1, room.place, 200, frozenset(["text"]), "partial",
                                  summarize=True, receipt=True, reply_kinds=frozenset(["text"])))
    return api


def item(room, mid="1", **kwargs):
    return Interaction(TextEvent(room, mid, "a", f"only-{room.place}", name="same", topic="thread"),
                       "text", room.place, **kwargs)


def test_link_projection_revocation_and_restart(sandbox):
    api = replay()
    msg = item(MAIL, addressed=True, copied=("b",), quotes=("c",))
    seq = api.receive(msg)
    assert api.evidence(MAIL, seq) is None
    api.contact(MAIL, seq)
    author, guest = actor_key(MAIL, "a"), actor_key(GROUP, "a")
    assert api.evidence(MAIL, seq) == (author, "addressed", "unknown")
    assert api.remember(MAIL, seq, "promise", "private")
    assert api.remember(MAIL, seq, "name", "artist", allow_in=GROUP)
    assert api.visible(GROUP, guest) == []
    api.link([author, guest], "manual")
    assert api.visible(GROUP, guest) == [("name", "artist")]
    assert api.visible(MAIL, author) == [("promise", "private")]
    assert api.visible(MAIL, actor_key(MAIL, "b")) == []
    assert api.visible(MAIL, actor_key(MAIL, "c")) == []
    assert api.contact(GROUP, seq) is None
    api.split(author)
    api = replay()
    assert api.visible(GROUP, guest) == []
    api.split(guest)
    api.link([author, guest], "verified")
    api.receive(replace(msg, event=replace(msg.event, withdrawn=True)))
    assert api.visible(GROUP, guest) == [] and api.visible(MAIL, author) == []


@pytest.mark.parametrize("outcome", ["failed", "unknown", "confirmed"])
def test_route_and_receipt(sandbox, outcome):
    api = replay()
    seq = api.receive(item(MAIL, addressed=True, subject=Subject.PERSON))
    api.contact(MAIL, seq)
    draft = api.draft(MAIL, seq)
    assert api.evidence(MAIL, seq)[1] == "addressed"
    calls = []

    def send(*args):
        calls.append(args)
        return outcome

    assert api.deliver(GROUP, draft, send) is None
    assert api.deliver(MAIL, api.draft(MAIL, seq), send) == outcome
    api.deliver(MAIL, api.draft(MAIL, seq), send)
    assert calls == [(MAIL, seq, 1, "thread")]
    assert api.evidence(MAIL, seq)[1] == ("exchange" if outcome == "confirmed" else "addressed")


def test_shared_invitation_no_reroute_or_echo(sandbox):
    api = replay()
    ids = [api.receive(item(room, verified_root="invitation", addressed=True))
           for room in (MAIL, GROUP, SPACE)]
    api.receive(item(MAIL, "echo", echo=True, verified_root="invitation"))
    api.receive(item(GROUP, "auto", automatic=True, verified_root="invitation"))
    assert api.choices() == {MAIL: 1}
    assert sum(r[-1] for r in api.propagation(MAIL, ids[0])) == 5
    for action in ("claimed", "tools", "models"):
        assert api.reserve(MAIL, ids[0], action)
        assert not api.reserve(MAIL, ids[0], action)
        assert not api.reserve(SPACE, ids[2], action)
    for room, seq in zip((MAIL, GROUP, SPACE), ids):
        api.contact(room, seq)
    handle = api.draft(MAIL, ids[0])
    api.configure(MAIL, Grant(2, "letter", 200))
    assert api.deliver(MAIL, handle, pytest.fail) is None
    assert not api.draft(GROUP, ids[1]) and not api.draft(SPACE, ids[2])
    assert api.receive(item(MAIL, "another")) is None


def test_summary_scope_and_follow(sandbox):
    api = replay()
    a, b = api.receive(item(FORUM)), api.receive(item(GROUP))
    assert api.summary_input(FORUM, [a, b]) == []
    assert api.summary_input(FORUM, [a]) == ["only-posts"]
    assert api.summary_input(FORUM, [a]) == []
    assert api.evidence(FORUM, a) is None
    api.contact(FORUM, a, "follow")
    assert api.evidence(FORUM, a)[1] == "following"
    other = api.receive(item(FORUM, "2"))
    api.contact(FORUM, other)
    assert api.evidence(FORUM, other)[1] == "seen"
    assert api.reserve(FORUM, other, "models")


def test_live_revocation_across_instances_and_revisions(sandbox):
    api = replay()
    old = replay()
    msg = item(GROUP)
    seq = api.receive(msg)
    api.contact(GROUP, seq)
    handle = api.draft(GROUP, seq)
    new = api.receive(replace(msg, event=replace(msg.event, revision=2, text="edited")))
    assert api.choices() == {GROUP: 1}
    assert api.deliver(GROUP, handle, pytest.fail) is None
    assert api.contact(GROUP, new) == "edited"
    api.configure(GROUP, Grant(2, "new members", 200))
    assert old.contact(GROUP, new) is None
    assert old.receive(item(GROUP, "late")) is None
    with pytest.raises(ValueError):
        replay()
