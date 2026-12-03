import asyncio
import json

import pytest


pytestmark = pytest.mark.usefixtures("enabled_client_channels")


class _MockCharacter:
    name = "Companion"


class _FakePipeline:
    """Brief 37: record_assistant_turn 现在分别调用 post_process_critical()（send
    前，conversation_gate 内 await）与 post_process_slow()（send 后 create_task，
    不 await）。critical 段承担原本 delay/active 计数语义，因为它是唯一被
    conversation_gate 包住、影响并发串行化断言的部分。"""
    effects = property(lambda self: self)

    def __init__(self, delay: float = 0.0):
        self.delay = delay
        self.active = 0
        self.max_active = 0

    async def capture_critical(self, uid, content, reply, **kwargs):
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            return {
                "turn_id": f"turn-{content}",
                "critical_written": True,
                "emotion": "neutral",
                "char_id": "companion",
                "scope_payload": {},
                "should_update_profile": False,
                "profile_recent": [],
            }
        finally:
            self.active -= 1

    async def run_deferred_effects(self, uid, content, reply, critical_result, **kwargs):
        return {"emotion": "gentle", "turn_id": critical_result["turn_id"]}


class _Channel:
    def __init__(self, name, fail=False):
        self.name = name
        self.fail = fail
        self.is_active = True
        self.sent = []
        self.msg_ids = []

    async def send(self, content, user_id, behavior=None, msg_id=None, *,
                   char_id=None, sticker=None, artifacts=None):
        if self.fail:
            raise RuntimeError("boom")
        self.sent.append((content, user_id, behavior))
        self.msg_ids.append(msg_id)


def _bind_autonomy_delivery(monkeypatch):
    from core import pipeline_registry
    from core.autonomy import runtime_ports
    from core.autonomy_delivery import send as deliver

    async def bound_delivery(*args, **kwargs):
        return await deliver(*args, pipeline=pipeline_registry.get(), **kwargs)

    monkeypatch.setattr(
        runtime_ports,
        "_ports",
        runtime_ports.AutonomyRuntimePorts(delivery_operation=bound_delivery),
    )


async def test_autonomy_rechecks_policy_after_waiting_for_conversation_gate(sandbox, monkeypatch):
    """R4/F3: revocation while a user turn holds the gate must prevent persistence and send."""
    from core.autonomy import talk_gate, store
    from core.conversation_gate import conversation_lock
    from channels import registry
    allowed = [True]
    channel = _Channel("inbox")
    monkeypatch.setattr(registry, "_channels", {"inbox":channel})
    pipeline = _FakePipeline()
    monkeypatch.setattr("core.pipeline_registry.get", lambda:pipeline)
    _bind_autonomy_delivery(monkeypatch)
    monkeypatch.setattr(talk_gate, "check", lambda *a, **k:("allow","ok") if allowed[0] else ("hard","permission_revoked"))
    monkeypatch.setattr("core.proactive.ledger.record_send", lambda *a, **k:None)
    async with conversation_lock("guard-owner"):
        task = asyncio.create_task(talk_gate.send("guard-owner","fixture_character","hello",source="test",run_id="guard-run"))
        for _ in range(5):
            await asyncio.sleep(0)
        assert store.load("guard-owner","fixture_character")["delivery_receipts"][-1]["status"]=="attempted"
        allowed[0] = False
    ok, reason = await asyncio.wait_for(task,2)
    assert not ok and reason == "permission_revoked"
    assert channel.sent == []


async def test_autonomy_rechecks_revocation_after_critical_write_wait(sandbox,monkeypatch):
    """A policy change during a critical-write await still stops channel delivery."""
    from core.autonomy import talk_gate,store
    from channels import registry
    entered,release=asyncio.Event(),asyncio.Event()
    allowed=[True]
    channel=_Channel("inbox")
    class WaitingPipeline(_FakePipeline):
        effects = property(lambda self: self)
        async def capture_critical(self,*args,**kwargs):
            entered.set();await release.wait()
            return await super().capture_critical(*args,**kwargs)
    monkeypatch.setattr(registry,"_channels",{"inbox":channel})
    monkeypatch.setattr("core.pipeline_registry.get",lambda:WaitingPipeline())
    _bind_autonomy_delivery(monkeypatch)
    monkeypatch.setattr(talk_gate,"check",lambda *a,**k:("allow","ok") if allowed[0] else ("hard","permission_revoked"))
    monkeypatch.setattr("core.proactive.ledger.record_send",lambda *a,**k:None)
    task=asyncio.create_task(talk_gate.send("guard-owner","fixture_character","hello",source="test",run_id="critical-guard-run"))
    await asyncio.wait_for(entered.wait(),2)
    allowed[0]=False;release.set()
    ok,reason=await asyncio.wait_for(task,2)
    assert not ok and reason=="permission_revoked"
    assert channel.sent==[]
    receipt=store.load("guard-owner","fixture_character")["delivery_receipts"][-1]
    assert receipt["persisted"] is True and receipt["reason_code"]=="permission_revoked"


async def test_autonomy_revocation_stops_later_channels_without_replaying_first(sandbox,monkeypatch):
    from core.autonomy import store,talk_gate
    from channels import registry
    allowed=[True]
    class First(_Channel):
        async def send(self,*args,**kwargs):
            await super().send(*args,**kwargs)
            allowed[0]=False
    first,second=First("first"),_Channel("second")
    monkeypatch.setattr(registry,"_channels",{"first":first,"second":second})
    monkeypatch.setattr("core.pipeline_registry.get",lambda:_FakePipeline())
    _bind_autonomy_delivery(monkeypatch)
    monkeypatch.setattr(talk_gate,"check",lambda *a,**k:("allow","ok") if allowed[0] else ("hard","permission_revoked"))
    monkeypatch.setattr("core.proactive.ledger.record_send",lambda *a,**k:None)
    assert await talk_gate.send("guard-owner","fixture_character","hello",source="test",run_id="partial-guard-run")== (True,"sent")
    assert len(first.sent)==1 and second.sent==[]
    receipt=store.load("guard-owner","fixture_character")["delivery_receipts"][-1]
    assert receipt["channels"]=={"first":"accepted","second":"failed"}


async def test_stale_desktop_activity_is_not_a_live_proactive_receiver(sandbox,monkeypatch):
    from core.autonomy import talk_gate,store
    from channels import registry
    from unittest.mock import AsyncMock
    pipeline=_FakePipeline()
    critical=AsyncMock(wraps=pipeline.effects.capture_critical)
    pipeline.effects.capture_critical=critical
    monkeypatch.setattr(registry,"_channels",{"desktop":_Channel("desktop")})
    monkeypatch.setattr("channels.desktop_ws.is_connected",lambda:False)
    monkeypatch.setattr("core.pipeline_registry.get",lambda:pipeline)
    _bind_autonomy_delivery(monkeypatch)
    monkeypatch.setattr(talk_gate,"check",lambda *a,**k:("allow","ok"))
    result=await talk_gate.send("guard-owner","fixture_character","hello",source="test",run_id="stale-desktop-run")
    assert result==(False,"no_delivery_channel")
    assert critical.await_count==0
    assert store.load("guard-owner","fixture_character")["delivery_receipts"]==[]


async def test_running_autonomy_job_observes_talk_revocation_while_waiting(sandbox,monkeypatch):
    """The real runner must refresh its talk grant, not retain its initial config."""
    from core.autonomy import runner,store,talk_gate
    from core.autonomy.models import Job,Run
    from core.conversation_gate import conversation_lock
    from channels import registry
    from types import SimpleNamespace
    uid,char_id="running-job-owner","fixture_character"
    state=store.load(uid,char_id);state["config"]["enabled"]=True;store.save(uid,char_id,state)
    channel=_Channel("inbox")
    monkeypatch.setattr(registry,"_channels",{"inbox":channel})
    monkeypatch.setattr("core.pipeline_registry.get",lambda:_FakePipeline())
    _bind_autonomy_delivery(monkeypatch)
    monkeypatch.setattr(runner,"_runtime_tools",lambda *a:([],{}))
    monkeypatch.setattr(runner,"_user_became_active_for_job",lambda job:False)
    monkeypatch.setattr(talk_gate,"check",lambda *a,**k:("allow","ok"))
    monkeypatch.setattr("core.proactive.ledger.record_send",lambda *a,**k:None)
    async def chat_turn(*args,**kwargs):
        return SimpleNamespace(tool_calls=[{"id":"synthetic-talk","name":"talk_owner","arguments":{"text":"synthetic current fact","reason":"synthetic observation"}}],continuation_items=[],assistant_message={})
    monkeypatch.setattr("core.llm_client.chat_turn",chat_turn)
    job=Job(uid=uid,char_id=char_id,source="autonomy")
    async with conversation_lock(uid):
        task=asyncio.create_task(runner._run_locked(job,state,Run(uid=uid,char_id=char_id,source="autonomy",job_id=job.id)))
        for _ in range(100):
            if store.load(uid,char_id)["delivery_receipts"]:break
            await asyncio.sleep(.01)
        assert store.load(uid,char_id)["delivery_receipts"][-1]["status"]=="attempted"
        fresh=store.load(uid,char_id);fresh["config"]["talk_enabled"]=False;store.save(uid,char_id,fresh)
    result=await asyncio.wait_for(task,3)
    assert result.talk_sent is False
    assert channel.sent==[]
    assert store.load(uid,char_id)["delivery_receipts"][-1]["reason_code"]=="autonomy_talk_disabled"


@pytest.mark.parametrize("schedule", [True, False])
async def test_post_process_scheduled_reports_actual_background_work(sandbox, schedule):
    """The slow-work flag follows admission after the mandatory critical write."""
    from starlette.background import BackgroundTasks
    from core.turn_sink import record_assistant_turn
    calls = []

    class Pipeline(_FakePipeline):
        effects = property(lambda self: self)
        async def run_deferred_effects(self, *args, **kwargs):
            calls.append("slow")

    background = BackgroundTasks()
    result = await record_assistant_turn(
        effects=Pipeline().effects, uid="schedule-owner", assistant_text="reply",
        source="user_chat", user_text="hello", fanout=[],
        schedule_slow=schedule,
        background_tasks=background,
    )
    await background()
    await asyncio.sleep(0)
    assert calls == (["slow"] if schedule else [])
    assert result.post_process_scheduled is schedule


@pytest.mark.asyncio
async def test_disabled_channel_cannot_send_even_when_active(monkeypatch):
    from channels import registry
    from core import client_channels, turn_sink

    channel = _Channel("desktop")
    monkeypatch.setattr(registry, "_channels", {"desktop": channel})
    monkeypatch.setattr(client_channels, "get_config", lambda: {"client_channels": {"desktop": False}})
    targets, failures = await turn_sink._fanout(assistant_text="fixture reply", uid="fixture_owner",
                                               fanout="desktop", behavior=None)
    assert channel.sent == []
    assert targets == [] and failures == {}


@pytest.mark.parametrize(
    ("source", "trigger_name", "user_text", "ws_connected", "expect_desktop"),
    [
        # USER_CHAT is never subject to the desktop broadcast-once filter.
        ("user_chat", None, "你好", False, True),
        # Proactive sources (trigger/sensor/watch) only reach desktop when the
        # WS is actually live; otherwise they must not fall back to
        # channel_queue.json (see test_proactive_turn_does_not_queue_to_desktop_*).
        ("trigger", "morning_greeting", None, True, True),
        ("trigger", "morning_greeting", None, False, False),
        ("sensor", "sensor_aware", None, True, True),
        ("watch", "hr_high", None, False, False),
    ],
)
async def test_record_assistant_turn_sources_success(
    monkeypatch, source, trigger_name, user_text, ws_connected, expect_desktop
):
    from channels import registry
    from core.turn_sink import record_assistant_turn

    channel = _Channel("desktop")
    registry.register(channel)
    monkeypatch.setattr("channels.desktop_ws.is_connected", lambda: ws_connected)

    result = await record_assistant_turn(
        assistant_text="在。",
        uid="uid1",
        source=source,
        trigger_name=trigger_name,
        user_text=user_text,
        fanout="all",
        effects=_FakePipeline().effects,
    )

    assert result.written_to_memory is True
    # Brief 37: emotion 字段现在只反映 critical 段的占位值（真实检测结果在
    # post_process_slow 里异步落进 mood_state，不再同步返回给调用方）。
    assert result.emotion == "neutral"
    if expect_desktop:
        assert result.fanout_targets == ["desktop"]
        assert channel.sent == [("在。", "uid1", None)]
    else:
        assert result.fanout_targets == []
        assert channel.sent == []


async def test_proactive_turn_does_not_queue_to_desktop_file_when_disconnected(monkeypatch, sandbox):
    """Bug fix：trigger/sensor/watch 等 proactive turn 在桌面 WS 未连接时，不应该
    写入 channel_queue.json 留到下次打开桌面端一次性补发——不管过了多久都会被
    当成"刚收到"弹出，很出戏。现在改成只广播一次，打不进直接静默丢弃；turn 仍然
    正常写入记忆/历史，只是不会晚点从队列里补投到桌面聊天窗口。"""
    from channels import registry
    from channels.desktop import DesktopChannel
    from core.turn_sink import TurnSource, record_assistant_turn

    registry.register(DesktopChannel())
    monkeypatch.setattr("channels.desktop_ws.is_connected", lambda: False)

    result = await record_assistant_turn(
        assistant_text="早安。",
        uid="owner",
        source=TurnSource.TRIGGER,
        trigger_name="morning_greeting",
        fanout="all",
        effects=_FakePipeline().effects,
    )

    assert "desktop" not in result.fanout_targets
    assert not sandbox.channel_queue().exists()


async def test_fanout_failure_does_not_block_other_channels():
    from channels import registry
    from core.turn_sink import TurnSource, record_assistant_turn

    broken = _Channel("broken", fail=True)
    ok = _Channel("ok")
    registry.register(broken)
    registry.register(ok)

    result = await record_assistant_turn(
        assistant_text="小心一点。",
        uid="uid2",
        source=TurnSource.TRIGGER,
        trigger_name="weather_alert",
        fanout="all",
        payload={"behavior": {"action_type": "notify", "params": {"text": "x"}}},
        effects=_FakePipeline().effects,
    )

    assert ok.sent == [
        ("小心一点。", "uid2", {"action_type": "notify", "params": {"text": "x"}})
    ]
    assert "broken" in result.fanout_failures
    assert result.fanout_targets == ["ok"]


async def test_mobile_mirror_is_persisted_before_slow_network_channel(sandbox, monkeypatch):
    from channels import registry
    import channels.mobile as mobile_module
    from core.turn_sink import _fanout, TurnSource

    mobile = mobile_module.MobileChannel()
    entered = asyncio.Event()
    release = asyncio.Event()

    class SlowChannel(_Channel):
        async def send(self, *args, **kwargs):
            entered.set()
            await release.wait()

    monkeypatch.setattr(registry, "_channels", {"slow": SlowChannel("slow"), "mobile": mobile})
    monkeypatch.setattr(mobile_module, "schedule_signal_publish", lambda item: None)
    task = asyncio.create_task(_fanout(
        assistant_text="fixture", uid="owner", fanout="all", behavior=None,
        source=TurnSource.USER_CHAT,
    ))
    try:
        await asyncio.wait_for(entered.wait(), timeout=1)
        assert [item["content"] for item in await mobile.poll()] == ["fixture"]
    finally:
        release.set()
        await task


@pytest.mark.parametrize("failed_file", ["mobile_queue", "mobile_queue_seq"])
@pytest.mark.parametrize("failure_mode", ["false", "exception"])
@pytest.mark.parametrize("source", ["user_chat", "trigger"])
async def test_mobile_durable_failure_reaches_turn_result(
    sandbox, monkeypatch, failed_file, failure_mode, source
):
    from channels import registry
    import channels.mobile as mobile_module
    from core.turn_sink import record_assistant_turn

    ok = _Channel("ok")
    mobile = mobile_module.MobileChannel()
    assert mobile.is_active is False
    monkeypatch.setattr(registry, "_channels", {"mobile": mobile, "ok": ok})
    signals = []
    monkeypatch.setattr(mobile_module, "schedule_signal_publish", signals.append)
    real_write = mobile_module.safe_write_json

    def fail_write(path, data):
        if path == getattr(sandbox, failed_file)():
            if failure_mode == "exception":
                raise OSError("injected persistence failure")
            return False
        return real_write(path, data)

    monkeypatch.setattr(mobile_module, "safe_write_json", fail_write)
    result = await record_assistant_turn(
        assistant_text="reply",
        uid="owner",
        source=source,
        user_text="hello" if source == "user_chat" else None,
        trigger_name="reminder" if source == "trigger" else None,
        fanout="all",
        effects=_FakePipeline().effects,
    )

    assert result.written_to_memory is True
    assert result.fanout_targets == ["ok"]
    assert set(result.fanout_failures) == {"mobile"}
    assert "persist" in result.fanout_failures["mobile"]
    assert ok.sent == [("reply", "owner", None)]
    assert signals == []
    assert not sandbox.mobile_queue().exists()


async def test_capture_turn_failure_enqueues_retry(sandbox, monkeypatch):
    from core.pipeline import Pipeline
    from core.turn_sink import TurnSource, record_assistant_turn

    enqueued = []

    def fake_enqueue(task_type, payload):
        enqueued.append((task_type, payload))

    def fail_capture(*args, **kwargs):
        raise RuntimeError("capture failed")

    monkeypatch.setattr("core.post_process.slow_queue.enqueue", fake_enqueue)
    monkeypatch.setattr("core.memory.fixation_pipeline.capture_turn", fail_capture)
    monkeypatch.setattr("core.memory.mood_state.update", lambda *args, **kwargs: None)

    from core.write_envelope import stamp_trigger
    from core.event_context import EventContext
    from core.memory.scope import MemoryScope
    pipeline = Pipeline(_MockCharacter(), lore_engine=None)
    event_context = EventContext.from_ingress(
        uid="uid3", char_id="companion", ingress_event_id="ingress-retry",
        dedupe_key="dedupe-retry", source="scheduler", channel="system", kind="trigger",
    )
    result = await record_assistant_turn(
        assistant_text="嗯。",
        uid="uid3",
        source=TurnSource.TRIGGER,
        trigger_name="night_reminder",
        fanout=[],
        effects=pipeline.effects,
        envelope=stamp_trigger(),
        char_id="companion",
        frozen_scope=MemoryScope.reality_scope("uid3", "companion"),
        event_context=event_context,
    )

    assert result.written_to_memory is False
    retry = [item for item in enqueued if item[0] == "capture_turn_retry"]
    assert retry, f"expected capture_turn_retry in {enqueued}"
    assert retry[0][1]["trigger_name"] == "night_reminder"
    restored = EventContext.from_payload(retry[0][1]["event_context"])
    assert restored.ingress_event_id == "ingress-retry"
    assert restored.turn_id == result.turn_id


async def test_sink_forwards_frozen_scope_pending_files_and_target_to_effect_owner(sandbox):
    """Retain QQ capture metadata while writing only the ingress-frozen bucket."""
    from pathlib import Path
    from types import SimpleNamespace
    from tests.fixtures.public_assets import TEST_CHAR_ID, TEST_PEER_CHAR_ID
    from core.memory import pending_perception, short_term
    from core.memory.scope import MemoryScope
    from core.pipeline import Pipeline
    from core.post_process.turn_effects import TurnEffects
    from core.turn_sink import record_assistant_turn
    from core.write_envelope import stamp_user_chat

    runtime = Pipeline(SimpleNamespace(name="Fixture Companion"), None, active_character_id=TEST_CHAR_ID)
    received = {}

    class ObservedEffects(TurnEffects):
        async def capture_critical(self, *args, **kwargs):
            received.update(kwargs)
            return await super().capture_critical(*args, **kwargs)

    runtime.effects = ObservedEffects(resolve_scope=runtime.character_state.reality_scope,
                                      is_active_character=runtime.character_state.is_active_character)
    pending_perception.write("fixture perception")
    _, pending = pending_perception.read_and_mark()
    assert pending and all(Path(path).exists() for path in pending)
    frozen = MemoryScope.reality_scope("capture-contract", TEST_PEER_CHAR_ID)
    result = await record_assistant_turn(
        uid=frozen.uid, assistant_text="reply", user_text="hello", source="user_chat",
        effects=runtime.effects, frozen_scope=frozen, char_id=TEST_PEER_CHAR_ID,
        pending_paths=pending, target_id="fixture-target", envelope=stamp_user_chat(),
        fanout=[], schedule_slow=False,
    )
    assert result.written_to_memory is True
    assert received["frozen_scope"] == frozen
    assert received["target_id"] == "fixture-target"
    assert not any(Path(path).exists() for path in pending)
    assert [row["content"] for row in short_term.load(frozen.uid, char_id=TEST_PEER_CHAR_ID)] == ["hello", "reply"]
    assert short_term.load(frozen.uid, char_id=TEST_CHAR_ID) == []


@pytest.mark.parametrize("conflict", ["character", "owner", "domain", "event_owner", "event_character"])
async def test_sink_rejects_conflicting_identity_before_any_effect(sandbox, monkeypatch, conflict):
    """A rejected turn must preserve pending artifacts and never write or deliver."""
    from unittest.mock import AsyncMock, Mock
    from core.memory.scope import MemoryScope
    from core.event_context import EventContext
    from core.tools import chat_artifacts
    from core.turn_sink import record_assistant_turn
    from channels import registry
    from tests.fixtures.public_assets import TEST_CHAR_ID, TEST_PEER_CHAR_ID

    scope = MemoryScope.reality_scope("sink-owner", TEST_CHAR_ID)
    uid, char_id = scope.uid, scope.character_id
    if conflict == "character":
        char_id = TEST_PEER_CHAR_ID
    elif conflict == "owner":
        uid = "other-owner"
    elif conflict == "domain":
        scope = MemoryScope.dream_scope(uid, char_id, "fixture-world")
    context = EventContext.from_ingress(
        uid="other-owner" if conflict == "event_owner" else uid,
        char_id=TEST_PEER_CHAR_ID if conflict == "event_character" else char_id,
        ingress_event_id="fixture-ingress", dedupe_key="fixture-dedupe",
        source="user_chat", channel="mobile", kind="user_message",
    )
    effects = _FakePipeline()
    effects.capture_critical = AsyncMock(wraps=effects.capture_critical)
    effects.run_deferred_effects = AsyncMock(wraps=effects.run_deferred_effects)
    started = Mock()
    monkeypatch.setattr("core.session_scope.mark_request_side_effects_started", started)
    channel = _Channel("mobile")
    monkeypatch.setattr(registry, "_channels", {"mobile": channel})
    artifact = {"id": "fixture-pending-artifact"}
    token = chat_artifacts._turn_artifacts.set([artifact])
    try:
        with pytest.raises(ValueError, match="scope"):
            await record_assistant_turn(
                uid=uid, char_id=char_id, frozen_scope=scope, event_context=context,
                assistant_text="reply", user_text="hello", source="user_chat",
                effects=effects, schedule_slow=False,
            )
        started.assert_not_called()
        assert chat_artifacts.peek_turn_artifacts() == [artifact]
        effects.capture_critical.assert_not_called()
        effects.run_deferred_effects.assert_not_called()
        assert channel.sent == []
    finally:
        chat_artifacts._turn_artifacts.reset(token)


async def test_conversation_gate_serializes_concurrent_turns():
    from core.turn_sink import TurnSource, record_assistant_turn

    pipeline = _FakePipeline(delay=0.05)
    await asyncio.gather(
        record_assistant_turn(
            assistant_text="一",
            uid="same",
            source=TurnSource.TRIGGER,
            trigger_name="random_message",
            fanout=[],
            effects=pipeline.effects,
        ),
        record_assistant_turn(
            assistant_text="二",
            uid="same",
            source=TurnSource.TRIGGER,
            trigger_name="weather_alert",
            fanout=[],
            effects=pipeline.effects,
        ),
    )

    assert pipeline.max_active == 1


async def test_bypass_gate_skips_conversation_gate():
    from core.turn_sink import TurnSource, record_assistant_turn

    pipeline = _FakePipeline(delay=0.05)
    await asyncio.gather(
        record_assistant_turn(
            assistant_text="一",
            uid="same-bypass",
            source=TurnSource.WATCH,
            trigger_name="hr_critical",
            fanout=[],
            bypass_gate=True,
            effects=pipeline.effects,
        ),
        record_assistant_turn(
            assistant_text="二",
            uid="same-bypass",
            source=TurnSource.WATCH,
            trigger_name="hr_critical",
            fanout=[],
            bypass_gate=True,
            effects=pipeline.effects,
        ),
    )

    assert pipeline.max_active == 2


# ── exclude_origin_channel ────────────────────────────────────────────────────

async def test_fanout_excludes_origin_channel():
    """fanout="all" + exclude_origin_channel="desktop" 时，
    desktop channel 不被调用，mobile channel 被调用。"""
    from channels import registry
    from core.turn_sink import TurnSource, record_assistant_turn

    desktop = _Channel("desktop")
    mobile = _Channel("mobile")
    registry.register(desktop)
    registry.register(mobile)

    result = await record_assistant_turn(
        assistant_text="回复内容",
        uid="owner",
        source=TurnSource.USER_CHAT,
        user_text="用户消息",
        fanout="all",
        bypass_gate=True,
        exclude_origin_channel="desktop",
        effects=_FakePipeline().effects,
    )

    assert "mobile" in result.fanout_targets
    assert "desktop" not in result.fanout_targets
    assert mobile.sent == [("回复内容", "owner", None)]
    assert desktop.sent == []


async def test_fanout_all_without_exclude_sends_to_all():
    """exclude_origin_channel=None 时，所有活跃 channel 均被调用（原有行为不变）。"""
    from channels import registry
    from core.turn_sink import TurnSource, record_assistant_turn

    desktop = _Channel("desktop")
    mobile = _Channel("mobile")
    registry.register(desktop)
    registry.register(mobile)

    result = await record_assistant_turn(
        assistant_text="回复内容",
        uid="owner",
        source=TurnSource.USER_CHAT,
        user_text="用户消息",
        fanout="all",
        bypass_gate=True,
        exclude_origin_channel=None,
        effects=_FakePipeline().effects,
    )

    assert set(result.fanout_targets) == {"desktop", "mobile"}
    assert desktop.sent == [("回复内容", "owner", None)]
    assert mobile.sent == [("回复内容", "owner", None)]


async def test_user_chat_reaches_offline_mobile_queue(sandbox):
    """QQ/微信式横幅：手机与桌宠共用 /desktop/chat（channel_name 恒为 "desktop"，
    见 admin/routers/chat.py），所以哪怕这条回复就是回给手机自己发的消息，只要
    mobile channel 当前读作离线（is_active=False，例如用户发完就切后台，poll 已经
    停了），也必须落进 mobile_queue.json + 触发中继信号，而不是只有 trigger/sensor/
    watch 才有这个待遇。Android 端 onResume() 会整个停掉 MobileNotificationService，
    所以这里不会在前台重复弹通知——见 core/turn_sink.py::_fanout 里的说明。"""
    from channels import registry
    from channels.mobile import MobileChannel
    from core.turn_sink import TurnSource, record_assistant_turn

    mobile = MobileChannel()
    # 显式不调用 mobile.set_active(True)：模拟用户发完消息立刻切后台、
    # is_active 已经过期/从未激活的场景。
    registry.register(mobile)

    result = await record_assistant_turn(
        assistant_text="在的，怎么了。",
        uid="owner",
        source=TurnSource.USER_CHAT,
        user_text="你在吗",
        fanout="all",
        bypass_gate=True,
        effects=_FakePipeline().effects,
    )

    assert "mobile" in result.fanout_targets
    queue = json.loads(sandbox.mobile_queue().read_text(encoding="utf-8"))
    assert queue[0]["content"] == "在的，怎么了。"


async def test_mobile_live_origin_keeps_durable_mirror_and_desktop_fanout(sandbox):
    """实时排除 mobile 不得取消同一 turn 的 durable mobile 副本。"""
    from channels import registry
    from channels.mobile import MobileChannel
    from core.turn_sink import TurnSource, record_assistant_turn

    desktop = _Channel("desktop")
    mobile = MobileChannel()
    registry.register(desktop)
    registry.register(mobile)

    result = await record_assistant_turn(
        assistant_text="手机回复",
        uid="owner",
        source=TurnSource.USER_CHAT,
        user_text="手机消息",
        fanout="all",
        bypass_gate=True,
        exclude_origin_channel="mobile",
        durable_mobile_mirror=True,
        effects=_FakePipeline().effects,
    )

    queue = json.loads(sandbox.mobile_queue().read_text(encoding="utf-8"))
    assert result.fanout_targets == ["mobile", "desktop"]
    assert desktop.sent == [("手机回复", "owner", None)]
    assert len(queue) == 1
    assert queue[0]["id"] == result.turn_id == "turn-手机消息"


async def test_mobile_fanout_queue_id_matches_turn_id(sandbox):
    from channels import registry
    from channels.mobile import MobileChannel
    from core.turn_sink import TurnSource, record_assistant_turn

    mobile = MobileChannel()
    mobile.set_active(True)
    registry.register(mobile)

    result = await record_assistant_turn(
        assistant_text="proactive message",
        uid="owner",
        source=TurnSource.TRIGGER,
        trigger_name="scheduler_message",
        fanout="mobile",
        effects=_FakePipeline().effects,
    )

    queue = json.loads(sandbox.mobile_queue().read_text(encoding="utf-8"))
    assert queue[0]["id"] == result.turn_id == "turn-scheduler_message"
    assert queue[0]["turn_id"] == result.turn_id == result.msg_id


class _PipelineWithoutTurnId(_FakePipeline):
    effects = property(lambda self: self)
    async def capture_critical(self, uid, content, reply, **kwargs):
        result = await super().capture_critical(uid, content, reply, **kwargs)
        result.pop("turn_id", None)
        return result

    async def run_deferred_effects(self, uid, content, reply, critical_result, **kwargs):
        return {"emotion": "gentle", "turn_id": critical_result.get("turn_id", "")}


async def test_mobile_fanout_mints_transport_id_without_turn_id_or_desktop(monkeypatch, sandbox):
    """Desktop WS 未连且 critical 未落 turn_id 时，队列仍须有可对账的不透明身份。"""
    from channels import registry
    from channels.mobile import MobileChannel
    from core.turn_sink import TurnSource, record_assistant_turn, _reset_identity_observability_for_tests

    _reset_identity_observability_for_tests()
    monkeypatch.setattr("channels.desktop_ws.is_connected", lambda: False)
    mobile = MobileChannel()
    mobile.set_active(True)
    registry.register(mobile)

    result = await record_assistant_turn(
        assistant_text="offline reply",
        uid="owner",
        source=TurnSource.TRIGGER,
        trigger_name="scheduler_message",
        fanout="mobile",
        effects=_PipelineWithoutTurnId().effects,
    )

    queue = json.loads(sandbox.mobile_queue().read_text(encoding="utf-8"))
    assert result.turn_id == ""
    assert result.msg_id
    assert queue[0]["id"] == queue[0]["turn_id"] == result.msg_id
    from core.turn_sink import identity_observability
    snapshot = identity_observability()
    assert snapshot["attempted"] == 1
    assert snapshot["generated_transport_id"] == 1
    assert snapshot["empty_transport_id"] == 0
    assert "content" not in snapshot
    assert "reply" not in snapshot


def test_chat_identity_observability_endpoint_is_content_free(sandbox, monkeypatch):
    from admin import auth
    from admin.admin_server import app
    from core.turn_sink import identity_observability, _reset_identity_observability_for_tests
    from fastapi.testclient import TestClient

    _reset_identity_observability_for_tests()
    monkeypatch.setattr(auth, "resolve_token", lambda token: auth.TokenInfo("obs", frozenset({token})))
    with TestClient(app, raise_server_exceptions=False) as client:
        denied = client.get("/observability/chat-identity")
        assert denied.status_code == 401
        allowed = client.get(
            "/observability/chat-identity",
            headers={"Authorization": "Bearer state.read"},
        )
    assert allowed.status_code == 200
    body = allowed.json()
    assert body == identity_observability()
    assert set(body) >= {
        "scope",
        "attempted",
        "persisted_turn_id",
        "generated_transport_id",
        "empty_transport_id",
        "persisted_coverage",
        "transport_coverage",
    }
    assert "content" not in body
    assert "reply" not in body


async def test_fanout_exclude_does_not_affect_named_fanout():
    """fanout 指定具体名称时，exclude_origin_channel 不产生影响。"""
    from channels import registry
    from core.turn_sink import TurnSource, record_assistant_turn

    desktop = _Channel("desktop")
    registry.register(desktop)

    result = await record_assistant_turn(
        assistant_text="回复内容",
        uid="owner",
        source=TurnSource.USER_CHAT,
        user_text="用户消息",
        fanout="desktop",
        bypass_gate=True,
        exclude_origin_channel="desktop",
        effects=_FakePipeline().effects,
    )

    # fanout 指定的是具体 channel 名称（非 "all"），exclude 不过滤
    assert "desktop" in result.fanout_targets
    assert desktop.sent == [("回复内容", "owner", None)]


# ── Narrative segments fanout tests ──────────────────────────────────────────
#
# All three tests use the *real* DesktopChannel so that push_message is called
# through the actual channel.send() path.  push_message and push_segments are
# monkeypatched at the desktop_ws module level to capture calls.

async def test_message_segments_fanout_with_say(desktop_wire):
    """message_segments envelope 正确发出，包含 say segment，msg_id 与 channel_message 共享。"""
    from core.turn_sink import record_assistant_turn

    await record_assistant_turn(
        assistant_text="她说：<say>你好</say>",
        uid="uid_seg",
        source="user_chat",
        user_text="hello",
        fanout="all",
        effects=_FakePipeline().effects,
    )

    message, = [frame for frame in desktop_wire if frame["type"] == "channel_message"]
    seg, = [frame for frame in desktop_wire if frame["type"] == "message_segments"]

    # msg_id is shared between channel_message and message_segments
    assert seg["msg_id"] is not None
    assert message["msg_id"] == seg["msg_id"]
    assert seg["msg_id"] == "turn-hello"

    # content has no tag markup
    assert "<say>" not in seg["content"]
    assert "</say>" not in seg["content"]
    assert "你好" in seg["content"]

    # segments contain a say entry with correct text
    say_segs = [s for s in seg["segments"] if s["type"] == "say"]
    assert len(say_segs) == 1
    assert say_segs[0]["text"] == "你好"


async def test_message_segments_exception_does_not_block_main_flow(monkeypatch, desktop_wire):
    """push_segments 抛异常时，主流程不中断，channel_message 仍已发出，TurnResult 有效。"""
    from core.turn_sink import record_assistant_turn

    async def failing_push_segments(*args, **kwargs):
        raise RuntimeError("segments fanout boom")

    monkeypatch.setattr("channels.desktop_ws.push_segments", failing_push_segments)

    # Must not raise
    result = await record_assistant_turn(
        assistant_text="普通回复",
        uid="uid_exc",
        source="user_chat",
        user_text="test",
        fanout="all",
        effects=_FakePipeline().effects,
    )

    # Original channel_message was delivered
    frame, = desktop_wire
    assert (frame["type"], frame["content"]) == ("channel_message", "普通回复")
    # TurnResult reflects successful write and fanout
    assert result.written_to_memory is True
    assert "desktop" in result.fanout_targets
    assert result.fanout_failures == {}


async def test_message_segments_plain_text(desktop_wire):
    """无标签普通文本仍发送 message_segments，segments 为单个 narration，content 等于原文。"""
    from core.turn_sink import record_assistant_turn

    raw = "普通的一句话，没有任何标签。"
    await record_assistant_turn(
        assistant_text=raw,
        uid="uid_plain",
        source="user_chat",
        user_text="hi",
        fanout="all",
        effects=_FakePipeline().effects,
    )

    seg, = [frame for frame in desktop_wire if frame["type"] == "message_segments"]

    # content equals original text (no tags to strip)
    assert seg["content"] == raw

    # single segment — markdown path classifies plain text as "say"
    assert len(seg["segments"]) == 1
    assert seg["segments"][0]["type"] == "say"
    assert seg["segments"][0]["text"] == raw
