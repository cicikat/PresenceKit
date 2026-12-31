import base64
import email
from email.policy import default

import pytest

from core.mail import gmail
from core.mail.social_replies import Replies
from core.tools.gmail_tools import gmail_reply_message
from test_gmail_messages import connected
from test_gmail_oauth import mailbox
from test_social_mailbox import inbox, letter


@pytest.fixture
def replay(inbox, monkeypatch):
    box, rows = inbox
    async def get(method, url, **kwargs):
        assert method == "GET"
        if "threads/" in url:
            thread = url.split("/")[-1]
            return {"id":thread, "messages":[r for r in rows.values() if r["threadId"]==thread]}
        return rows[url.split("/")[-1]]
    monkeypatch.setattr(gmail, "request", get)
    return Replies(box, can_draft=lambda:True, can_reply=lambda:True, human_input=lambda *_:True,
                   contact_allowed=lambda _:True), rows


async def prepare(service):
    key = service.box.menu()[1]["handle"]
    assert await service.box.read(key, "new", lambda _: True)
    return await service.prepare(key, "Reply")


async def test_exact_thread_and_tool_duplicate(replay):
    service, rows = replay
    rows["incoming"] = letter(**{"References":"<first@example.test>", "In-Reply-To":"<first@example.test>"})
    frames = []
    async def send(payload):
        frames.append(payload)
        return {"id":"accepted"}

    draft = await prepare(service)
    assert not frames
    assert (await service.simulate(draft, send))["status"] == "sent"
    assert frames[0]["threadId"]=="alpha"
    msg = email.message_from_bytes(base64.urlsafe_b64decode(frames[0]["raw"]), policy=default)
    assert msg["To"]=="peer@example.test" and not msg["Cc"] and not msg["Bcc"]
    assert msg["Subject"]=="same" and msg["In-Reply-To"]=="<incoming@example.test>"
    assert str(msg["References"])=="<first@example.test> <incoming@example.test>"
    assert msg.get_content().strip()=="Reply"
    assert len(service.box.menu())==2
    duplicate = await gmail_reply_message("owner","character","incoming","Reply","new")
    assert duplicate["status"]=="already_sent" and len(frames)==1


@pytest.mark.parametrize("headers", [
    {"Reply-To":"else@example.test"}, {"Cc":"third@example.test"}, {"From":"sender@example.test"},
    {"Auto-Submitted":"auto-replied"}, {"List-Id":"list"}, {"From":"no-reply@example.test"},
    {"Return-Path":"<>"}, {"Sender":"third@example.test"}, {"References":"<x@test> <x@test>"},
    {"In-Reply-To":"<invalid@test>"}, {"To":"sender@example.test, third@example.test"}])
async def test_draft_stays_unsent(replay, headers):
    service, rows = replay
    rows["incoming"] = letter(**headers)
    draft = await prepare(service)
    assert draft
    with pytest.raises(gmail.GmailError, match="manual_review_required"):
        await service.simulate(draft, pytest.fail)
    assert len(service.box.menu())==3 and not gmail.load().get("deliveries")


@pytest.mark.parametrize("change", ["latest","body","role","human","refusal"])
async def test_interrupted_reply(replay, change):
    service, rows = replay
    draft = await prepare(service)
    if change=="latest":
        rows["next"] = letter("next")
    elif change=="body":
        rows["incoming"]["payload"]["body"]["data"]="YWJj"
    elif change=="role":
        service.box.active=lambda:"other"
    elif change=="human":
        service.human_input=lambda *_:False
    else:
        service.contact_allowed=lambda _:False
    with pytest.raises(gmail.GmailError):
        await service.simulate(draft, pytest.fail)
    assert not gmail.load().get("deliveries")


async def test_disconnect_retains_pending_across_new_instance(replay):
    service, rows = replay
    async def drop(payload):
        raise gmail.GmailError("outcome_unknown")
    with pytest.raises(gmail.GmailError, match="outcome_unknown"):
        await service.simulate(await prepare(service), drop)
    assert len(service.box.menu())==3
    fresh = Replies(service.box, can_draft=lambda:True, can_reply=lambda:True,
                    human_input=lambda *_:True, contact_allowed=lambda _:True)
    with pytest.raises(gmail.GmailError, match="outcome_unknown"):
        await fresh.simulate(await prepare(fresh), pytest.fail)
    assert len(gmail.load()["deliveries"])==1


async def test_changing_threads_cannot_reset_contact_budget(replay):
    from test_gmail_pending import _seed
    service, rows = replay
    sent = []

    async def post(payload):
        sent.append(payload)
        return {"id": "receipt"}

    for n in range(4):
        mid = f"new{n}"
        _seed(mid)
        rows[mid] = letter(mid, f"thread{n}", Subject=f"subject{n}")
        rows[mid]["payload"]["body"]["data"] = base64.urlsafe_b64encode(f"different{n}".encode()).decode()
        handle = service.box.menu()[-1]["handle"]
        assert await service.box.read(handle, "new", lambda _: True)
        key = await service.prepare(handle, f"new reply {n}")
        if n < 3:
            assert (await service.simulate(key, post))["status"] == "sent"
        else:
            with pytest.raises(gmail.GmailError, match="correspondence_paused"):
                await service.simulate(key, post)
    assert len(sent) == 3


async def test_restart_does_not_repeat_uncertain(replay):
    import subprocess
    import sys
    service, _ = replay
    async def disconnected(payload):
        raise gmail.GmailError("outcome_unknown")
    with pytest.raises(gmail.GmailError, match="outcome_unknown"):
        await service.simulate(await prepare(service), disconnected)
    script = """
import asyncio, sys
from pathlib import Path
from core.mail import gmail, gmail_messages
gmail.state_path = lambda: Path(sys.argv[1])
gmail.owner = lambda: 'owner'
async def token(*args):
    return 'test'
gmail.access_token = token
gmail.token_current = lambda *_: True
async def post(*args, **kw):
    raise AssertionError('duplicate')
gmail.request = post
try:
    asyncio.run(gmail_messages.send('owner','character',recipient='peer@example.test',subject='same',
                                    body='Reply',delivery_key='tool:retry',parent={'id':'incoming'}))
except gmail.GmailError as exc:
    assert str(exc)=='outcome_unknown'
else:
    raise AssertionError('lost uncertainty')
"""
    subprocess.run([sys.executable, "-c", script, str(gmail.state_path())], check=True, timeout=30)
