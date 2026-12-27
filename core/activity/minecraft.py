"""Minecraft domain orchestration. Startup owns its supervisor; routers never spawn it."""
from __future__ import annotations

import asyncio
import hashlib
import json
import time
import uuid
from dataclasses import dataclass, field

from core.activity import minecraft_wardrobe as wardrobe, minecraft_world, store, transcript
from core.activity.minecraft_companion import SURVIVAL, validate_survival
from core.activity.minecraft_reaction import choices, failure_code, resolve, surroundings, trigger_reason, work_actions
from core.activity import minecraft_household as household, minecraft_survival, minecraft_routes, minecraft_goals, minecraft_wishes, minecraft_lessons, minecraft_practice
from core.activity.minecraft_context import live_facts, recent_dialogue
from core.activity.minecraft_proactive import Moments, propose
from core.activity.minecraft_bridge import Bridge, BridgeError, HttpBridge, MinecraftBody
from core.gaming.registry import attach_proposal, detach_proposal, games
from core.gaming.runtime import Command, Rejected, Runtime, Scope
from core.activity.minecraft_settings import bridge_token, readiness, settings
from core.config_loader import get_config
from core.dream.dream_state import DreamGuardStatus, get_reality_guard_status

CANCEL_PLAN = {"取消计划", "!pk cancel"}
STOP_REQUESTS = {"!pk revoke", "停下", "停止", "!pk stop"} | CANCEL_PLAN
TRAIL_REQUESTS = {"开路跟我走", "!pk trail"}
CONTROLS = {"!pk follow": "follow", "!pk return": "return", "!pk chest": "retrieve_chest",
            "取水下宝箱": "retrieve_chest", "跟我走": "accompany", "继续跟我走": "accompany"}


def chat_actions(cfg, game):
    allowed = ("none", "approach", "follow", "accompany", "stop", *work_actions(cfg, game))
    if cfg.allow_defend:
        allowed += ("protect",)
    if game.get("self_preservation"):
        allowed = ("none", "stop")
    return [d.model_dump() for d in choices(allowed, game).values() if d.action != "finish_plan"]


def public_receipt(receipt):
    return {k: v for k, v in receipt.items() if k not in ("site", "clue", "container", "contents")}


class MinecraftError(RuntimeError):
    pass


@dataclass
class Binding:
    uid: str
    char_id: str
    session_id: str
    epoch: str
    config_digest: str
    event_seq: int = 0
    revision: int = 0
    last_model_at: float = 0
    model_calls: int = 0
    reaction_calls: int = 0
    last_reaction_at: float = 0
    reaction_signature: str = ""
    pause_reason: str = ""
    movement_id: str = ""
    reaction_receipt: dict | None = None
    failed_motion_revision: int = -1
    reaction_trigger: str = ""
    reaction_decision: str = ""
    reaction_retry_at: float = 0
    route_digest: str = ""
    companion_goal: str | None = None
    objective: str = "stay_together"
    goal_renewed_at: float = 0
    work: minecraft_survival.Work = field(default_factory=minecraft_survival.Work)
    wardrobe_instance: str = ""
    appearance: str | None = None
    world: str = ""
    progress_error: bool = False
    practice: minecraft_practice.Practice = field(default_factory=minecraft_practice.Practice)
    learning: bool = True
    advice: str = ""
    wish: dict = field(default_factory=dict)
    wish_command: str = ""
    wish_started: float = 0
    home: minecraft_goals.Home = field(default_factory=minecraft_goals.Home)
    trip: minecraft_routes.Trip | None = None
    discovery: str = ""
    route_reason: str = ""
    recording: bool = False
    recorded: int = 0
    moments: Moments = field(default_factory=Moments)

    @property
    def reaction_paused(self):
        return bool(self.pause_reason)


class MinecraftService:
    def __init__(self, *, config=get_config, principal=None, bridge_factory=None, planner=None, reactor=None, survival_preference=None):
        self.config = config
        self.principal = principal or self._principal
        self.bridge_factory = bridge_factory or (lambda cfg: HttpBridge(cfg.bridge_url, bridge_token()))
        self.planner = planner
        self.reactor = reactor
        self.survival_preference = survival_preference
        self.binding: Binding | None = None
        self.bridge: Bridge | None = None
        self.runtime: Runtime | None = None
        self.lock = asyncio.Lock()
        self.snapshot: dict = {}
        self.last_error: str | None = None
        self.worker_alive = False
        self.chat_task: asyncio.Task | None = None
        self.model_busy = False
        self.dropped_messages = 0
        self.last_model_latency_seconds: float | None = None
        self.chat_error: str | None = None
        self.reaction_task: asyncio.Task | None = None
        self.reaction_error: str | None = None
        self.reaction_latency_seconds: float | None = None
        self.reaction_busy = False

    def route_digest(self) -> str:
        return hashlib.sha256(json.dumps(self.config().get("model_presets", {}), sort_keys=True, default=str).encode()).hexdigest()

    def _principal(self) -> tuple[str, str]:
        from core.character_context import active_character_id
        cfg = self.config()
        uid = str(cfg.get("scheduler", {}).get("owner_id") or cfg.get("default_user_id") or "owner")
        if get_reality_guard_status(uid) != DreamGuardStatus.ALLOW:
            raise MinecraftError("reality_unavailable")
        return uid, active_character_id()

    @staticmethod
    def digest(cfg) -> str:
        # Include feature grants and budgets: changes revoke previous authority.
        return hashlib.sha256(cfg.model_dump_json().encode()).hexdigest()

    def valid(self, b: Binding) -> bool:
        try:
            cfg = settings(self.config())
            return cfg.enabled and self.digest(cfg) == b.config_digest and self.route_digest() == b.route_digest and self.principal() == (b.uid, b.char_id)
        except Exception:
            return False

    def sync_appearance(self):
        b = self.binding
        if b:
            try:
                b.appearance = wardrobe.publish(b, settings(self.config()).owner_uuid, self.snapshot)
            except (ValueError, OSError, KeyError):
                b.appearance = "wardrobe_unavailable"

    def save_progress(self, b, *, chat=""):
        try:
            minecraft_routes.record(b, self.snapshot.get("game") or {})
            minecraft_world.observe(b, self.snapshot, chat=chat)
            minecraft_world.attach(b, self.snapshot)
            b.progress_error = False
        except (OSError, ValueError, KeyError):
            b.progress_error = True

    def observation(self) -> dict:
        b = self.binding
        return {"worker_alive": self.worker_alive, "active": b is not None,
                "stop_unconfirmed": bool(self.runtime and self.runtime.pending_stop),
                "appearance": b.appearance if b else None, "progress_error": bool(b and b.progress_error),
                "connection_state": self.snapshot.get("status", "unavailable"),
                "snapshot_age_seconds": max(0, time.time() - self.snapshot.get("observed_at", 0) / 1000) if self.snapshot.get("observed_at") else None,
                "current": self.snapshot.get("current"),
                "survival": (self.snapshot.get("game") or {}).get("survival"),
                "receipts": [public_receipt(r) for r in self.snapshot.get("receipts", [])[-30:]],
                "error": self.last_error, "model_calls": b.model_calls if b else 0,
                "dropped_messages": self.dropped_messages,
                "last_model_latency_seconds": self.last_model_latency_seconds,
                "chat_error": self.chat_error,
                "reaction_calls": b.reaction_calls if b else 0, "reaction_error": self.reaction_error,
                "reaction_latency_seconds": self.reaction_latency_seconds,
                "reaction_paused": bool(b and b.reaction_paused),
                "reaction_pause_reason": b.pause_reason if b else "",
                "reaction_receipt": b.reaction_receipt if b else None,
                "reaction_busy": self.reaction_busy,
                "reaction_trigger": b.reaction_trigger if b else "",
                "reaction_decision": b.reaction_decision if b else "",
                "companion_goal": b.companion_goal if b else None,
                "cooperation": {"agreement": b.work.agreement, "handoff": b.work.handoff} if b else {},
                "learning": {"enabled": bool(b and b.learning), "applied": b.advice if b else "",
                             "combinations": len(b.practice.learned) if b else 0,
                             "steps_left": len(b.practice.remaining) if b else 0,
                             "check_required": bool(b and b.practice.blocked)},
                "wish": {k:v for k,v in b.wish.items() if k in ("action","status","evidence","limit","done")} if b else {},
                "home_goal": {k:v for k,v in b.home.state.items() if k in ("phase","status","reason","evidence")} if b else {},
                "travel": {"discovery": b.discovery if b else "", "phase": b.trip.phase if b and b.trip else "off",
                           "reason": b.route_reason if b else "",
                           "evidence": "ground_contact" if b and b.recording else "",
                           "remaining_seconds": max(0, int(b.trip.deadline-time.monotonic())) if b and b.trip else 0},
                "movement_objective": b.objective if b else None,
                "proactive_score": round(b.moments.score(), 2) if b else 0,
                "water": {k: (self.snapshot.get("game") or {}).get(k) for k in ("in_water", "oxygen", "diving")},
                "action_outcomes": {status: sum(r.get("status") == status for r in self.snapshot.get("receipts", []))
                                    for status in ("running", "succeeded", "failed", "canceled", "outcome_unknown")}}

    async def start(self) -> dict:
        async with self.lock:
            if not self.worker_alive:
                raise MinecraftError("worker_offline")
            cfg = settings(self.config())
            ready = readiness(cfg)
            if ready != "ready":
                raise MinecraftError(ready)
            uid, char_id = self.principal()
            if self.binding:
                raise MinecraftError("session_already_active")
            bridge = self.bridge_factory(cfg)
            session = store.create_session(uid, char_id, "minecraft", {"connection": "connecting", "model_calls": 0})
            runtime = None
            try:
                world = minecraft_world.key(cfg)
                options = {
                    "host": cfg.host, "port": cfg.port, "version": cfg.version, "username": cfg.username,
                    "auth": cfg.auth, "owner_uuid": cfg.owner_uuid, "allow_defend": cfg.allow_defend,
                }
                if cfg.allow_survival:
                    options.update(allow_survival=True, recover_drops=cfg.allow_pickup,
                                   protected_sites=minecraft_world.protected_sites(uid, char_id, world))
                runtime, snapshot = await Runtime.connect(
                    uid=uid, character=char_id, game="minecraft", world=world, session=session.session_id,
                    body=MinecraftBody(bridge), skills=games()["minecraft"].skills, options=options)
                binding = Binding(uid, char_id, session.session_id, runtime.scope.epoch, self.digest(cfg))
                binding.world = world
                saved = minecraft_world.read(uid, char_id, world)
                minecraft_lessons.refresh(binding)
                binding.practice.load(binding)
                binding.wish = saved.get("wish", {})
                if binding.wish.get("status") in ("pending","running"):
                    minecraft_wishes.save(binding,status="unknown" if binding.wish["status"] == "running" else "paused")
                goal = saved.get("home_goal") or {}
                project = saved.get("project") or {}
                if (project.get("design") and project.get("site") and project.get("status") != "succeeded"
                        and goal.get("status") not in ("completed","canceled")):
                    binding.objective = "wait_here"
                if goal and goal.get("status") not in ("completed","canceled"):
                    binding.home.pause(binding, "reconnect")
                elif goal:
                    binding.home.state = goal
                binding.route_digest = self.route_digest()
                minecraft_world.attach(binding, snapshot)
                if not self.valid(binding):
                    raise MinecraftError("authority_changed")
                session.state = {"connection": snapshot["status"], "connection_epoch": binding.epoch, "model_calls": 0}
                store.save_session(session)
            except Exception:
                if runtime:
                    try:
                        await runtime.disconnect()
                    except BridgeError:
                        pass
                store.close_session(char_id, uid, "minecraft", session.session_id)
                raise
            self.binding, self.bridge, self.snapshot = binding, bridge, snapshot
            self.runtime = runtime
            self.dropped_messages = 0
            self.last_error = None
            self.chat_error = self.last_model_latency_seconds = None
            self.reaction_error = self.reaction_latency_seconds = None
            self.sync_appearance()
            attach_proposal("minecraft", binding.session_id, propose)
            return {"session_id": session.session_id, "state": snapshot}

    async def _close(self, reason: str):
        b = self.binding
        runtime, self.runtime = self.runtime, None
        self.binding = None; self.bridge = None
        if self.chat_task:
            self.chat_task.cancel()
        if self.reaction_task:
            self.reaction_task.cancel()
        if b:
            detach_proposal("minecraft", b.session_id)
            self.last_error = reason
            try:
                wardrobe.clear(b)
            except OSError:
                pass  # Client also expires a lease after 12 seconds.
            try:
                if runtime:
                    final = await runtime.disconnect()
                    if final.get("connection_epoch") == b.epoch:
                        self.snapshot = final
            except BridgeError:
                pass  # Body lease expires independently; never claim a successful disconnect.
            finally:
                self.save_progress(b)
                session = store.load_session(b.char_id, b.uid, "minecraft", b.session_id)
                if session:
                    session.state = {"connection": "closed", "close_reason": reason,
                                     "model_calls": b.model_calls, "last_model_latency_seconds": self.last_model_latency_seconds,
                                     "reaction_calls": b.reaction_calls, "reaction_error": self.reaction_error,
                                     "reaction_latency_seconds": self.reaction_latency_seconds,
                                     "current": self.snapshot.get("current"), "receipts": self.snapshot.get("receipts", [])[-30:]}
                    store.save_session(session)
                store.close_session(b.char_id, b.uid, "minecraft", b.session_id)
        self.snapshot = {}

    async def close(self, reason: str = "owner_closed"):
        async with self.lock:
            await self._close(reason)

    def _bound(self, b):
        return (self.runtime is not None and self.binding is b and
                self.runtime.scope == Scope(b.uid, b.char_id, "minecraft", b.world, b.session_id, b.epoch))

    async def _dispatch(self, b, action, params, *, command_id=None, automatic=False, manual=False):
        runtime = self.runtime
        if not self._bound(b):
            raise MinecraftError("stale_plan")
        facts = {"owner_stop_revision": self.snapshot.get("owner_stop_revision", 0)}
        if automatic:
            facts["automatic"] = True
        try:
            grants = {**SURVIVAL, "pickup": "allow_pickup", "retrieve_chest": "allow_chest",
                      "protect": "allow_defend", "defend": "allow_defend",
                      "collect_iron": "allow_mining", "build_house": "allow_building"}
            cfg = settings(self.config())
            permitted = runtime.skills.difference(k for k, flag in grants.items() if not getattr(cfg, flag))
            view = runtime.observe(b.revision, {action}, permitted, facts)
            cmd = Command(view, action, params, command_id or uuid.uuid4().hex)
            if action == "return" and params.get("trip"):
                if not (b.trip and b.trip.token == params["trip"] and cfg.allow_exploration and cfg.allow_survival):
                    raise MinecraftError("capability_disabled")
                ttl = min(20, b.trip.deadline - time.monotonic())
                cmd = Command(view, action, params, cmd.id, int((time.time()+ttl)*1000))
            return await runtime.submit(cmd, pause=manual and action == "stop",
                                        resume=manual and action not in {"stop", "say"})
        except Rejected as exc:
            raise MinecraftError("action_failed" if str(exc) == "invalid_receipt" else str(exc)) from exc

    async def command(self, action: str, params: dict | None = None, *, command_id: str | None = None,
                      expected: Binding | None = None, revision: int | None = None,
                      environment: str = "", proactive: bool = False, trail: bool = False,
                      survival: bool = False, planned: bool = False, personal: bool = False, chain: tuple = ()) -> dict:
        requested = self.binding
        if requested and expected is None:
            # Revoke an in-flight decision even while its final heartbeat holds the lock.
            requested.revision += 1
        async with self.lock:
            b = self.binding
            if requested is not b:
                raise MinecraftError("stale_plan")
            if not b or not self.bridge:
                raise MinecraftError("no_active_session")
            if expected is not None and (b is not expected or b.revision != revision):
                raise MinecraftError("stale_plan")
            if planned:
                live = await self.runtime.poll()
                session = store.find_active_session(b.char_id,b.uid,"minecraft")
                if (not session or session.session_id != b.session_id or not self.valid(b)
                        or not live.get("game") or abs(time.time()*1000-live.get("observed_at",0)) > 6000):
                    raise MinecraftError("stale_plan")
                minecraft_world.attach(b, live)
                if (not b.home.active or b.trip or b.revision != revision or b.reaction_paused
                        or live.get("current") or live.get("status") != "connected"
                        or live.get("event_seq", 0) > b.event_seq or live["game"].get("self_preservation")
                        or live.get("owner_stop_revision", 0) != self.snapshot.get("owner_stop_revision", 0)
                        or b.home.decide(b, settings(self.config()), live["game"])[1] != (action, params)):
                    raise MinecraftError("stale_plan")
                self.snapshot = live
            if survival:
                if not settings(self.config()).allow_survival:
                    raise MinecraftError("capability_disabled")
                live = await self.runtime.poll()
                game = live.get("game") or {}
                if (live.get("session_id") != b.session_id or live.get("connection_epoch") != b.epoch
                        or live.get("status") != "connected" or not self.valid(b) or b.revision != revision
                        or live.get("owner_stop_revision", 0) != self.snapshot.get("owner_stop_revision", 0)
                        or live.get("event_seq", 0) > b.event_seq or live.get("current") != self.snapshot.get("current")
                        or self.model_busy or b.reaction_paused or game.get("self_preservation")
                        or not game.get("owner_visible") or (game.get("survival") or {}).get("paused")):
                    raise MinecraftError("stale_plan")
                minecraft_world.attach(b, live)
                b.work.apply(game)
                if personal or chain:
                    session = store.find_active_session(b.char_id,b.uid,"minecraft")
                    if (not session or session.session_id != b.session_id
                            or abs(time.time()*1000-live.get("observed_at",0)) > 6000
                            or (personal and minecraft_wishes.choose(b,settings(self.config()),game) != (action,params))
                            or (chain and b.practice.next(b,settings(self.config()),game) != ((action,params),chain))):
                        raise MinecraftError("stale_plan")
                if (minecraft_survival.episode(game) != b.work.context
                        or (not personal and not chain and (action, params) not in minecraft_survival.options(settings(self.config()), game))):
                    raise MinecraftError("stale_plan")
            if proactive:
                live = await self.runtime.poll()
                if (action != "say" or b.revision != revision or b.reaction_paused
                        or live.get("session_id") != b.session_id or live.get("connection_epoch") != b.epoch
                        or live.get("event_seq", 0) > b.event_seq or live.get("status") != "connected"
                        or not (live.get("game") or {}).get("owner_visible")
                        or live.get("owner_stop_revision", 0) != self.snapshot.get("owner_stop_revision", 0)):
                    raise MinecraftError("stale_plan")
            if environment:
                live = await self.runtime.poll()
                session = store.find_active_session(b.char_id, b.uid, "minecraft")
                if (not session or session.session_id != b.session_id or not self.valid(b)
                        or live.get("session_id") != b.session_id or live.get("connection_epoch") != b.epoch
                        or live.get("owner_stop_revision", 0) != self.snapshot.get("owner_stop_revision", 0)
                        or live.get("event_seq", 0) > b.event_seq or b.revision != revision
                        or b.reaction_paused or self.model_busy or environment != surroundings(live)
                        or live.get("current") != self.snapshot.get("current")
                        or action not in self.environment_actions(b)):
                    raise MinecraftError("stale_reaction")
            if action != "stop" and not self.valid(b):
                await self._close("authority_changed")
                raise MinecraftError("authority_changed")
            cfg = settings(self.config())
            params = params or {}
            if expected and action == "give" and params.get("item") in b.work.uncertain:
                raise MinecraftError("handoff_unconfirmed")
            if action in ("give","craft") and b.work.agreement == "enough" and params.get("item") == "torch" and expected:
                raise MinecraftError("capability_disabled")
            if b.trip and action not in ("say", "stop"):
                raise MinecraftError("body_busy")
            if action == "stop":
                if b.trip:
                    minecraft_routes.finish(b, "stopped")
                b.recording = False
                b.practice.reset()
                b.work.agreement = ""
            if action not in games()["minecraft"].skills:
                raise MinecraftError("invalid_action")
            if action == "retrieve_chest" and (not cfg.allow_chest or expected is not None):
                raise MinecraftError("capability_disabled")
            if action == "pickup" and not cfg.allow_pickup or action in {"defend", "protect"} and not cfg.allow_defend:
                raise MinecraftError("capability_disabled")
            if action in SURVIVAL:
                if not getattr(cfg, SURVIVAL[action]):
                    raise MinecraftError("capability_disabled")
                try:
                    if action in ("plan_home", "plan_pen"):
                        from core.activity.minecraft_build import BuildParams, PenParams
                        if action == "plan_pen" and not cfg.allow_farming:
                            raise MinecraftError("capability_disabled")
                        schema = PenParams if action == "plan_pen" else BuildParams
                        params = schema.model_validate(params).model_dump(exclude_none=True)
                    else:
                        validate_survival(action, params)
                        if (action == "craft" and "_fence" in params["item"]
                                and params["item"] not in (self.snapshot.get("game") or {}).get("pen_palette", [])):
                            raise ValueError("unknown_fence")
                    if action in household.GRANTS:
                        game = self.snapshot.get("game") or {}
                        if (action, params) not in household.options(game):
                            raise ValueError("target_unavailable")
                        if action == "lure":
                            pen = minecraft_world.read(b.uid,b.char_id,b.world).get("pen") or {}
                            if pen.get("status") != "succeeded" or not pen.get("site"):
                                raise ValueError("pen_unavailable")
                            params = {**params, "pen": {"site":pen["site"], "design":pen["design"]}}
                        if action in {"inspect_chest","deposit","withdraw"}:
                            params = dict(params)
                            boxes = game["chests"]
                            chosen = params.pop("box")
                            box = next(c for c in boxes if c["box"] == chosen)
                            params["container"] = {k:box[k] for k in ("x","y","z","dimension")}
                except ValueError:
                    raise MinecraftError("invalid_params") from None
            elif action == "build_house":
                if not cfg.allow_building:
                    raise MinecraftError("capability_disabled")
                from core.activity.minecraft_build import BuildParams
                params = BuildParams.model_validate(params).model_dump()
                if not params["site"]:
                    raise MinecraftError("invalid_params")
            elif action == "collect_iron":
                if not cfg.allow_mining:
                    raise MinecraftError("capability_disabled")
                if set(params) != {"count", "radius"} or any(type(params[k]) is not int or not 1 <= params[k] <= 8 for k in params):
                    raise MinecraftError("invalid_params")
            elif action == "pickup":
                if set(params) != {"entity_id"} or type(params["entity_id"]) is not int:
                    raise MinecraftError("invalid_params")
            elif action == "say":
                if set(params) != {"text"} or not isinstance(params["text"], str):
                    raise MinecraftError("invalid_params")
            elif params:
                raise MinecraftError("invalid_params")
            elif action == "follow" and trail:
                params = {"trail": True}  # Only the explicit player control below, never model params.
            if action == "stop" and expected is None:
                b.pause_reason = "owner_stop"
                b.companion_goal = None
            if action in ("plan_home","build_house","plan_pen"):
                from core.activity.minecraft_build import Blueprint, PenBlueprint
                command_id = command_id or uuid.uuid4().hex
                design = (PenBlueprint if action == "plan_pen" else Blueprint).model_validate(params["design"])
                previous = minecraft_world.read(b.uid,b.char_id,b.world).get("pen" if action == "plan_pen" else "project", {})
                keep = previous if previous.get("design") == params["design"] and previous.get("site") == params.get("site") else {}
                project = {**keep, **params, "command_id":command_id, "bill":design.bill(), "status":"planned"}
                minecraft_world.set_record(b, "pen" if action == "plan_pen" else "project", project)
            if personal:
                command_id = command_id or uuid.uuid4().hex
                minecraft_wishes.begin(b, (action,params))
                b.wish_command = command_id
            if survival and (personal or b.work.agreement=="mining"):
                command_id = command_id or uuid.uuid4().hex
                b.practice.begin(b,(action,params),command_id,live["game"],personal,chain)
            elif action != "say":
                b.practice.reset()
            result = await self._dispatch(b, action, params, command_id=command_id,
                                          automatic=survival, manual=expected is None or trail or planned)
            b.practice.observe(b,result)
            if personal:
                minecraft_wishes.observe(b,result)
            if action in {*SURVIVAL, "build_house", "collect_iron", "pickup"}:
                minecraft_world.track_work(b, action, result)
            if action in ("plan_home","build_house","plan_pen"):
                minecraft_world.observe(b, {"receipts":[{**result, "action":action}]})
                minecraft_world.attach(b, self.snapshot)
            if action == "give" and result.get("status") in ("succeeded","outcome_unknown","running"):
                b.work.uncertain.add(params["item"])
            if b.home.active and not planned and action != "say":
                b.home.pause(b, "interrupted")
            if action == "stop" and expected is None:
                # Do not let an unread !pk follow undo a newer manual stop.
                b.event_seq = max(b.event_seq, result.get("event_seq", self.snapshot.get("event_seq", 0)))
            if action not in {"stop", "say"}:
                b.movement_id = result.get("command_id", "")
                self.check_motion(b, result)
            if action != "say" and result.get("status") in {"running", "succeeded"}:
                b.companion_goal = action if action in {"accompany", "protect"} else None
                b.goal_renewed_at = time.monotonic()
                if action != "stop" and expected is None:
                    b.pause_reason = ""
                    b.objective = "stay_together"
                    b.reaction_signature = ""
            return result

    @staticmethod
    def check_motion(b: Binding, receipt: dict):
        if not b.movement_id or receipt.get("command_id") != b.movement_id:
            return
        if receipt.get("status") in {"failed", "canceled", "outcome_unknown"}:
            b.reaction_signature = ""
            b.companion_goal = None
            b.movement_id = ""
            b.revision += 1
            b.failed_motion_revision = b.revision
        elif receipt.get("status") == "succeeded" and receipt.get("action") == "approach" and b.objective == "meet_up":
            b.objective = "wait_here"
            b.movement_id = ""
        elif receipt.get("status") == "succeeded" and receipt.get("action") == "inspect_chest":
            # The bridge can finish between heartbeats with no visible change
            # to the player's surroundings. Consume that completion only once.
            b.reaction_signature = ""
            b.movement_id = ""

    def environment_actions(self, b: Binding) -> tuple[str, ...]:
        if b.trip or b.home.active or b.home.state.get("status") == "paused":
            return ()
        game = self.snapshot.get("game") or {}
        if game.get("self_preservation") or (game.get("survival") or {}).get("paused"):
            return ()  # Local evasion or combat owns movement until clear.
        current = (self.snapshot.get("current") or {}).get("action")
        if not current:
            if b.objective == "wait_here":
                return ()
            if b.objective == "meet_up":
                return ("none", "approach")
            if settings(self.config()).allow_survival and (game.get("survival") or {}).get("activity") and not game.get("work_plan"):
                return ()  # The local planner owns idle movement and division of labor.
            work = work_actions(settings(self.config()), game)
            if game.get("owner_moving") is True:
                return ("none", "accompany" if (game.get("owner_distance") or 0) > 3 else "follow", *work)
            if game.get("owner_moving") is False:
                return ("none", "approach", *work)
            return ("none", "approach", "follow", "accompany", *work)
        if current == b.companion_goal and current in {"accompany", "protect"}:
            # A background judgement must not turn an automatic walk into an owner stop.
            if settings(self.config()).allow_survival:
                return ()
            return ("none", "stop")
        return ()

    def consider_environment(self, b: Binding):
        cfg = settings(self.config())
        scene = surroundings(self.snapshot)
        if not scene or not self.environment_actions(b):
            b.reaction_signature = ""
            return
        if (not cfg.reaction_enabled or b.reaction_paused or self.model_busy
                or b.reaction_calls >= cfg.reaction_calls_per_session
                or (self.chat_task and not self.chat_task.done())
                or (self.reaction_task and not self.reaction_task.done())):
            return
        now = time.monotonic()
        if scene == b.reaction_signature and (not b.reaction_retry_at or now < b.reaction_retry_at):
            return
        if self.reaction_busy or b.last_reaction_at and now - b.last_reaction_at < cfg.reaction_cooldown_seconds:
            return  # Keep the change pending until the cooldown expires.
        self.reaction_task = asyncio.create_task(self.react(b))

    async def perform(self, b, action, params, rev, text, scene=""):
        if action in ("plan_home", "redesign_home", "plan_pen", "redesign_pen"):
            from core.activity.minecraft_build import design_house
            cfg = settings(self.config())
            if not cfg.allow_building or not cfg.model_enabled:
                raise MinecraftError("capability_disabled")
            pen = action in ("plan_pen", "redesign_pen")
            if pen and not cfg.allow_farming:
                raise MinecraftError("capability_disabled")
            project = minecraft_world.read(b.uid,b.char_id,b.world).get("pen" if pen else "project")
            if project and action in ("plan_home", "plan_pen"):
                params = {k:project[k] for k in ("design","site") if k in project}
            else:
                design = await design_house(self,b,text,rev,cfg,project,pen=pen)
                params = {"design":design.model_dump()}
            action = "plan_pen" if pen else "plan_home"
        return await self.command(action,params,expected=b,revision=rev,environment=scene)

    async def react(self, b: Binding, text: str = "") -> dict | None:
        cfg = settings(self.config())
        if self.reaction_busy or not cfg.reaction_enabled or not self.valid(b) or b.reaction_calls >= cfg.reaction_calls_per_session:
            return None
        if b.reaction_paused or (not text and b.last_reaction_at and time.monotonic() - b.last_reaction_at < cfg.reaction_cooldown_seconds):
            return None
        if self.snapshot.get("status") != "connected" or not self.snapshot.get("game"):
            return None
        current = self.snapshot.get("current") or {}
        busy = bool(b.trip or self.snapshot["game"].get("self_preservation")) or current.get("action") not in {
            None, "follow", "accompany", "protect", "approach", "return"
        }
        if busy and not (text and self.model_busy):
            return None
        scene = ""
        context = {**self.snapshot, "objective": b.objective, "last_result": b.reaction_receipt,
                   "recent_dialogue": recent_dialogue(b.char_id, b.uid, b.session_id, rounds=3)}
        if text:
            context["allowed_actions"] = ("none", "approach", "follow", "accompany", "stop", *work_actions(cfg, context["game"]))
            if cfg.allow_defend:
                context["allowed_actions"] += ("protect",)
            if busy:
                context["allowed_actions"] = ("none", "stop")
            if not busy and cfg.allow_building and context["game"].get("project"):
                context["allowed_actions"] += ("redesign_home",)
            if not busy and cfg.allow_building and cfg.allow_farming and context["game"].get("pen"):
                context["allowed_actions"] += ("redesign_pen",)
            context["allowed_actions"] += ("ask_main",)
        else:
            scene = surroundings(self.snapshot)
            allowed = self.environment_actions(b)
            if not scene or not allowed or b.reaction_paused or self.model_busy or b is not self.binding:
                return None
            trigger = trigger_reason(b.reaction_signature, scene)
            context.update(trigger=trigger, allowed_actions=allowed)
            b.reaction_signature = scene
            b.reaction_retry_at = 0
        b.reaction_trigger = "owner_chat" if text else trigger
        b.reaction_decision = ""
        self.reaction_error = self.reaction_latency_seconds = None
        b.reaction_calls += 1; b.last_reaction_at = time.monotonic()
        self.reaction_busy = True
        rev = b.revision; started = time.monotonic()
        try:
            from core.activity.minecraft_reaction import judge
            decision = await asyncio.wait_for((self.reactor or judge)(b.char_id, context, text), timeout=3)
            self.reaction_latency_seconds = round(time.monotonic() - started, 3)
            if b is not self.binding or not self.valid(b) or b.revision != rev:
                raise MinecraftError("stale_reaction")
            self.reaction_error = None
            decision = resolve(decision, choices(context["allowed_actions"], context["game"]))
            action = decision.action
            b.reaction_decision = action
            if action not in context["allowed_actions"]:
                raise MinecraftError("reaction_not_permitted")
            if action == "finish_plan" and b.home.active:
                return None
            if action == "finish_plan":
                if (self.snapshot.get("current") or b.reaction_paused or
                        (not text and (scene != surroundings(self.snapshot) or self.model_busy
                                       or self.snapshot.get("event_seq", 0) > b.event_seq))):
                    raise MinecraftError("stale_reaction")
                minecraft_world.set_record(b, "work_plan", None)
                minecraft_world.attach(b, self.snapshot)
                b.reaction_retry_at = time.monotonic() + 45
                return {"action":"none", "receipt":None, "revision":rev, "plan":"retired"}
            if not text:
                if (scene != surroundings(self.snapshot) or b.reaction_signature != scene
                        or b.reaction_paused or self.model_busy or action not in self.environment_actions(b)):
                    raise MinecraftError("stale_reaction")
                if action == "none":
                    if not current:
                        b.reaction_retry_at = time.monotonic() + 45
                    return None
                result = await self.perform(b,action,decision.params,rev,text,scene)
                b.reaction_receipt = public_receipt(result)
                b.revision += 1
                if context["game"].get("work_plan"):
                    b.reaction_retry_at = time.monotonic() + 45
                if result.get("status") not in {"running", "succeeded"}:
                    self.reaction_error = result.get("error") or "action_failed"
                return {"action": action, "receipt": result, "revision": b.revision}
            if action == "ask_main":
                return {"action": "none", "handoff": "player_question", "receipt": None, "revision": rev}
            if action == "none" or action == current.get("action"):
                return {"action": action, "receipt": None, "revision": rev}
            if (action in {*SURVIVAL, "collect_iron", "pickup"}
                    and action not in work_actions(cfg, self.snapshot.get("game") or {})):
                raise MinecraftError("stale_reaction")
            # The bridge replaces a walking goal atomically. Stopping before a slow
            # design would invalidate the drawing when the old movement receipt arrives.
            if current.get("action") and action not in ("stop", "plan_home", "redesign_home", "plan_pen", "redesign_pen"):
                await self.command("stop", expected=b, revision=rev)
            result = await self.perform(b,action,decision.params,rev,text)
            b.reaction_receipt = public_receipt(result)
            if result.get("status") in {"running", "succeeded"}:
                b.pause_reason = "owner_stop" if action == "stop" else ""
            b.revision += 1
            return {"action": action, "params": decision.params, "receipt": result, "revision": b.revision}
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if b is not self.binding:
                return None
            self.reaction_latency_seconds = round(time.monotonic() - started, 3)
            if scene and isinstance(exc, MinecraftError) and str(exc) == "stale_reaction":
                b.reaction_signature = ""
            self.reaction_error = str(exc) if isinstance(exc, (MinecraftError, BridgeError)) else failure_code(exc)
            if scene and b.revision == rev and self.reaction_error != "stale_reaction":
                b.reaction_retry_at = time.monotonic() + 45
            return None
        finally:
            self.reaction_busy = False

    def _cancel_plan(self, b):
        if b.home.state:
            b.home.pause(b, "cancel")
        minecraft_world.set_record(b, "work_plan", None)
        minecraft_world.attach(b, self.snapshot)
        b.reaction_signature = ""
        b.reaction_retry_at = 0

    async def tick(self):
        async with self.lock:
            b, bridge = self.binding, self.bridge
            if not b or not bridge:
                return
            if not self._bound(b):
                await self._close("stale_binding")
                return
            session = store.find_active_session(b.char_id, b.uid, "minecraft")
            if not self.valid(b) or not session or session.session_id != b.session_id:
                await self._close("authority_changed")
                return
            cfg = settings(self.config())
            heartbeat_revision = b.revision
            heartbeat = {}
            if b.trip and cfg.allow_survival and cfg.allow_exploration and not b.reaction_paused:
                heartbeat.update(trip=b.trip.token, stop_revision=b.trip.stop_version)
            elif ((self.snapshot.get("game") or {}).get("expedition") or {}).get("v") == 1:
                heartbeat["trip"] = None
            if cfg.allow_survival:
                heartbeat["protected_sites"] = minecraft_world.protected_sites(
                    b.uid, b.char_id, b.world, self.snapshot.get("game"))
            try:
                snapshot = await self.runtime.poll(**heartbeat)
            except BridgeError as exc:
                if exc.code != "stale_binding":
                    raise
                await self._close("stale_binding")
                return
            if snapshot.get("owner_stop_revision", 0) != self.snapshot.get("owner_stop_revision", 0):
                b.revision += 1
                b.practice.reset()
                b.companion_goal = None
                b.reaction_signature = ""
                if snapshot.get("local_stop_reason") in (None, "owner_stop"):
                    b.pause_reason = "owner_stop"
            for receipt in snapshot.get("receipts", []):
                if b.reaction_receipt and receipt.get("command_id") == b.reaction_receipt.get("command_id"):
                    b.reaction_receipt = public_receipt(receipt)
                self.check_motion(b, receipt)
            b.moments.observe(self.snapshot, snapshot)
            self.snapshot = snapshot
            self.save_progress(b)
            self.sync_appearance()
            if b.practice.pending:
                for result in snapshot.get("receipts", []):
                    b.practice.observe(b,result)
                if b.practice.pending and time.monotonic()>b.practice.deadline:
                    b.practice.observe(b,{"command_id":b.practice.pending,"status":"outcome_unknown"})
            if b.wish_command:
                for result in snapshot.get("receipts", []):
                    minecraft_wishes.observe(b, result)
                if b.wish_command and time.monotonic()-b.wish_started>120:
                    minecraft_wishes.observe(b, {"command_id":b.wish_command,"status":"outcome_unknown"})
            if b.home.active:
                if b.reaction_paused or b.progress_error:
                    b.home.pause(b, "interrupted")
                else:
                    for result in snapshot.get("receipts", []):
                        b.home.observe(b, result)
            current = snapshot.get("current") or {}
            if (b.companion_goal and not current.get("automatic") and current.get("action") == b.companion_goal
                    and not current.get("stage") and time.monotonic() - b.goal_renewed_at > 90):
                revision = b.revision
                await self._dispatch(b, "stop", {})
                if revision != b.revision or not self.valid(b):
                    return
                receipt = await self._dispatch(b, b.companion_goal, {})
                b.movement_id = receipt.get("command_id", "")
                self.check_motion(b, receipt)
                b.goal_renewed_at = time.monotonic(); b.revision += 1
                if receipt.get("status") != "running": b.companion_goal = None
            elif b.companion_goal and not current:
                b.companion_goal = None  # Never restart a locally stopped/unsafe action.
            # Heartbeat itself keeps the activity alive without persisting all game ticks.
            if time.time() - float(session.state.get("saved_at", 0)) > 30:
                session.state = {"connection": snapshot.get("status"), "connection_epoch": b.epoch,
                                 "model_calls": b.model_calls, "reaction_calls": b.reaction_calls,
                                 "reaction_error": self.reaction_error, "reaction_latency_seconds": self.reaction_latency_seconds,
                                 "saved_at": time.time(),
                                 "current": snapshot.get("current"), "receipts": snapshot.get("receipts", [])[-30:]}
                session.updated_at = store.now_iso(); store.save_session(session)
            events = await bridge.request("GET", f"/v1/events?after={b.event_seq}")
            if events.get("connection_epoch") != b.epoch:
                raise BridgeError("stale_event_epoch")
            # The bridge retains unread lines. Advance only when a job can accept one.
            for event in events.get("events", [])[:20]:
                if type(event.get("seq")) is not int or event["seq"] <= b.event_seq:
                    continue
                text = event.get("text", "")
                if not isinstance(text, str) or not text.strip():
                    b.event_seq = event["seq"]
                    continue
                stop = text.strip() in STOP_REQUESTS
                busy = self.chat_task and not self.chat_task.done()
                if stop:
                    if busy:
                        self.chat_task.cancel()
                    b.revision += 1
                    b.pause_reason = "owner_stop"
                    b.companion_goal = None
                    if b.trip:
                        minecraft_routes.finish(b, "stopped")
                    b.recording = False
                    b.work.agreement = ""
                    if text.strip() in CANCEL_PLAN:
                        self._cancel_plan(b)
                    b.event_seq = event["seq"]
                    # The bridge already stopped immediately on receiving this line.
                    continue
                else:
                    cfg = settings(self.config())
                    if busy or self.model_busy or snapshot.get("status") != "connected":
                        return
                    if (not text.strip().startswith("!pk ") and text.strip() not in TRAIL_REQUESTS and text.strip() not in ("取水下宝箱","火把够了","准备下矿","来帮我") and b.last_model_at
                            and time.monotonic() - b.last_model_at < cfg.model_cooldown_seconds):
                        return
                self.dropped_messages += max(0, event["seq"] - b.event_seq - 1)
                b.event_seq = event["seq"]
                if self.reaction_task and not self.reaction_task.done():
                    b.revision += 1
                self.chat_task = asyncio.create_task(self._game_chat(b, text[:500]))
                return
            game = snapshot.get("game") or {}
            if b.trip:
                if b.revision != heartbeat_revision or self.model_busy or snapshot.get("event_seq", 0) > b.event_seq:
                    return
                trip = b.trip
                try:
                    leg = minecraft_routes.advance(b, snapshot)
                except (OSError, ValueError):
                    b.progress_error = True
                    minecraft_routes.finish(b, "storage_failed")
                    leg = None
                session = store.find_active_session(b.char_id,b.uid,"minecraft")
                if not session or session.session_id != b.session_id or not self.valid(b):
                    return await self._close("authority_changed")
                if leg:
                    result = await self._dispatch(b, "return", leg, command_id=trip.pending, manual=True)
                    if result.get("error") == "route_blocked":
                        minecraft_routes.blocked(b, trip)
                    if result["status"] not in ("running", "succeeded"):
                        minecraft_routes.finish(b, "segment_rejected")
                if not b.trip:
                    if current and current.get("command_id") == trip.pending:
                        await self._dispatch(b, "stop", {}, manual=True)
                    if b.route_reason != "stopped":
                        notice = {"returned":"已核实回到出发点。", "met":"已在约定点会合。",
                                  "waiting":"已到约定点，还没见到你。"}.get(b.route_reason,"路线或安全条件无法核实，远行已中断。")
                        if trip.limit:
                            notice += {"visible_clue":"看到村庄线索，尚未确认。",
                                       "bell_and_resident_nearby":"近处同时看到了钟和村民。"}.get(b.discovery,"这次没有确认村庄线索。")
                        await self._dispatch(b, "say", {"text": "[MC] " + notice})
                return
            b.work.refresh(game, snapshot.get("receipts", []))
            resting = (current.get("automatic") and current.get("action") == "accompany" and not current.get("stage")
                       and game.get("owner_moving") is False and (game.get("owner_distance") or 0) <= 4)
            choice = None
            personal = None
            chain = ()
            planned = b.home.active
            if planned:
                if (current or self.model_busy or self.reaction_busy or b.home.pending or b.reaction_paused
                        or snapshot.get("status") != "connected" or game.get("self_preservation")
                        or b.revision != heartbeat_revision):
                    return
                choice = b.home.next(b, cfg, game)
                if not choice:
                    return
            elif (cfg.allow_survival and (not current or resting) and snapshot.get("status") == "connected"
                    and not b.reaction_paused and (b.objective == "stay_together"
                        or (b.objective == "wait_here" and b.work.agreement == "mining"
                            and (game.get("survival") or {}).get("intent") == "mining"
                            and (game.get("owner_distance") or 0) <= 8))
                    and not (self.model_busy or self.reaction_busy or game.get("self_preservation"))
                    and not (game.get("survival") or {}).get("paused")
                    and not (self.chat_task and not self.chat_task.done())
                    and not (self.reaction_task and not self.reaction_task.done())
                    and game.get("owner_visible")):
                personal = minecraft_wishes.choose(b, cfg, game)
                if (not personal and b.wish.get("status") in ("pending","running","paused","unknown")
                        and (game.get("survival") or {}).get("activity")=="idle" and not game.get("owner_moving")
                        and not {"food","space"}.intersection((game.get("survival") or {}).get("needs",[]))
                        and not b.work.agreement):
                    return
                if b.practice.pending or (b.practice.blocked and b.work.agreement=="mining"):
                    return
                learned = b.practice.next(b,cfg,game)
                if learned:
                    choice, chain = learned
                else:
                    if b.practice.remaining:
                        b.practice.reset()
                    choice = personal or minecraft_survival.select(cfg, game, self.survival_preference, b.work)
                if choice and choice[0] in minecraft_wishes.LABEL and not personal:
                    if (choice[0] in b.wish.get("veto",[]) or
                            choice[0] == b.wish.get("action") and b.wish.get("status") != "completed"):
                        return
            if not planned and b.objective == "wait_here" and choice and choice[0] not in ("give","craft"):
                return
            if not choice:
                return self.consider_environment(b)
            revision = b.revision
        # Reuse the command checks after releasing the heartbeat lock.
        try:
            receipt = await self.command(*choice, expected=b, revision=revision, survival=not planned,
                                         planned=planned, personal=bool(personal), chain=chain)
            if planned and b.home.active:
                b.home.pending, b.home.action = receipt["command_id"], choice[0]
                b.home.observe(b, receipt)
            elif not planned:
                b.work.submitted(game, choice, receipt)
                if choice[0] == "give" and receipt.get("status") == "outcome_unknown":
                    minecraft_lessons.remember(b,receipt["command_id"],"handoff_unknown")
        except (MinecraftError, BridgeError) as exc:
            if b is self.binding and revision == b.revision:
                self.last_error = str(exc)

    async def _game_chat(self, b: Binding, text: str):
        try:
            await self.chat(text, expected=b)
            if b is self.binding:
                self.last_error = None
        except (MinecraftError, BridgeError) as exc:
            if b is not self.binding or not self.valid(b):
                return
            self.last_error = str(exc)
            # Never send a generated claim about an action the bridge refused.
            notice = {
                "model_budget_unavailable": "游戏聊天已关闭或本次聊天次数已用完。",
                "model_failed": "游戏聊天暂时无法生成回复。",
                "body_busy": "当前动作还没结束，没能切换动作。",
                "action_failed": "这个动作没能执行。",
                "capability_disabled": "这个游戏动作没有开启。",
            }.get(self.last_error)
            if notice:
                try:
                    await self.command("say", {"text": "[MC] " + notice}, expected=b, revision=b.revision)
                except (MinecraftError, BridgeError) as error:
                    self.last_error = str(error)

    async def chat(self, text: str, *, expected: Binding | None = None) -> dict:
        if expected is not None and expected is not self.binding:
            raise MinecraftError("stale_plan")
        # Stop is intentionally outside the model gate, including from HTTP.
        if text.strip() in STOP_REQUESTS:
            b = self.binding
            receipt = await self.command("stop")
            if text.strip() in CANCEL_PLAN and b is self.binding:
                self._cancel_plan(b)
            return {"reply": "指令已提交。", "receipt": receipt}
        if self.model_busy:
            raise MinecraftError("model_busy")
        if self.binding and self.reaction_task and not self.reaction_task.done():
            self.binding.revision += 1  # A player's message supersedes a pending environmental decision.
        self.model_busy = True
        try:
            return await self._chat(text, expected=expected)
        finally:
            self.model_busy = False

    async def _chat(self, text: str, *, expected: Binding | None = None) -> dict:
        b = expected or self.binding
        if not b or b is not self.binding or not self.valid(b):
            raise MinecraftError("no_active_session")
        cfg = settings(self.config())
        if text.strip() in minecraft_lessons.CONTROLS:
            async with self.lock:
                if not self._bound(b) or not self.valid(b):
                    raise MinecraftError("stale_plan")
                b.revision += 1
                reply = minecraft_lessons.control(b, text.strip())
                minecraft_lessons.refresh(b)
                return {"reply":reply,"receipt":await self._dispatch(b,"say",{"text":"[MC] "+reply})}
        if text.strip() in ("!pk wish","!pk wish cancel","!pk wish pause","!pk wish join"):
            b.revision += 1
            if text.strip() in ("!pk wish pause","!pk wish cancel") and b.wish.get("status") == "running":
                await self.command("stop")
                b.wish_command = ""
            reply = minecraft_wishes.control(b,text.strip())
            return {"reply":reply,"receipt":await self.command("say",{"text":"[MC] "+reply}, expected=b,revision=b.revision)}
        if text.strip() in ("!pk mine", "准备下矿", "火把够了", "!pk enough"):
            intent = "enough" if text.strip() in ("火把够了", "!pk enough") else "mining"
            b.revision += 1
            b.practice.reset()
            b.work.agree(self.snapshot.get("game") or {}, intent)
            if intent == "enough":
                minecraft_lessons.remember(b, "torch-" + str(b.revision), "torch_declined")
                minecraft_lessons.refresh(b)
            current = self.snapshot.get("current") or {}
            if (intent == "enough" and current.get("automatic") and current.get("command_id") == b.work.torch_command):
                await self.command("stop", expected=b, revision=b.revision)
                b.work.agree(self.snapshot.get("game") or {}, intent)
            reply = "不再追加火把。" if intent == "enough" else "下矿前会按现有授权检查火把。"
            return {"reply":reply,"receipt":await self.command("say", {"text":"[MC] "+reply},expected=b,revision=b.revision)}
        if text.strip() in ("!pk resume", "继续建家", "!pk plan"):
            async with self.lock:
                if not self._bound(b) or not self.valid(b):
                    raise MinecraftError("stale_plan")
                if text.strip() == "!pk plan":
                    state = b.home.state
                    minecraft_world.attach(b, self.snapshot)
                    project = (self.snapshot.get("game") or {}).get("project") or {}
                    phase = state.get("phase") or ("待复核" if project else "未启动")
                    missing = project.get("missing", "待核实")
                    reply = f"建家进度 {phase} {state.get('reason','')} 按上次工地和当前背包估算缺料 {str(missing)[:120]}"
                elif b.trip or self.snapshot.get("current"):
                    reply = "请先结束当前动作。"
                elif not minecraft_world.read(b.uid,b.char_id,b.world).get("project"):
                    reply = "请先约定图纸并选址。"
                else:
                    b.home = minecraft_goals.Home(active=True)
                    b.home.save(b, "pending", "survey")
                    b.revision += 1
                    b.pause_reason = ""
                    reply = "会重新核对原图、工地和背包。"
                return {"reply":reply, "receipt":await self._dispatch(b,"say",{"text":"[MC] "+reply})}
        if text.strip().startswith(("!pk mark", "!pk trip", "!pk home", "!pk scout", "!pk help", "来帮我")):
            revision = b.revision
            async with self.lock:
                live = await self.runtime.poll()
                if (not self._bound(b) or not self.valid(b) or revision != b.revision
                        or live.get("owner_stop_revision", 0) != self.snapshot.get("owner_stop_revision", 0)
                        or live.get("status") != "connected"):
                    raise MinecraftError("stale_plan")
                if live.get("event_seq", 0) > b.event_seq or abs(time.time()*1000-live.get("observed_at",0)) > 6000:
                    raise MinecraftError("stale_plan")
                self.snapshot = live
                self.save_progress(b)
                reply = ("路线存档写入失败，远行暂停。" if b.progress_error else
                         minecraft_routes.request(b, cfg, live, text.strip()))
                if b.trip:
                    b.practice.reset()
                if b.trip and b.home.active:
                    b.home.pause(b, "travel")
                receipt = await self._dispatch(b, "say", {"text": "[MC] " + reply})
                return {"reply": reply, "receipt": receipt}
        if text.strip() in TRAIL_REQUESTS:
            receipt = await self.command("follow", trail=True, expected=b, revision=b.revision)
            if receipt.get("status") not in {"running", "succeeded"}:
                raise MinecraftError("action_failed")
            b.pause_reason = ""
            b.objective = "stay_together"
            return {"reply": "本次跟随允许有限开路和垫脚。", "receipt": receipt}
        # Keep explicit controls and the offline fallback available.
        if text.strip() in CONTROLS and (text.startswith("!pk ") or text.strip() == "取水下宝箱"
                or not cfg.model_enabled or b.model_calls >= cfg.model_calls_per_session or b.reaction_paused):
            receipt = await self.command(CONTROLS[text.strip()])
            if receipt.get("status") in {"failed", "canceled", "outcome_unknown"}:
                raise MinecraftError("action_failed")
            return {"reply": "指令已提交。", "receipt": receipt}
        if not cfg.model_enabled or b.model_calls >= cfg.model_calls_per_session:
            raise MinecraftError("model_budget_unavailable")
        if self.snapshot.get("status") != "connected" or time.time() * 1000 - self.snapshot.get("observed_at", 0) > 8000:
            raise MinecraftError("snapshot_not_ready")
        if time.monotonic() - b.last_model_at < cfg.model_cooldown_seconds:
            raise MinecraftError("model_cooldown")
        b.moments.consume()
        if b.moments.last_spoke:
            from core.proactive.ledger import record_user_message
            record_user_message(b.uid)
        b.last_model_at = time.monotonic(); b.model_calls += 1
        rev = b.revision
        fast = None
        if cfg.reaction_enabled:
            if self.reaction_task and not self.reaction_task.done():
                self.reaction_task.cancel()
                await asyncio.gather(self.reaction_task, return_exceptions=True)
                if b.revision != rev:
                    raise MinecraftError("stale_plan")
            fast = await self.react(b, text)
            if fast:
                rev = fast["revision"]
        if b.revision != rev or not self.valid(b):
            raise MinecraftError("stale_plan")
        if self.planner is None:
            from core.activity.minecraft_companion import plan_reply
            planner = plan_reply
        else:
            planner = self.planner
        try:
            model_started = time.monotonic()
            self.chat_error = None
            try:
                outfits = wardrobe.context(b.uid, b.char_id)
            except (ValueError, OSError, KeyError):
                outfits = {}
            facts = live_facts(self.snapshot, fast)
            facts["judgement_enabled"] = cfg.reaction_enabled
            if not cfg.reaction_enabled:
                facts["available_actions"] = chat_actions(cfg, facts["game"])
            elif not fast:
                facts["decision"] = {"status": "not_started", "handoff": "judgement_unavailable",
                                     "reason": self.reaction_error or "unavailable"}
            try:
                facts["world_save"] = minecraft_world.for_game(b)
            except (LookupError, OSError, ValueError):
                facts["world_save"] = {"status": "unavailable"}
            facts.update({
                "wardrobe": {"wearing": outfits["wearing"], "options": list(outfits["options"].values())} if outfits else {},
                "capabilities": {k: getattr(cfg, k) for k in ("allow_building", "allow_defend", "allow_survival", "allow_pickup", "allow_mining", *SURVIVAL.values())},
                "movement_paused": b.reaction_paused,
                "movement_objective": b.objective if cfg.reaction_enabled and not b.reaction_paused else None,
                "accepted_fast_action": fast["action"] if fast and fast["receipt"] and fast["receipt"].get("status") in {"succeeded", "running"} else None})
            prior_pickups = (facts.get("game") or {}).get("recent_pickups", [])
            plan = await planner(b.uid, b.char_id, b.session_id, text, facts)
            # A collection can arrive during speech generation even without a pickup command.
            pickups = (self.snapshot.get("game") or {}).get("recent_pickups", [])
            initial = (fast or {}).get("receipt") or {}
            latest = b.reaction_receipt or {}
            if (b is self.binding and self.valid(b) and not b.reaction_paused
                    and b.revision == rev + 1 == b.failed_motion_revision
                    and initial.get("status") == "running" and initial.get("command_id")
                    and latest.get("command_id") == initial["command_id"]
                    and latest.get("status") in {"failed","canceled","outcome_unknown"}
                    and b.model_calls < cfg.model_calls_per_session):
                rev = b.revision
                b.model_calls += 1
                fast = {**fast, "receipt":latest, "revision":rev}
                facts.update(live_facts(self.snapshot, fast), world_save=minecraft_world.for_game(b),
                             accepted_fast_action=None)
                plan = await planner(b.uid,b.char_id,b.session_id,text,facts)
            elif (b is self.binding and self.valid(b) and b.revision == rev and not b.reaction_paused
                  and b.model_calls < cfg.model_calls_per_session and pickups and pickups[-1] not in prior_pickups
                  and (not fast or fast["action"] in ("none", "pickup"))):
                b.model_calls += 1
                facts = {**facts, **live_facts(self.snapshot, fast)}
                if not cfg.reaction_enabled:
                    facts["available_actions"] = chat_actions(cfg, facts["game"])
                plan = await planner(b.uid, b.char_id, b.session_id, text, facts)
            self.last_model_latency_seconds = round(time.monotonic() - model_started, 3)
            if b is not self.binding or not self.valid(b) or rev != b.revision:
                raise MinecraftError("stale_plan")
            if plan.outfit is not None:
                options = list(outfits.get("options", {}))
                if plan.outfit >= len(options):
                    raise MinecraftError("outfit_not_allowed")
                try:
                    wardrobe.change(b.uid, b.char_id, outfits, options[plan.outfit])
                except (ValueError, OSError, KeyError):
                    raise MinecraftError("outfit_not_allowed") from None
                self.sync_appearance()
            receipt = fast["receipt"] if fast else None
            requested_action = fast["action"] if fast else plan.action
            if (plan.objective and cfg.reaction_enabled and not b.reaction_paused and (not fast or fast["action"] == "none")
                    and plan.action == "none" and not self.snapshot.get("current")):
                b.objective = plan.objective
                b.reaction_signature = ""
            if plan.action != "none" and not cfg.reaction_enabled and (not b.reaction_paused or plan.action == "stop"):
                receipt = await self.perform(b,plan.action,plan.params,rev,text)
                if plan.action in ("plan_home", "plan_pen") and b.model_calls < cfg.model_calls_per_session:
                    initial_plan = plan.work_plan
                    b.model_calls += 1
                    rev = b.revision
                    facts.update(live_facts(self.snapshot, {"action":plan.action, "receipt":receipt}),
                                 world_save=minecraft_world.for_game(b), judgement_enabled=True)
                    plan = await planner(b.uid,b.char_id,b.session_id,text,facts)
                    if plan.work_plan is None:
                        plan.work_plan = initial_plan
                elif receipt.get("status") in {"failed", "canceled", "outcome_unknown"}:
                    raise MinecraftError("action_" + receipt["status"])
            sent = await self.command("say", {"text": plan.reply}, expected=b, revision=rev)
            if sent.get("status") != "succeeded":
                raise MinecraftError("chat_failed")
            for kind, content in (("user_chat", text), ("assistant_chat", plan.reply)):
                transcript.append_entry(b.char_id, b.uid, "minecraft", b.session_id,
                                        {"type": kind, "text": content, "ts": store.now_iso()})
            if plan.work_plan is not None and not b.reaction_paused and not (fast and fast.get("plan") == "retired"):
                minecraft_world.set_record(b, "work_plan", plan.work_plan.model_dump())
                if receipt:
                    minecraft_world.track_work(b, receipt.get("action") or requested_action, receipt)
                b.reaction_signature = ""
            self.save_progress(b, chat=text)
            return {"reply": plan.reply, "receipt": receipt, "chat_receipt": sent}
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.last_error = str(exc) if isinstance(exc, (MinecraftError, BridgeError)) else "model_failed"
            if self.last_error == "model_failed":
                self.chat_error = failure_code(exc).replace("reaction_", "chat_", 1)
                self.last_model_latency_seconds = round(time.monotonic() - model_started, 3)
            raise MinecraftError(self.last_error) from None

    async def run(self):
        self.worker_alive = True
        try:
            while True:
                try:
                    await self.tick()
                    if self.chat_task and self.chat_task.done():
                        if not self.chat_task.cancelled():
                            self.chat_task.exception()  # All errors are recorded, no unhandled task logs.
                        self.chat_task = None
                except Exception:
                    async with self.lock:
                        await self._close("bridge_or_storage_failure")
                await asyncio.sleep(2)
        finally:
            self.worker_alive = False
            await self.close("backend_shutdown")


_service: MinecraftService | None = None


def install_service() -> MinecraftService:
    global _service
    _service = MinecraftService()
    return _service


def get_service() -> MinecraftService:
    if _service is None:
        raise MinecraftError("worker_offline")
    return _service
