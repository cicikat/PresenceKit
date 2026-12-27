from __future__ import annotations

import asyncio
import time

import pytest
from pydantic import ValidationError

from core.activity import store
from core.activity.minecraft import MinecraftError, MinecraftService
from core.activity.minecraft_companion import Plan
from core.activity.minecraft_settings import MinecraftSettings


def test_daylight_changes_supply_trip_and_pickup_priority():
    from core.activity.minecraft_survival import select
    from core.activity.minecraft_proactive import Moments

    cfg = MinecraftSettings(allow_wood=True, allow_exploration=True, allow_survival=True)
    game = dict(daylight="day", health=20, owner_distance=6, survival={"activity": "idle"})
    assert select(cfg, game) == ("find_tree", {})
    dusk = {**game, "daylight": "dusk"}
    moments = Moments()
    moments.observe({"game": game}, {"game": dusk})
    assert "sunset" in moments.events
    assert select(cfg, dusk) == ("accompany", {})
    game.update(dropped_items=[{"entity_id": 4, "offered": True}])
    assert select(cfg, game) == ("find_tree", {})
    cfg.allow_pickup = True
    assert select(cfg, game) == ("pickup", {"entity_id": 4})
    game.update(threats=[{"name": "creeper"}])
    assert select(cfg, game) is None


def test_chat_sees_latest_physical_outcome_after_fast_acceptance():
    from core.activity.minecraft_context import live_facts

    fast = {"action": "pickup", "receipt": {"command_id": "a", "status": "running"}}
    snapshot = {"game": {"recent_pickups": [{"name": "bread"}]},
                "receipts": [{"command_id": "a", "status": "succeeded"}]}
    facts = live_facts(snapshot, fast)
    assert facts["current"] is None
    assert facts["decision"]["receipt"]["status"] == "succeeded"
    assert facts["game"]["recent_pickups"] == [{"name": "bread"}]


class FakeBridge:
    def __init__(self):
        self.calls = []
        self.session = None
        self.events = []

    async def request(self, method, path, payload=None):
        self.calls.append((path, payload))
        if path == "/v1/connect":
            self.session = payload["session_id"]
        if path.startswith("/v1/events"):
            return {"connection_epoch": "fixture-epoch", "events": self.events}
        if path == "/v1/commands":
            return {"command_id": payload["command_id"], "status": "succeeded"}
        return {"protocol_version": 1, "connection_epoch": "fixture-epoch", "session_id": self.session,
                "status": "connected", "observed_at": int(time.time() * 1000), "game": {"health": 20}}


@pytest.fixture
def runtime(sandbox, monkeypatch):
    monkeypatch.setattr("core.activity.minecraft.readiness", lambda cfg: "ready" if cfg.enabled else "disabled")
    cfg = {"minecraft": MinecraftSettings(enabled=True, host="localhost", version="1.21.1",
                                             username="FixtureBody", auth="offline",
                                             owner_uuid="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa").model_dump()}
    bridge = FakeBridge()
    principal = ["test_owner", "fixture_character"]
    async def planner(*args):
        return Plan(reply="我会跟上你。", action="follow")
    service = MinecraftService(config=lambda: cfg, principal=lambda: tuple(principal),
                               bridge_factory=lambda _: bridge, planner=planner)
    service.worker_alive = True
    return service, bridge, cfg, principal


@pytest.mark.asyncio
async def test_pickup_while_speaking_updates_reply_before_sending(runtime):
    service, bridge, _, _ = runtime

    async def speak(uid, char, session, text, facts):
        if not facts["game"].get("recent_pickups"):
            service.snapshot = {**service.snapshot, "game": {"health": 20, "recent_pickups": [{"name": "bread"}]}}
            return Plan(reply="我已经有了。")
        return Plan(reply="面包收到了。")

    service.planner = speak
    await service.start()
    result = await service.chat("刚扔给你的面包收到了吗？")
    assert result["reply"] == "面包收到了。"
    assert [d["action"] for p, d in bridge.calls if p == "/v1/commands"] == ["say"]
    await service.close()


@pytest.mark.asyncio
async def test_activity_chat_does_not_write_main_memory(runtime, sandbox):
    service, bridge, _, _ = runtime
    before = {p for p in sandbox._base.rglob("*") if p.is_file()}
    started = await service.start()
    await service.chat("跟着我")
    paths = [str(p.relative_to(sandbox._base)).replace("\\", "/") for p in sandbox._base.rglob("*") if p.is_file() and p not in before]
    assert paths and all(p.startswith("runtime/activity/") for p in paths)
    assert any(p.endswith("transcript.jsonl") for p in paths)
    assert [p[1]["action"] for p in bridge.calls if p[0] == "/v1/commands"] == ["follow", "say"]
    await service.close()
    assert store.load_session("fixture_character", "test_owner", "minecraft", started["session_id"]).status == "closed"


@pytest.mark.asyncio
async def test_settings_and_principal_changes_revoke_before_next_action(runtime):
    service, bridge, cfg, principal = runtime
    await service.start()
    principal[1] = "other_character"
    await service.tick()
    assert service.binding is None
    assert any(path == "/v1/disconnect" for path, _ in bridge.calls)
    with pytest.raises(MinecraftError, match="no_active_session"):
        await service.command("follow")


@pytest.mark.asyncio
async def test_late_model_plan_cannot_restart_after_owner_stop(runtime):
    service, bridge, _, _ = runtime
    entered, release = asyncio.Event(), asyncio.Event()
    async def planner(*args):
        entered.set(); await release.wait()
        return Plan(reply="我来了。", action="follow")
    service.planner = planner
    await service.start()
    task = asyncio.create_task(service.chat("跟随"))
    await entered.wait()
    await service.command("stop")
    release.set()
    with pytest.raises(MinecraftError, match="stale_plan"):
        await task
    assert [p[1]["action"] for p in bridge.calls if p[0] == "/v1/commands"] == ["stop"]


@pytest.mark.asyncio
async def test_capability_and_budget_gates_preserve_emergency_stop(runtime):
    service, bridge, cfg, _ = runtime
    await service.start()
    with pytest.raises(MinecraftError, match="capability_disabled"):
        await service.command("defend")
    service.binding.model_calls = 120
    with pytest.raises(MinecraftError, match="model_budget_unavailable"):
        await service.chat("你好")
    assert (await service.chat("停下"))["receipt"]["status"] == "succeeded"


@pytest.mark.asyncio
async def test_concurrent_start_and_chat_are_bounded(runtime):
    service, _, _, _ = runtime
    results = await asyncio.gather(service.start(), service.start(), return_exceptions=True)
    assert sum(isinstance(r, dict) for r in results) == 1
    assert sum(isinstance(r, MinecraftError) for r in results) == 1
    service.model_busy = True
    with pytest.raises(MinecraftError, match="model_busy"):
        await service.chat("你好")
    assert (await service.chat("停止"))["receipt"]


@pytest.mark.asyncio
async def test_stale_bridge_epoch_closes_session(runtime):
    service, bridge, _, _ = runtime
    await service.start()
    service.binding.epoch = "old-epoch"
    await service.tick()
    assert service.binding is None


def test_settings_reject_remote_bridge_unknown_authority_and_invalid_uuid():
    for bad in ({"bridge_url": "http://example.com:80"}, {"shell": "x"}, {"owner_uuid": "player-name"}):
        with pytest.raises(ValidationError):
            MinecraftSettings(**bad)


def test_registry_backend_only_no_client_commands_or_main_memory():
    from core.activity.registry import get_activity_meta
    meta = get_activity_meta("minecraft")
    assert meta and not meta.enabled and not meta.frontend_key and not meta.tauri_commands
    assert meta.memory_policy.main_memory == "episodic"
    assert not meta.memory_policy.writes_hidden_state


def test_plan_rejects_arbitrary_action_and_authority():
    with pytest.raises(ValidationError):
        Plan(reply="ok", action="shell")
    with pytest.raises(ValidationError):
        Plan(reply="ok", token="x")
    with pytest.raises(ValidationError):
        Plan(reply="/op player", action="follow")
    with pytest.raises(ValidationError):
        Plan(reply="ok", action="follow", params={"host": "bad"})


def test_offline_name_rejects_invalid_java_login_packet():
    from core.activity.minecraft_settings import MinecraftSettings
    for name in ("a" * 17, "invalid name", "角色"):
        with pytest.raises(ValidationError):
            MinecraftSettings(auth="offline", username=name)
    assert MinecraftSettings(auth="offline", username="PresenceTest").username == "PresenceTest"


def test_default_bridge_credential_survives_normal_backend_restart(tmp_path, monkeypatch):
    from core.activity.minecraft_settings import bridge_token
    monkeypatch.delenv("PRESENCEKIT_MINECRAFT_TOKEN_FILE", raising=False)
    monkeypatch.setattr("core.config_loader.get_config_path", lambda: tmp_path / "config.yaml")
    assert bridge_token() == ""
    (tmp_path / ".env.minecraft.bridge-token").write_bytes(b"x" * 32)
    assert bridge_token() == "x" * 32


def test_model_json_fence_keeps_strict_action_authority():
    from core.activity.minecraft_companion import parse_plan
    assert parse_plan('```json\n{"reply":"好。","action":"follow"}\n```').action == "follow"
    for raw in ('我来了 {"reply":"好。"}', '```json\n{"reply":"好。","action":"shell"}\n```'):
        with pytest.raises(ValidationError):
            parse_plan(raw)


@pytest.mark.asyncio
async def test_collection_grant_and_bounds_checked_before_bridge(runtime):
    service, bridge, cfg, _ = runtime
    await service.start()
    with pytest.raises(MinecraftError, match="capability_disabled"):
        await service.command("collect_iron", {"count": 1, "radius": 4})
    cfg["minecraft"]["allow_mining"] = True
    # Config changes revoke the previous session; new authority requires a new session.
    await service.close(); await service.start()
    with pytest.raises(MinecraftError, match="invalid_params"):
        await service.command("collect_iron", {"count": 9, "radius": 4})
    assert (await service.command("collect_iron", {"count": 1, "radius": 4}))["status"] == "succeeded"


@pytest.mark.asyncio
@pytest.mark.parametrize("trees,action", [([], "find_tree"), ([{"name": "oak_log"}], "chop_tree")])
async def test_game_suggestion_starts_work_before_speech_and_passes_receipt(runtime, trees, action):
    """Suggestions without movement keywords must reach judgement and never start two jobs."""
    from core.activity.minecraft_reaction import Decision
    service, bridge, cfg, _ = runtime
    cfg["minecraft"].update(reaction_enabled=True, allow_wood=True, allow_exploration=True)
    async def judge(char, context, text):
        assert text == "我们是不是应该去砍树？"
        assert action in context["allowed_actions"]
        assert ("chop_tree" in context["allowed_actions"]) == bool(trees)
        return Decision(action=action)
    async def speak(*args):
        assert bridge.calls[-1][1]["action"] == action
        assert args[-1]["decision"]["receipt"]["status"] == "running"
        return Plan(reply="一起吧。", action="follow")
    request = bridge.request
    async def observe(method, path, payload=None):
        result = await request(method, path, payload)
        if path == "/v1/commands" and payload["action"] != "say":
            return {**result, "action": payload["action"], "status": "running"}
        return {**result, "game": {"health":20, "visible_trees": trees}}
    service.planner, service.reactor, bridge.request = speak, judge, observe
    await service.start()
    bridge.events = [{"seq":1, "text":"我们是不是应该去砍树？"}]
    await service.tick()
    await service.chat_task
    assert [p["action"] for path,p in bridge.calls if path == "/v1/commands"] == [action, "say"]
    await service.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("decision", ["ask_main", "timeout", "breaker_open", "budget"])
async def test_unanswered_player_question_goes_to_main_without_interrupting_work(runtime, decision):
    """Unknown questions always get a main-model answer, never a speculative command."""
    from core.activity.minecraft_reaction import Decision, ReactionUnavailable
    service, bridge, cfg, _ = runtime
    cfg["minecraft"].update(reaction_enabled=True, allow_mining=True)
    question = "这个附魔为什么打不上去呀"
    async def judge(char, context, text):
        assert "ask_main" in context["allowed_actions"]
        if decision == "timeout":
            raise asyncio.TimeoutError
        if decision == "breaker_open":
            raise ReactionUnavailable(decision)
        return Decision(action="ask_main")
    async def speak(*args):
        assert args[-2] == question
        assert args[-1]["decision"]["handoff"] == ("player_question" if decision == "ask_main" else "judgement_unavailable")
        assert args[-1]["current"]["action"] == "collect_iron"
        return Plan(reply="你想把哪两种附魔放在一起？", action="stop")
    request = bridge.request
    async def observe(*args):
        return {**await request(*args), "current":{"command_id":"active", "action":"collect_iron"}}
    service.planner, service.reactor, bridge.request = speak, judge, observe
    await service.start()
    if decision == "budget":
        service.binding.reaction_calls = cfg["minecraft"]["reaction_calls_per_session"]
    bridge.events = [{"seq":1,"text":question}]
    await service.tick()
    await service.chat_task
    assert [(p["action"],p["params"]) for path,p in bridge.calls if path == "/v1/commands"] == [
        ("say", {"text":"你想把哪两种附魔放在一起？"})]
    await service.close()


DRAWING = {"direction":"east", "palette":{"A":"cherry_planks","B":"stone"},
           "layers":[["AAAA","AAAA","AAAA"],["A.AA","A..A","AAAA"],
                     ["A.AA","A..A","AAAA"],["BBBB","BBBB","BBBB"]]}


@pytest.mark.asyncio
@pytest.mark.parametrize("selection,params", [
    ("collect_iron_2", {"count":2, "radius":8}),
    ("plan_home", {"design":DRAWING}),
])
async def test_decision_selects_parameters_and_main_model_gets_real_context(runtime, monkeypatch, selection, params):
    """Two real routes, one command. The main model sees a failed preflight and the correct memory scope."""
    from types import SimpleNamespace
    from core.activity import minecraft_companion as companion
    from core.memory import short_term
    service, bridge, cfg, (uid, cid) = runtime
    cfg["minecraft"].update(reaction_enabled=True, allow_mining=True, allow_building=True)
    service.planner = None
    monkeypatch.setattr("core.model_registry.get_model_client", lambda *a, **kw: SimpleNamespace(api_protocol="chat"))
    monkeypatch.setattr(companion, "load", lambda _: SimpleNamespace(description="角色设定"))
    monkeypatch.setattr(companion, "get_char_name", lambda _: "同伴")
    monkeypatch.setattr(companion, "get_user_display_name", lambda: "玩家")
    short_term.append(uid, "user", "现实里的清晨", char_id=cid)
    short_term.append(uid, "user", "无关对话", char_id="somebody_else")
    async def identity(user, *, char_id):
        assert (user, char_id) == (uid, cid)
        return "喜欢绣球花"
    monkeypatch.setattr("core.memory.user_identity.format_for_prompt", identity)
    calls = []
    async def reply(messages, **kwargs):
        calls.append((kwargs["call_category"], messages))
        if kwargs["call_category"] == "minecraft_reaction":
            return '{"action":"' + selection + '"}'
        if messages[0].get("_layer")=="minecraft_architect":
            import json
            return json.dumps(DRAWING)
        return "这里不合适，再看看吧。"
    monkeypatch.setattr(companion.llm_client, "chat", reply)
    request = bridge.request
    async def observe(method, path, payload=None):
        result = await request(method, path, payload)
        if path == "/v1/commands" and payload["action"] != "say":
            return {**result, "status":"failed", "error":"fixture_refusal"}
        return result
    bridge.request = observe
    await service.start()
    service.snapshot["game"].update(build_materials=["cobblestone", "cherry_planks"],
                                    visible_iron=[{"x":1}, {"x":2}, {"x":3}])
    await service.chat("你看，咱们现在做点什么好？")
    assert [name for name, _ in calls] == ["minecraft_reaction"] + (["chat"] if selection=="plan_home" else []) + ["chat"]
    for _, messages in calls:
        assert messages[-1]["content"].startswith("【MC游戏内发生的】")
        assert messages[-1]["content"].endswith("【MC游戏内结束】")
    assert selection in str(calls[0]) and "现实里的清晨" not in str(calls[0])
    assert all(word in str(calls[-1]) for word in ("角色设定", "现实里的清晨", "喜欢绣球花", "fixture_refusal"))
    assert "无关对话" not in str(calls) and "handbook" not in str(calls)
    commands = [c for path,c in bridge.calls if path == "/v1/commands"]
    assert commands[0]["params"] == params
    assert commands[1]["params"] == {"text":"这里不合适，再看看吧。"}
    await service.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("interrupted", [False, True])
async def test_backend_autonomy_accumulates_game_evidence_without_reality_delivery(runtime, monkeypatch, interrupted):
    """Repeated heartbeats cannot pad the score. New player input wins over a pending remark."""
    from core.activity import minecraft, transcript
    from core.autonomy import runner, store as jobs, policy
    from core.proactive import ledger
    from tests.test_autonomy_admission_budget_stale_activity import _admission_ready
    _admission_ready(monkeypatch)
    monkeypatch.setattr("core.autonomy.talk_gate.is_dnd", lambda uid: False)
    monkeypatch.setattr("core.autonomy.talk_gate.can_send", lambda *a, **kw: (True, "ok"))
    monkeypatch.setattr("core.autonomy.talk_gate.continuity_status", lambda uid: {"consecutive_unanswered_talks":0})
    sends = []
    monkeypatch.setattr(ledger, "record_send", lambda *a, **kw: sends.append(kw))
    service, bridge, cfg, principal = runtime
    # A reserved last call must still be deliverable after the post-generation gate.
    cfg["minecraft"]["model_calls_per_session"] = 1
    uid, cid = principal
    monkeypatch.setattr(minecraft, "get_service", lambda: service)
    state = jobs.load(uid, cid)
    state["config"].update(enabled=True, overflow={"enabled": True, "threshold": 1.6})
    jobs.save(uid, cid, state)
    receipts = [{"action":"craft", "status":"succeeded", "command_id":"first"}]
    seq = 0
    request = bridge.request
    async def observe(*args):
        return {**await request(*args), "game":{"health":20, "owner_visible":True, "owner_distance":3},
                "receipts":list(receipts), "event_seq":seq}
    bridge.request = observe
    async def speak(*args):
        nonlocal seq
        assert not args[-2] and "craft:succeeded" in args[-1]["proactive_events"]
        if interrupted:
            seq = 1
        return Plan(reply="背包里又多了点东西。", action="follow")
    service.planner = speak
    sid = (await service.start())["session_id"]
    assert policy.admission(uid, cid, state) == "blocked_user_active"
    await service.tick()
    await service.tick()
    await runner.tick(uid, cid)
    assert service.binding.model_calls == 0
    receipts.append({"action":"chop_tree", "status":"succeeded", "command_id":"second"})
    await service.tick()
    await runner.tick(uid, cid)
    saved = jobs.load(uid, cid)
    assert service.binding.model_calls == 1, saved["runs"]
    assert saved["daily"]["talks"] == int(not interrupted)
    assert [p["action"] for path,p in bridge.calls if path == "/v1/commands"] == ([] if interrupted else ["say"])
    entries = transcript.load_recent(cid, uid, "minecraft", sid)
    assert [e.get("proactive") for e in entries] == ([] if interrupted else [True])
    assert [s["channel"] for s in sends] == ([] if interrupted else ["minecraft"])
    assert "背包" not in str(saved)
    await service.close()


@pytest.mark.asyncio
async def test_reality_game_lookup_is_framed_isolated_and_expires(runtime):
    """Real dispatcher and sink keep game quotes out of normal history and stop after three rounds."""
    from core.activity import minecraft_recall
    from core.memory import short_term, event_query
    from core.memory.scope import MemoryScope
    from core.tool_dispatcher import execute_structured
    from core.turn_sink import record_assistant_turn, TurnSource
    from core.write_envelope import stamp_user_chat
    from tests.test_tool_loop import _make_pipeline
    service, _, _, (uid, cid) = runtime
    await service.start()
    await service.chat("我们在林地捡到紫晶了")
    await service.close()
    assert not minecraft_recall.prompt_reference(uid, cid)
    with minecraft_recall.bind(uid, cid):
        answer = await execute_structured("query_activity_records", {"keyword":"紫晶"}, uid, uid, False,
                                          None, origin="assistant_loop", char_id=cid)
        assert answer.status == "tool_executed"
        assert "【MC游戏内发生的】" in answer.result and "紫晶" in answer.result and "【MC游戏内结束】" in answer.result
        assert "result_id=" not in answer.result
        assert minecraft_recall.recalled(uid, cid) and not minecraft_recall.recalled(uid, "another")
        scope = MemoryScope.reality_scope(uid, cid)
        saved = await record_assistant_turn(envelope=stamp_user_chat(), uid=uid, user_text="那次捡到了什么？",
            assistant_text="我们捡到了紫晶。", source=TurnSource.USER_CHAT, effects=_make_pipeline().effects,
            frozen_scope=scope, fanout=[], schedule_slow=False)
    assert not minecraft_recall.recalled(uid, cid)
    assert "紫晶" not in str(short_term.load_for_prompt(uid, char_id=cid))
    assert event_query.get_event(scope, saved.turn_id + ":assistant") is None
    for i in range(3):
        value = minecraft_recall.prompt_reference(uid, cid)
        assert value.startswith("【MC游戏内发生的】") and "紫晶" in value and value.endswith("【MC游戏内结束】")
        for role in ("user", "assistant"):
            short_term.append(uid, role, "另一件事", char_id=cid, turn_id=f"new{i}")
    assert not minecraft_recall.prompt_reference(uid, cid)


@pytest.mark.asyncio
async def test_fast_judgement_executes_before_slow_persona_and_has_separate_budget(runtime):
    from core.activity.minecraft_reaction import Decision
    service, bridge, cfg, _ = runtime
    cfg["minecraft"]["reaction_enabled"] = True
    seen = []
    async def reactor(*args):
        seen.append("reaction"); return Decision(action="approach")
    async def planner(*args):
        seen.append("persona")
        assert args[-1]["accepted_fast_action"] == "approach"
        assert any(p == "/v1/commands" and c["action"] == "approach" for p, c in bridge.calls)
        return Plan(reply="我过来陪你。", action="none")
    service.reactor = reactor; service.planner = planner
    await service.start(); result = await service.chat("靠近我")
    assert seen == ["reaction", "persona"]
    assert result["receipt"]["status"] == "succeeded"
    assert service.binding.reaction_calls == 1


@pytest.mark.asyncio
async def test_late_fast_result_cannot_undo_stop_and_never_interrupts_work(runtime):
    from core.activity.minecraft_reaction import Decision
    service, bridge, cfg, _ = runtime
    cfg["minecraft"]["reaction_enabled"] = True
    entered, release = asyncio.Event(), asyncio.Event()
    async def reactor(*args):
        entered.set(); await release.wait(); return Decision(action="follow")
    service.reactor = reactor
    await service.start()
    task = asyncio.create_task(service.react(service.binding, "跟着我"))
    await entered.wait(); await service.command("stop"); release.set()
    assert await task is None
    assert service.reaction_error == "stale_reaction"
    assert not any(p == "/v1/commands" and c["action"] == "follow" for p, c in bridge.calls)
    service.binding.last_reaction_at = 0
    service.snapshot["current"] = {"action": "collect_iron"}
    assert await service.react(service.binding, "靠近我") is None
    assert service.binding.reaction_calls == 1


@pytest.mark.asyncio
async def test_route_edit_revokes_old_game_authority(runtime):
    service, _, cfg, _ = runtime
    await service.start()
    cfg["model_presets"] = {"active_routing": "changed"}
    await service.tick()
    assert service.binding is None


@pytest.mark.asyncio
async def test_failed_action_never_sends_claimed_model_reply(runtime):
    service, bridge, _, _ = runtime
    original = bridge.request
    async def failed(method, path, payload=None):
        if path == "/v1/commands" and payload["action"] == "follow":
            bridge.calls.append((path, payload))
            return {"status": "failed", "error": "path_unavailable"}
        return await original(method, path, payload)
    bridge.request = failed
    await service.start()
    with pytest.raises(MinecraftError, match="action_failed"):
        await service.chat("跟着我")
    assert not any(p == "/v1/commands" and c["action"] == "say" for p, c in bridge.calls)


def test_http_scopes_reject_mutation_before_bridge_or_storage(runtime, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from admin.auth import TokenInfo
    from admin.routers import minecraft
    import admin.auth
    service, bridge, _, _ = runtime
    monkeypatch.setattr(minecraft, "get_service", lambda: service)
    monkeypatch.setattr(admin.auth, "resolve_token", lambda raw: TokenInfo(label="fixture", scopes=frozenset({"state.read"}), profile=None))
    app = FastAPI()
    app.include_router(minecraft.router, prefix="/activity")
    app.include_router(minecraft.control_router)
    with TestClient(app) as client:
        assert client.post("/activity/minecraft/start").status_code == 401
        assert client.post("/activity/minecraft/start", headers={"Authorization": "Bearer fixture"}).status_code == 403
        assert client.get("/observability/minecraft", headers={"Authorization": "Bearer fixture"}).status_code == 200
        assert client.get("/settings/minecraft", headers={"Authorization": "Bearer fixture"}).status_code == 403
    assert not bridge.calls


@pytest.mark.asyncio
async def test_building_is_separately_authorized_and_has_strict_coordinates(runtime):
    service, bridge, cfg, _ = runtime
    await service.start()
    params = {"design":DRAWING, "site":{"x":4,"y":64,"z":0,"dimension":"overworld"}}
    with pytest.raises(MinecraftError, match="capability_disabled"):
        await service.command("build_house", params)
    cfg["minecraft"]["allow_building"] = True
    await service.close()
    await service.start()
    with pytest.raises(ValidationError):
        await service.command("build_house", {**params, "design":{**DRAWING,"palette":{"A":"tnt","B":"stone"}}})
    with pytest.raises(ValidationError):
        await service.command("build_house", {**params, "site":{**params["site"],"x":True}})
    with pytest.raises(ValidationError):
        Plan(reply="可以开始。", action="build_house", params={"material": "oak_planks"})
    await service.command("build_house", params)
    assert bridge.calls[-1][1]["params"] == params
    assert service.binding.companion_goal is None
    await service.close()


@pytest.mark.asyncio
async def test_architect_repair_missing_supplies_and_world_resume(runtime,monkeypatch):
    """A corrected design and its real site survive a reconnect, not a different save."""
    import json
    from types import SimpleNamespace
    from core.activity.minecraft_reaction import Decision
    service,bridge,cfg,_=runtime
    cfg["minecraft"].update(reaction_enabled=True,allow_building=True)
    draws=[]
    async def model(messages, **kwargs):
        assert kwargs["call_category"]=="chat"
        assert messages[0]["_layer"]=="minecraft_architect"
        assert "石头屋顶" in messages[1]["content"]
        draws.append(messages)
        return json.dumps(DRAWING if len(draws)>1 else {**DRAWING,"layers":[["A"]]})
    monkeypatch.setattr("core.llm_client.chat",model)
    monkeypatch.setattr("core.character_loader.load",lambda _: SimpleNamespace(personality="简洁"))
    monkeypatch.setattr("core.character_name_provider.get_char_name",lambda _: "同伴")
    async def judge(char,ctx,text):
        return Decision(action="plan_home")
    service.reactor=judge
    original=bridge.request
    requests=[]
    site={"x":6,"y":64,"z":1,"dimension":"overworld"}
    async def body(method,path,payload=None):
        answer=await original(method,path,payload)
        if path=="/v1/commands" and payload["action"]=="plan_home":
            requests.append(payload["params"])
            return {**answer,"status":"failed","error":"build_materials_insufficient","site":site,
                    "missing":{"stone":12},"placed":0,"total":42}
        return answer
    bridge.request=body
    await service.start()
    await service.chat("设计一座石头屋顶的小房子")
    assert len(draws)==2 and "correction" in str(draws[-1])
    assert service.snapshot["game"]["project"]["missing"]=={"stone":12}
    await service.close()
    await service.start()
    await service.chat("我们继续吧")
    assert len(draws)==2
    assert requests==[{"design":DRAWING},{"design":DRAWING,"site":site}]
    await service.close()
    cfg["minecraft"]["world_id"]="another"
    await service.start()
    assert "project" not in service.snapshot["game"]
    await service.close()


@pytest.mark.asyncio
async def test_game_job_fails_while_model_speaks(runtime):
    """A late refusal requires a fresh main-model reply, never a second physical action."""
    from core.activity.minecraft_reaction import Decision
    service,bridge,cfg,_=runtime
    cfg["minecraft"].update(reaction_enabled=True,allow_crafting=True)
    async def judge(*args):
        return Decision(action="craft_chest")
    original=bridge.request
    receipts=[]
    async def body(method,path,payload=None):
        result=await original(method,path,payload)
        if path=="/v1/commands" and payload["action"]=="craft":
            return {**result,"action":"craft","status":"running"}
        return {**result,"receipts":receipts} if path=="/v1/heartbeat" else result
    async def speak(*args):
        result=args[-1]["decision"]["receipt"]
        if result["status"]=="running":
            receipts.append({**result,"status":"failed","error":"job_ingredients_missing",
                             "missing":{"planks":4},"requested":"chest"})
            await service.tick()
            return Plan(reply="已经做好了。")
        assert args[-1]["game"]["craft_goal"]["missing"]=={"planks":4}
        return Plan(reply="还缺四块木板。")
    service.reactor,service.planner,bridge.request=judge,speak,body
    await service.start()
    await service.chat("做个箱子吧")
    assert [(c["action"],c["params"]) for path,c in bridge.calls if path=="/v1/commands"]==[
        ("craft",{"item":"chest"}),("say",{"text":"还缺四块木板。"})]
    await service.close()


@pytest.mark.asyncio
async def test_two_drawings_keep_their_sites_and_permissions(runtime, monkeypatch):
    """A pen may neither bypass grants nor replace the home during design or resume."""
    import json
    from types import SimpleNamespace
    from core.activity.minecraft_reaction import Decision, work_actions
    from core.activity import minecraft_world
    service, bridge, cfg, _ = runtime
    cfg["minecraft"].update(reaction_enabled=True, allow_building=True)
    await service.start()
    palette = {"F":"oak_fence", "G":"oak_fence_gate"}
    site = {"x":5, "y":65, "z":0, "dimension":"overworld"}
    pen = {"palette":palette, "direction":"east","layers":[["FFGFF","F...F","F...F","FFFFF"]]}
    game = service.snapshot["game"]
    game["pen_palette"] = list(palette.values())
    assert "plan_pen" not in work_actions(MinecraftSettings(**cfg["minecraft"]), game)
    with pytest.raises(MinecraftError,match="capability_disabled"):
        await service.command("plan_pen", {"design":pen})
    await service.close()
    cfg["minecraft"].update(allow_farming=True)
    monkeypatch.setattr("core.character_loader.load", lambda _: SimpleNamespace(personality="平和"))
    monkeypatch.setattr("core.character_name_provider.get_char_name", lambda _:"同伴")
    drawings = [DRAWING,pen]
    async def model(messages, **kw):
        assert kw["call_category"] == "chat"
        assert messages[-1]["content"].startswith("【MC游戏内发生的】")
        return json.dumps(drawings.pop(0))
    monkeypatch.setattr("core.llm_client.chat", model)
    async def decide(char, context, text):
        return Decision(action="plan_home" if text=="房子" else "plan_pen")
    service.reactor = decide
    original=bridge.request
    async def body(method,path,payload=None):
        result=await original(method,path,payload)
        if path=="/v1/commands" and payload["action"] in ("plan_pen","plan_home"):
            return {**result, "action":payload["action"], "site":site if payload["action"]=="plan_pen" else {**site,"x":-8},
                    "placed":0,"total":14,"status":"failed","missing":{"oak_fence":13}}
        return result
    bridge.request=body
    for request in ("房子","给小羊围个院子","接着建围栏"):
        await service.start()
        service.snapshot["game"]["pen_palette"]=list(palette.values())
        await service.chat(request)
        if not drawings:
            saved=minecraft_world.for_game(service.binding)
            assert saved["design"]==DRAWING and saved["pen_design"]==pen
        await service.close()
    builds = [p for path,p in bridge.calls if path=="/v1/commands" and p["action"]=="plan_pen"]
    assert [p["params"] for p in builds] == [{"design":pen},{"design":pen,"site":site}]
    assert not drawings


@pytest.mark.asyncio
async def test_pen_progress_survives_main_model_receipt_reply(runtime, monkeypatch):
    from types import SimpleNamespace
    import json
    service, bridge, cfg, _ = runtime
    cfg["minecraft"].update(allow_building=True, allow_farming=True, reaction_enabled=False)
    pen = {"direction":"north", "palette":{"F":"oak_fence", "G":"oak_fence_gate"},
           "layers":[["FGFF", "F..F", "F..F", "FFFF"]]}
    async def draw(*args, **kwargs):
        return json.dumps(pen)
    monkeypatch.setattr("core.llm_client.chat", draw)
    monkeypatch.setattr("core.character_loader.load", lambda _: SimpleNamespace(personality="简洁"))
    monkeypatch.setattr("core.character_name_provider.get_char_name", lambda _: "同伴")
    async def planner(*args):
        if args[-1].get("decision", {}).get("receipt"):
            return Plan(reply="围栏好了。")
        return Plan(reply="先搭围栏。", action="plan_pen",
                    work_plan={"goal":"开牧场", "steps":["搭围栏","带羊进去"]})
    service.planner = planner
    await service.start()
    service.snapshot["game"]["pen_palette"] = list(pen["palette"].values())
    result = await service.chat("先搭围栏，再带羊进去")
    assert result["reply"] == "围栏好了。"
    assert service.snapshot["game"]["work_plan"]["evidence"] == [{"action":"plan_pen", "status":"succeeded"}]
    assert [p["action"] for path,p in bridge.calls if path == "/v1/commands"] == ["plan_pen", "say"]
    await service.close()


@pytest.mark.asyncio
async def test_pair_options_and_stop_during_design(runtime,monkeypatch):
    """Only supported animal pairs and live designs should reach the body."""
    import json
    from types import SimpleNamespace
    from core.activity.minecraft_reaction import Decision, choices, work_actions
    service,bridge,cfg,_=runtime
    cfg["minecraft"].update(allow_farming=True,allow_building=True,reaction_enabled=True)
    await service.start()
    game=service.snapshot["game"]
    game.update(animals=[{"id":i,"name":"cow","x":i,"y":64,"z":0,"baby":i==1} for i in [1,2,3]],
                inventory=[{"name":"wheat","count":2}],pen_palette=["oak_fence","oak_fence_gate"])
    allowed=work_actions(MinecraftSettings(**cfg["minecraft"]), game)
    assert [d.params for d in choices(allowed,game).values() if d.action=="breed"] == [
        {"item":"wheat","entity_id":2,"partner_id":3}]
    with pytest.raises(MinecraftError,match="invalid_params"):
        await service.command("breed",{"item":"wheat","entity_id":1,"partner_id":3})
    monkeypatch.setattr("core.character_loader.load",lambda _:SimpleNamespace(personality="平和"))
    monkeypatch.setattr("core.character_name_provider.get_char_name",lambda _:"同伴")
    async def model(*args,**kw):
        await service.command("stop")
        return json.dumps({"palette":{"F":"oak_fence","G":"oak_fence_gate"},"direction":"north",
                           "layers":[["FGFF","F..F","F..F","FFFF"]]})
    monkeypatch.setattr("core.llm_client.chat",model)
    async def decide(*args):
        return Decision(action="plan_pen")
    service.reactor=decide
    with pytest.raises(MinecraftError,match="stale_plan"):
        await service.chat("搭个围栏")
    assert [p["action"] for path,p in bridge.calls if path=="/v1/commands"]==["stop"]
    assert "pen" not in game
    await service.close()


@pytest.mark.asyncio
async def test_owned_boxes_stay_distinct_and_foreign_targets_are_refused(runtime):
    """A second chest cannot replace the first, and the model cannot redirect a transfer."""
    from core.activity.minecraft_reaction import choices
    service, bridge, cfg, _ = runtime
    cfg["minecraft"].update(allow_storage=True)
    await service.start()
    site = {"x": 2, "y": 64, "z": 0, "dimension": "overworld"}
    game = service.snapshot["game"]
    game.update(dimension="overworld", free_slots=30)
    def record(action, x, contents):
        return {"action": action, "status": "succeeded", "container": {**site, "x": x}, "contents": contents}
    service.snapshot["receipts"] = [
        record("place_station", 2, {}), record("deposit", 2, {"stone": 12}),
        record("place_station", 8, {}), record("deposit", 8, {"bread": 3}),
        record("inspect_chest", 15, {"diamond": 2}),
        {**record("place_station", 1, {}), "container": {**site, "dimension": "nether"}},
    ]
    service.save_progress(service.binding)
    assert {box["x"] for box in game.get("chests", [])} == {2, 8}
    await service.close()
    await service.start()
    game = service.snapshot["game"]
    game.update(dimension="overworld", free_slots=30)
    service.save_progress(service.binding)
    options = choices(["inspect_chest", "withdraw"], game)
    assert len([d for d in options.values() if d.action=="inspect_chest"]) == 2
    take = next(d for d in options.values() if d.params.get("item")=="stone")
    with pytest.raises(MinecraftError, match="invalid_params"):
        await service.command("withdraw", {**take.params, "box":"unknown"})
    await service.command("withdraw", take.params)
    assert bridge.calls[-1][1]["params"]["container"] == site
    assert "box" not in bridge.calls[-1][1]["params"]
    await service.close()


@pytest.mark.asyncio
async def test_old_box_inspection_unlocks_transfer_without_inventory_change(runtime):
    from core.activity import minecraft_world
    from core.activity.minecraft_reaction import Decision

    service, bridge, cfg, _ = runtime
    cfg["minecraft"].update(allow_storage=True, reaction_enabled=True)
    await service.start()
    b = service.binding
    site = {"x": 2, "y": 64, "z": 0, "dimension": "overworld"}
    minecraft_world.set_record(b, "storage", {**site, "contents": {}})
    original = bridge.request
    receipts = []
    async def body(method, path, payload=None):
        result = await original(method, path, payload)
        if path == "/v1/heartbeat":
            result["game"].update(dimension="overworld", owner_visible=True, owner_distance=2,
                                  position={"x": 0, "y": 64, "z": 0})
            result["receipts"] = list(receipts)
        if path == "/v1/commands" and payload["action"] == "inspect_chest":
            receipts.append({**result, "action": "inspect_chest", "container": site,
                             "contents": {"bread": 3}, "finished_at": 1234})
            return {**result, "action": "inspect_chest", "status": "running"}
        return result
    bridge.request = body
    async def choose(char, context, text):
        box, = context["game"]["chests"]
        return Decision(action="withdraw_bread_1" if box["contents"] else "inspect_chest")
    service.reactor = choose
    await service.tick()
    await service.reaction_task
    b.last_reaction_at = 0
    await service.tick()
    await service.reaction_task
    assert [p["action"] for path,p in bridge.calls if path == "/v1/commands"] == ["inspect_chest", "withdraw"]
    assert service.snapshot["game"]["chests"][0]["checked_at"] == 1234
    await service.close()
    cfg["minecraft"]["world_id"] = "another_world"
    await service.start()
    await service.tick()
    assert service.snapshot["game"]["chests"] == []
    await service.close()


@pytest.mark.asyncio
async def test_large_storage_can_focus_any_box_below_native_choice_limit(runtime):
    """A full inventory and eight full boxes must not hide a distant box permanently."""
    from core.activity.minecraft_reaction import choices, work_actions
    service, bridge, cfg, _ = runtime
    cfg["minecraft"].update(allow_storage=True,allow_crafting=True,allow_giving=True)
    await service.start()
    game = service.snapshot["game"]
    game.update(dimension="overworld",owner_visible=True,
                inventory=[{"name":f"item_{i}","count":64} for i in range(36)])
    placements = [{"action":"place_station","status":"succeeded",
                   "container":{"x":x,"y":64,"z":0,"dimension":"overworld"},"contents":{}} for x in range(8)]
    checks = [{**r, "action":"inspect_chest","contents":{f"supply_{i}":64 for i in range(27)}}
              for r in placements]
    service.snapshot["receipts"] = placements + checks
    service.save_progress(service.binding)
    selected = next(c["box"] for c in game["chests"] if c["x"]==7)
    allowed = work_actions(MinecraftSettings(**cfg["minecraft"]),game)
    actions = choices(allowed, game)
    assert len(actions)<=255
    assert sum(d.action=="inspect_chest" for d in actions.values())==8
    for kind, item in (("deposit","item_35"), ("withdraw","supply_26")):
        target = next(d for d in actions.values() if d.action==kind and
                      d.params=={"item":item,"count":64,"box":selected})
        await service.command(kind, target.params)
        assert bridge.calls[-1][1]["params"]["container"]==placements[7]["container"]
    await service.close()


@pytest.mark.asyncio
async def test_live_work_plan_survives_reconnect_and_can_be_retired(runtime):
    """Only the game keeps a shared goal. Reconnect restores context, never an old command."""
    from core.activity.minecraft_reaction import Decision
    service, bridge, cfg, _ = runtime
    cfg["minecraft"].update(reaction_enabled=True, allow_crafting=True)
    async def respond(*args):
        return Plan(reply="带上工具一起去。", work_plan={"goal":"出发前准备工具", "steps":["准备木板","合成木镐"]})
    async def decide(char, context, text):
        return Decision(action="craft_planks" if text else "finish_plan")
    service.reactor, service.planner = decide, respond
    await service.start()
    await service.chat("给我们准备一下工具")
    await service.close()
    await service.start()
    assert service.snapshot["game"].get("work_plan", {}).get("goal") == "出发前准备工具"
    assert service.snapshot["game"]["work_plan"]["evidence"] == [{"action":"craft","status":"succeeded"}]
    service.snapshot["game"].update(owner_distance=2,owner_visible=True)
    await service.react(service.binding)
    assert "work_plan" not in service.snapshot["game"]
    assert [p["action"] for path,p in bridge.calls if path=="/v1/commands"] == ["craft","say"]
    await service.close()


@pytest.mark.asyncio
async def test_cancel_paused_plan_without_model_or_replay(runtime):
    service, bridge, cfg, _ = runtime
    async def plan(*args):
        return Plan(reply="一起准备。", work_plan={"goal": "开牧场", "steps": ["备料", "搭围栏"]})
    service.planner = plan
    await service.start()
    await service.chat("准备材料，搭个牧场")
    await service.chat("停下")
    assert service.snapshot["game"]["work_plan"]["goal"] == "开牧场"
    service.binding.model_calls = cfg["minecraft"]["model_calls_per_session"]
    bridge.events = [{"seq": 1, "text": "取消计划"}]
    await service.tick()
    assert service.binding.reaction_paused
    assert "work_plan" not in service.snapshot["game"]
    await service.close()
    await service.start()
    assert "work_plan" not in service.snapshot["game"]
    assert [p["action"] for path,p in bridge.calls if path == "/v1/commands"] == ["say", "stop"]
    await service.close()


@pytest.mark.asyncio
async def test_authorized_storage_choices_before_full_inventory(runtime):
    """The model may store early but cannot name an unverified chest or override its site."""
    from core.activity.minecraft_reaction import Decision,choices
    service,bridge,cfg,_=runtime
    cfg["minecraft"].update(reaction_enabled=True,allow_storage=True)
    await service.start()
    site={"x":3,"y":64,"z":0,"dimension":"overworld"}
    game=service.snapshot["game"]
    game.update(free_slots=32,inventory=[{"name":"iron_ingot","count":4}],dimension="overworld")
    with pytest.raises(MinecraftError,match="invalid_params"):
        await service.command("deposit",{"item":"iron_ingot","count":4})
    service.snapshot["receipts"]=[{"action":"place_station","container":site,"status":"succeeded"}]
    service.save_progress(service.binding)
    async def judge(char,ctx,text):
        assert "deposit_iron_ingot_4" in choices(ctx["allowed_actions"],ctx["game"])
        return Decision(action="deposit_iron_ingot_4")
    service.reactor=judge
    await service.chat("出门之前收拾一下")
    assert [c["params"] for path,c in bridge.calls if path=="/v1/commands" and c["action"]=="deposit"]==[
        {"item":"iron_ingot","count":4,"container":site}]
    with pytest.raises(MinecraftError,match="invalid_params"):
        await service.command("deposit",{"item":"iron_ingot","count":4,"container":{**site,"x":123}})
    await service.close()


@pytest.mark.asyncio
async def test_local_game_stop_revokes_pending_model_before_chat_event_poll(runtime):
    service, bridge, _, _ = runtime
    entered, release = asyncio.Event(), asyncio.Event()
    async def planner(*args):
        entered.set()
        await release.wait()
        return Plan(reply="开始陪你走。", action="accompany")
    service.planner = planner
    await service.start()
    task = asyncio.create_task(service.chat("陪我走"))
    await entered.wait()
    request = bridge.request
    async def stopped_snapshot(method, path, payload=None):
        result = await request(method, path, payload)
        if path == "/v1/heartbeat":
            result["owner_stop_revision"] = 1
        return result
    bridge.request = stopped_snapshot
    await service.tick()
    release.set()
    with pytest.raises(MinecraftError, match="stale_plan"):
        await task
    assert not any(path == "/v1/commands" for path, _ in bridge.calls)
    await service.close()


@pytest.fixture
def wardrobe_files(tmp_path, monkeypatch):
    from core.activity import minecraft_wardrobe as wardrobe
    monkeypatch.setattr(wardrobe, "root", lambda: tmp_path / "shared")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.delenv("PRESENCEKIT_MINECRAFT_DIRS", raising=False)
    avatars = tmp_path / ".minecraft" / "figura" / "avatars"
    for name in ("cap", "coat", "veil", "untrusted"):
        folder = avatars / name
        folder.mkdir(parents=True)
        (folder / "avatar.json").write_text("{}")
        (folder / "model.bbmodel").write_text(name)
        if name == "untrusted":
            (folder / "script.lua").write_text("arbitrary()")
    return wardrobe


@pytest.mark.asyncio
async def test_wardrobe_admin_import_rejects_bad_grants_and_preserves_session(runtime, wardrobe_files, monkeypatch):
    from admin import auth
    from admin.routers import minecraft
    from fastapi import FastAPI
    import httpx
    service, _, _, principal = runtime
    monkeypatch.setattr(minecraft, "get_service", lambda: service)
    monkeypatch.setattr(auth, "resolve_token", lambda raw: auth.TokenInfo("fixture", frozenset({raw}), None))
    app = FastAPI()
    app.include_router(minecraft.control_router)
    url = "/settings/minecraft/wardrobe"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        client.headers["Authorization"] = "Bearer activity"
        assert (await client.post(url + "/scan")).status_code == 403
        assert not wardrobe_files.root().exists()
        client.headers["Authorization"] = "Bearer admin"
        assert (await client.post(url + "/scan")).json() == {"imported": 3, "skipped": 1}
        data = (await client.get(url)).json()
        keys = {v: k for k, v in data["outfits"].items()}
        choice = dict(instance=data["instances"][0]["id"], owner=keys["cap"], agent=keys["coat"])
        for item in ("../other", keys["cap"]):
            assert (await client.put(url, json=dict(choice, allowed=[item]))).status_code == 422
        session = await service.start()
        response = await client.put(url, json=dict(choice, allowed=[keys["veil"]]))
        assert response.json()["choices"][choice["instance"]]["agent"] == keys["coat"]
        assert service.binding.session_id == session["session_id"]
        assert service.observation()["appearance"] == "waiting_for_distinct_players"
        await service.close()
        principal[1] = "different"
        assert (await client.get(url)).json()["choices"] == {}


@pytest.mark.asyncio
async def test_display_name_without_outfit_needs_one_live_client(runtime, wardrobe_files, monkeypatch):
    """A name-only lease must leave the skin untouched and never guess which client to bind."""
    w = wardrobe_files
    monkeypatch.setattr(w, "get_char_name", lambda _: "同行者")
    w.root().mkdir(exist_ok=True)
    key = "a" * 16
    (w.root() / f"{key}.seen").write_text("-\nwaiting_for_players")
    service, _, _, _ = runtime
    await service.start()
    service.snapshot["bot_uuid"] = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
    service.sync_appearance()
    lease = w.root() / f"{key}.live"
    lines = lease.read_text("utf-8").splitlines()
    assert lines[2:4] == ["-", "-"] and lines[-1] == "同行者"
    (w.root() / ("b" * 16 + ".seen")).write_text("-\nwaiting_for_players")
    service.sync_appearance()
    assert not lease.exists()
    await service.close()


@pytest.mark.asyncio
async def test_outfit_choice_bound_to_players_and_restored_on_reconnect(runtime, wardrobe_files, monkeypatch):
    w = wardrobe_files
    monkeypatch.setattr(w, "get_char_name", lambda _: "同行者")
    service, bridge, _, principal = runtime
    w.scan()
    ids = {v: k for k, v in w.catalog().items()}
    key = next(iter(w.instances()))
    choice = w.Choice(instance=key, owner=ids["cap"], agent=ids["coat"], allowed=[ids["veil"]])
    w.save(*principal, choice)
    live = w.root() / (key + ".live")
    async def planner(*args):
        assert args[-1]["wardrobe"]["options"] == ["veil"]
        assert "bot_uuid" not in args[-1]
        return Plan(reply="试试这件。", outfit=0)
    service.planner = planner
    await service.start()
    service.snapshot["bot_uuid"] = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
    service.sync_appearance()
    assert not live.exists()
    bot = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
    service.snapshot["bot_uuid"] = bot
    service.sync_appearance()
    assert live.read_text("utf-8").splitlines()[1:4] == [bot, ids["cap"], ids["coat"]]
    from integrations.minecraft.client.connect import LEASE
    assert LEASE.fullmatch(live.read_text("utf-8")) and live.read_text("utf-8").endswith("\n同行者")
    await service.chat("换一件吧")
    assert live.read_text("utf-8").splitlines()[2:4] == [ids["cap"], ids["veil"]]
    await service.close()
    assert not live.exists()
    await service.start()
    service.snapshot["bot_uuid"] = bot
    service.sync_appearance()
    assert live.read_text("utf-8").splitlines()[2:4] == [ids["cap"], ids["veil"]]
    async def unauthorized(*args):
        return Plan(reply="换装。", outfit=1)
    service.planner = unauthorized
    with pytest.raises(MinecraftError, match="outfit_not_allowed"):
        await service.chat("随意挑选")
    assert live.read_text("utf-8").splitlines()[2:4] == [ids["cap"], ids["veil"]]
    await service.close()


def test_private_world_profiles_persist_through_admin_switch(runtime, tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from admin import auth
    from admin.routers import minecraft

    path = tmp_path / "config.yaml"
    path.write_text("minecraft: {world_id: world}\n", encoding="utf8")
    monkeypatch.setattr("core.activity.minecraft_routing.route_view", lambda: {})
    monkeypatch.setattr(minecraft, "CONFIG_FILE", path)
    monkeypatch.setattr(minecraft, "get_config", lambda: minecraft.read_config_file(path))
    monkeypatch.setattr(minecraft, "get_service", lambda: runtime[0])
    monkeypatch.setattr("core.config_loader.reload_config", lambda: None)
    monkeypatch.setattr(auth, "resolve_token", lambda raw: auth.TokenInfo("fixture", frozenset({raw}), None))
    app = FastAPI()
    app.include_router(minecraft.control_router)
    url = "/settings/minecraft"
    with TestClient(app, headers={"Authorization": "Bearer admin"}) as client:
        new = dict(world_id="flat2", game_mode="creative", level_type="flat", seed="-9223372036854775808")
        assert client.put(url, json=new).status_code == 200
        assert client.put(url, json={"world_id": "world"}).status_code == 200
        for bad in [{"world_id": "../world"}, {"seed": "a\nb"}, {"game_mode": "invalid"}]:
            assert client.put(url, json=bad).status_code == 422
        data = client.get(url).json()
        assert data["configured"]["game_mode"] == "survival"
        assert data["world_profiles"]["world"]["seed"] == ""
        assert data["world_profiles"]["flat2"]["seed"] == new["seed"]
        assert data["world_profiles"]["flat2"]["level_type"] == "flat"


def test_bridge_check_requires_active_connection_fields(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from admin import auth
    from admin.routers import minecraft
    from core.activity.minecraft_bridge import HttpBridge

    state = {"protocol_version": 1}

    async def request(self, method, path, payload=None):
        assert (method, path) == ("GET", "/v1/state")
        return state

    monkeypatch.setattr(HttpBridge, "request", request)
    monkeypatch.setattr(minecraft, "bridge_token", lambda: "fixture")
    monkeypatch.setattr(minecraft, "get_config", lambda: {"minecraft": {"allow_survival": True}})
    monkeypatch.setattr(auth, "resolve_token", lambda raw: auth.TokenInfo("fixture", frozenset({raw}), None))
    app = FastAPI()
    app.include_router(minecraft.control_router)
    with TestClient(app, headers={"Authorization": "Bearer admin"}) as client:
        url = "/settings/minecraft/check"
        assert client.get(url).json()["status"] == "unconfirmed_fields"
        state["connect_fields"] = ["allow_defend"]
        assert client.get(url).json()["status"] == "incompatible_bridge"
        state["connect_fields"].extend(["allow_survival", "recover_drops", "protected_sites"])
        assert client.get(url).json()["status"] == "verified"


def test_private_world_names_and_bridge_key_are_not_interchangeable(runtime, tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from admin import auth
    from admin.routers import minecraft
    from integrations.minecraft.private import whitelist
    cfg = MinecraftSettings(host="world", version="1.21.1", auth="offline", owner_name="Notch", username="Companion")
    assert cfg.owner_uuid == "b50ad385-829d-3141-a216-7e7d7539ba7f"
    assert whitelist(cfg)[0]["uuid"] == cfg.owner_uuid != whitelist(cfg)[1]["uuid"]
    with pytest.raises(ValidationError):
        MinecraftSettings(auth="offline", owner_name="Alice", username="alice")
    monkeypatch.setattr(auth, "resolve_token", lambda raw: auth.TokenInfo("fixture", frozenset({raw}), None))
    path = tmp_path / "key"
    monkeypatch.setenv("PRESENCEKIT_MINECRAFT_TOKEN_FILE", str(path))
    app = FastAPI()
    app.include_router(minecraft.control_router)
    url = "/settings/minecraft/bridge-key"
    with TestClient(app) as client:
        assert client.post(url, headers={"Authorization":"Bearer activity"}).status_code == 403
        assert not path.exists()
        client.headers["Authorization"] = "Bearer admin"
        assert client.post(url).json() == {"ready": True, "created": True}
        secret = path.read_text()
        assert len(secret) >= 32
        assert client.post(url).json() == {"ready": True, "created": False}
        assert path.read_text() == secret
        assert "熔炉" in client.get("/settings/minecraft/guide", params={"q":"怎么烧矿"}).json()["items"][0]["tip"]


@pytest.mark.asyncio
async def test_survival_authorization_is_independent_of_combat_and_collection(runtime):
    from core.activity.minecraft_companion import SURVIVAL
    service, bridge, cfg, _ = runtime
    await service.start()
    for action in SURVIVAL:
        with pytest.raises(MinecraftError, match="capability_disabled"):
            await service.command(action)
    await service.close()
    cfg["minecraft"]["allow_crafting"] = True
    await service.start()
    with pytest.raises(MinecraftError, match="invalid_params"):
        await service.command("craft", {"item":"tnt"})
    await service.command("craft", {"item":"stone_pickaxe"})
    assert bridge.calls[-1][1]["params"] == {"item":"stone_pickaxe"}
    await service.close()


@pytest.mark.asyncio
async def test_mc_http_keeps_raw_chat_local_world_progress_and_searchable_reference(runtime, monkeypatch):
    """The public summary must omit coordinates even when the session ID contains the same digits."""
    import core.activity.minecraft as domain
    from core.activity import minecraft_world as worlds
    from core.tools.activity_records import query_activity_records
    from admin import activity_dialogue
    from admin.routers import minecraft, _common
    service, bridge, cfg, principal = runtime
    monkeypatch.setattr(domain, "get_service", lambda: service)
    monkeypatch.setattr(minecraft, "get_service", lambda: service)
    monkeypatch.setattr(_common, "active_char_id", lambda: principal[1])
    monkeypatch.setattr(activity_dialogue, "get_config", lambda: {"scheduler": {"owner_id": principal[0]}})
    async def forbidden(**kwargs):
        pytest.fail("MC raw turn reached main history")
    monkeypatch.setattr(activity_dialogue, "record_assistant_turn", forbidden)
    with monkeypatch.context() as ids:
        ids.setattr(store, "new_session_id", lambda: "a" * 29 + "473")
        started = await service.start()
    body = minecraft.Chat(text="秘密暗号海星，怎么烧铁矿", request_id="fixture1")
    result = await minecraft.chat(body)
    assert result == await minecraft.chat(body)
    assert len([1 for p,v in bridge.calls if p == "/v1/commands" and v["action"] == "say"]) == 1
    service.snapshot["receipts"] = [{"action":"plan_home", "site":{"x":473, "y":64, "z":11},
                                     "placed":80, "total":80, "status":"succeeded"}]
    service.save_progress(service.binding)
    public = service.observation()
    assert public["receipts"] == [{"action": "plan_home", "placed": 80, "total": 80, "status": "succeeded"}]
    # The decimal part of a duration can contain any three digits.
    for field in ("snapshot_age_seconds", "last_model_latency_seconds", "reaction_latency_seconds"):
        seconds = public.pop(field)
        assert seconds is None or (type(seconds) in (int, float) and seconds >= 0 and seconds != 473)
    assert "473" not in str(public)
    await service.close()
    brief = worlds.summary(*principal, MinecraftSettings(**cfg["minecraft"]))
    assert brief["recent_dialogue_refs"] == [f"activity:minecraft:{started['session_id']}:dialogue"]
    assert "建好小屋" in str(brief["progress"]) and "采矿与冶炼" in str(brief["progress"])
    assert "海星" not in str(brief)
    assert "473" not in str({key: value for key, value in brief.items() if key != "recent_dialogue_refs"})
    assert "海星" in await query_activity_records(principal[0], keyword="海星", char_id=principal[1])
    assert "海星" not in await query_activity_records(principal[0], keyword="海星", char_id="other")
    await service.start()
    previous = worlds.for_game(service.binding)
    assert previous["home"]["x"] == 473 and "海星" in str(previous["previous_chat"])
    await service.close()
    cfg["minecraft"]["world_id"] = "second"
    await service.start()
    assert worlds.for_game(service.binding) == {"previous_chat":[]}
    await service.close()


def test_remote_wardrobe_revalidates_received_content_and_paths(wardrobe_files, tmp_path, monkeypatch):
    from integrations.minecraft.client import connect
    w = wardrobe_files
    w.scan()
    key = next(iter(w.catalog()))
    files = connect.export_pack(key)
    monkeypatch.setattr(w, "root", lambda: tmp_path / "remote")
    connect.import_pack(key, files)
    assert connect.export_pack(key) == files
    with pytest.raises(ValueError):
        connect.import_pack(key, {**files, "../script.lua":"YQ=="})
    with pytest.raises(ValueError):
        connect.import_pack(key, {**files, "script.lua":"YQ=="})


def test_remote_wardrobe_handshake_serves_only_the_current_lease(wardrobe_files, tmp_path, monkeypatch):
    from io import BytesIO
    from integrations.minecraft.client import connect
    w = wardrobe_files
    w.scan()
    key = next(iter(w.catalog()))
    files = connect.export_pack(key)
    directory = tmp_path / "receiver"
    directory.mkdir()
    monkeypatch.setattr(w, "root", lambda: directory)
    device = "abc123abc123abcd"
    session = "a" * 32
    lease = "\n".join(["aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb", "-", key, session])
    (directory / (device + ".live")).write_text(lease)
    src, dst = BytesIO(), BytesIO()
    for message in [{"instance":{"id":device,"name":"fixture","installed":True},"catalog":{key:"cap"}},
                    files, {"ack":"-\nwaiting_for_players"}, [key]]:
        connect.send(src, message)
    src.seek(0)
    with pytest.raises(EOFError):
        connect.serve(src, dst)
    dst.seek(0)
    assert connect.receive(dst) == [key]
    assert connect.receive(dst) == "ready"
    assert connect.receive(dst) == lease
    assert connect.receive(dst) == files
    assert w.profiles()[device]["remote"] is True
    assert (directory / (device + ".seen")).read_text() == "-\nwaiting_for_players"


def test_local_game_profile_scopes_identity_to_its_verified_host(tmp_path):
    from integrations.minecraft.client.connect import ssh_target
    identity = tmp_path / "fixture key"
    identity.touch()
    config = {"host": "player@private.example", "alias": "game", "identity": str(identity),
              "public_host": "player@public.example"}
    for target in (None, "game", "player@private.example"):
        args, host = ssh_target(target, config)
        assert host == "player@private.example"
        assert str(identity) in args and "StrictHostKeyChecking=yes" in args
    args, host = ssh_target("player@public.example", config)
    assert "HostKeyAlias=private.example" in args and host == "player@public.example"
    assert str(identity) not in ssh_target("other.example", config)[0]
    with pytest.raises(ValueError):
        ssh_target("-oProxyCommand=something", config)


def test_game_probe_requires_java_status_not_just_an_open_port(monkeypatch):
    from integrations.minecraft.client import connect
    from io import BytesIO
    import json
    class Client:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def sendall(self, request):
            self.request = request
        def makefile(self, mode):
            return BytesIO(self.reply)
    client = Client()
    monkeypatch.setattr(connect.socket, "create_connection", lambda *a, **kw: client)
    data = json.dumps({"version":{"protocol":767}}).encode()
    client.reply = bytes([len(data)+2,0,len(data)]) + data
    assert connect.check_game(25565) == 767
    assert client.request == b"\x10\x00\xff\x05\x09localhost\x63\xdd\x01\x01\x00"
    client.reply = b""
    with pytest.raises(ConnectionError):
        connect.check_game(25565)


def test_closed_wardrobe_stream_does_not_tear_down_game_forwarding(monkeypatch, capsys):
    from integrations.minecraft.client import connect
    from io import BytesIO
    streams = []
    class Child:
        def __init__(self, cmd, **kwargs):
            self.cmd, self.closed = cmd, False
            self.stdin, self.stdout = BytesIO(), BytesIO()
            streams.append(self)
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def poll(self):
            return 0 if self.closed else None
        def terminate(self):
            self.closed = True
        def wait(self):
            assert self is streams[0] and not self.closed and streams[1].closed
            self.waited = True
    monkeypatch.setattr(connect.subprocess, "Popen", Child)
    monkeypatch.setattr(connect, "check_game", lambda port: 767)
    monkeypatch.setattr(connect.w, "profiles", lambda: {"game": {"id":"game"}})
    monkeypatch.setattr(connect.w, "catalog", lambda: {})
    def no_character(self):
        raise ValueError("unconfigured local character")
    monkeypatch.setattr("core.activity.minecraft.MinecraftService._principal", no_character)
    with pytest.raises(ConnectionError, match="disconnected"):
        connect.play(["ssh"], "fixture", "/test", 25565, "game")
    assert streams[0].waited and "-L" in streams[0].cmd and "-L" not in streams[1].cmd
    assert "Game tunnel remains open" in capsys.readouterr().out


@pytest.mark.asyncio
async def test_silent_companion_pending_distance_and_budget(runtime):
    """Waiting must not poll every tick or swallow a change during cooldown."""
    from core.activity.minecraft_reaction import Decision
    service, bridge, cfg, _ = runtime
    cfg["minecraft"].update(reaction_enabled=True, reaction_calls_per_session=2)
    seen = []
    async def decide(char, facts, text):
        seen.append((facts["trigger"], facts["game"]["owner_distance"], text))
        return Decision(action="none" if len(seen) == 1 else "approach")
    service.reactor = decide
    await service.start()
    game = {"health": 20, "owner_visible": True, "owner_distance": 2}
    request = bridge.request
    async def observe(*args):
        return {**await request(*args), "game": dict(game)}
    bridge.request = observe
    await service.tick()
    await service.reaction_task
    assert service.observation()["reaction_decision"] == "none"
    game["owner_distance"] = 7
    await service.tick()
    assert len(seen) == 1
    service.binding.last_reaction_at = 0
    await service.tick()
    await service.reaction_task
    assert seen == [("owner_in_sight", 2, ""), ("distance_changed", 7, "")]
    assert service.observation()["reaction_receipt"]["status"] == "succeeded"
    service.binding.last_reaction_at = 0
    game["owner_distance"] = 12
    await service.tick()
    assert service.observation()["reaction_calls"] == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["stop", "lost", "busy", "health", "disconnect", "chat", "character", "low_air"])
async def test_silent_decision_rechecks_live_scene_before_moving(runtime, change):
    """A stale decision cannot start walking between two heartbeat polls."""
    from core.activity.minecraft_reaction import Decision
    service, bridge, cfg, principal = runtime
    cfg["minecraft"]["reaction_enabled"] = True
    await service.start()
    scene = {"game": {"health": 20, "owner_visible": True, "owner_distance": 6}}
    request = bridge.request
    async def observe(*args):
        return {**await request(*args), **scene}
    async def decide(*args):
        if change == "character":
            principal[1] = "another"
        scene.update({"stop": {"owner_stop_revision": 1}, "lost": {"game": {}},
                      "low_air": {"game": {**scene["game"], "in_water": True, "oxygen": 6}},
                      "busy": {"current": {"action": "build_house"}}, "health": {"game": {"health": 4}},
                      "disconnect": {"status": "disconnected"}, "chat": {"event_seq": 1}}.get(change, {}))
        return Decision(action="accompany")
    bridge.request = observe
    service.reactor = decide
    await service.tick()
    await service.reaction_task
    assert not any(p == "/v1/commands" for p, _ in bridge.calls)


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["path_unavailable", "bot_died", "unsafe_or_owner_lost", "job_unsafe"])
async def test_interruption_allows_new_decision_but_owner_stop_still_wins(runtime, reason):
    """A fresh decision can move after interruption, never after explicit stop."""
    from core.activity.minecraft_reaction import Decision
    service, bridge, cfg, _ = runtime
    cfg["minecraft"]["reaction_enabled"] = True
    await service.start()
    receipt = await service.command("follow")
    request = bridge.request
    async def observe(*args):
        return {**await request(*args), "owner_stop_revision": 1, "local_stop_reason": reason,
                "game": {"health": 4, "owner_visible": True, "owner_distance": 6},
                "receipts": [{**receipt, "status": "canceled", "error": reason}]}
    async def decide(*args):
        return Decision(action="approach")
    service.reactor = decide
    bridge.request = observe
    await service.tick()
    assert not service.observation()["reaction_paused"]
    await service.reaction_task
    await service.command("stop")
    await service.tick()
    assert service.observation()["reaction_pause_reason"] == "owner_stop"
    await service.chat("今天天气怎么样")
    assert [p["action"] for path, p in bridge.calls if path == "/v1/commands"] == ["follow", "approach", "stop", "say"]
    await service.chat("!pk follow")
    await service.tick()
    assert not service.observation()["reaction_paused"]


@pytest.mark.asyncio
async def test_game_chat_waits_for_cooldown_and_delivers_both_messages(runtime):
    """Two chat lines in one heartbeat must both reach the game in order."""
    service, bridge, cfg, _ = runtime
    async def reply(uid, char, session, text, facts):
        return Plan(reply="收到" + text)
    service.planner = reply
    await service.start()
    bridge.events = [{"seq": 1, "text": "甲"}, {"seq": 2, "text": "乙"}]
    await service.tick()
    await service.chat_task
    await service.tick()
    assert service.observation()["dropped_messages"] == 0
    service.binding.last_model_at -= cfg["minecraft"]["model_cooldown_seconds"]
    await service.tick()
    await service.chat_task
    assert [p["params"]["text"] for path, p in bridge.calls if path == "/v1/commands"] == ["收到甲", "收到乙"]


@pytest.mark.asyncio
async def test_panel_stop_revokes_pending_game_control(runtime):
    """A follow waiting behind chat must not undo a newer panel stop."""
    service, bridge, _, _ = runtime
    await service.start()
    original = bridge.request
    async def observed(*args):
        return {**await original(*args), "event_seq": 1}
    bridge.request = observed
    bridge.events = [{"seq": 1, "text": "!pk follow"}]
    service.model_busy = True
    await service.tick()
    await service.command("stop")
    service.model_busy = False
    await service.tick()
    if service.chat_task:
        await service.chat_task
    assert service.observation()["reaction_paused"]
    assert [p["action"] for path, p in bridge.calls if path == "/v1/commands"] == ["stop"]


@pytest.mark.asyncio
async def test_chest_is_owner_only_and_walk_can_resume_without_panel(runtime):
    """Model decisions cannot turn generic item pickup permission into a container withdrawal."""
    service, bridge, cfg, _ = runtime
    cfg["minecraft"].update(allow_pickup=True, model_enabled=False)
    await service.start()
    with pytest.raises(MinecraftError, match="capability_disabled"):
        await service.chat("取水下宝箱")
    await service.close()
    cfg["minecraft"]["allow_chest"] = True
    await service.start()
    with pytest.raises(MinecraftError, match="capability_disabled"):
        await service.command("retrieve_chest", expected=service.binding, revision=service.binding.revision)
    await service.chat("取水下宝箱")
    await service.chat("停下")
    await service.chat("继续跟我走")
    assert [p["action"] for path, p in bridge.calls if path == "/v1/commands"] == ["retrieve_chest", "stop", "accompany"]
    assert not service.observation()["reaction_paused"]


@pytest.mark.asyncio
async def test_persona_goal_and_owner_motion_drive_choices_without_a_panel(runtime):
    """Starting to walk in the same distance band must trigger a decision, not a forced follow."""
    from core.activity.minecraft_reaction import Decision
    service, bridge, cfg, _ = runtime
    cfg["minecraft"]["reaction_enabled"] = True
    game = {"health":20, "owner_visible":True, "owner_distance":6, "owner_moving":False}
    request = bridge.request
    async def observe(*args):
        return {**await request(*args), "game":dict(game)}
    bridge.request = observe
    choices = []
    async def choose(char, context, text):
        choices.append((context["objective"], context["allowed_actions"]))
        return Decision(action="accompany" if len(choices) == 2 else "none")
    service.reactor = choose
    await service.start()
    await service.tick()
    await service.reaction_task
    game["owner_moving"] = True
    service.binding.last_reaction_at = 0
    await service.tick()
    await service.reaction_task
    assert service.observation()["reaction_trigger"] == "motion_changed"
    assert [p["action"] for path, p in bridge.calls if path == "/v1/commands"] == ["accompany"]
    async def meet(*args):
        return Plan(reply="我们在这里碰头吧。", objective="meet_up")
    service.planner = meet
    await service.chat("我们在哪里会合？")
    service.binding.last_reaction_at = 0
    await service.tick()
    await service.reaction_task
    assert choices == [("stay_together", ("none", "approach")), ("stay_together", ("none", "accompany")),
                       ("stay_together", ("none", "approach", "follow", "accompany", "stop", "ask_main")),
                       ("meet_up", ("none", "approach"))]


@pytest.mark.asyncio
async def test_game_plain_speech_is_chat_only_even_with_action_words(runtime, monkeypatch):
    """A plain response from a chat preset should reach the game without gaining motion authority."""
    from core.activity import minecraft_companion as companion
    from types import SimpleNamespace
    service, bridge, _, _ = runtime
    service.planner = None
    monkeypatch.setattr(companion, "load", lambda _: SimpleNamespace(description="fixture"))
    monkeypatch.setattr(companion, "get_char_name", lambda _: "测试角色")
    monkeypatch.setattr(companion, "get_user_display_name", lambda: "测试玩家")
    monkeypatch.setattr(companion, "load_main_chat_recall", lambda *_: "")
    async def reply(messages, **kwargs):
        return "我们一起走吧。"
    monkeypatch.setattr(companion.llm_client, "chat", reply)
    await service.start()
    bridge.events = [{"seq": 1, "text": "出发吗"}]
    await service.tick()
    await service.chat_task
    assert [(p["action"], p["params"]) for path, p in bridge.calls if path == "/v1/commands"] == [
        ("say", {"text": "我们一起走吧。"})]


@pytest.mark.asyncio
async def test_game_chat_failure_is_visible_without_leaking_exception(runtime):
    """Failed generation produces a game notice without exposing provider text."""
    service, bridge, _, _ = runtime
    async def failed(*args):
        raise ValueError("fixture private error")
    service.planner = failed
    await service.start()
    bridge.events = [{"seq": 1, "text": "在吗"}]
    await service.tick()
    await service.chat_task
    assert service.observation()["error"] == "model_failed"
    assert [p["params"]["text"] for path, p in bridge.calls if path == "/v1/commands"] == [
        "[MC] 游戏聊天暂时无法生成回复。"]


@pytest.mark.asyncio
async def test_preview_requires_admin_registration_and_unchanged_pack(wardrobe_files, tmp_path, monkeypatch):
    """The renderer must never disclose pack files or follow substituted assets."""
    import json
    from fastapi import FastAPI
    import httpx
    from admin import auth
    from admin.routers import minecraft

    wd = wardrobe_files
    folder = tmp_path / ".minecraft" / "figura" / "avatars" / "veil"
    png = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aGj8AAAAASUVORK5CYII="
    cube = dict(type="cube", uuid="box", **{"from": [0, 0, 0]}, to=[1, 1, 1],
                faces={"north": dict(texture=0, uv=[0, 0, 1, 1])})
    mesh = dict(type="mesh", uuid="cloth", origin=[1, 0, 0],
                vertices=dict(a=[0, 0, 0], b=[1, 0, 0], c=[0, 1, 0]),
                faces={"f": dict(vertices=["a", "b", "c"], texture=0,
                                 uv=dict(a=[0, 0], b=[1, 0], c=[0, 1]))})
    model = dict(elements=[cube, mesh], textures=[dict(source=png, path="private")],
                 resolution=dict(width=2, height=2),
                 outliner=[dict(name="Head", origin=[1, 0, 0], rotation=[0, 0, 90],
                                children=["box", dict(name="Veil", children=["cloth"])])])
    (folder / "model.bbmodel").write_text(json.dumps(model))
    (folder / "script.lua").write_text('vanilla_model.PLAYER:setVisible(false) local veil = models.model.Head.Veil '
                                       'veil:setPrimaryRenderType("TRANSLUCENT") veil:setOpacity(0.38)')
    wd.scan()
    keys = {v: k for k, v in wd.catalog().items()}
    monkeypatch.setattr(auth, "resolve_token", lambda raw: auth.TokenInfo("fixture", frozenset({raw}), None))
    app = FastAPI()
    app.include_router(minecraft.control_router)
    prefix = "/settings/minecraft/wardrobe/preview/"
    url = prefix + keys["veil"]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        client.headers["Authorization"] = "Bearer activity"
        assert (await client.get(url)).status_code == 403
        client.headers["Authorization"] = "Bearer admin"
        assert (await client.get(prefix + "a"*64)).status_code == 404
        assert (await client.get(prefix + keys["cap"])).status_code == 422
        data = (await client.get(url)).json()
        assert set(data) == {"texture", "triangles"} and data["texture"] == png
        first, _, veil = data["triangles"]
        assert first[1] == [0, 0, 0, 0, 0] and first[3][-2:] == [.5, .5]
        assert veil[0] == .38 and veil[2][:3] == [1, 1, 0]
        (wd.root() / "avatars" / keys["veil"] / "avatar.json").write_text('{"changed":true}')
        assert (await client.get(url)).status_code == 422


@pytest.mark.asyncio
async def test_wait_near_owner_reconsiders_without_movement(runtime):
    """A deliberate wait must not freeze idle play until the player moves."""
    from core.activity.minecraft_reaction import Decision
    service, bridge, cfg, _ = runtime
    cfg["minecraft"].update(reaction_enabled=True, allow_wood=True)
    await service.start()
    request = bridge.request
    async def observe(*args):
        return {**await request(*args), "game": {"health": 20, "owner_visible": True,
                "owner_distance": 2, "visible_trees": [{"x": 3, "y": 64, "z": 2}]}}
    async def decide(char, context, text):
        return Decision(action="chop_tree" if context["trigger"] == "idle_check" else "none")
    bridge.request, service.reactor = observe, decide
    await service.tick()
    await service.reaction_task
    b = service.binding
    assert b.reaction_retry_at > time.monotonic()
    b.last_reaction_at -= 46
    await service.tick()
    assert b.reaction_calls == 1
    b.reaction_retry_at -= 46
    await service.tick()
    await service.reaction_task
    assert [c["action"] for path, c in bridge.calls if path == "/v1/commands"] == ["chop_tree"]
    await service.close()


@pytest.mark.asyncio
async def test_silent_reunion_cannot_grant_combat_or_replace_job(runtime):
    """Even with combat enabled, an unsolicited decision has movement authority only."""
    from core.activity.minecraft_reaction import Decision
    service, bridge, cfg, _ = runtime
    cfg["minecraft"].update(reaction_enabled=True, allow_defend=True)
    await service.start()
    scene = {"game": {"health": 20, "owner_visible": True, "owner_distance": 7}}
    request = bridge.request
    seen = []
    async def observe(*args):
        return {**await request(*args), **scene}
    async def decide(char, context, text):
        seen.append(context["allowed_actions"])
        return Decision(action="protect" if len(seen) > 1 else "none")
    bridge.request = observe
    service.reactor = decide
    await service.tick()
    await service.reaction_task
    service.binding.last_reaction_at = 0
    await service.tick()
    assert len(seen) == 1
    scene["game"]["owner_visible"] = False
    await service.tick()
    scene["game"]["owner_visible"] = True
    await service.tick()
    await service.reaction_task
    assert len(seen) == 2 and "protect" not in seen[-1]
    assert not any(p == "/v1/commands" for p, _ in bridge.calls)
    scene["current"] = {"action": "build_house"}
    service.binding.last_reaction_at = 0
    await service.tick()
    assert service.observation()["reaction_calls"] == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("reply,expected", [(401, "upstream_auth_failed"), (422, "reaction_http_422"),
                                            (200, None), (201, None), (202, None)])
async def test_minecraft_native_idle_choices_and_failure_visibility(runtime, monkeypatch, reply, expected):
    """A valid choice moves even at zero confidence. Transport failures never send commands."""
    import json
    from types import SimpleNamespace
    import httpx
    from core import model_registry, llm_failover
    service, bridge, cfg, _ = runtime
    cfg["minecraft"]["reaction_enabled"] = True
    await service.start()
    request = bridge.request
    async def observe(*args):
        return {**await request(*args), "game": {"health": 20, "owner_visible": True, "owner_distance": 6}}
    bridge.request = observe
    sent = []
    async def handle(req):
        criteria = json.loads(req.content)["questions"]["action"]["criteria"]
        sent.append(set(criteria))
        if reply >= 400:
            return httpx.Response(reply, text="private detail")
        return httpx.Response(reply, json={"model": "fixture", "answers": {"action": {
            "type": "choice", "choice": "approach", "confidence": {200: .51, 201: .95, 202: 0.0}[reply],
            "probabilities": {key: float(key == "approach") for key in criteria}}}})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        native = SimpleNamespace(name=f"native{reply}", api_protocol="systemone", client=client,
            base_url="https://api.example/v1", api_key="fixture", model="fixture", provider_kind="openai",
            request_timeout_s=3)
        monkeypatch.setattr(model_registry, "get_model_client", lambda *a, **kw: native)
        monkeypatch.setattr(llm_failover, "resolve_fallback_client", lambda *a, **kw: (None, "not_configured"))
        await service.tick()
        await service.reaction_task
    assert service.observation()["reaction_error"] == expected
    assert sent == [{"none", "approach", "follow", "accompany"}]
    assert [c["action"] for p, c in bridge.calls if p == "/v1/commands"] == ([] if expected else ["approach"])


@pytest.mark.parametrize("modern", [False, True])
def test_sync_matches_installed_mod_and_acknowledges_original_lease(wardrobe_files, monkeypatch, modern):
    """A legacy jar rejects a sixth line. Its receipt must still match the backend lease."""
    import hashlib
    from io import BytesIO
    from zipfile import ZipFile
    from integrations.minecraft.client import connect

    w = wardrobe_files
    w.scan()
    device, (_, game) = next(iter(w.instances().items()))
    (game / "mods").mkdir()
    with ZipFile(game / "mods" / "presence-wardrobe.jar", "w") as jar:
        if modern:
            jar.writestr("presence/mixin/BadgeMixin.class", b"fixture")
    pack = next(iter(w.catalog()))
    lease = "\n".join(["a" * 36, "b" * 36, "-", pack, "c" * 32, "同行者"])
    incoming, outgoing = BytesIO(), BytesIO()
    for msg in [[], "ready", lease, ""]:
        connect.send(incoming, msg)
    incoming.seek(0)
    monkeypatch.setattr("core.activity.minecraft.MinecraftService", lambda: MinecraftService(
        principal=lambda: ("test_owner", "fixture_character")))
    live = w.root() / (device + ".live")
    def tick(seconds):
        if live.exists():
            payload = live.read_text("utf8")
            assert payload == (lease if modern else lease.rsplit("\n", 1)[0])
            live.with_suffix(".seen").write_bytes((hashlib.sha256(payload.encode()).hexdigest() + "\nloaded").encode())
    monkeypatch.setattr(connect.time, "sleep", tick)
    with pytest.raises(EOFError):
        connect.sync(device, incoming, outgoing, tunnel=type("Tunnel", (), {"poll": lambda self: None})())
    outgoing.seek(0)
    for _ in range(3):
        connect.receive(outgoing)
    assert connect.receive(outgoing) == {"ack": hashlib.sha256(lease.encode()).hexdigest() + "\nloaded"}


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [False, True])
async def test_body_receives_session_defense_permission(runtime, enabled):
    """A follow command cannot grant itself combat privileges."""
    service, bridge, cfg, _ = runtime
    cfg["minecraft"]["allow_defend"] = enabled
    await service.start()
    assert next(data for path, data in bridge.calls if path == "/v1/connect").get("allow_defend", False) is enabled
    await service.close()


@pytest.mark.asyncio
async def test_retreat_prevents_new_environment_follow(runtime):
    """Local escape must not compete with a model trying to follow a moving player."""
    service, bridge, cfg, _ = runtime
    cfg["minecraft"]["reaction_enabled"] = True
    await service.start()
    game = service.snapshot["game"]
    game.update(owner_moving=True, owner_distance=8, self_preservation="retreat")
    assert not service.environment_actions(service.binding)
    game["self_preservation"] = None
    assert "accompany" in service.environment_actions(service.binding)
    await service.close()


@pytest.mark.asyncio
async def test_only_explicit_trail_request_allows_terrain_changes(runtime):
    """Ordinary follow and arbitrary action params cannot authorize digging."""
    service, bridge, _, _ = runtime
    await service.start()
    with pytest.raises(MinecraftError, match="invalid_params"):
        await service.command("follow", {"trail": True})
    await service.chat("开路跟我走")
    await service.chat("!pk follow")
    moves = [d for path, d in bridge.calls if path == "/v1/commands" and d["action"] == "follow"]
    assert [m["params"] for m in moves] == [{"trail": True}, {}]
    await service.close()


@pytest.mark.asyncio
async def test_survival_uses_world_protection_and_respects_owner_stop(runtime):
    """Session grants must not imply combat, or restart motion after an owner stop."""
    service, bridge, cfg, principal = runtime
    from core.activity import minecraft_world
    cfg["minecraft"].update(allow_survival=True, model_enabled=False)
    world = minecraft_world.key(MinecraftSettings.model_validate(cfg["minecraft"]))
    site = {"dimension": "overworld", "x": 1, "y": 60, "z": 3}
    from core.safe_write import safe_write_json
    assert safe_write_json(minecraft_world.path(*principal, world), {"project": {"site": site}})
    await service.start()
    data = next(d for p, d in bridge.calls if p == "/v1/connect")
    assert data["allow_survival"] and not data["allow_defend"]
    assert site in data["protected_sites"]
    original = bridge.request
    async def moving(method, path, payload=None):
        result = await original(method, path, payload)
        if path == "/v1/heartbeat":
            result["game"].update(owner_moving=True, owner_visible=True, owner_distance=7)
        return result
    bridge.request = moving
    await service.tick()
    await service.chat("停下")
    await service.tick()
    assert [d["action"] for p, d in bridge.calls if p == "/v1/commands"] == ["accompany", "stop"]
    await service.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("grant", [False, True])
async def test_survival_supplies_respect_separate_crafting_grant(runtime, grant):
    """Torch shortages may only start one authorized craft while the owner is resting."""
    service, bridge, cfg, _ = runtime
    cfg["minecraft"].update(allow_survival=True, allow_crafting=grant, model_enabled=False)
    await service.start()
    original = bridge.request
    async def resting(method, path, payload=None):
        result = await original(method, path, payload)
        if path == "/v1/heartbeat":
            result["game"].update(owner_visible=True, owner_moving=False, owner_distance=2,
                                  survival={"needs": ["light"]},
                                  inventory=[{"name": "stick", "count": 1}, {"name": "coal", "count": 2}])
        return result
    bridge.request = resting
    await service.tick()
    await service.tick()
    commands = [(d["action"], d["params"]) for p, d in bridge.calls if p == "/v1/commands"]
    assert commands == ([("craft", {"item": "torch"})] if grant else [])
    await service.close()


@pytest.mark.asyncio
async def test_survival_preference_ranks_feasible_choices_only(runtime):
    """Role hooks can prefer equipment over lighting without granting weapon access."""
    service, bridge, cfg, _ = runtime
    cfg["minecraft"].update(allow_survival=True, allow_crafting=True, model_enabled=False)
    service.survival_preference = lambda intent: {"stone_sword": 5, "stone_pickaxe": 3}.get(intent.item, 0)
    await service.start()
    original = bridge.request
    async def workshop(method, path, payload=None):
        result = await original(method, path, payload)
        if path == "/v1/heartbeat":
            result["game"].update(owner_visible=True, owner_moving=False, owner_distance=2,
                                  nearby_blocks=[{"name": "crafting_table"}],
                                  survival={"needs": ["light", "pickaxe", "weapon"]},
                                  inventory=[{"name": name, "count": 4} for name in ("stick", "coal", "cobblestone")])
        return result
    bridge.request = workshop
    await service.tick()
    assert [d["params"] for p, d in bridge.calls if p == "/v1/commands"] == [{"item": "stone_pickaxe"}]
    await service.close()


@pytest.mark.asyncio
async def test_cooperation_changes_jobs_and_supplies_without_chat(runtime):
    """A nearby builder gets matching supplies once, then a miner gets light, then independent work."""
    service, bridge, cfg, _ = runtime
    cfg["minecraft"].update(allow_survival=True, allow_giving=True, allow_crafting=True,
                            allow_wood=True, model_enabled=False)
    await service.start()
    original = bridge.request
    scene = dict(owner_visible=True, owner_moving=True, owner_distance=6,
                 survival={"activity": "building", "material": "oak_planks", "episode": 1},
                 inventory=[{"name": "oak_planks", "count": 12}])

    async def observe(method, path, payload=None):
        result = await original(method, path, payload)
        if path == "/v1/heartbeat":
            result["game"].update(scene)
        return result

    bridge.request = observe
    await service.tick()
    await service.tick()
    scene.update(owner_moving=False, survival={"activity": "mining", "episode": 2},
                 inventory=[{"name": "stick", "count": 2}, {"name": "coal", "count": 1}])
    await service.tick()
    scene.update(inventory=[{"name": "torch", "count": 8}])
    await service.tick()
    scene.update(survival={"activity": "idle"}, inventory=[], visible_trees=[{"name": "oak_log"}])
    await service.tick()
    assert [(d["action"], d["params"]) for p, d in bridge.calls if p == "/v1/commands"] == [
        ("give", {"item": "oak_planks", "count": 12}), ("craft", {"item": "torch"}),
        ("give", {"item": "torch", "count": 8}), ("chop_tree", {})]
    await service.close()


@pytest.mark.asyncio
async def test_survival_revalidates_movement_before_submitting(runtime):
    """If the player stops while the service is choosing a route, discard the stale walk."""
    service, bridge, cfg, _ = runtime
    cfg["minecraft"].update(allow_survival=True, model_enabled=False)
    await service.start()
    original = bridge.request
    async def stopped(method, path, payload=None):
        result = await original(method, path, payload)
        if path == "/v1/heartbeat":
            result["game"].update(owner_visible=True, owner_moving=True, owner_distance=6)
            if service.snapshot.get("game", {}).get("owner_moving"):
                result.update(owner_stop_revision=1, local_stop_reason="owner_stop")
        return result
    bridge.request = stopped
    await service.tick()
    await service.tick()
    assert service.observation()["reaction_paused"]
    assert not any(p == "/v1/commands" for p, _ in bridge.calls)
    await service.close()


@pytest.mark.asyncio
async def test_cooperation_rechecks_owner_activity_before_giving(runtime):
    """A builder who switches to farming before dispatch must not receive stale supplies."""
    service, bridge, cfg, _ = runtime
    cfg["minecraft"].update(allow_survival=True, allow_giving=True, model_enabled=False)
    await service.start()
    original = bridge.request
    phases = iter(["building", "farming"])

    async def changed(method, path, payload=None):
        result = await original(method, path, payload)
        if path == "/v1/heartbeat":
            result["game"].update(owner_visible=True, owner_distance=2, owner_moving=False,
                                  survival={"activity": next(phases), "material": "oak_planks"},
                                  inventory=[{"name": "oak_planks", "count": 8}])
        return result

    bridge.request = changed
    await service.tick()
    assert service.last_error == "stale_plan"
    assert not any(p == "/v1/commands" for p, _ in bridge.calls)
    await service.close()


@pytest.mark.asyncio
async def test_lived_in_base_survives_reconnect(runtime):
    """Remember the player's furnished sleeping place even without a bot-built house."""
    service, bridge, cfg, _ = runtime
    cfg["minecraft"].update(allow_survival=True, model_enabled=False)
    await service.start()
    original = bridge.request
    base = {"dimension": "overworld", "x": 3, "y": 62, "z": -4}

    async def sleeping(method, path, payload=None):
        result = await original(method, path, payload)
        if path == "/v1/heartbeat":
            result["game"]["survival"] = {"base": base}
        return result

    bridge.request = sleeping
    await service.tick()
    await service.close()
    await service.start()
    assert base in [d for p, d in bridge.calls if p == "/v1/connect"][-1]["protected_sites"]
    await service.close()


@pytest.mark.asyncio
async def test_stop_timeout_is_visible_until_same_connection_confirms(runtime):
    from core.activity.minecraft_bridge import BridgeError

    service, bridge, _, _ = runtime
    await service.start()
    original = bridge.request
    stop = {}

    async def delayed(method, path, payload=None):
        if path == "/v1/commands":
            stop.update(payload)
            raise BridgeError("bridge_unavailable")
        data = await original(method, path, payload)
        if path == "/v1/heartbeat":
            data["receipts"] = [{"command_id": stop["command_id"], "status": "succeeded"}]
        return data

    bridge.request = delayed
    with pytest.raises(BridgeError):
        await service.command("stop")
    assert service.observation()["stop_unconfirmed"]
    await service.tick()
    assert not service.observation()["stop_unconfirmed"]
    assert service.observation()["reaction_paused"]
    await service.close()


@pytest.mark.asyncio
async def test_trip_requires_negotiation_and_never_accepts_coordinates(runtime):
    service, bridge, cfg, _ = runtime
    await service.start()
    result = await service.chat("!pk trip 湖 400 360")
    assert "桥" in result["reply"]
    assert not any(p.get("action") == "return" for path, p in bridge.calls if path == "/v1/commands")
    with pytest.raises(MinecraftError):
        await service.command("return", {"path": [[0, 0, 0]]})
    await service.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["return", "stop", "offline", "false_success"])
async def test_known_trip_checks_position_presence_and_revocation(runtime, outcome):
    service, bridge, cfg, _ = runtime
    cfg["minecraft"].update(allow_exploration=True, allow_survival=True)
    original = bridge.request
    probe = {"v": 1, "presence": "visible", "grounded": True, "steps": []}
    receipts, legs = [], []

    def move(x):
        probe["steps"].append({"n": len(probe["steps"])+1, "cell": [x, 64, 0], "linked": True, "dim": "overworld"})

    async def request(method, path, payload=None):
        result = await original(method, path, payload)
        if "game" in result:
            result["game"].update(expedition=probe, dimension="overworld", owner_distance=2,
                                  position=dict(zip("xyz", probe["steps"][-1]["cell"])),
                                  food=20, time_of_day=1000, inventory=[{"name": "bread", "count": 5}])
            result["receipts"] = list(receipts)
        if path == "/v1/commands" and payload["action"] == "return":
            legs.append(payload["params"]["path"])
            receipts.append({**result, "action": "return"})
            if outcome != "false_success":
                move(legs[-1][-1][0])
        return result

    move(24)
    bridge.request = request
    await service.start()
    await service.chat("!pk mark 湖")
    for x in reversed(range(24)):
        move(x)
    await service.chat("!pk trip 湖 40 120")
    probe["presence"] = "online"
    await service.tick()
    assert legs[0][0] == [0, 64, 0]
    if outcome == "stop":
        await service.chat("!pk revoke")
    if outcome == "offline":
        probe["presence"] = "offline"
    for _ in range(5):
        await service.tick()
    travel = service.observation()["travel"]
    assert travel["phase"] == "off"
    if outcome == "return":
        assert legs[1][-1] == [24, 64, 0] and legs[-1][-1] == [0, 64, 0]
        assert travel["reason"] == "returned"
    else:
        assert len(legs) == 1 and travel["reason"] != "returned"
    await service.close()


@pytest.mark.asyncio
async def test_home_rechecks_blocks_and_inventory_before_finishing(runtime):
    from core.activity import minecraft_world
    service, bridge, cfg, _ = runtime
    cfg["minecraft"].update(allow_survival=True, allow_building=True, allow_crafting=True)
    original = bridge.request
    site = dict(x=4, y=64, z=0, dimension="overworld")
    actions = []
    stock = [{"name": "cherry_log", "count": 1}, {"name": "cherry_planks", "count": 2}]

    async def request(method, path, payload=None):
        result = await original(method, path, payload)
        if "game" in result:
            result["game"].update(owner_visible=True, inventory=stock, dimension="overworld")
        if path == "/v1/commands" and payload["action"] in ("plan_home", "craft"):
            actions.append(payload["action"])
            if payload["action"] == "craft":
                stock[:] = [{"name":"cherry_planks", "count":6}]
            else:
                assert payload["params"] == {"site":site,"design":DRAWING}
                result.update(site=site, total=42, placed=42, remaining={})
                if len(actions) == 1:
                    result.update(status="failed", error="build_materials_insufficient",
                                  remaining={"cherry_planks":6}, placed=36)
        return result

    bridge.request = request
    await service.start()
    b = service.binding
    minecraft_world.set_record(b, "project", {"site":site, "design":DRAWING, "placed":30, "remaining":{"cherry_planks":6}})
    minecraft_world.set_record(b, "work_plan", {"goal":"建家", "steps":["已经完成"]})
    report = await service.chat("!pk plan")
    assert "cherry_planks" in report["reply"] and "4" in report["reply"]
    await service.chat("!pk resume")
    await service.tick()
    await service.tick()
    assert service.binding.home.state["missing"] == {"cherry_planks":4}
    await service.close()
    await service.start()
    await service.tick()
    assert service.binding.objective == "wait_here"
    assert actions == ["plan_home","craft"]
    await service.chat("继续建家")
    await service.tick()
    assert service.observation()["home_goal"]["status"] == "completed"
    assert actions == ["plan_home","craft","plan_home"]
    await service.chat("!pk cancel")
    assert minecraft_world.read(b.uid,b.char_id,b.world)["project"]["placed"] == 42
    await service.close()


@pytest.mark.asyncio
async def test_scout_revisits_other_frontier_without_inventing_a_village(runtime):
    service, bridge, cfg, _ = runtime
    cfg["minecraft"].update(allow_survival=True, allow_exploration=True)
    original = bridge.request
    steps, receipts, ends = [], [], []

    def move(x):
        steps.append(dict(cell=[x,64,0], n=len(steps)+1, dim="overworld", linked=True))

    async def request(method, path, payload=None):
        result = await original(method, path, payload)
        if "game" in result:
            x = steps[-1]["cell"][0]
            result.update(receipts=receipts)
            result["game"].update(position=dict(x=x,y=64,z=0), dimension="overworld", food=20,
                inventory=[dict(name="bread",count=4)], time_of_day=1000, owner_distance=2,
                expedition=dict(v=1, presence="visible",grounded=True,steps=steps,
                                rays=[[1,0,4],[-1,0,4]] if x==0 else []))
        if path == "/v1/commands" and payload["action"] == "return":
            for p in payload["params"]["path"][1:]:
                move(p[0])
            ends.append(steps[-1]["cell"][0])
            receipts.append(result)
        return result

    bridge.request = request
    move(0)
    for _ in range(2):
        await service.start()
        await service.chat("!pk scout 30 100")
        for _ in range(3):
            await service.tick()
        travel = service.observation()["travel"]
        assert travel["reason"] == "returned" and not travel["discovery"]
        await service.close()
    assert ends == [4,0,-4,0]


@pytest.mark.asyncio
async def test_mining_agreement_prepares_before_swing_and_honors_correction(runtime):
    service, bridge, cfg, _ = runtime
    cfg["minecraft"].update(allow_survival=True, allow_giving=True, allow_crafting=True, model_enabled=False)
    original = bridge.request
    scene = dict(dimension="overworld", owner_visible=True, owner_distance=3,
                 inventory=[dict(name="stick",count=1),dict(name="coal",count=1)],
                 survival=dict(activity="idle",episode=1))

    async def request(method,path,payload=None):
        result = await original(method,path,payload)
        if "game" in result:
            result["game"].update(scene)
        return result

    bridge.request = request
    await service.start()
    await service.chat("准备下矿")
    await service.tick()
    scene.update(inventory=[dict(name="torch",count=4)],survival=dict(activity="mining",episode=2))
    await service.chat("火把够了")
    await service.tick()
    assert [(d["action"],d["params"]) for p,d in bridge.calls if p == "/v1/commands" and d["action"] != "say"] == [
        ("craft",{"item":"torch"})]
    await service.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("wish", ["plant", "explore"])
async def test_personal_choice_yields_to_work_and_remembers_veto(runtime, wish):
    from core.activity import minecraft_wishes
    service, bridge, cfg, _ = runtime
    cfg["minecraft"].update(allow_survival=True,allow_farming=True,allow_exploration=True)
    original = bridge.request
    scene = dict(health=20,food=20,owner_visible=True,owner_distance=2,daylight="day",
                 inventory=[dict(name="wheat_seeds",count=3)],survival={"activity":"idle"},
                 nearby_blocks=[dict(name="farmland",vacant=True)])

    async def request(method,path,payload=None):
        result = await original(method,path,payload)
        if "game" in result:
            result["game"].update(scene)
        return result

    bridge.request = request
    await service.start()
    settings = MinecraftSettings(**cfg["minecraft"])
    b = service.binding
    assert set(minecraft_wishes.offer(b,settings,scene)) == {"plant","explore"}
    minecraft_wishes.adopt(b,settings,scene,wish,"new_day")
    scene["survival"] = {"activity":"combat"}
    await service.tick()
    assert not [p for path,p in bridge.calls if path == "/v1/commands"]
    scene["survival"] = {"activity":"idle"}
    await service.tick()
    assert [p["action"] for path,p in bridge.calls if path == "/v1/commands"] == [wish]
    assert service.observation()["wish"]["status"] == "completed"
    await service.chat("!pk wish cancel")
    await service.close()
    await service.start()
    assert wish not in minecraft_wishes.offer(service.binding,settings,scene)
    await service.tick()
    assert len([p for path,p in bridge.calls if path == "/v1/commands" and p["action"] == wish]) == 1
    await service.close()


@pytest.mark.asyncio
async def test_same_trip_learns_from_low_food_and_reverts_after_correction(runtime):
    from core.activity import minecraft_world
    service, bridge, cfg, _ = runtime
    cfg["minecraft"].update(allow_survival=True,allow_exploration=True)
    original = bridge.request
    receipts, steps = [], []
    food = 20

    def step(x):
        steps.append(dict(n=len(steps)+1, cell=[x,64,0], dim="overworld", linked=True))

    async def request(method,path,payload=None):
        result = await original(method,path,payload)
        if "game" in result:
            result["game"].update(dimension="overworld",position=dict(zip("xyz",steps[-1]["cell"])),
                                  food=food,inventory=[dict(name="bread",count=1)],time_of_day=2000,
                                  expedition=dict(v=1,presence="visible",grounded=True,steps=steps))
            result["receipts"] = list(receipts)
        if path == "/v1/commands" and payload["action"] == "return":
            for x,y,z in payload["params"]["path"][1:]:
                step(x)
            receipts.extend([result,result])
        return result

    bridge.request = request
    step(8)
    await service.start()
    await service.chat("!pk mark 木屋")
    for i in reversed(range(8)):
        step(i)
    command = "!pk trip 木屋 20 100"
    await service.chat(command)
    await service.tick()
    food = 12
    await service.tick()
    food = 20
    await service.tick()
    assert service.observation()["travel"]["reason"] == "returned"
    await service.close()
    await service.start()
    assert "额外准备 1 份" in (await service.chat(command))["reply"]
    assert service.binding.trip is None
    await service.chat("!pk lessons correct food")
    await service.chat(command)
    assert service.binding.trip is not None
    await service.chat("!pk revoke")
    await service.chat("!pk lessons clear")
    b = service.binding
    save = minecraft_world.read(b.uid,b.char_id,b.world)
    assert save["lessons"]["items"] == [] and "木屋" in save["trails"]["marks"]
    await service.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("branch", ["finish","cancel","unknown","reserved","budget"])
async def test_personal_torch_project_uses_verified_steps_across_sessions(runtime,branch):
    from core.activity import minecraft_wishes as wishes, minecraft_world
    service, bridge, cfg, _ = runtime
    cfg["minecraft"].update(allow_survival=True,allow_crafting=True)
    settings = MinecraftSettings(**cfg["minecraft"])
    original = bridge.request
    scene = dict(health=20,food=20,owner_visible=True,owner_distance=2,daylight="day",
                 dimension="overworld",survival={"activity":"idle","needs":["light","blocks"]})
    stock = dict(oak_log=1, coal=1)
    actions = []

    async def request(method,path,payload=None):
        result = await original(method,path,payload)
        if "game" in result:
            result["game"].update(scene,inventory=[dict(name=k,count=v) for k,v in stock.items() if v])
        if path == "/v1/commands" and payload["action"]=="craft":
            item=payload["params"]["item"]
            actions.append(item)
            if branch=="unknown":
                return dict(result,status="outcome_unknown")
            if item=="planks":
                stock.update(oak_log=0,oak_planks=4)
            elif item=="stick":
                stock.update(oak_planks=2,stick=4)
            elif item=="torch":
                stock.update(stick=3,coal=0,torch=4)
            result.update(item="oak_planks" if item=="planks" else item,produced=4,requested=item)
        return result

    bridge.request=request
    await service.start()
    b=service.binding
    wishes.adopt(b,settings,service.snapshot["game"],"lighting","new_day")
    assert b.wish["status"]=="pending"
    if branch=="reserved":
        minecraft_world.set_record(b,"project",dict(remaining={"oak_log":1},design=DRAWING))
    if branch=="budget":
        b.model_calls=settings.model_calls_per_session
    await service.tick()
    if branch in ("reserved","budget"):
        assert actions==[]
    else:
        assert actions==["planks"]
        if branch=="cancel":
            await service.chat("!pk wish cancel")
        await service.close()
        await service.start()
        await service.tick()
        assert actions==["planks"]
        if branch=="finish":
            await service.chat("!pk wish join")
            scene["survival"]={"activity":"combat"}
            await service.tick()
            assert actions==["planks"]
            scene["survival"]={"activity":"idle"}
            await service.tick()
            await service.tick()
            assert actions==["planks","stick","torch"]
            assert service.observation()["wish"]["status"]=="completed"
            assert stock["torch"]==4
        else:
            assert service.observation()["wish"]["status"]==("unknown" if branch=="unknown" else "canceled")
    await service.close()


@pytest.mark.asyncio
async def test_garden_rechecks_vacancy_and_seed_across_dawn(runtime):
    from core.activity import minecraft_wishes as wishes
    service,bridge,cfg,_=runtime
    cfg["minecraft"].update(allow_survival=True,allow_farming=True)
    original=bridge.request
    seeds=[dict(name="wheat_seeds",count=2)]
    fields=[dict(name="farmland",vacant=True,x=x) for x in (0,1)]
    scene=dict(health=20,food=20,owner_visible=True,owner_distance=2,daylight="day",
               survival={"activity":"idle"},inventory=seeds,nearby_blocks=fields)
    async def request(method,path,payload=None):
        result=await original(method,path,payload)
        if "game" in result:
            from copy import deepcopy
            result["game"].update(deepcopy(scene))
        if path=="/v1/commands" and payload["action"]=="plant":
            assert payload["params"]=={"item":"wheat_seeds"}
            fields.pop()
            seeds[0]["count"]-=1
            result["planted"]="wheat"
        return result
    bridge.request=request
    await service.start()
    wishes.adopt(service.binding,MinecraftSettings(**cfg["minecraft"]),scene,"garden","new_day")
    await service.tick()
    assert seeds[0]["count"]==1
    scene["daylight"]="night"
    await service.tick()
    scene["daylight"]="day"
    fields[0]["vacant"]=False
    await service.tick()
    assert seeds[0]["count"]==1
    fields[0]["vacant"]=True
    await service.tick()
    assert seeds[0]["count"]==0 and service.observation()["wish"]["done"]==2
    await service.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("interrupt",["finish","stop","revoke","off","failed","world"])
async def test_learned_recipe_requires_distinct_successes_and_live_grants(runtime,interrupt):
    from core.activity import minecraft_wishes as wishes
    service,bridge,cfg,_=runtime
    cfg["minecraft"].update(allow_survival=True,allow_crafting=True)
    settings=MinecraftSettings(**cfg["minecraft"])
    stock,actions,receipts={},[],[]
    original=bridge.request
    async def request(method,path,payload=None):
        result=await original(method,path,payload)
        if "game" in result:
            result.update(receipts=receipts[:])
            result["game"].update(owner_visible=True,owner_distance=2,dimension="overworld",
                health=20,food=20,daylight="day",survival=dict(activity="idle"),
                inventory=[dict(name=k,count=v) for k,v in stock.items() if v])
        if path=="/v1/commands" and payload["action"]=="craft":
            item=payload["params"]["item"]
            actions.append(item)
            if len(actions)>6 and interrupt=="failed":
                return dict(result,status="outcome_unknown")
            if item=="planks":
                stock.update(oak_log=0,oak_planks=4)
            elif item=="stick":
                stock.update(oak_planks=2,stick=4)
            else:
                stock.update(stick=3,coal=0,torch=4)
            result.update(action="craft",item="oak_planks" if item=="planks" else item,produced=4)
            receipts.extend([result,result])
        return result

    bridge.request=request
    for n in (1,2):
        stock.clear()
        stock.update(oak_log=1,coal=1)
        receipts.clear()
        await service.start()
        wishes.adopt(service.binding,settings,service.snapshot["game"],"lighting","new_day")
        for _ in range(3):
            await service.tick()
        assert actions[-3:]==["planks","stick","torch"]
        assert service.observation()["learning"]["combinations"]==n//2
        await service.close()

    stock.clear()
    stock.update(oak_log=1,coal=1)
    if interrupt=="world":
        cfg["minecraft"]["world_id"]="other"
    await service.start()
    if interrupt=="off":
        await service.chat("!pk lessons off")
    await service.chat("准备下矿")
    await service.tick()
    if interrupt in ("world","off"):
        assert actions[-1]=="stick"
    else:
        assert actions[-1]=="planks"
        if interrupt=="stop":
            await service.chat("!pk stop")
        if interrupt=="revoke":
            cfg["minecraft"]["allow_crafting"]=False
        await service.tick()
        await service.tick()
        if interrupt=="finish":
            assert actions[6:]==["planks","stick","torch"]
            await service.chat("!pk lessons clear")
            assert service.observation()["learning"]["combinations"]==0
        else:
            assert actions[6:]==["planks"]
    await service.close()


@pytest.mark.asyncio
async def test_learned_light_handoff_checks_every_receipt_and_obeys_correction(runtime):
    service,bridge,cfg,_=runtime
    cfg["minecraft"].update(allow_survival=True,allow_crafting=True,allow_giving=True)
    original=bridge.request
    actions,receipts,items=[],[],[]
    async def request(method,path,payload=None):
        result=await original(method,path,payload)
        if "game" in result:
            result.update(receipts=list(receipts))
            result["game"].update(health=20,food=20,owner_visible=True,owner_distance=2,dimension="overworld",
                                   survival=dict(activity="idle"),inventory=list(items))
        if path=="/v1/commands" and payload["action"] in ("craft","give"):
            action=payload["action"]
            actions.append(action)
            if action=="craft":
                assert payload["params"]=={"item":"torch"}
                items[:]=[dict(name="torch",count=4)]
                receipts.append(dict(result,action=action,item="torch",produced=4))
                return dict(result,status="running")
            assert payload["params"]=={"item":"torch","count":4}
            items.clear()
            result.update(action="give",item="torch",dropped=4)
        return result
    bridge.request=request
    for n in range(4):
        actions.clear()
        receipts.clear()
        items[:]=[dict(name="stick",count=1),dict(name="coal",count=1)]
        await service.start()
        await service.chat("!pk mine")
        await service.tick()
        assert actions==["craft"]
        if n>=2:
            assert service.observation()["learning"]["steps_left"]==2
        if n==3:
            await service.chat("火把够了")
        await service.tick()
        await service.tick()
        if n==3:
            assert actions==["craft"]
        else:
            assert actions==["craft","give"]
            assert service.observation()["cooperation"]["handoff"]=="dropped_unconfirmed"
        await service.close()


@pytest.mark.asyncio
async def test_returned_scout_can_prepare_torches_without_spending_house_supplies(runtime):
    service, bridge, cfg, _ = runtime
    cfg["minecraft"].update(allow_survival=True, allow_crafting=True, allow_giving=True)
    original = bridge.request
    stock = [{"name":"coal","count":1}, {"name":"stick","count":1}]
    actions = []

    async def request(method, path, payload=None):
        result = await original(method, path, payload)
        if "game" in result:
            result["game"].update(owner_visible=True, owner_distance=2, dimension="overworld",
                                  inventory=stock, survival={"activity":"idle"},
                                  project={"remaining":{"cherry_planks":30,"stone":12}})
        if path == "/v1/commands" and payload["action"] != "say":
            actions.append((payload["action"],payload["params"]))
        return result

    bridge.request = request
    await service.start()
    service.binding.objective = "wait_here"
    await service.tick()
    assert actions == []
    await service.chat("!pk mine")
    await service.tick()
    assert actions == [("craft",{"item":"torch"})]
    await service.chat("!pk stop")
    await service.tick()
    assert actions[-1][0] == "stop"
    await service.close()


def test_shared_wood_does_not_prevent_using_unreserved_sticks():
    from core.activity.minecraft_survival import select
    cfg = MinecraftSettings(allow_crafting=True, allow_giving=True)
    game = dict(survival={"activity":"mining","intent":"mining"},
                inventory=[{"name":"stick","count":1},{"name":"coal","count":1}],
                project={"remaining":{"cherry_planks":30}})
    assert select(cfg,game) == ("craft",{"item":"torch"})
    game["project"]["remaining"]["stick"] = 1
    assert select(cfg,game) is None
    game["inventory"] = [{"name":"torch","count":4}]
    game["project"]["remaining"]["torch"] = 2
    assert select(cfg,game) is None


def test_mining_handoff_does_not_spend_spare_fuel_on_repeat_supply():
    from core.activity.minecraft_survival import Work, select
    cfg = MinecraftSettings(allow_crafting=True, allow_giving=True)
    game = dict(dimension="overworld",owner_visible=True,survival={"activity":"idle"},
                inventory=[{"name":"torch","count":4},{"name":"stick","count":1},{"name":"coal","count":1}])
    work = Work()
    work.agree(game,"mining")
    work.refresh(game,[])
    choice = select(cfg,game,work=work)
    assert choice == ("give",{"item":"torch","count":4})
    work.submitted(game,choice,{"command_id":"drop","status":"succeeded"})
    game["inventory"].pop(0)
    assert select(cfg,game,work=work) is None
