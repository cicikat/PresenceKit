import asyncio
import base64
import email
import json
import time

import pytest

from admin.config_control import read_config_file, write_config_file
from core import config_loader, llm_client, qzone_events, qzone_service, social_telegram_runtime
from core.autonomy import runner
from core.mail import gmail
from test_gmail_messages import connected
from test_gmail_oauth import mailbox
from test_gmail_pending import _seed
from test_qq_social_runtime import bridge, until
from test_social_mailbox import letter
from test_social_telegram import message


async def save(b, kind, **settings):
    url = "/settings/social/external/" + kind
    current = (await b.http.get(url)).raise_for_status().json()
    data = dict(character="alpha", revision=current["revision"], settings=settings)
    response = await b.http.put(url, json=data)
    assert response.status_code == 200, response.text
    assert (await b.http.put(url, json=data)).status_code == 409
    assert "123:synthetic" not in response.text
    return response.json()


async def run(b):
    app = b.service.external
    await runner.tick("99", "alpha")
    await asyncio.wait_for(asyncio.gather(*(t for k, t in app.tasks.items() if k != "poll")), 10)
    assert not any(s.startswith(("activity_", "setup_")) for s in app.status.values()), app.status


@pytest.fixture
def accounts(connected, monkeypatch):
    monkeypatch.setattr(gmail, "owner", lambda: "99")
    gmail.save({**gmail.load(), "uid":"99", "char_id":"alpha"})
    _seed("incoming", "automatic")
    sent = []
    auth = {"Authentication-Results":"mx.google.com; dmarc=pass (p=NONE) header.from=example.test"}
    rows = {"incoming":letter("incoming", "alpha", **auth),
            "automatic":letter("automatic", "bulk", **auth, **{"Auto-Submitted":"auto-replied"})}

    async def request(method, url, **kwargs):
        if method == "POST":
            assert url.endswith("messages/send")
            sent.append(kwargs["json"])
            return {"id":"sent"}
        name = url.split("/")[-1]
        if "threads/" in url:
            return {"id":name, "messages":[v for v in rows.values() if v["threadId"] == name]}
        return rows[name]

    monkeypatch.setattr(gmail, "request", request)
    return sent


def space(monkeypatch):
    path = config_loader.get_config_path()
    cfg = read_config_file(path)
    cfg["qzone"] = dict(enabled=True, events_enabled=True, write_enabled=True, replies_enabled=False,
                        autonomy_interactions_enabled=True, account_id="12345", allowed_char_ids=["alpha"],
                        watched_user_ids=["67890"], poll_interval_seconds=60)
    write_config_file(path, cfg)
    config_loader.reload_config()
    posts, writes = [], []
    clock = [time.time()]
    monkeypatch.setattr(qzone_events.time, "time", lambda: clock[0])
    monkeypatch.setattr(qzone_service, "_pacing", dict.fromkeys(qzone_service._pacing, 0))
    monkeypatch.setattr(qzone_service, "_now", lambda: clock[0])

    async def delay(seconds):
        clock[0] += seconds

    async def request(url, token, action, params):
        if action == "get_login_info":
            data = dict(user_id="12345")
        elif action == "get_emotion_list":
            data = dict(msglist=posts)
        elif action in ("send_like", "send_comment"):
            writes.append((action, params))
            data = {}
        else:
            data = dict(commentlist=[])
        return dict(ok=True, data=data)

    monkeypatch.setattr(qzone_service, "_sleep", delay)
    monkeypatch.setattr(qzone_service, "request", request)
    return clock, posts, writes


async def telegram(b, monkeypatch):
    queue = asyncio.Queue()
    replies, polls = [], []

    async def request(client, token, method, payload):
        assert token == "123:synthetic"
        if method == "getMe":
            result = dict(id=123, username="Alpha_bot", can_read_all_group_messages=True)
        elif method == "getChatMember":
            if payload["chat_id"] == -44:
                return dict(ok=False, error_code=403)
            result = dict(status="administrator")
        elif method == "getUpdates":
            polls.append(payload)
            result = await queue.get()
        else:
            assert method == "sendMessage"
            replies.append(payload)
            result = dict(message_id=501+len(replies), message_thread_id=payload["message_thread_id"],
                          chat=dict(id=payload["chat_id"]))
        return dict(ok=True, result=result)

    monkeypatch.setattr(social_telegram_runtime, "request", request)
    await save(b, "telegram", enabled=True, token="123:synthetic", groups=[
        dict(chat=-33, label="workshop", ordinary=True, summary=True, reply=True, topics=[7,8]),
        dict(chat=-44)])
    await until(lambda: polls)
    now = int(time.time())
    await queue.put([message(i, message_thread_id=i+6, date=now) for i in range(1,4)])
    await until(lambda: len(polls)>1)
    assert polls[-1]["offset"] == 4
    return replies


def route(monkeypatch, action):
    seen = []
    async def chat(messages, *, call_category, **kwargs):
        data = json.loads(messages[-1]["content"])
        step = data.get("step")
        seen.append((step, str(messages)))
        if call_category == "external_social_reply":
            result = dict(text="hello")
        elif step == "menu":
            result = dict(choices=[dict(slot=r["slot"], action="recent") for r in data["sessions"] if r["unread"]])
        elif step == "original":
            result = dict(actions=[dict(id=m["id"], action="reply") for m in data["messages"]])
        elif step in ("gmail", "qzone"):
            result = dict(choices=[dict(slot=r["slot"], action="send_draft" if r.get("draft")
                                       else "read" if step=="qzone" else "original")
                                   for r in data["entries"] if r["unread"] or r.get("draft")])
        elif step == "letter":
            result = dict(action=action, remember="New text")
        elif step == "post":
            result = dict(like=True, comment=True, remember="space topic")
        else:
            raise AssertionError(step)
        return json.dumps(result)
    monkeypatch.setattr(llm_client, "chat", chat)
    return seen


MAIL = dict(enabled=True, contacts=["peer@example.test"], summary=True, memory=True, draft=True, reply=True)


async def test_process_tick_and_verified_multi_channel_identity(bridge, accounts, monkeypatch):
    b = bridge
    clock, posts, writes = space(monkeypatch)
    seen = route(monkeypatch, "reply")
    assert (await save(b, "gmail", **MAIL))["send"]
    assert (await save(b, "zone", enabled=True, memory=True, like=True))["like"]
    await qzone_events.tick("99", "alpha")
    clock[0] += 61
    posts.append(dict(tid="new", created_time=clock[0], content="SPACE"))
    await qzone_events.tick("99", "alpha")
    replies = await telegram(b, monkeypatch)
    await run(b)
    app = b.service.external
    assert len(accounts) == 1 and accounts[0]["threadId"] == "alpha", app.status
    msg = email.message_from_bytes(base64.urlsafe_b64decode(accounts[0]["raw"]))
    assert msg["To"] == "peer@example.test" and msg["Auto-Submitted"] == "auto-replied"
    assert msg["In-Reply-To"] == "<incoming@example.test>"
    assert app.mail.box.counts() == {"pending":1,"unread":0}
    assert len(writes) == 1 and writes[0][0] == "send_like" and writes[0][1]["tid"] == "new", app.status
    assert {(p["message_thread_id"], p["reply_parameters"]["message_id"]) for p in replies} == {(7,1),(8,2)}, app.status
    assert all(p["chat_id"] == -33 for p in replies)
    assert not b.frames

    async def rooms():
        response = (await b.http.get("/settings/social")).raise_for_status()
        assert "New text" not in response.text and "private-text" not in response.text
        return {r["platform"]:r for r in response.json()["rooms"]}

    for name in ("gmail", "qzone"):
        data = await rooms()
        r = data[name]
        result = await b.http.post("/settings/social", json=dict(action="link", room=r["id"],
            actor=r["people"][0]["id"], peer=data["telegram"]["people"][0]["id"]))
        assert result.status_code == 200, result.text
    data = await rooms()
    assert len({r["people"][0]["person"] for r in data.values()}) == 1
    assert data["gmail"]["people"][0]["exchange"] == 1
    assert data["qzone"]["moments"]
    await run(b)
    assert len(writes) == len(accounts) == 1 and len(replies) == 2
    for step, prompt in seen:
        assert "PRIVATE" not in prompt
        assert "New text" not in prompt or step in ("letter", "mail_reply")
        assert "SPACE" not in prompt or step == "post"
        assert "private-text" not in prompt or step in ("original", None)
    r = data["gmail"]
    (await b.http.post("/settings/social", json=dict(action="split", room=r["id"],
        actor=r["people"][0]["id"]))).raise_for_status()
    assert len({r["people"][0]["person"] for r in (await rooms()).values()}) == 2
    qzone_events.withdrawn("99", "alpha", "67890", "new")
    assert not (await rooms())["qzone"]["moments"]
    await save(b, "telegram", enabled=False, clear_token=True)
    assert b.service.telegram_inbox is None and b.service.external.mail
    await b.stop()
    await b.start()
    assert b.service.social_mailbox and not b.service.telegram_inbox


async def test_draft_survives_unrelated_settings_and_rechecks_mailbox(bridge, accounts, monkeypatch):
    b = bridge
    route(monkeypatch, "draft")
    await save(b, "gmail", **MAIL)
    await run(b)
    assert not accounts
    app = b.service.external
    assert app.mail.saved
    await save(b, "telegram", enabled=False)
    await run(b)
    assert len(accounts) == 1
    gmail.save({**gmail.load(), "email":"another@example.test"})
    assert not app.mail.bound()
    assert not (await b.http.get("/settings/social/external/gmail")).json()["read"]
    assert not (await b.http.get("/settings/social")).json()["gmail"]
    await run(b)
    assert len(accounts) == 1
