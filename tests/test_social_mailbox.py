import base64

import pytest

from core.mail import gmail
from core.mail.social_mailbox import Mailbox, classify
from test_gmail_messages import connected
from test_gmail_oauth import mailbox
from test_gmail_pending import _seed


def letter(mid="incoming", thread="alpha", **fields):
    headers = {"Subject":"same", "From":"peer@example.test", "To":"sender@example.test",
               "Message-ID":f"<{mid}@example.test>", **fields}
    body = "New text\n> OLD\n-- \nSIGNATURE"
    return {"id":mid, "threadId":thread, "labelIds":["INBOX","UNREAD"],
            "payload":{"mimeType":"text/plain", "body":{"data":base64.urlsafe_b64encode(body.encode()).decode()},
                       "headers":[{"name":k,"value":v} for k,v in headers.items()]}}


@pytest.fixture
def inbox(connected, monkeypatch):
    _seed("first", "incoming", "unrelated")
    rows = {m:letter(m, "other" if m=="unrelated" else "alpha") for m in ("first","incoming","unrelated")}

    async def request(method, url, **kwargs):
        assert method=="GET"
        if "threads/" in url:
            return {"messages":list(rows.values())}
        mid = url.split("/")[-1]
        if mid not in rows:
            raise gmail.GmailError("not_found")
        return rows[mid]
    monkeypatch.setattr(gmail, "request", request)
    box = Mailbox("owner","character",lambda:"character", verified=lambda *_:"peer", memory_enabled=lambda:True)
    return box, rows


@pytest.mark.parametrize("fields,kind", [
    ({"Cc":"sender@example.test"}, "cc"), ({"List-Id":"group"}, "list"),
    ({"Subject":"Fwd: PRIVATE"}, "forward"), ({"Auto-Submitted":"auto-replied"}, "automatic"),
    ({"Return-Path":"<>"}, "bounce"), ({"Sender":"another@example.test"}, "shared"),
    ({"To":"sender@example.test, third@example.test"}, "shared")])
def test_restricted_headers(fields, kind):
    env = classify(letter(**fields), "sender@example.test", pytest.fail)
    assert env.kind == kind and not env.owner and not env.peer


async def test_four_states_and_limits(inbox):
    box, rows = inbox
    handles = [r["handle"] for r in box.menu()]
    assert not any(x in str(box.menu()) for x in ("@example.test", "incoming", "same", "New text"))
    _seed("incoming")
    assert handles == [r["handle"] for r in box.menu()]
    first, current, other = handles
    assert await box.prior(current)==[first]
    assert not await box.prior(other)
    await box.change([current],"clear")
    assert box.counts() == {"pending": 3, "unread": 2}
    assert not box.menu()[1]["unread"] and box.menu()[1]["contact"]=="none"
    assert not await box.read(current, "summary", pytest.fail)
    async def summary(messages):
        assert "New text" in str(messages) and "OLD" not in str(messages)
        return "summary"
    box.summary_route = lambda: summary
    display = []
    assert await box.read(current, "summary", lambda view: display.append(view) or True)
    assert box.menu()[1]["contact"] == "summary"
    assert not await box.evidence(current)
    assert await box.read(current, "original", lambda view: display.append(view) or True, limit=3)
    assert display[-1]["text"]=="New" and display[-1]["truncated"]
    assert (await box.evidence(current))["excerpt"]=="New"
    assert rows["incoming"]["labelIds"] == ["INBOX", "UNREAD"]
    assert box.menu()[1]["status"]=="pending"
    await box.change([current],"handled")
    assert len(box.menu())==2
    with pytest.raises(gmail.GmailError):
        await box.change([current],"reopen")
    await box.change([box.menu(handled=True)[1]["handle"]],"reopen")
    assert len(box.menu())==3


async def test_revoked_or_deleted_before_display(inbox):
    box, rows = inbox
    first, current, _ = [r["handle"] for r in box.menu()]
    del rows["first"]
    with pytest.raises(gmail.GmailError, match="not_found"):
        await box.read(first, "new", pytest.fail)
    assert len(box.menu())==2
    async def change_binding(messages):
        gmail.save({**gmail.load(), "binding_revision":"changed"})
        return "must not appear"
    box.summary_route = lambda: change_binding
    with pytest.raises(gmail.GmailError, match="selection_expired"):
        await box.read(current,"summary",pytest.fail)
    gmail.save({**gmail.load(), "poll":{"enabled":False}})
    assert box.menu()==[]


async def test_forged_owner_and_unseen_no_evidence(inbox):
    box, rows = inbox
    rows["first"] = letter("first", From="owner <spoof@example.test>")
    box.verified = lambda *_: None
    handle = box.menu()[0]["handle"]
    shown = []
    assert await box.read(handle, "envelope", lambda v: shown.append(v) or True)
    assert not shown[0]["owner"] and box.menu()[0]["unread"]
    assert not await box.read(handle,"new",lambda _:False)
    assert not await box.evidence(handle)


async def test_range_memory_revoked_on_peer_change(inbox):
    box, _ = inbox
    key = box.menu()[0]["handle"]
    await box.change([key], "later")
    assert box.menu()[0]["deferred"]
    assert await box.read(key, "new", lambda _: True, limit=3)
    assert not await box.remember(key, "name", 0, 5)
    assert await box.remember(key, "topic", 0, 3)
    assert await box.impressions(key) == {"topic": "New"}
    assert "New text" not in str(gmail.load())
    box.verified = lambda *_: "other"
    assert not await box.impressions(key)
