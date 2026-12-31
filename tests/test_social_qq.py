import json
from dataclasses import replace
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core import qq_adapter, qq_service
from core.social_channels import Channels
from core.social_identity import Identities
from core.social_inbox import Inbox, Room
from core.social_qq import AT, QQInbox, Connection, Subscription

ROOM = Room("alpha", "onebot", "11", "33")


def setup(room=ROOM, mode="text"):
    connection = Connection(room.platform, room.account, 1, frozenset([AT, "group", "ordinary"]), True, True)
    env = SimpleNamespace(active="alpha", session=connection)
    api = Channels(Inbox("alpha", clock=lambda: 100))
    runtime = QQInbox(api, lambda: env.active, lambda: env.session)
    runtime.configure(Subscription(room, mode, 1, "members", True))
    return env, runtime


def frame(n, message="ordinary"):
    return dict(post_type="message", self_id=11, user_id=22, group_id=33,
                message_type="group", message_id=n, message=message, sender={"card": "alias"})


async def test_legacy_queue_never_receives_selected_frames(sandbox, monkeypatch):
    env, runtime = setup(mode="mentions")
    monkeypatch.setattr(qq_adapter, "_message_callback", pytest.fail)
    monkeypatch.setattr(qq_adapter, "_blacklist", [])
    monkeypatch.setattr("core.config_loader.get_config", lambda: {"scheduler": {"owner_id": "22"}})
    identities = Identities(runtime.channels, onebot_account="11")

    async def replay(raw):
        await qq_adapter._handle_raw_message(json.dumps(raw), social=runtime, connection=env.session)
        return await runtime.drain_one()

    assert await replay(frame(1)) is None
    assert await replay(frame(2, "[CQ:at,qq=all] all")) is None
    assert await replay(frame(3, "@11")) is None
    assert await replay(frame(4, [{"type": "forward", "data": {"content": "[CQ:at,qq=11]"}}])) is None
    direct = frame(5, [{"type": "at", "data": {"qq": "11"}}, {"type": "reply", "data": {"id": "2"}}])
    seq = await replay(direct)
    assert identities.candidate(ROOM, seq).special
    assert await replay(direct) is None
    runtime.configure(Subscription(ROOM, "text", 2, "members", True))
    assert identities.candidate(ROOM, seq) is None
    normal = await replay(frame(6))
    assert identities.candidate(ROOM, normal).special
    peer = await replay({**frame(7), "user_id": 44})
    assert not identities.candidate(ROOM, peer).special
    assert not runtime.channels.box.evidence(ROOM)
    await replay({**frame(7), "post_type": "notice", "notice_type": "group_recall"})
    assert identities.candidate(ROOM, peer) is None
    assert await replay(frame(7)) is None
    assert not runtime.channels.draft(ROOM, normal)


@pytest.mark.parametrize("change", ["role", "off", "reconnect"])
async def test_stale_delivery(sandbox, change):
    env, runtime = setup()
    assert runtime.enqueue(env.session, frame(1))
    if change == "role":
        env.active = "beta"
    elif change == "off":
        runtime.configure(Subscription(ROOM, "off", 2, "members", True))
    else:
        env.session = replace(env.session, generation=2)
    assert await runtime.drain_one() is None
    assert runtime.channels.box.snapshot(ROOM).unread == 0


async def test_official_application_subscription_and_duplicate(sandbox):
    room = replace(ROOM, platform="qq_official")
    env, runtime = setup(room)
    data = {"t": AT, "d": {"group_openid": "33", "id": "event", "content": "sample",
                            "author": {"member_openid": "22"}, "timestamp": "1970-01-01T00:01:00Z"}}
    assert runtime.rows()[0]["visibility"] == "mentions"
    assert not runtime.enqueue(replace(env.session, account="unknown"), data)
    assert not runtime.enqueue(env.session, {**data, "t": "GROUP_MESSAGE_CREATE"})
    assert runtime.enqueue(env.session, data)
    seq = await runtime.drain_one()
    assert seq and not Identities(runtime.channels, onebot_account="11").candidate(room, seq).special
    env.session = replace(env.session, generation=2)
    assert runtime.enqueue(env.session, data)
    assert await runtime.drain_one() is None
    for kwargs, reason in [({"subscriptions": frozenset()}, "unsubscribed"),
                           ({"authorized": False}, "unauthorized"),
                           ({"connected": False}, "disconnected"), ({"muted": True}, "muted")]:
        old = env.session
        env.session = replace(old, **kwargs)
        assert not runtime.enqueue(env.session, data)
        assert runtime.rows()[0]["state"] == reason
        env.session = old


def test_admin_status_without_content(sandbox, monkeypatch):
    from admin.routers import settings_clients
    env, runtime = setup()
    app = FastAPI()
    app.include_router(settings_clients.router)
    route = next(r for r in app.routes if getattr(r, "path", "") == "/settings/clients")
    app.dependency_overrides[route.dependant.dependencies[0].call] = lambda: None
    monkeypatch.setattr(qq_service, "get_service", lambda: SimpleNamespace(social_inbox=runtime))
    response = TestClient(app).get("/settings/clients")
    assert response.status_code == 200
    assert response.json()["qq_social"] == [dict(platform="onebot", account="11", group="33",
        configured="text", bound=True, last=None, state="receive_only", visibility="text", gap=False)]


async def test_receipt_does_not_wait_for_private_generation(sandbox, monkeypatch):
    import asyncio
    from core import message_queue
    started, release = asyncio.Event(), asyncio.Event()

    async def slow_generation(message):
        started.set()
        await release.wait()

    monkeypatch.setattr(message_queue, "_queues", {})
    monkeypatch.setattr(message_queue, "_tasks", {})
    monkeypatch.setattr(message_queue, "_handler", slow_generation)
    monkeypatch.setattr(qq_adapter, "_blacklist", [])
    await message_queue.enqueue({"user_id": "owner"})
    try:
        await asyncio.wait_for(started.wait(), 2)
        env, runtime = setup()
        await qq_adapter._handle_raw_message(json.dumps(frame(1)), social=runtime, connection=env.session)
        assert await asyncio.wait_for(runtime.drain_one(), 2)
        assert runtime.channels.choices() == {ROOM: 1}
        assert not runtime.channels.box.evidence(ROOM)
    finally:
        release.set()
        await message_queue._tasks["user_owner"]
