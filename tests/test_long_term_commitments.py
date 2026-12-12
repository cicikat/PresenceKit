"""10A-D: public synthetic chat, canonical evidence and controlled delivery only."""
import time

import pytest

from core.agent_runtime import commitments as c, self_wake
from core.memory.fixation_capture import _append_event_ledger
from core.turn_sink import TurnSource, record_assistant_turn
from core.write_envelope import stamp_user_chat

UID, CHAR = "fixture-owner", "fixture_character"
PROMISE = "等你周五面试结束，我再问问你怎么样"
TOPIC = "这本书还没看完，下次接着读第三章"


@pytest.fixture
def cfg(sandbox, monkeypatch, enabled_client_channels):
    from core.config_loader import get_config
    conf = {**get_config(), "scheduler": {"owner_id": UID},
            c.FLAG: {"enabled": True}, "self_wakeup": {"enabled": True}}
    monkeypatch.setattr("core.config_loader.get_config", lambda: conf)
    return conf


class Effects:
    async def capture_critical(self, uid, content, reply, **kw):
        _append_event_ledger(uid=uid, char_id=CHAR, turn_id=self.turn, user_msg=content,
            reply=reply, visible_reply=kw["visible_reply"], raw_user_text=content,
            trigger_name="", channel=kw["event_channel"], source="user_chat", media_refs=[],
            envelope=kw["envelope"], occurred_at=time.time())
        return {"critical_written": True, "turn_id": self.turn}


async def chat(turn="t1", text=PROMISE, user="聊一聊", channel="desktop", **kw):
    effects = Effects()
    effects.turn = turn
    return await record_assistant_turn(assistant_text=text, uid=UID, source=TurnSource.USER_CHAT,
        user_text=user, event_channel=channel, char_id=CHAR, fanout=[], schedule_slow=False,
        envelope=stamp_user_chat(), effects=effects, **kw)


def rows():
    return list(self_wake._load_store(UID, CHAR).get("commitments", {}).values())


async def test_accept_only_after_same_scope_verified_reply(cfg):
    from channels.mobile import MobileChannel
    text = PROMISE + "。我会帮你整理作品集发给你。"
    await chat(text=text)
    assert not rows()
    mobile = MobileChannel()
    await mobile.send(text, UID, msg_id="t1", char_id="peer")
    await mobile.ack(100)
    assert not rows()
    await mobile.send(text, UID, msg_id="t1", char_id=CHAR)
    assert not rows()
    await mobile.ack(100)
    assert not rows()  # Legacy cursor is not scoped to a character or device.
    from core.reply_context import resolve_reply_context
    reply = resolve_reply_context({"message_id": "t1:assistant"}, user_id=UID, char_id=CHAR)
    for _ in range(3):
        c.stage(UID, CHAR, "t1", "desktop", "assistant")
        c.accept_reply(UID, CHAR, reply)
    assert len(rows()) == 2
    assert {r["kind"] for r in rows()} == {"followup", "work"}
    assert all(r["source_proof"] == "verified_reply" for r in rows())
    assert "作品集" not in self_wake._store_path(UID, CHAR).read_text(encoding="utf-8")
    assert not self_wake.list_pins(UID, CHAR)


async def test_no_history_or_untrusted_sources(cfg):
    for n, text in enumerate(("有空想去看海", "他说我会整理作品集", "我不会整理作品集",
                              "建议你下次再问问", "“我会整理作品集”", "如果我会整理作品集")):
        await chat(str(n), text=text)
    await chat("group", is_group=True)
    await chat("dream", provenance_source="dream_echo")
    await chat("failed")
    c.accept(UID, CHAR, ["failed"], "transport_accepted")
    c.accept(UID, CHAR, ["group", "dream"] + [str(x) for x in range(6)], "verified_reply")
    assert not rows()
    await chat("topic", user=TOPIC, text="好。", channel="qq")
    assert [item["kind"] for item in rows()] == ["topic"]
    assert c.read_clause(UID, CHAR, rows()[0]) == TOPIC
    assert not c.read_clause("peer", CHAR, rows()[0])
    assert not self_wake.list_pins(UID, CHAR)


async def test_verified_reply_and_rollback(cfg):
    from core.reply_context import resolve_reply_context
    await chat()
    reply = resolve_reply_context({"message_id": "t1:assistant"}, user_id=UID, char_id=CHAR)
    await chat("t2", text="嗯", reply_context=reply)
    assert len(rows()) == 1 and rows()[0]["source_proof"] == "verified_reply"
    cfg[c.FLAG]["enabled"] = False
    await chat("t3", text=PROMISE, user=TOPIC)
    cfg[c.FLAG]["enabled"] = True
    c.accept(UID, CHAR, ["t3"], "verified_reply")
    assert len(rows()) == 1


async def route(text, channel="mobile", user=UID, role=CHAR, **kwargs):
    from core.pretool_router import route_pretool
    from core.session_state import SessionState
    result = await route_pretool(text, user, role, channel, user,
        kwargs.pop("group", False), SessionState(), tool_loop_enabled=True, **kwargs)
    return result.direct_response or ""


async def promise(text=PROMISE, key="t1"):
    from core.reply_context import resolve_reply_context
    await chat(key, text)
    reply = resolve_reply_context({"message_id": key + ":assistant"}, user_id=UID, char_id=CHAR)
    await chat(key + "_reply", text="嗯", channel="mobile", reply_context=reply)


async def test_desktop_mobile_qq_cas_and_isolation(cfg):
    from core.agent_runtime.commitment_dialogue import change
    await promise()
    item, = rows()
    assert item["status"] == "waiting"
    ask = "你上次答应了我什么？"
    assert PROMISE in await route(ask)
    for scope in (dict(user="other"), dict(role="fixture_peer"), dict(group=True),
                  dict(allowed_tool_names=frozenset()), dict(channel="dream")):
        assert PROMISE not in await route(ask, **scope)
        await route("不用问了", **scope)
        assert rows()[0]["revision"] == 1
    assert "具体" in await route("面试改到以后")
    assert "已改到" in await route("面试推迟到下周三")
    assert "已变" in change(UID, CHAR, item["id"], 1, "cancel")
    assert rows()[0]["revision"] == 2
    assert not self_wake.list_pins(UID, CHAR)
    assert "已取消" in await route("不用问了", "qq")
    assert "已取消" in await route(ask, "desktop")
    assert rows()[0]["revision"] == 3


async def test_clarification_withdrawal_and_topic_resume(cfg):
    from core.memory.event_store import tombstone_event
    from core.agent_runtime.commitment_dialogue import topic_anchor
    await promise()
    await chat("book", text="好", user=TOPIC, channel="mobile")
    assert "你指哪一件" in await route("那个不用了")
    assert "第三章" in topic_anchor(UID, CHAR, "继续读这本书", {})
    assert not topic_anchor(UID, CHAR, "天气如何", {})
    assert not topic_anchor(UID, CHAR, "继续读《另一本书》", {})
    assert rows()[1]["revision"] == 1
    tombstone_event(c.MemoryScope.reality_scope(UID, CHAR), "book:user")
    assert not topic_anchor(UID, CHAR, "继续读这本书", {})
    assert TOPIC not in await route("查看约定")
    item = rows()[0]
    assert "已取消" in await route("取消约定 #" + item["id"][:8] + "v1")
    assert rows()[0]["status"] == "cancelled"
