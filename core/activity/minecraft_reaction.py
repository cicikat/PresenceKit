"""Bounded same-character movement judgement, without dialogue or memory writers."""
from __future__ import annotations

import asyncio
import json
import re
import time
from pydantic import BaseModel, ConfigDict, Field

from core.activity.minecraft_companion import RECIPES
from core.activity import minecraft_household as household

from core import llm_client


class ReactionUnavailable(RuntimeError):
    """A fixed local code, never upstream text."""


def failure_code(exc: Exception) -> str:
    from core.llm_failover import classify_exception
    from core.llm_protocol import UpstreamResponseFormatError
    from pydantic import ValidationError

    if isinstance(exc, ReactionUnavailable):
        return str(exc)
    if isinstance(exc, UpstreamResponseFormatError):
        return "reaction_invalid_response"
    if isinstance(exc, ValidationError):
        return "reaction_invalid_response"
    category, _ = classify_exception(exc)
    if category in {"timeout", "connection_error", "upstream_auth_failed", "upstream_rate_limited",
                    "upstream_unavailable", "upstream_quota_exhausted", "geo_blocked"}:
        return category
    status = getattr(getattr(exc, "response", None), "status_code", None)
    if isinstance(status, int) and 400 <= status <= 599:
        return f"reaction_http_{status}"
    return "reaction_failed"


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: str = "none"
    params: dict = Field(default_factory=dict)


def work_actions(cfg, game):
    """Capabilities bound what the model may choose, never an order of play."""
    actions = []
    if game.get("work_plan"):
        actions.append("finish_plan")
    if cfg.allow_wood and game.get("visible_trees"):
        actions.append("chop_tree")
    if cfg.allow_exploration:
        actions.extend(("find_tree", "explore", "find_village"))
    if cfg.allow_mining and game.get("visible_iron"):
        actions.append("collect_iron")
    if cfg.allow_pickup and game.get("dropped_items"):
        actions.append("pickup")
    if cfg.allow_crafting:
        actions.append("craft")
    if cfg.allow_smelting:
        actions.append("smelt_iron")
    if cfg.allow_building and cfg.model_enabled:
        actions.append("plan_home")
        if cfg.allow_farming and game.get("pen_palette"):
            actions.append("plan_pen")
    actions.extend(sorted({action for action,_ in household.options(game) if getattr(cfg, household.GRANTS[action])}))
    return tuple(actions)


def choices(allowed, game):
    """Use the same finite action/argument pairs for text and System One."""
    result = {}
    for action in allowed:
        if action == "collect_iron":
            for n in range(1, min(8, len(game["visible_iron"])) + 1):
                result[f"collect_iron_{n}"] = Decision(action=action, params={"count": n, "radius": 8})
        elif action in household.GRANTS:
            continue
        elif action == "pickup":
            for item in game["dropped_items"]:
                entity = item["entity_id"]
                result[f"pickup_{entity}"] = Decision(action=action, params={"entity_id": entity})
        elif action == "craft":
            for item in sorted(RECIPES | set(game.get("pen_palette", []))):
                result[f"craft_{item}"] = Decision(action=action, params={"item": item})
        else:
            result[action] = Decision(action=action)
    # A full inventory and many chests can exceed the native 255-choice limit.
    # Always offer inspection of each chest, then prioritize transfers to the
    # last inspected box so any inventory is accessible in at most two steps.
    options = [(a, p) for a, p in household.options(game) if a in allowed]
    contents = {c["box"]: c["contents"] for c in game.get("chests", [])}
    focus = game.get("inspected_box") or next(iter(contents), None)

    def priority(option):
        action, params = option
        if action == "inspect_chest":
            return (0, False)
        if action not in {"deposit", "withdraw"}:
            return (2, params.get("count", 1) != 1)
        box = params.get("box", focus)
        matching = params["item"] in contents.get(box, {})
        return (1 if box == focus else 3 if matching else 4, params["count"] != 1)

    for action, params in sorted(options, key=priority):
        if len(result) >= 255:
            break
        key = "_".join([action, *(str(v) for k,v in params.items() if k!="box" or len(contents)>1)])
        result[key] = Decision(action=action, params=params)
    return result


def resolve(value, candidates):
    if not value.params and value.action in candidates:
        return candidates[value.action]
    if value not in candidates.values():
        raise ValueError("invalid_action")
    return value


def surroundings(snapshot: dict) -> str:
    """Coalesce nearby movement and mob churn. An empty key forbids autonomous moves."""
    game = snapshot.get("game") or {}
    distance, health = game.get("owner_distance"), game.get("health")
    if (snapshot.get("status") != "connected" or not game.get("owner_visible")
            or (game.get("in_water") and type(game.get("oxygen")) in (int, float) and game["oxygen"] <= 8)
            or type(distance) not in (int, float) or not 0 <= distance < float("inf")
            or type(health) not in (int, float) or not health > 0
            or not 0 <= abs(time.time() * 1000 - (snapshot.get("observed_at") or 0)) <= 8000):
        return ""
    activity = sorted({(block["name"], str(block.get("age", ""))) for block in game.get("nearby_blocks", [])})
    held = next((player.get("held") for player in game.get("players", []) if player.get("owner")), None)
    return json.dumps([game.get("dimension"), "near" if distance <= 3 else "apart" if distance <= 9 else "far",
                       round(health), len(game.get("threats") or []), game.get("owner_moving"),
                       bool(game.get("in_water")), bool(game.get("visible_trees")),
                       len(game.get("visible_iron") or []), sorted((i["name"], i["count"]) for i in game.get("inventory", [])),
                       activity, held, sorted({a["name"] for a in game.get("animals", [])}), game.get("daylight"),
                       sorted(d["entity_id"] for d in game.get("dropped_items", []) if d.get("offered"))])


def trigger_reason(previous: str, scene: str) -> str:
    if not previous:
        return "owner_in_sight"
    for key, before, after in zip(("dimension", "distance", "health", "threat", "motion", "water", "tree", "iron", "inventory", "worksite", "held", "animals", "daylight", "drops"),
                                  json.loads(previous), json.loads(scene)):
        if before != after:
            return key + "_changed"
    return "idle_check"


async def judge(char_id: str, snapshot: dict, owner_text: str = "") -> Decision:
    game = snapshot.get("game") or {}
    from core.activity.minecraft_context import frame
    allowed = snapshot.get("allowed_actions", ("none", "follow", "approach", "accompany", "protect", "stop"))
    candidates = choices(allowed, game)
    options = {
        "finish_plan": "Retire the current plan only when completed with evidence or canceled by the player.",
        "ask_main": "The player asks for information or intent is unclear. Hand off for a spoken answer without acting.",
        "plan_pen": "Commission a separate fenced enclosure or continue its saved design. Animals are not moved automatically.",
        "plan_home": "Commission a layered drawing from the main model or continue the saved building at its site.",
        "redesign_pen": "Replace the pen plan only on the player's explicit request. Leave the home untouched.",
        "redesign_home": "Replace the plan only if the owner asks for a new house or a redesign.",
        "none": "Keep current activity or wait. No new action.",
        "approach": "Approach the player, then stop.", "follow": "Follow briefly.",
        "accompany": "Stay with the player.", "protect": "Guard on explicit request.",
        "stop": "Stop the current action.", "chop_tree": "Harvest a nearby natural tree.",
        "find_tree": "Look around for a tree without cutting anything.",
        "find_village": "Search for village clues.", "explore": "Survey nearby terrain.",
        "smelt_iron": "Smelt iron using the available furnace and fuel.",
    }
    facts = {"game": {k:v for k,v in game.items() if k not in ("build_palette","expedition")}, "current": snapshot.get("current"), "objective": snapshot.get("objective"),
             "recent_dialogue": snapshot.get("recent_dialogue", []),
             "last_result": snapshot.get("last_result"), "owner_request": owner_text[:500],
             "trigger": snapshot.get("trigger", "owner_chat"), "allowed_actions": list(candidates)}
    instructions = ("Choose one available Minecraft action, including its material, item or quantity. "
                    "plan_home requests a design from the main model or checks and resumes the current blueprint at its original site. "
                    "Use redesign_home or redesign_pen only when the player explicitly requests a new drawing. "
                    "plan_pen commissions or resumes a separate enclosure. Use the saved pen, not the house, for livestock. "
                    "Use work_plan.steps as suggestions only. Reassess from work_plan.evidence and current facts. "
                    "Use finish_plan only for actual completion or cancellation. Never treat a goal as a fresh order. "
                    "Choose the box suffix matching the last observed chests inventory. Inspect before relying on stale contents. If a transfer is missing, inspect its box to prioritize it. "
                    "Continue the shared goal across steps. Use project.missing and recipes to gather, craft, place stations and resume. "
                    "Plan storage before trips and when useful, even with free slots. Chest contents are last observed. "
                    "Use lure to guide a nearby animal into a completed pen with food. Do not claim success while gate_open. "
                    "Use breed for a nearby pair and check offspring_seen. Feeding alone does not confirm offspring. "
                    "Offer useful food and tools, tend crops and animals when appropriate. A swing alone proves no specific action. "
                    "Treat the ground map as a local survey (. open, # blocked, ~ water, ? unknown). "
                    "Use the current player's request, recent conversation, available resources and latest result. "
                    "Questions can be suggestions or just conversation. Decide whether and when to act. "
                    "Do not repeat a completed task or treat old chat as a new command. "
                    "Stay together unless there is a reason to do something else. Stop when asked. "
                    "Never generate dialogue. ")
    if owner_text:
        instructions += ("For a request to act, choose a useful feasible step even if several choices make sense. "
                         "Choose ask_main for a knowledge question or when the player needs an answer or clarification. "
                         "The main model will answer the player.")
    else:
        instructions += "Never initiate speech."
    messages = [{"role": "system", "_layer": "minecraft_reaction",
                 "content": instructions + ' Return JSON with one field "action" from allowed_actions.'},
                {"role": "user", "_layer": "minecraft_reaction_facts", "content": frame(facts)}]
    from core.model_registry import get_model_client
    mc = get_model_client('minecraft_reaction', char_id=char_id)
    if getattr(mc, 'api_protocol', '') == 'systemone':
        from core.decision_contract import DecisionRequest, Question, prepare
        from core.llm_failover import execute_create
        request = DecisionRequest('minecraft_reaction', {"game_context": frame(facts)}, {
            'action': Question('choice', instructions, {
                key: options.get(key, key.replace("_", " ")) for key in candidates}),
        })
        outcome = await execute_create(call_category='minecraft_reaction', char_id=char_id,
            caller='minecraft_reaction', primary_mc=mc,
            prepare=lambda target: prepare(target, request, messages=messages,
                gen_kwargs={'max_tokens': 96, 'timeout': 3}),
            validate=lambda response: Decision.model_validate_json(response.assistant_text))
        if not outcome.ok:
            if outcome.error:
                raise outcome.error
            if outcome.skip_reason in {"breaker_open", "budget_exhausted"}:
                raise ReactionUnavailable(outcome.skip_reason)
            raise ReactionUnavailable("reaction_failed")
        raw = outcome.value.assistant_text
    else:
        raw = await asyncio.wait_for(llm_client.chat(messages, call_category="minecraft_reaction",
                                                    char_id=char_id, max_tokens_override=96), timeout=3)
    value = raw.strip()
    fence = re.fullmatch(r"```(?:json)?\s*\n(.*?)\n```", value, re.DOTALL)
    return resolve(Decision.model_validate_json(fence.group(1) if fence else value), candidates)
