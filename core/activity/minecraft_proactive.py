"""Session-local Minecraft evidence, evaluated only by the backend autonomy cycle."""
from dataclasses import dataclass, field
import time

from core.activity.minecraft_world import LABELS


@dataclass
class Moments:
    events: dict = field(default_factory=dict)
    seen: set = field(default_factory=set)
    generation: int = 0
    last_spoke: float = 0

    def observe(self, before, after):
        game, old = after.get("game") or {}, before.get("game") or {}
        now = time.time()

        def add(event, weight):
            self.events[event] = (now, weight)

        if old and game:
            if old.get("dimension") != game.get("dimension"):
                add("dimension_changed", 1.0)
            if old.get("daylight") == "night" and game.get("daylight") in ("day","dawn"):
                add("new_day", 1.6)
            if old.get("daylight") == "day" and game.get("daylight") in ("dusk", "night"):
                add("sunset", 1.6)
            if game.get("visible_trees") and not old.get("visible_trees"):
                add("trees_discovered", .5)
            if game.get("threats") and not old.get("threats"):
                add("threat_appeared", .8)
            if (game.get("health") or 0) < (old.get("health") or 0):
                add("damage", .8)
            if game.get("visible_iron") and not old.get("visible_iron"):
                add("ore_discovered", .5)
            if game.get("owner_visible") and not old.get("owner_visible"):
                add("reunion", .5)
        for receipt in after.get("receipts", []):
            action, status = receipt.get("action"), receipt.get("status")
            key = receipt.get("command_id")
            if not key or key in self.seen or status not in ("succeeded", "failed", "outcome_unknown"):
                continue
            self.seen.add(key)
            if action in LABELS and action not in ("accompany", "protect"):
                add(f"{action}:{status}", 1.6 if action in ("build_house", "plan_home") else .9)
        self.prune()

    def prune(self):
        now = time.time()
        self.events = {k: v for k, v in self.events.items() if now - v[0] < 300}

    def consume(self):
        self.events.clear()
        self.generation += 1

    def score(self):
        self.prune()
        return sum(weight for _, weight in self.events.values())


def eligible(service, b, state, *, reserved=False):
    from core.activity.minecraft_settings import settings
    from core.autonomy.effective_state import autonomy_min_interval, autonomy_talk_enabled
    from core.proactive.overflow import OVERFLOW_THRESHOLD
    cfg = settings(service.config())
    overflow = state["config"].get("overflow", {})
    snap = service.snapshot
    return (b is service.binding and service.valid(b) and not b.reaction_paused
            and cfg.model_enabled and b.model_calls - int(reserved) < cfg.model_calls_per_session
            and snap.get("status") == "connected" and (snap.get("game") or {}).get("owner_visible")
            and snap.get("event_seq", 0) <= b.event_seq
            and abs(time.time() - snap.get("observed_at", 0) / 1000) < 8
            and time.monotonic() - b.last_model_at >= cfg.model_cooldown_seconds
            and time.time() - b.moments.last_spoke >= autonomy_min_interval(b.uid, b.char_id, state)
            and overflow.get("enabled") and autonomy_talk_enabled(b.uid, b.char_id, state)
            and b.moments.score() >= float(overflow.get("threshold") or OVERFLOW_THRESHOLD))


def propose(uid, char_id, state):
    from core.activity.minecraft import MinecraftError, get_service
    from core.autonomy import store
    from core.autonomy.models import Signal, Opportunity
    try:
        service = get_service()
    except MinecraftError:
        return
    b = service.binding
    if not b or (b.uid, b.char_id) != (uid, char_id) or service.model_busy or not eligible(service, b, state):
        return
    # Keep all game facts, including chat, out of ordinary opportunities and prompts.
    signal = Signal(source="minecraft", action_mode="talk", expiry=time.time() + 90,
                    evidence=[{"score": round(b.moments.score(), 2)}])
    store.enqueue(uid, char_id, "minecraft", ttl_seconds=90,
                  dedupe_key=f"minecraft:{b.session_id}:{b.moments.generation}",
                  opportunity=Opportunity.merge([signal]))


async def deliver(job, run, state):
    from core.activity.minecraft import MinecraftError, get_service
    from core.activity.minecraft_bridge import BridgeError
    from core.autonomy import policy, store, talk_gate
    from core.autonomy.models import Disposition
    from core.proactive.ledger import record_send

    try:
        service = get_service()
    except MinecraftError:
        return Disposition.BLOCKED_USER_ACTIVE.value
    b = service.binding
    if (not b or (job.uid, job.char_id) != (b.uid, b.char_id)
            or job.dedupe_key != f"minecraft:{b.session_id}:{b.moments.generation}"
            or service.model_busy or service.reaction_busy or (service.chat_task and not service.chat_task.done())
            or not eligible(service, b, state)):
        return Disposition.BLOCKED_USER_ACTIVE.value

    def allowed(current):
        return (not policy.admission(b.uid, b.char_id, current, allow_observed_activity=True,
                                     game_session=("minecraft", b.session_id))
                and talk_gate.check(b.uid, allow_soft=False)[0] == "allow")

    if not allowed(state):
        return Disposition.BLOCKED_USER_ACTIVE.value
    rev = b.revision
    service.model_busy = True
    try:
        from core.activity.minecraft_companion import plan_reply
        from core.activity.minecraft_context import live_facts
        from core.activity.minecraft_world import for_game
        facts = live_facts(service.snapshot, None)
        from core.activity import minecraft_wishes
        from core.activity.minecraft_settings import settings
        facts["wish_options"] = minecraft_wishes.offer(b, settings(service.config()), facts["game"])
        facts.update(proactive_events=list(b.moments.events), world_save=for_game(b))
        b.model_calls += 1
        plan = await (service.planner or plan_reply)(b.uid, b.char_id, b.session_id, "", facts)
        latest = store.load(b.uid, b.char_id)
        if (not eligible(service, b, latest, reserved=True) or not allowed(latest) or b.revision != rev
                or not store.renew(job)):
            return Disposition.CANCELED_BY_USER_ACTIVITY.value
        sent = await service.command("say", {"text": plan.reply}, expected=b, revision=rev, proactive=True)
        if sent.get("status") != "succeeded":
            return Disposition.TOOL_FAILED.value
        if plan.wish and plan.wish in facts["wish_options"] and b.revision == rev and service.valid(b):
            minecraft_wishes.adopt(b, settings(service.config()), service.snapshot.get("game") or {},
                                   plan.wish, next(iter(b.moments.events), "idle"))
        run.talk_sent = True
        b.moments.consume()
        b.moments.last_spoke = time.time()
        b.last_model_at = time.monotonic()
        record_send("autonomy", channel="minecraft", uid=b.uid, char_id=b.char_id)
        from core.activity import store as activities, transcript
        transcript.append_entry(b.char_id, b.uid, "minecraft", b.session_id,
                                {"type": "assistant_chat", "text": plan.reply, "proactive": True,
                                 "ts": activities.now_iso()})
        service.save_progress(b, chat=plan.reply)
        return Disposition.COMPLETED_TALK_SENT.value
    except (BridgeError, MinecraftError):
        return Disposition.CANCELED_BY_USER_ACTIVITY.value
    except Exception:
        service.chat_error = "proactive_failed"
        return Disposition.LLM_FAILED.value
    finally:
        service.model_busy = False
