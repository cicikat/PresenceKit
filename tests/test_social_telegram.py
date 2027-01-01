from dataclasses import replace
import sqlite3

import pytest

from core.social_attention import Attention
from core.social_channels import Channels
from core.social_delivery import PublicView, SilentDelivery
from core.social_digest import Summaries
from core.social_disclosure import Disclosure, Rule, USES
from core.social_identity import Identities
from core.social_inbox import Inbox, Room, TextEvent
from core.social_participation import Participation, Situation
from core.social_qq import QQInbox, Connection, Subscription
from core.social_review import Review
from core.social_telegram import Bot, Group, Telegram
from core.social_topics import Topics

ROOM = Room("role", "telegram", "11", "-33")
GROUP = Group(-33, 1, "members", ordinary=True, summaries=True, replies=True, can_send=True)
BOT = Bot(11, "alpha_bot", "11:synthetic", (GROUP,), privacy=False, verified_owner=22)


def setup(bot=BOT):
    now = [100]
    api = Channels(Inbox("role", clock=lambda: now[0]))
    tg = Telegram(api, lambda: "role", bot)
    policy = Disclosure(api, tg.active_character)
    attention = Attention(Identities(api, telegram=tg), policy)
    return tg, attention, now


def message(n, **fields):
    msg = {"message_id": n, "message_thread_id": 7, "chat": {"type": "supergroup", "id": -33},
           "date": 99, "from": {"id": 22, "is_bot": False, "first_name": "private-peer"},
           "text": "🌻 @Alpha_bot private-text", "entities": [{"type": "mention", "offset": 3, "length": 10}]}
    msg.update(fields)
    return {"update_id": n, "message": msg}


def accept(tg, attention, update):
    ok, seq = tg.webhook(tg.session, update)
    assert ok and seq
    assert attention.policy.authorize(ROOM, seq, Rule(USES, (), 900))
    return seq


def prepare(tg, attention, n=1):
    seq = accept(tg, attention, message(n))
    assert tg.channels.contact(ROOM, seq)
    role = Participation(Topics(attention.policy))
    delivery = SilentDelivery(role, lambda: "reply_only", telegram=tg)
    delivery.configure(ROOM, PublicView("speaker"), "mentions")
    handle = role.choose(ROOM, seq, Situation("books", "peer", "quiet", "awake"), lambda _: "reply")
    return delivery, delivery.generate(handle, lambda _: {"text": "hello"})


def test_privacy_entities_edits_and_durable_ack(sandbox):
    tg, attention, now = setup(replace(BOT, privacy=True))
    assert tg.webhook("stale", message(1)) == (False, None)
    assert tg.webhook(tg.session, message(2, entities=[])) == (True, None)
    assert not attention.menu()
    seq = accept(tg, attention, message(1))
    menu = attention.menu()[0]
    assert menu["mentions"] == menu["owner"] == menu["count"] == 1
    assert tg.webhook(tg.session, message(1, message_id=5)) == (True, None)
    new = message(1, text="updated", entities=[], edit_date=100)["message"]
    assert tg.webhook(tg.session, dict(update_id=4, edited_message=new)) == (True, None)
    assert tg.channels.contact(ROOM, seq) is None
    new_session = Telegram(Channels(tg.box), tg.active_character, tg.bot)
    assert new_session.webhook(new_session.session, message(1, message_id=44)) == (True, None)
    assert tg.webhook(tg.session, message(7)) == (False, None)
    assert not attention.menu()
    view = Review(new_session).overview()
    assert view[0]["visibility"] == "mentions" and not view[0]["counts"]["received"]
    assert "synthetic" not in repr(tg.bot) + str(view)


def test_commit_failure_does_not_consume_update(sandbox):
    tg, attention, _ = setup()
    with tg.box.transaction() as db:
        db.execute("""CREATE TRIGGER interrupt BEFORE INSERT ON encounters
                      BEGIN SELECT RAISE(ABORT, 'failure'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        tg.webhook(tg.session, message(1))
    assert not tg.box.snapshot(ROOM).unread
    with tg.box.transaction() as db:
        db.execute("DROP TRIGGER interrupt")
    assert accept(tg, attention, message(1))


def test_anonymous_reply_and_out_of_order(sandbox):
    tg, attention, _ = setup()
    seq = accept(tg, attention, message(1, sender_chat={"id": -33}))
    assert not attention.ids.candidate(ROOM, seq).special
    tg.channels.contact(ROOM, seq)
    assert not tg.channels.evidence(ROOM, seq)
    parent = message(8, **{"from": {"id": 11, "is_bot": True}})["message"]
    seq = accept(tg, attention, message(2, entities=[], reply_to_message=parent,
        forward_origin={"sender_user": {"id": 22}}, **{"from": {"id": 55, "is_bot": False}}))
    item = attention.menu()[0]
    assert item["replies"] == 1 and item["owner"] == 0
    edited = message(2, edit_date=101, text="new", entities=[])["message"]
    revised = accept(tg, attention, {"update_id": 10, "edited_message": edited})
    assert tg.webhook(tg.session, {"update_id": 9, "edited_message": dict(edited, text="old")}) == (True, None)
    assert not tg.channels.contact(ROOM, seq)
    assert tg.channels.contact(ROOM, revised) == "new"
    other = accept(tg, attention, message(3, message_thread_id=9))
    tg.channels.contact(ROOM, other)
    turns = Topics(attention.policy).snapshot(ROOM)[1]
    assert turns[other].thread != turns[revised].thread


@pytest.mark.parametrize("change", ["migration", "closed", "disconnect", "switch", "muted", "revoke"])
def test_no_fallback(sandbox, change):
    tg, attention, _ = setup()
    delivery, draft = prepare(tg, attention)
    assert draft
    if change == "disconnect":
        tg.disconnect()
    elif change == "switch":
        Telegram(Channels(tg.box), tg.active_character, replace(BOT, account=88, token="88:other"))
    elif change == "revoke":
        tg.active_character = lambda: "other"
    elif change == "muted":
        tg.groups[ROOM] = replace(GROUP, can_send=False)
    else:
        fields = {"migrate_to_chat_id": -55} if change == "migration" else {"forum_topic_closed": {}}
        tg.webhook(tg.session, message(2, **fields))
        if change == "closed":
            tg.webhook(tg.session, message(3, forum_topic_reopened={}))
    assert not delivery.simulate(draft)
    assert not delivery.frames and not tg.requests


@pytest.mark.parametrize("response,state", [
    (None, "unknown"), ({"ok": False, "error_code": 403}, "failed"),
    ({"ok": True, "result": {"message_id": 99, "chat": {"id": -33}, "message_thread_id": 7}}, "confirmed"),
    ({"ok": True, "result": {"message_id": 99, "chat": {"id": -33}}}, "unknown")])
def test_original_topic_and_receipt(sandbox, response, state):
    tg, attention, _ = setup()
    delivery, draft = prepare(tg, attention)
    assert delivery.simulate(draft, outcomes=(response,)) == state
    assert not delivery.simulate(draft)
    assert tg.requests == [dict(chat_id=-33, message_thread_id=7, text="hello",
        reply_parameters=dict(message_id=1, allow_sending_without_reply=False))]


def test_rate_limit(sandbox):
    tg, attention, now = setup()
    delivery, draft = prepare(tg, attention)
    limit = {"ok": False, "error_code": 429, "parameters": {"retry_after": 15}}
    assert delivery.simulate(draft, outcomes=(limit,)) == "failed"
    assert not prepare(tg, attention, 2)[1]
    now[0] += 15
    assert prepare(tg, attention, 3)[1]
    assert len(tg.requests) == 1


async def test_same_digits_different_audience(sandbox):
    tg, attention, _ = setup()
    api = tg.channels
    qqroom = Room("role", "onebot", "11", "33")
    conn = Connection("onebot", "11", 1, frozenset({"group", "ordinary"}), True, True)
    qq = QQInbox(api, tg.active_character, lambda: conn)
    qq.configure(Subscription(qqroom, "text", 1, "members", True, True))
    first = qq.accept(TextEvent(qqroom, "1", "22", "other-body", mentions=("11",)))
    attention.policy.authorize(qqroom, first, Rule(USES, (), 900))
    second = accept(tg, attention, message(1))

    async def model(messages):
        assert "other-body" not in str(messages)
        return [dict(title="book", gist="book club", question="?", ids=[second])]

    digest = Summaries(attention, model)
    menu = attention.menu()
    assert len(menu) == 2 and all(r["count"] == r["mentions"] == 1 for r in menu)
    handle = next(r["handle"] for r in menu if r["platform"] == "telegram")
    key = await digest.request(handle)
    assert digest.show(key, lambda _: True)
    assert not api.box.snapshot(ROOM).unread and api.box.snapshot(qqroom).unread == 1
    assert api.contact(qqroom, first)
    assert attention.ids.person(ROOM, second) != attention.ids.person(qqroom, first)
    from admin.routers.social_review import Change
    panel = Review(tg)
    data = panel.overview()[0]
    peer = Review(qq).overview()[0]["people"][0]
    assert panel.change(Change(room=data["id"], action="link", actor=data["people"][0]["id"],
                               peer=peer["id"]), peers=[qq]) == 1
    assert attention.ids.person(ROOM, second) == attention.ids.person(qqroom, first)
    assert not api.contact(qqroom, second) and not api.contact(ROOM, first)


def test_no_implicit_owner_or_reply_and_no_history_revival(sandbox):
    from core.social_channels import Controls
    tg, attention, _ = setup(replace(BOT, verified_owner=None, groups=(replace(GROUP, replies=False),)))
    seq = accept(tg, attention, message(1))
    assert not attention.ids.candidate(ROOM, seq).special
    assert not tg.channels.live(ROOM).reply_kinds
    tg.channels.restrict(ROOM, Controls(1, receiving=False))
    edit = message(1, edit_date=101, text="new")["message"]
    assert tg.webhook(tg.session, {"update_id": 2, "edited_message": edit}) == (True, None)
    tg.channels.restrict(ROOM, Controls(2))
    assert not tg.channels.contact(ROOM, seq)
    assert not attention.menu()


def test_reopened_topic_allows_fresh_decisions_and_reconnect(sandbox):
    tg, attention, _ = setup()
    delivery, draft = prepare(tg, attention)
    tg.webhook(tg.session, message(2, forum_topic_closed={}))
    tg.webhook(tg.session, message(3, forum_topic_reopened={}))
    assert not delivery.simulate(draft)
    handle = delivery.role.choose(ROOM, 1, Situation("", "", "", ""), lambda _: "reply")
    assert delivery.generate(handle, lambda _: {"text": "new decision"})
    next_session = Telegram(tg.channels, tg.active_character, tg.bot)
    assert tg.webhook(tg.session, message(4)) == (False, None)
    assert next_session.webhook(next_session.session, message(4))[1]

def test_channel_forward_receipts_share_only_verified_origin(sandbox):
    tg, attention, _ = setup()
    origin = dict(type="channel", chat=dict(id=-987), message_id=46)
    accept(tg, attention, message(1, forward_origin=origin))
    accept(tg, attention, message(2, forward_origin=origin, message_thread_id=8))
    assert tg.channels.choices()[ROOM] == 1
    accept(tg, attention, message(3, forward_origin={**origin, "message_id":47}))
    assert tg.channels.choices()[ROOM] == 2
