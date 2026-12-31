import json

import pytest

from core.autonomy.runner_cycle import social_idle_cycle
from core.social_attention import Attention
from core.social_channels import Channels, Grant, Interaction
from core.social_disclosure import Disclosure, Rule, USES
from core.social_identity import Identities
from core.social_inbox import Room, Inbox, TextEvent

G = Room("role", "onebot", "11", "friends")
H = Room("role", "onebot", "11", "book")


def build(now):
    api = Channels(Inbox("role", clock=lambda: now[0]))
    for room in [G, H]:
        api.configure(room, Grant(1, room.place, 10000, frozenset(["text"]), "partial"))
    return Attention(Identities(api, onebot_account="11"), Disclosure(api, lambda: "role"))


@pytest.fixture
def feed(sandbox, monkeypatch):
    from core.proactive import dnd
    monkeypatch.setattr(dnd, "_dnd_expire", {})
    monkeypatch.setattr("core.config_loader.get_config", lambda: {"scheduler": {"owner_id": "22"}})
    now = [100]
    return build(now), now


def add(feed, n, owner=False, mention=False, room=G, reply=False):
    event = TextEvent(room, str(n), "22" if owner else "33", f"SECRET-{n}",
                      mentions=("11",) if mention else (), name="HIDDEN")
    seq = feed.api.receive(Interaction(event, "text", room.place, replied_actor="11" if reply else None))
    feed.policy.authorize(room, seq, Rule(USES, (), 9999))
    return seq


@pytest.mark.parametrize("overlap", [True, False])
def test_snapshot_scope_overlaps(feed, overlap):
    inbox, now = feed
    for i in range(1, 102):
        add(inbox, i, owner=i > 99, mention=i == (101 if overlap else 99))
    choice, = inbox.menu()
    assert (choice["count"], choice["owner"], choice["mentions"]) == (101, 2, 1)
    assert "SECRET" not in str(choice) and "HIDDEN" not in str(choice)
    assert inbox.decide(choice["handle"], "clear_ordinary")
    assert inbox.box.snapshot(G).unread == (2 if overlap else 3)
    assert not inbox.box.evidence(G)
    choice, = inbox.menu()
    page = []
    assert inbox.decide(choice["handle"], "owner", limit=1, display=lambda items: page.extend(items) or True)
    assert [m["text"] for m in page] == ["SECRET-101"]
    assert inbox.box.evidence(G) == [("101", 1)]
    choice, = inbox.menu()
    add(inbox, 102, owner=True)
    inbox.decide(choice["handle"], "clear")
    assert inbox.box.snapshot(G).unread == 1 and inbox.menu()[0]["owner"] == 1


def test_presented_priority_defer_skip_and_restart(feed):
    inbox, now = feed
    add(inbox, 1, room=H)
    add(inbox, 2, owner=True)
    assert not social_idle_cycle("22", "role", inbox, pytest.fail, available=False)
    assert not social_idle_cycle("22", "role", inbox, lambda _: [], available=True)
    seen = []

    def present(msg):
        choices = json.loads(msg["content"])
        seen.extend(choices)
        return [choices[0]["handle"]]

    handle, = social_idle_cycle("22", "role", inbox, present, available=True, limit=1)
    assert seen[0]["group"] == "friends" and "SECRET" not in str(seen)
    inbox.decide(handle, "later", delay=10)
    inbox = build(now)
    assert [m["group"] for m in inbox.menu()] == ["book"]
    now[0] += 10
    handle, = social_idle_cycle("22", "role", inbox, present, available=True)
    inbox.decide(handle, "skip")
    assert [m["group"] for m in inbox.menu()] == ["book"]
    add(inbox, 3, reply=True)
    assert inbox.menu()[0]["replies"] == 1
    assert inbox.box.snapshot(G).unread == 2 and not inbox.box.evidence(G)


def test_direct_one_of_101_and_revisit(feed):
    inbox, _ = feed
    for i in range(101):
        add(inbox, i, owner=i >= 99, mention=i == 100)
    handle = inbox.menu()[0]["handle"]
    assert not inbox.decide(handle, "recent", chars=1, display=pytest.fail)
    assert inbox.decide(handle, "owner", limit=1, display=lambda page: page[0]["text"] == "SECRET-100")
    assert inbox.box.snapshot(G).unread == 100
    inbox.decide(inbox.menu()[0]["handle"], "clear")
    assert not inbox.menu()
    revisit = inbox.menu(browse=True, history=True)[0]
    assert revisit["count"] == 101
    assert inbox.decide(revisit["handle"], "mentions", display=lambda page: len(page) == 1)
    assert inbox.box.evidence(G) == [("100", 1)]
