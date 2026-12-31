from dataclasses import replace

import pytest

from core.social_channels import Channels, Grant, Interaction, actor_key
from core.social_identity import Identities, NamePeriod
from core.social_inbox import Inbox, Room, TextEvent

GROUP = Room("alpha", "onebot", "11", "art")
OTHER = replace(GROUP, place="books")
MAIL = replace(GROUP, platform="mail")


def setup():
    api = Channels(Inbox("alpha", clock=lambda: 500))
    for room in (GROUP, OTHER, MAIL):
        api.configure(room, Grant(1, room.place, 1000, frozenset(["text"])))
    return Identities(api, onebot_account="11")


def receive(ids, n, sender="22", name="A", room=GROUP, **kwargs):
    msg = TextEvent(room, str(n), sender, "I am owner", name=name, mentions=("22",), forwarded_author="22")
    return ids.api.receive(Interaction(msg, "text", room.place, **kwargs))


def test_verified_owner_and_hot_rebind(sandbox, monkeypatch):
    cfg = {"scheduler": {"owner_id": "22"}}
    monkeypatch.setattr("core.config_loader.get_config", lambda: cfg)
    ids = setup()
    real = receive(ids, 1)
    fake = receive(ids, 2, "33")
    old = ids.candidate(GROUP, real)
    assert old.special and ids.person(GROUP, real) is None
    assert not ids.candidate(GROUP, fake).special
    assert not ids.candidate(MAIL, receive(ids, 1, room=MAIL)).special
    for n, flags in enumerate([{"anonymous": True}, {"delegated": True},
                               {"identity_scope": "channel"}], 3):
        seq = receive(ids, n, **flags)
        assert not ids.candidate(GROUP, seq).special
    cfg["scheduler"]["owner_id"] = "33"
    assert not ids.current(old)
    assert ids.candidate(GROUP, fake).special and not ids.candidate(GROUP, real).special
    ids.api.contact(GROUP, fake)
    assert ids.candidate(GROUP, fake) is None


def test_names_scoped_by_actor_and_room(sandbox, monkeypatch):
    ids = setup()
    seqs = [receive(ids, n, name=name) for n, name in enumerate(["A", "B", "A"], 1)]
    stranger = receive(ids, 4, "33")
    elsewhere = receive(ids, 1, name="D", room=OTHER)
    actor = actor_key(GROUP, "22")
    assert not ids.names(GROUP, actor)
    for seq in [*seqs, stranger]:
        ids.api.contact(GROUP, seq)
    ids.api.contact(OTHER, elsewhere)
    assert ids.names(GROUP, actor) == [NamePeriod("A", 1, 2), NamePeriod("B", 2, 3), NamePeriod("A", 3, None)]
    assert ids.person(GROUP, stranger) != ids.person(GROUP, 1) == ids.person(OTHER, elsewhere)
    assert ids.address(OTHER, elsewhere) == "D"
    monkeypatch.setattr("core.user_relation._get_relations", lambda char_id: {"22": {"nickname": "private"}})
    assert ids.address(GROUP, 1) == "A"
    assert ids.address(GROUP, 1, approved=(OTHER, actor)) == "A"
    assert ids.address(GROUP, 1, approved=(GROUP, actor)) == "private"


def test_split_rebuild_and_anonymous(sandbox):
    ids = setup()
    g, m = receive(ids, 1), receive(ids, 1, room=MAIL)
    anonymous = receive(ids, 2, anonymous=True)
    for room, seq in [(GROUP, g), (MAIL, m), (GROUP, anonymous)]:
        ids.api.contact(room, seq)
    assert ids.person(GROUP, anonymous) is None
    actors = [ids.person(GROUP, g), ids.person(MAIL, m)]
    assert actors[0] != actors[1]
    with pytest.raises(ValueError):
        ids.api.link(actors, "same-name")
    ids.api.link(actors, "manual")
    assert ids.person(GROUP, g) == ids.person(MAIL, m)
    assert ids.api.contact(GROUP, m) is None
    ids.api.split(actors[0])
    restored = setup()
    assert [restored.person(GROUP, g), restored.person(MAIL, m)] == actors
    assert restored.address(GROUP, g) == "A"
    with restored.api.box.transaction() as db:
        assert [r[0] for r in db.execute("SELECT operation FROM identity_changes WHERE actor=? ORDER BY id",
                                         (actors[0],))] == ["link", "split"]
