from dataclasses import replace

import pytest

from core import qq_guard, qq_adapter
from core.autonomy.runner_cycle import social_initiative_cycle
from core.social_channels import Controls, actor_key
from core.social_disclosure import Rule, USES
from core.social_history import History
from core.social_inbox import TextEvent
from core.social_initiative import Initiative
from core.social_qq import QQInbox, Subscription
from test_social_guests import GROUP, VIEW, letters


def setup(env, *, grant=True, private=False):
    env.cfg["qq"]["group_enabled"] = True
    conn = env.guests.connection() if private else replace(env.guests.connection(), subscriptions=frozenset({"group", "private", "ordinary"}))
    env.guests.connection = lambda: conn
    qq = QQInbox(env.api, env.policy.active_character, env.guests.connection)
    qq.guests = env.guests
    qq.configure(Subscription(GROUP, "text", 1, "members", True, initiate=grant))
    env.history = History(env.guests.delivery.role.topics)
    env.mode, env.available, env.quiet, env.willing = "all", True, False, True
    env.qq = qq
    return restart(env)


def restart(env):
    return Initiative(env.history, env.qq, available=lambda: env.available,
        quiet=lambda room: env.quiet, willing=lambda room, actor: env.willing, outbound=lambda: env.mode)


def agreement(env, n=1):
    seq = env.qq.accept(TextEvent(GROUP, str(n), "22", "GROUP_RAW"))
    assert env.policy.authorize(GROUP, seq, Rule(USES, ("22",), 20000))
    assert env.api.contact(GROUP, seq)
    assert env.history.record(GROUP, seq, "agreement", "books", explicit=True, expires=19000)
    return seq


def cycle(service, decide=lambda _: {"text": "想聊聊最近看的书吗？"}):
    return social_initiative_cycle("alpha", service, decide, available=True)


def test_default_off_and_no_inherited_private_permission(letters):
    env = letters
    service = setup(env, grant=False)
    seq = agreement(env)
    assert not env.api.live(GROUP).initiate
    assert not cycle(service, pytest.fail)
    assert not service.frames


@pytest.mark.parametrize("change", ["role", "quiet", "busy", "declined", "blacklist", "off", "expired",
                                    "stop", "pause", "resume", "changed", "revoke", "switch", "restart", "withdraw"])
def test_group_inflight_recheck(letters, change, monkeypatch):
    env = letters
    service = setup(env)
    seq = agreement(env)
    assert not env.guests.senders
    key = cycle(service)
    assert key
    if change == "role":
        env.qq.active_character = lambda: "beta"
    elif change == "quiet":
        env.quiet = True
    elif change == "busy":
        env.available = False
    elif change == "declined":
        env.willing = False
    elif change == "blacklist":
        monkeypatch.setattr(qq_adapter, "_blacklist", ["22"])
    elif change == "off":
        env.api.restrict(GROUP, Controls(1, simulation=False))
        env.api.restrict(GROUP, Controls(2))
    elif change == "expired":
        env.now[0] += 121
    elif change == "stop":
        env.api.stop_contact(actor_key(GROUP, "22"))
    elif change == "pause":
        qq_guard.control("11", "g:33")
    elif change == "resume":
        qq_guard.control("11")
        qq_guard.control("11", resume=True)
    elif change == "changed":
        agreement(env, 2)
    elif change == "revoke":
        env.qq.configure(Subscription(GROUP, "text", 2, "members", True))
    elif change == "switch":
        env.mode = "reply_only"
    elif change == "restart":
        service = restart(env)
    elif change == "withdraw":
        env.qq.accept(TextEvent(GROUP, "1", "22", "", withdrawn=True))
    assert not service.simulate(key) and not service.frames
    assert not env.owner


def test_role_choice_cooldown_and_unknown(letters, monkeypatch):
    real_time = qq_guard.time.time()
    env = letters
    service = setup(env)
    seq = agreement(env)
    assert not cycle(service, lambda _: {"text": "[CQ:at,qq=all]"})
    assert not cycle(service, lambda _: {"tool": "send", "target": "private"})
    assert not cycle(service, lambda _: {})
    seen = []
    def speak(messages):
        seen.append(messages)
        return {"text": "你们上次说的书，我倒是想先看看装帧。"}
    key = cycle(service, speak)
    assert "books" in str(seen) and "GROUP_RAW" not in str(seen)
    assert service.simulate(key) == "unknown"
    assert service.frames == [(GROUP, "group", "你们上次说的书，我倒是想先看看装帧。")]
    assert not service.simulate(key)
    service = restart(env)
    agreement(env, 2)
    assert not cycle(service, pytest.fail)
    env.now[0] += service.role.cooldown
    monkeypatch.setattr(qq_guard.time, "time", lambda: real_time+service.role.cooldown+1)
    assert service.simulate(cycle(service), outcome="confirmed") == "confirmed"
    assert not env.owner and not env.guests.delivery.frames


async def test_private_is_exact_and_independent(letters):
    env = letters
    service = setup(env, private=True)
    room = env.guests.allow("22", "confirmed", 1, 900, VIEW, initiate=True)
    peer = env.guests.allow("23", "confirmed", 1, 900, VIEW, reply=True)
    await env.send()
    await env.send(user_id=23, message="OTHER_PRIVATE")
    seq, *_ = env.guests.listing(room)[0]
    other, *_ = env.guests.listing(peer)[0]
    assert not cycle(service, pytest.fail)
    assert env.guests.act(room, seq, "read")
    assert env.guests.act(peer, other, "read")
    assert not env.api.live(peer).initiate and env.api.live(room).initiate
    assert not env.api.draft(room, seq)
    seen = []
    key = cycle(service, lambda value: seen.append(value) or {"text": "new question"})
    assert key and "PRIVATE_MARKER" in str(seen) and "OTHER_PRIVATE" not in str(seen)
    assert service.simulate(key, outcome="confirmed") == "confirmed"
    assert service.frames == [(room, "private", "new question")]
    assert not env.owner and not env.api.visible(GROUP, actor_key(GROUP, "22"))


async def test_refusal_cancels_private(letters):
    env = letters
    service = setup(env, private=True)
    room = env.guests.allow("22", "confirmed", 1, 900, VIEW, initiate=True)
    await env.send()
    seq, *_ = env.guests.listing(room)[0]
    assert env.guests.act(room, seq, "read")
    key = cycle(service)
    assert key and env.guests.act(room, seq, "stop_contact")
    assert not service.simulate(key) and not service.frames


def test_opened_interests_without_manual_scene_or_script(letters):
    env = letters
    service = setup(env)
    seq = env.qq.accept(TextEvent(GROUP, "1", "22", "聊装帧"))
    env.policy.authorize(GROUP, seq, Rule(USES, ("22",), 20000))
    assert not cycle(service, pytest.fail)
    env.api.contact(GROUP, seq)
    seen = []
    assert cycle(service, lambda messages: seen.extend(messages) or {}) is None
    assert "聊装帧" in str(seen)
    draft = cycle(service, lambda _: {"text": "我突然想试试用线装做一本小册子。"})
    env.qq.accept(TextEvent(GROUP, "2", "23", "UNREAD"))
    assert service.simulate(draft, outcome="confirmed") == "confirmed"
    assert service.frames == [(GROUP, "group", "我突然想试试用线装做一本小册子。")]
    assert env.api.box.snapshot(GROUP).unread == 1


async def test_shown_digest_can_inspire_a_new_topic_without_originals(letters):
    from core.social_attention import Attention
    from core.social_identity import Identities
    from core.social_digest import Summaries
    env = letters
    service = setup(env)
    env.qq.configure(Subscription(GROUP, "text", 2, "members", True, summarize=True, initiate=True))
    attention = Attention(Identities(env.api), env.policy)
    seq = env.qq.accept(TextEvent(GROUP, "1", "22", "UNOPENED"))
    assert env.policy.authorize(GROUP, seq, Rule(USES, ("22",), 20000))

    async def summarize(_):
        return [dict(title="art", gist=gist, question="", ids=[seq]) for gist in ("shown-topic", "hidden-topic")]

    service.summaries = Summaries(attention, summarize)
    key = await service.summaries.request(attention.menu()[0]["handle"])
    assert not cycle(service, pytest.fail)
    assert service.summaries.show(key, lambda _: True, limit=1)
    seen = []
    draft = cycle(service, lambda messages: seen.extend(messages) or {"text": "水彩和版画能结合吗？"})
    assert draft and "shown-topic" in str(seen)
    assert "hidden-topic" not in str(seen) and "UNOPENED" not in str(seen)
    assert not env.api.box.evidence(GROUP)
    service.summaries.discard(key)
    assert not service.simulate(draft)
