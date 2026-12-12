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
    await chat("wrong", text="嗯", user="明天八点提醒我带面试资料")
    assert not rows()
    await chat("rem", text="记好了", user="2099-12-01 08:00提醒我带面试资料")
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


async def test_04_owner_baseline_and_real_scoped_query(cfg, monkeypatch, caplog):
    """Synthetic stream, real owner service / router / turn sink / metrics / ledger."""
    import json
    from core import chat_timing
    from core.owner_chat.service import run_owner_chat_turn
    from scripts.chat_baseline import summarize

    class Pipeline(Effects):
        effects = generation = context = property(lambda self: self)
        turn = ""
        calls = []

        async def fetch(self, uid, message, **kwargs):
            return {}

        def build_prompt(self, uid, message, context, **kwargs):
            return [{"role": "user", "content": message}], {}

        async def run_llm_stream(self, messages, **kwargs):
            self.calls.append(messages)
            chat_timing.record_attempt(0, None)
            yield PROMISE

    async def noop(*a, **kw):
        return None

    monkeypatch.setattr("channels.ui_push.any_connected", lambda: True)
    for name in ("push_stream_start", "push_stream_delta", "push_stream_end"):
        monkeypatch.setattr("channels.ui_push." + name, noop)
    monkeypatch.setattr("channels.desktop_ws.push_message", noop)
    monkeypatch.setattr("channels.desktop_ws.push_segments", noop)
    monkeypatch.setattr("core.perform_mapper.enrich_say_segments", noop)
    monkeypatch.setattr("core.tool_dispatcher.get_tools_schema", lambda **kw: [])
    monkeypatch.setattr("core.tool_dispatcher.tool_loop_active", lambda uid: False)
    monkeypatch.setattr("core.conversation_activity.mark_user_active", lambda: None)
    monkeypatch.setattr("core.scheduler.state_machine.notify_owner_turn", lambda uid: None)
    pipeline = Pipeline()

    async def owner(message, channel="desktop", reply_to=None):
        return await run_owner_chat_turn(message, channel, pipeline_override=pipeline,
            frozen_scope=c.MemoryScope.reality_scope(UID, CHAR), fixed_user_id=UID,
            durable_mobile_mirror=False, fanout=[], schedule_slow=False, reply_to=reply_to)

    reports = {}
    for enabled in (False, True):
        caplog.clear()
        cfg[c.FLAG]["enabled"] = enabled
        with caplog.at_level("INFO", logger="core.chat_timing"):
            for n in range(4):
                pipeline.turn = f"fixture_{enabled}_{n}"
                await owner("聊聊面试")
        sample = summarize(caplog.messages)["desktop/ok"]
        assert sample["turns"] == sample["first_push_ms"]["n"] == sample["attempts"] == 4
        assert sample["known_input_tokens"] is None and sample["measured"] == 0
        reports[str(enabled)] = sample
    print("10D_baseline", json.dumps(reports, sort_keys=True))
    assert len(pipeline.calls) == 8 and pipeline.calls[:4] == pipeline.calls[4:]
    assert not rows()
    pipeline.turn = "mobile_lookup"
    reply = await owner("你上次答应了我什么？", "mobile", {"message_id": "fixture_True_3:assistant"})
    assert PROMISE in reply["reply"] and "等待条件" in reply["reply"]
    assert len(pipeline.calls) == 8 and len(rows()) == 1


async def test_match_the_verified_event_not_a_calendar_or_competing_subject(delivery, monkeypatch):
    from core.dream.dream_state import DreamGuardStatus
    await promise("等你下周三的作品答辩结束，我再问问你怎么样")
    await chat("different", text="辛苦了", user="面试结束了")
    assert rows()[0]["status"] == "waiting"
    await chat("reported", text="嗯", user="她说作品答辩结束了")
    assert rows()[0]["status"] == "waiting"
    await chat("actual", text="辛苦了", user="我的作品答辩已经结束了")
    assert rows()[0]["status"] == "pending"
    when = rows()[0]["next_check"] + 1
    monkeypatch.setattr("core.dream.dream_state.get_reality_guard_status", lambda uid: DreamGuardStatus.BLOCK_UNCERTAIN)
    assert (await due(when))["deferred"] == 1 and not delivery
    monkeypatch.setattr("core.dream.dream_state.get_reality_guard_status", lambda uid: DreamGuardStatus.ALLOW)
    assert (await due(when + 1))["ran"] == 1
    assert delivery == ["作品答辩怎么样？"]


async def test_ambiguous_completion_cannot_make_a_wake(delivery):
    await promise("等你考试结束，我再问问你怎么样")
    await promise("等你下周五考试结束，我再问问你怎么样", key="other")
    await chat("signal", text="辛苦了", user="考试结束了")
    assert [i["status"] for i in rows()] == ["waiting", "waiting"]
    assert not self_wake._load_store(UID, CHAR)["pins"] and not delivery


async def test_observation_auth_redaction_and_rollback(delivery, cfg, monkeypatch):
    import json
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from admin.routers import observability
    from core.agent_runtime import goal_loop
    from core.tools import reminder
    from core import session_scope
    from admin import auth
    from admin.routers import mobile
    await promise()
    await chat("signal", text="辛苦了", user="面试结束了")
    monkeypatch.setattr(auth, "resolve_token", lambda token: auth.TokenInfo(
        token, frozenset({"chat", "state.read"} if token == "ops" else {"chat"})))
    app = FastAPI()
    app.include_router(observability.router)
    app.include_router(mobile.router)
    session_scope.reset_for_tests()
    grant = session_scope.create_session(token_label="ops", char_id=CHAR)
    with TestClient(app, raise_server_exceptions=False) as client:
        path = "/observability/self-wakeups"
        assert client.get(path, headers={"Authorization": "Bearer peer"}).status_code == 403
        denied = client.post("/mobile/chat", headers={"Authorization": "Bearer peer",
            "X-Presence-Session": grant.session_id}, json={"message": "不用问了"})
        assert denied.status_code == 403, denied.text
        result = client.get(path, headers={"Authorization": "Bearer ops"})
        assert result.status_code == 200, result.text
        scope, = result.json()["commitments"]
        item, = scope["items"]
        assert item["last_reason"] == "event_confirmed" and not item["receipt"]
        assert item["next_check"] and item["changes"] and item["source_channel"] == "desktop"
        assert UID not in str(scope) and "面试" not in str(scope)
        assert "source_id" not in str(scope) and "fingerprint" not in str(scope)
    session_scope.reset_for_tests()
    cfg[c.FLAG]["enabled"] = False
    cfg["goal_loop"] = {"enabled": True}
    await chat("later", user=TOPIC)
    await due(item["next_check"] + 1)
    assert len(rows()) == 1 and not delivery
    gid = goal_loop.create_goal(UID, CHAR, description="normal", source="fixture", auth_scope="existing")["goal_id"]
    assert goal_loop.get_goal(UID, CHAR, gid)["goal_id"] == gid
    result = json.loads(reminder.add_reminder(UID, "normal", "2099-12-01 08:00", char_id=CHAR))
    assert result["ok"] and reminder.get_reminder(UID, result["schedule_id"], char_id=CHAR)["ok"]


async def test_snapshot_includes_scoped_commitment_state(cfg, tmp_path_factory):
    from pathlib import Path
    from tempfile import TemporaryDirectory
    await promise()
    base = tmp_path_factory.mktemp("pk10")
    # Long Windows runner TEMP prefixes can consume the restore path budget.
    with TemporaryDirectory(dir=base if len(str(base)) < 80 else Path.cwd()) as short_root:
        check_snapshot(Path(short_root))


def check_snapshot(tmp_path):
    import json
    from core import backup_state as backup
    install = tmp_path / "isolated"
    install.mkdir()
    (install / "VERSION").write_text("v1.0.0", encoding="utf-8")
    (install / "config.yaml").write_text("character:\n  default: default\n", encoding="utf-8")
    paths = backup.paths_for_installation(install)
    target = paths.agent_runtime_self_wakeups(UID, char_id=CHAR)
    target.parent.mkdir(parents=True)
    target.write_bytes(self_wake._store_path(UID, CHAR).read_bytes())
    (install / "data" / "layout_version.json").write_text(json.dumps({"product_baseline": "v1",
        "data_layout_schema_version": 1, "first_initialized_version": "v1.0.0"}), encoding="utf-8")
    out = tmp_path / "backups" / "snapshot"
    out.parent.mkdir()
    backup.create_snapshot(install, out, protection_mode="protected_volume",
                           get_service_state=lambda _: backup.ServiceState.OFFLINE)
    manifest = json.loads((out / backup.MANIFEST_NAME).read_text(encoding="utf-8"))
    assert target.relative_to(install).as_posix() in {row["path"] for row in manifest["files"]}
    restored = tmp_path / "restore"
    assert backup.restore_snapshot(install, out, restored, startup_check=False)["ok"]
    assert (restored / target.relative_to(install)).read_bytes() == target.read_bytes()


async def test_same_source_intention_owns_the_schedule(delivery):
    from core.agent_runtime import intentions
    await promise()
    intentions.propose(UID, CHAR, goal="跟进约定", motivation="fixture",
                       anchors=[{"kind": "message", "id": rows()[0]["source_id"]}])
    await chat("signalled", text="辛苦了", user="面试结束了")
    assert rows()[0]["last_reason"] == "existing_intention"
    assert not self_wake._load_store(UID, CHAR)["pins"] and not delivery


async def test_cancel_between_claim_and_fanout_preserves_terminal_state(delivery, monkeypatch):
    from core.agent_runtime.commitment_dialogue import change
    from core.autonomy import talk_gate
    from types import SimpleNamespace
    await promise()
    await chat("event", text="辛苦啦", user="我的面试结束了")
    item = rows()[0]

    async def operation(uid, char_id, text, *, source_guard, **kwargs):
        change(uid, char_id, item["id"], item["revision"], "cancel")
        assert source_guard() == "stale"
        return False, "stale"

    monkeypatch.setattr(talk_gate, "runtime_ports", lambda: SimpleNamespace(delivery_operation=operation))
    await due(item["next_check"] + 1)
    assert rows()[0]["status"] == "cancelled" and not delivery
    assert self_wake._load_store(UID, CHAR)["pins"][0]["status"] == "cancelled"
