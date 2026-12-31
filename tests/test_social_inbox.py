"""SOCIAL-02 isolated receipts, no real accounts or platform traffic."""
import subprocess
import sys
from dataclasses import replace
from pathlib import PurePosixPath

import pytest

from core.social_inbox import GroupIngress, Inbox, Room, TextEvent
from core.qq_adapter import receive_group_text

ROOM = Room("alpha", "onebot", "11", "33")


def event(n, room=ROOM, **kw):
    return TextEvent(room, str(n), "22", f"body-{n}", **kw)


def test_snapshot_sparse_reads_and_process_restart(sandbox):
    store = Inbox("alpha")
    ids = [store.receive(event(i)) for i in range(1, 101)]
    snap = store.snapshot(ROOM)
    assert snap.unread == 100 and "body-" not in str(store.notices(snap))
    for i in (3, 80):
        assert store.read(snap, ids[i-1]) == f"body-{i}"
    assert store.snapshot(ROOM).unread == 98
    assert store.evidence(ROOM) == [("3", 1), ("80", 1)]
    store.receive(event(101))
    store.clear(snap)
    store.clear(snap)
    assert store.read(snap, 101) is None
    script = """
import sys
from pathlib import Path
import core.sandbox as sandbox
from core.social_inbox import Inbox, Room
sandbox._instance = sandbox.DataPaths(mode="test", test_session_id="restart")
sandbox._instance._base = Path(sys.argv[1])
box = Inbox("alpha")
room = Room("alpha", "onebot", "11", "33")
assert box.snapshot(room).unread == 1
assert [n["native_id"] for n in box.notices(box.snapshot(room))] == ["101"]
assert box.evidence(room) == [("3", 1), ("80", 1)]
assert box.read(box.snapshot(room), 1) == "body-1"
"""
    subprocess.run([sys.executable, "-c", script, str(sandbox._base)], timeout=30, check=True)


def test_selected_and_multiple_rooms(sandbox):
    box = Inbox("alpha")
    other = replace(ROOM, place="44")
    account = replace(ROOM, account="55")
    platform = replace(ROOM, platform="other")
    beta = replace(ROOM, character="beta")
    for room in (ROOM, other, account, platform, beta):
        dest = Inbox(room.character)
        for n in (1, 2):
            dest.receive(event(n, room))
    a, b = box.snapshot(ROOM), box.snapshot(other)
    box.clear(a, selected=[1])
    assert box.snapshot(ROOM).unread == 1 and not box.evidence(ROOM)
    box.receive(event(3, other))
    box.clear(a, b)
    assert [box.snapshot(r).unread for r in (ROOM, other, account, platform)] == [0, 1, 2, 2]
    assert Inbox("beta").snapshot(beta).unread == 2
    with pytest.raises(ValueError):
        box.clear(a, Inbox("beta").snapshot(beta))


def test_retired_replay_edit_and_ttl(sandbox):
    now = [100]
    box = Inbox("alpha", clock=lambda: now[0], limit=2, ttl=10)
    snap = box.snapshot(ROOM)
    box.receive(event(1, withdrawn=True))
    assert box.receive(event(1)) is None
    first = box.receive(event(2))
    assert box.receive(event(2)) is None
    snap = box.snapshot(ROOM)
    assert box.read(snap, first) == "body-2"
    edited = box.receive(replace(event(2), text="new", revision=2))
    assert box.read(snap, first) is None
    assert box.snapshot(ROOM).unread == 1 and box.evidence(ROOM) == [("2", 1)]
    assert box.read(box.snapshot(ROOM), edited) == "new"
    box.receive(event(3))
    box.receive(event(4))
    assert box.receive(event(2)) is None
    box.receive(event(3, withdrawn=True))
    assert box.receive(event(3)) is None
    now[0] += 11
    assert box.snapshot(ROOM).unread == 0
    assert box.receive(event(4)) is None
    assert not box.evidence(ROOM)


def test_space_purge_backup(sandbox):
    from core.backup_state import _is_excluded_data_path
    from core.recovery_validation import validate_sqlite_states
    installation = sandbox._base / "restore"
    sandbox._base = installation / "data"
    box = Inbox("alpha", capacity=1200)
    for i in range(4):
        box.receive(replace(event(i), text="x"*500))
    assert box.snapshot(ROOM).unread == 1
    assert box.receive(event(0)) is None
    assert not _is_excluded_data_path(PurePosixPath("data", *box.path.relative_to(sandbox._base).parts))
    assert validate_sqlite_states(installation)["sqlite_databases_checked"] == 1
    box.purge(ROOM)
    assert not box.notices(box.snapshot(ROOM), unread_only=False)
    assert box.receive(event(3)) is None


def test_onebot_isolated_admission(sandbox, monkeypatch):
    from core import qq_adapter
    monkeypatch.setattr(qq_adapter, "_blacklist", [])
    box = Inbox("alpha")
    grants = {}
    ingress = GroupIngress(box, grants)
    raw = dict(post_type="message", message_type="group", self_id=11, group_id=33, user_id=22,
               message_id=1, message=[{"type": "text", "data": {"text": "hello"}}])

    def accept(**kw):
        return receive_group_text({**raw, **kw}, character="alpha", account="11", ingress=ingress)

    assert accept() is None
    grants[ROOM] = "mentions"
    assert accept() is None
    assert accept(message="[CQ:at,qq=all] hello") is None
    assert accept(message="[CQ:at,qq=11][CQ:at,qq=22] hello")
    grants[ROOM] = "text"
    assert accept(group_id=44) is None
    assert accept(message_id=2, message=[{"type": "reply", "data": {"id": "1"}},
                   {"type": "image", "data": {"url": "hidden"}}, *raw["message"]])
    a, b = box.notices(box.snapshot(ROOM))
    assert a["mentions"] == ["11", "22"] and b["reply_to"] == "1"
    assert box.read(box.snapshot(ROOM), b["seq"]) == "hello"
    accept(post_type="notice", notice_type="group_recall", message_id=2)
    assert box.read(box.snapshot(ROOM), b["seq"]) is None
    assert accept(message_id=2) is None
