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
    bound = {"active_thread": {"thread_id": "book"}, "message_thread_index": {"book:user": "book"}}
    assert "第三章" in topic_anchor(UID, CHAR, "继续读这本书", bound)
    assert not topic_anchor(UID, CHAR, "继续读这本书", {})
    assert not topic_anchor(UID, CHAR, "继续读这本书", {**bound, "active_thread": {"thread_id": "other"}})
    assert not topic_anchor(UID, CHAR, "天气如何", {})
    assert not topic_anchor(UID, CHAR, "继续读《另一本书》", {})
    assert rows()[1]["revision"] == 1
    tombstone_event(c.MemoryScope.reality_scope(UID, CHAR), "book:user")
    assert not topic_anchor(UID, CHAR, "继续读这本书", bound)
    assert TOPIC not in await route("查看约定")
    item = rows()[0]
    assert "已取消" in await route("取消约定 #" + item["id"][:8] + "v1")
    assert rows()[0]["status"] == "cancelled"


@pytest.fixture
def delivery(cfg, monkeypatch):
    from types import SimpleNamespace
    from core.autonomy import talk_gate, store
    from core.dream.dream_state import DreamGuardStatus
    from core.write_envelope import stamp_trigger
    monkeypatch.setattr("core.dream.dream_state.get_reality_guard_status", lambda uid: DreamGuardStatus.ALLOW)
    monkeypatch.setattr(self_wake, "_conversation_busy", lambda uid: False)
    monkeypatch.setattr("core.character_loader.is_proactive_disabled", lambda *a: False)
    monkeypatch.setattr(talk_gate, "check", lambda *a, **kw: ("allow", "ok"))
    sent = []

    async def send(uid, char_id, text, *, correlation_id, source_guard, **kw):
        assert not source_guard()
        assert store.claim_delivery_correlation(uid, char_id, correlation_id)
        _append_event_ledger(uid=uid, char_id=char_id, turn_id="follow", user_msg="", reply=text,
            visible_reply=text, raw_user_text="", trigger_name="autonomy", channel="scheduler",
            source="trigger", media_refs=[], envelope=stamp_trigger(), occurred_at=time.time())
        assert store.record_delivery(uid, char_id, correlation_id, status="accepted",
            turn_id="follow", persisted=True, channels={"mobile": "accepted"})
        sent.append(text)
        return True, "sent"

    monkeypatch.setattr(talk_gate, "runtime_ports", lambda: SimpleNamespace(delivery_operation=send))
    return sent


async def due(now):
    return await self_wake.run_due_self_wakeups(now=now, scopes=[(UID, CHAR)])


async def test_clock_is_not_event_and_delivery_needs_verified_receipt(delivery):
    from core.reply_context import resolve_reply_context
    await promise()
    assert (await due(time.time() + 7 * 86400))["ran"] == 0
    await chat("event", text="辛苦啦", user="我的面试结束了")
    item, = rows()
    assert item["status"] == "pending", item
    for _ in range(3):
        c.on_turn(UID, CHAR, "event", "desktop", "我的面试结束了", "辛苦啦", None)
    assert len(self_wake._load_store(UID, CHAR)["pins"]) == 1
    assert not self_wake.list_pins(UID, CHAR)
    when = item["next_check"] + 1
    assert (await due(when))["ran"] == 1
    assert rows()[0]["status"] == "awaiting_ack"
    assert (await due(when + 1))["ran"] == 0
    assert len(delivery) == 1
    reply = resolve_reply_context({"message_id": "follow:assistant"}, user_id=UID, char_id=CHAR)
    assert reply.get("_source_turn_id") == "follow", reply
    await chat("response", text="真好", user="挺好的", reply_context=reply)
    assert rows()[0]["status"] == "done"


@pytest.mark.parametrize("block", ["move", "cancel", "disabled", "expired", "withdraw", "quiet", "unknown"])
async def test_single_pin_guards(cfg, delivery, monkeypatch, block):
    from core.agent_runtime.commitment_dialogue import change
    from core.autonomy import talk_gate
    from core.memory.event_store import tombstone_event
    await promise()
    await chat("signal", text="辛苦了", user="面试结束了")
    item, = rows()
    assert item["status"] == "pending", item
    when = item["next_check"] + 1
    if block in {"move", "cancel"}:
        change(UID, CHAR, item["id"], item["revision"], block, "2099-12-31")
    elif block == "disabled":
        cfg[c.FLAG]["enabled"] = False
    elif block == "withdraw":
        tombstone_event(c.MemoryScope.reality_scope(UID, CHAR), "signal:user")
    elif block == "expired":
        when += 7 * 86400
    elif block == "quiet":
        monkeypatch.setattr(talk_gate, "check", lambda *a, **kw: ("hard", "dnd"))
    elif block == "unknown":
        async def unknown(*args, **kw):
            delivery.append("attempt")
            raise TimeoutError
        monkeypatch.setattr(talk_gate, "send", unknown)
    await due(when)
    await due(when + 120)
    assert delivery == (["attempt"] if block == "unknown" else [])
    if block == "unknown":
        assert rows()[0]["status"] == "unknown"
    assert rows()[0]["status"] != "done"


async def test_reminder_is_the_only_schedule(delivery):
    import json
    from core.tools.reminder import add_reminder
    receipt = json.loads(add_reminder(UID, "带面试资料", "2099-12-01 08:00", char_id=CHAR))
    assert receipt["ok"], receipt
    await chat("rem", text="记好了", user="明天八点提醒我带面试资料")
    assert rows()[0]["schedule_id"] == receipt["schedule_id"]
    await promise()
    await chat("end", text="辛苦了", user="面试结束了")
    assert rows()[1]["last_reason"] == "existing_reminder"
    assert not self_wake._load_store(UID, CHAR)["pins"]
    assert not delivery


async def test_work_needs_a_task_and_receipt_for_the_matching_artifact(cfg):
    import json
    from core.agent_runtime import goal_loop as goals, task_manager as tasks
    from core.agent_runtime.models import TaskPrincipal
    from core.tools.chat_artifacts import write_artifact, get_artifact_record, link_turn_artifacts
    from core.reply_context import resolve_reply_context
    from core.agent_runtime.commitment_dialogue import handle
    cfg["goal_loop"] = {"enabled": True}
    gid = goals.create_goal(UID, CHAR, description="整理作品集", source="fixture", auth_scope="existing",
        steps=[{"step_id": "a", "title": "整理"}])["goal_id"]
    await promise("我会帮你整理作品集发给你")
    assert rows()[0]["goal_id"] == gid
    goals.mark_ready(UID, CHAR, gid)
    goals.begin_step(UID, CHAR, gid, step_id="a")
    principal = TaskPrincipal.reality(UID, CHAR)
    receipt, _ = tasks.create_task(principal, capability="test.work", source="tool",
        idempotency_key="test_work", ttl_seconds=3600)
    lease = tasks.claim_next(principal, task_id=receipt["task_id"])
    goals.delegate_goal(UID, CHAR, gid, step_id="a", task_id=lease.task_id, source="start_agent_task")
    artifact = json.loads(write_artifact("sample.md", "fixture", user_id=UID, char_id=CHAR))
    tasks.complete_task(principal, lease, result_metadata={"artifact_ids": [artifact["id"]]})
    goals.consume_task_result(UID, CHAR, lease.task_id)
    goals.complete_goal(UID, CHAR, gid)
    assert "工作已完成，尚无分享回执" in handle(UID, CHAR, "查看约定")
    await chat("shared", text="发你啦")
    record = get_artifact_record(artifact["id"], uid=UID, char_id=CHAR)
    assert link_turn_artifacts("shared", [record], uid=UID, char_id=CHAR)
    assert "工作已完成，尚无分享回执" in handle(UID, CHAR, "查看约定")
    reply = resolve_reply_context({"message_id": "shared:assistant"}, user_id=UID, char_id=CHAR)
    await chat("confirmed", text="好", user="文件很好看", reply_context=reply)
    assert "已履行" in handle(UID, CHAR, "查看约定")
    assert not self_wake._load_store(UID, CHAR)["pins"]
