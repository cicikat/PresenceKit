"""One-shot, source-guarded follow-ups on the existing self-wake scheduler."""
from __future__ import annotations

from datetime import datetime
import re
import time
from zoneinfo import ZoneInfo

from core.agent_runtime import commitments as c, self_wake, intentions, goal_loop
from core.agent_runtime.commitment_dialogue import transition
from core.autonomy import store, talk_gate
from core.tools import reminder

# No inferred event completion from a date, clock, model output or another subject.
FINISHED = re.compile(r"^(?:我(?:的)?)?面试(?:已经|刚刚|刚)?(?:结束了|完了|结束啦|面完了)[。！!]*$")
INTERVIEW = re.compile(r"^(?:(?:本|下)?周[一二三四五六日天]|今天|明天|后天)?(?:的)?面试$")
WINDOW = 3600


def _local_date(uid, char_id, when):
    name = store.load(uid, char_id)["config"]["schedule"]["timezone"]
    return datetime.fromtimestamp(when, None if name == "local" else ZoneInfo(name)).date().isoformat()


def _other_schedule(uid, char_id, item, state):
    """Never claim ownership of a reminder or an autonomous intention."""
    result = reminder.list_reminders(uid, char_id=char_id)
    if not result.get("ok"):
        return "schedule_unavailable"
    if any("面试" in str(row.get("content") or "") for row in result["items"]):
        return "existing_reminder"
    for row in intentions._load(uid, char_id)["rows"].values():
        if intentions._open(row) and ("面试" in row["goal"] or any(
                a["id"] == item["source_id"] for a in row.get("source_anchors", []))):
            return "existing_intention"
    for pin in state.get("pins", []):
        if (pin.get("status") in ("scheduled", "in_flight") and not pin.get("commitment_link")
                and "面试" in pin.get("title", "")):
            return "existing_pin"
    for goal in state.get("goals", []):
        if "面试" in goal["description"] and goal["status"] not in goal_loop.TERMINAL_STATUSES:
            return "existing_goal"
    return ""


def _interview(uid, char_id, item):
    if item["kind"] != "followup":
        return False
    match = c.FOLLOW.fullmatch(c.read_clause(uid, char_id, item))
    return bool(match and INTERVIEW.fullmatch(match["event"] or ""))


def signal(uid, char_id, turn_id, channel, response):
    ev = c.source_event(uid, char_id, f"{turn_id}:user")
    if not ev or ev["channel"] != channel or not FINISHED.fullmatch(ev["visible_text"].strip()):
        return
    with c.transaction(uid, char_id) as state:
        if not c.eligible(uid, char_id):
            return
        matches = [i for i in state.get("commitments", {}).values()
                   if i["status"] not in c.TERMINAL and _interview(uid, char_id, i)]
        if len(matches) != 1:
            return
        item = matches[0]
        now = time.time()
        if (item["status"] != "waiting" or item.get("delivery") or item.get("signal_id")
                or ev["occurred_at"] < item["updated_at"] or now - ev["occurred_at"] > WINDOW):
            return
        if item.get("event_date") and _local_date(uid, char_id, ev["occurred_at"]) < item["event_date"]:
            return
        reason = _other_schedule(uid, char_id, item, state)
        # Avoid a second question when this very turn already followed up.
        if re.search(r"怎么样|如何|顺利吗|感觉怎样|还好吗|[？?]", response or ""):
            reason = "possible_same_turn_followup"
        if reason or not self_wake.self_wakeup_enabled(char_id):
            transition(state, item, "needs_confirmation", reason or "wake_disabled", signal_id=ev["event_id"])
            return
        due = now + max(120, self_wake.MIN_WAKE_LEAD_SECONDS)
        link = {"id": item["id"], "revision": item["revision"] + 1, "expires_at": now + WINDOW}
        try:
            pin = self_wake._admit_pin(state, uid, char_id, title="等待跟进", wake_at=due,
                commitment_link=link, idempotency_key=f"commitment:{item['id']}:{link['revision']}", now=now)
        except self_wake.SelfWakeError as exc:
            transition(state, item, "needs_confirmation", exc.code, signal_id=ev["event_id"])
            return
        # Append exactly one new revision. Exclude that revision from invalidation.
        transition(state, item, "pending", "event_confirmed", signal_id=ev["event_id"],
                   pin_id=pin["pin_id"], next_check=due)


def _guard(state, uid, char_id, pin, now):
    from core.character_loader import is_proactive_disabled
    link = pin["commitment_link"]
    item = state.get("commitments", {}).get(link["id"])
    if (not item or item.get("pin_id") != pin["pin_id"] or item["revision"] != link["revision"]
            or item["status"] not in {"pending", "unknown"}):
        return "stale"
    if not c.eligible(uid, char_id) or not self_wake.self_wakeup_enabled(char_id):
        return "disabled"
    if now > link["expires_at"]:
        return "expired"
    ev = c.source_event(uid, char_id, item["signal_id"])
    if not ev or not FINISHED.fullmatch(ev["visible_text"].strip()) or not _interview(uid, char_id, item):
        return "withdrawn"
    reason = _other_schedule(uid, char_id, item, state)
    if reason:
        return reason
    if is_proactive_disabled(char_id) or self_wake._conversation_busy(uid):
        return "not_available"
    mode, _ = talk_gate.check(uid)
    return "" if mode == "allow" else "quiet"


def admit(state, uid, char_id, pin, now):
    try:
        reason = _guard(state, uid, char_id, pin, now)
    except Exception:
        reason = "guard_unavailable"
    link = pin["commitment_link"]
    item = state.get("commitments", {}).get(link["id"])
    if reason:
        if reason in {"not_available", "quiet", "guard_unavailable"} and now < link["expires_at"]:
            item.update(last_reason=reason, next_check=min(now + 60, link["expires_at"]))
            pin.update(wake_at=item["next_check"], wake_at_local=self_wake._format_local(item["next_check"]))
            return False
        if reason != "stale" and item:
            transition(state, item, "withdrawn" if reason == "withdrawn" else "needs_confirmation", reason)
        else:
            pin.update(status="cancelled", revision=pin["revision"] + 1)
        return False
    # Persist the consumed attempt with the in-flight claim. A crash is not a retry ticket.
    if item.get("delivery"):
        pin.update(status="cancelled", revision=pin["revision"] + 1)
        return False
    item.update(status="unknown", delivery=f"commitment:{item['id']}:{item['revision']}",
                last_reason="attempt_claimed", next_check=None)
    return True


async def dispatch(uid, char_id, pin, now):
    link = pin["commitment_link"]
    correlation = f"commitment:{link['id']}:{link['revision']}"

    def guard():
        try:
            state = self_wake._load_store(uid, char_id)
            live = self_wake._find_pin(state, pin["pin_id"])
            if not live or live.get("status") != "in_flight" or live["revision"] != pin["revision"]:
                return "stale"
            return _guard(state, uid, char_id, live, max(time.time(), now))
        except Exception:
            return "guard_unavailable"

    accepted = False
    reason = guard()
    if not reason:
        try:
            accepted, _ = await talk_gate.send(uid, char_id, "面试感觉怎么样？", source="self_wakeup",
                run_id=pin["pin_id"], correlation_id=correlation, source_guard=guard)
            reason = "awaiting_ack" if accepted else "delivery_unconfirmed"
        except Exception:
            reason = "outcome_unknown"
    with c.transaction(uid, char_id) as state:
        item = state.get("commitments", {}).get(link["id"])
        live = self_wake._find_pin(state, pin["pin_id"])
        if not item or not live or item["revision"] != link["revision"] or live["status"] != "in_flight":
            return False
        live.update(status="completed", revision=live["revision"] + 1,
                    last_run={"ran_at": now, "outcome": reason, "talk_sent": bool(accepted)})
        transition(state, item, "awaiting_ack" if accepted else "unknown", reason)
    return True


def confirm_delivery(uid, char_id, turn_id):
    rows = store.load(uid, char_id)["delivery_receipts"]
    receipts = {r["correlation_id"] for r in rows if r.get("turn_id") == turn_id
                and r.get("persisted") and r.get("status") == "accepted"}
    if not receipts:
        return
    with c.transaction(uid, char_id) as state:
        if not c.eligible(uid, char_id):
            return
        for item in state.get("commitments", {}).values():
            if (item.get("delivery") in receipts and item["status"] in {"awaiting_ack", "unknown"}
                    and c.read_clause(uid, char_id, item) and c.source_event(uid, char_id, item["signal_id"])):
                transition(state, item, "done", "verified_delivery", receipt=True)
