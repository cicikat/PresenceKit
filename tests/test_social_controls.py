from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from admin import auth
from admin.routers import settings_clients
from core import qq_service
from core.social_identity import Identities
from core.social_qq import Connection, QQInbox, Subscription

from core.social_channels import Channels, Controls, Grant, Interaction
from core.social_disclosure import Disclosure, Rule, USES
from core.social_inbox import Inbox, Room, TextEvent


def setup():
    now = [1]
    room = Room("alpha", "onebot", "private-account", "private-group")
    api = Channels(Inbox("alpha", clock=lambda: now[0]))
    api.configure(room, Grant(1, "members", 10000, frozenset({"text"}), summarize=True))
    seq = api.receive(Interaction(TextEvent(room, "1", "private-author", "private-text"), "text", "members"))
    return api, room, seq, now


def test_expiry_all_views(sandbox):
    api, room, seq, now = setup()
    api.restrict(room, Controls(1, hours=1))
    now[0] += 3601
    assert api.box.snapshot(room).unread == 0


def test_revoked_material_cannot_reappear(sandbox):
    api, room, seq, now = setup()
    policy = Disclosure(api, lambda: room.character)
    policy.authorize(room, seq, Rule(USES, (), 9999))
    key = policy.invoke(room, [seq], lambda _: "digest", summary=True)
    assert policy.recall(room, key)
    api.restrict(room, Controls(1, summaries=False))
    api.restrict(room, Controls(2))
    assert policy.recall(room, key) is None


def test_parallel_writer_cannot_reopen(sandbox):
    api, room, seq, now = setup()
    other = Channels(api.box)
    other.configure(room, api.grants[room])
    api.restrict(room, Controls(1, receiving=False))
    from core.social_attention import Attention
    assert not Attention(Identities(other), Disclosure(other, lambda: room.character)).menu()
    assert other.contact(room, seq) is None
    assert not other.receive(Interaction(TextEvent(room, "2", "a", "x"), "text", "members"))


def test_admin_review(sandbox, monkeypatch):
    api, room, seq, now = setup()
    active = [room.character]
    conn = Connection("onebot", room.account, 1, frozenset({"group","ordinary"}), True, True)
    adapter = QQInbox(api, lambda: active[0], lambda: conn)
    adapter.subs[room] = Subscription(room, "text", 1, "members", True, True)
    monkeypatch.setattr(qq_service, "get_service", lambda: SimpleNamespace(social_inbox=adapter))
    monkeypatch.setattr(auth, "resolve_token", lambda raw: auth.TokenInfo("test", frozenset({raw})))
    app = FastAPI()
    app.include_router(settings_clients.router)
    client = TestClient(app)
    url = "/settings/social"
    client.headers["Authorization"] = "Bearer memory.read"
    assert client.get(url).status_code == 403
    assert client.post(url, json={}).status_code == 403
    client.headers["Authorization"] = "Bearer admin"

    def view():
        response = client.get(url)
        assert response.status_code == 200 and "private-" not in response.text
        return response.json()["rooms"][0]

    assert view()["unread"] == api.box.snapshot(room).unread == 1
    assert not view()["people"]
    api.contact(room, seq)
    second = api.receive(Interaction(TextEvent(room, "2", "private-other", "private-name"), "text", "members"))
    api.contact(room, second)
    data = view()
    assert data["counts"]["original"] == 2
    peer, actor = data["people"]
    def post(action, **kwargs):
        return client.post(url, json=dict(room=data["id"], action=action, **kwargs))

    assert post("alias", actor=actor["id"], alias="editor").status_code == 200
    assert Identities(api).address(room, seq) == "editor"
    assert post("link", actor=actor["id"], peer=peer["id"]).status_code == 200
    linked = view()["people"]
    assert linked[0]["person"] == linked[1]["person"]
    assert post("split", actor=linked[0]["id"]).status_code == 200
    assert not view()["people"][0]["linked"]
    assert post("forget", actor=actor["id"]).json()["affected"] == 1
    assert not api.contact(room, seq) and api.contact(room, second)
    settings = dict(receiving=False, simulation=False, summaries=False, hours=2)
    assert post("settings", settings={**settings,"hours":0}).status_code == 422
    assert post("settings", settings=settings).status_code == 200
    assert view()["state"] == "disabled" and not view()["people"]
    assert post("settings", settings=settings).status_code == 409
    assert not api.contact(room, second)
    data = view()
    active[0] = "beta"
    assert client.get(url).json()["rooms"] == []
    assert post("purge").status_code == 409
    active[0] = room.character
    assert post("purge").json() == {"affected": 1}
    assert not api.box.evidence(room)


def test_restricted_restart(sandbox):
    import subprocess
    import sys
    api, room, seq, now = setup()
    api.restrict(room, Controls(1, False, False, False, 12))
    script = """
import sys
from pathlib import Path
import core.sandbox as sandbox
from core.social_channels import Channels, Controls, Grant
from core.social_inbox import Inbox, Room
sandbox._instance = sandbox.DataPaths(mode="test", test_session_id="restart")
sandbox._instance._base = Path(sys.argv[1])
api = Channels(Inbox("alpha", clock=lambda: 2))
room = Room("alpha", "onebot", "private-account", "private-group")
api.configure(room, Grant(1, "members", 10000, frozenset({"text"}), summarize=True))
assert not api.live(room) and not api.choices()
assert api.controls[room] == Controls(1, False, False, False, 12)
assert api.box.snapshot(room).unread == 1
"""
    subprocess.run([sys.executable, "-c", script, str(sandbox._base)], timeout=30, check=True)


def test_review_counts_all_retained_actions(sandbox):
    from core.social_review import Review
    api, room, seq, _ = setup()
    conn = Connection("onebot", room.account, 1, frozenset({"group","ordinary"}), True, True)
    adapter = QQInbox(api, lambda: room.character, lambda: conn)
    adapter.subs[room] = Subscription(room, "text", 1, "members", True)
    for _ in range(105):
        assert api.contact(room, seq)
    view = Review(adapter).overview()[0]
    assert view["counts"]["original"] == 105
    assert len(view["timeline"]) == 106
    api.box.purge(room)
    assert not Review(adapter).overview()[0]["timeline"]
