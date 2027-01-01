"""Session-bound opening and ephemeral player drafts."""
import asyncio
import json
import logging

from core.dream import dream_state, session_control, session_spec, handoff
from core.conversation_gate import conversation_lock

logger = logging.getLogger(__name__)
OPENING = ("这是本场首次互动。按当前身份、关系、地点、可见人事和目标自然行动或开口，"
           "把开场素材当作情境，自行组织语言。只演自己，为对方留出回应空间。"
           "不替玩家行动，不裁决或推进阶段，不输出控制块或未公开信息。")
_openings = {}
_drafts = {}


async def ask(messages, *, char_id, call_category):
    from core import llm_client
    return await llm_client.chat(messages, char_id=char_id, call_category=call_category)


async def _rpg_open(uid, state, lease, view):
    from core.dream import rpg_runtime, rpg_store, rpg_views
    from core.character_loader import load
    from . import rpg_party
    from .turn_delivery import visible
    did, cid = lease.dream_id, lease.char_id
    core, events, snapshot = rpg_runtime._load_context(uid, did, cid)
    script = state["frozen_script"]
    perspective = rpg_views.view(script, events, core, "character")
    rows, partial = rpg_store.read_transcript(uid, did, char_id=cid)
    if partial:
        return
    if rows or core.scene_revision or (perspective and not perspective["together"]):
        for row in rows:
            if (row.get("correlation_id") == state["opening_pending"]
                    and row.get("kind") == "character_reply"
                    and row.get("branch_id") == (core.active_branch_id or "root")):
                state["opening_message"] = {"msg_id": row["entry_id"], "role": "assistant",
                                            "content": row["content"]}
                break
        state.pop("opening_pending", None)
        dream_state.write_state_if_version(uid, state, expected_version=lease.version)
        return
    messages = rpg_runtime._character_prompt(load(cid), snapshot, message="", entries=[], party=rpg_party.view(core, "character"),
                                            profile=session_spec.companion(core))
    messages[0]["content"] += OPENING
    messages[1]["content"] += json.dumps({"place": (perspective or {}).get("place"),
                                         "title": script.get("title")}, ensure_ascii=False)
    text = visible(await ask(messages, call_category="chat", char_id=cid))
    if rpg_party.echoes_background(rpg_party.view(core, "kp"), text):
        return
    try:
        payload = json.loads(text)
    except ValueError:
        payload = None
    if isinstance(payload, dict) and ("roll_spec" in payload or "request_id" in payload):
        return
    from .rpg_runtime import parse_character_marker
    text = parse_character_marker(text).visible_text
    if not text or not lease.current(view):
        return
    entry = rpg_runtime._entry(lane="character", kind="character_reply", content=text,
                               correlation_id=state["opening_pending"], revision=core.scene_revision,
                               branch_id=core.active_branch_id or "root")
    if rpg_store.append_transcript(uid, did, entry, char_id=cid):
        state.pop("opening_pending", None)
        state["opening_message"] = {"msg_id": entry["entry_id"], "role": "assistant", "content": text}
        dream_state.write_state_if_version(uid, state, expected_version=lease.version)


async def _open(uid, did, view):
    from .dream_pipeline import dream_turn
    try:
        async with conversation_lock(uid):
            state = dream_state.read_state(uid)
            lease = session_control.DreamLease.bind(uid, state)
            if (lease.dream_id != did or lease.status != "DREAM_ACTIVE" or not state.get("opening_pending")
                    or state.get("branch_from") or not lease.current(view)):
                return
            if state.get("dream_mode") == "rpg":
                await _rpg_open(uid, state, lease, view)
            else:
                await dream_turn(uid, "", view_guard=view, opening_turn=True, msg_id=state["opening_pending"])
    except Exception as exc:
        logger.warning("Dream opening failed: %s", type(exc).__name__)
    finally:
        _openings.pop((uid, did), None)


def start(uid, did, view):
    key = (uid, did)
    if key not in _openings:
        _openings[key] = asyncio.create_task(_open(uid, did, view))


def _player_context(uid, state):
    if state.get("dream_mode") == "rpg":
        from . import rpg_runtime, rpg_views
        core, events, snap = rpg_runtime._load_context(uid, state["dream_id"], state["char_id"])
        view = rpg_views.view(state["frozen_script"], events, core, "player") or {}
        from . import rpg_store
        rows, _ = rpg_store.read_transcript(uid, state["dream_id"], char_id=state["char_id"])
        recent = [{"role": "user" if row["kind"] == "user_action" else "assistant", "content": row["content"]}
                  for row in rows if row.get("branch_id") == snap["active_branch_id"] and
                  (row.get("kind") == "user_action" or row.get("lane") == "shared"
                   or row.get("kind") in ("character_reply", "character_followup"))]
        return {"messages": recent, "branch": snap["active_branch_id"], "revision": core.scene_revision,
                "public": snap["shared_facts"], "known": {k: v for k, v in snap["player_known_facts"].items()
                               if v.get("knowledge") in (None, "known")},
                "witnessed": view.get("witnessed"), "place": view.get("place"),
                "opening": (state.get("opening_message") or {}).get("content")}
    from . import scene_cards
    return {"messages": handoff.committed(uid, state),
            "opening": (state.get("opening_message") or {}).get("display_content"),
            "scene": scene_cards.card(state, live=False)}


async def _prepare(uid, slot, context, e):
    try:
        messages = [{"role": "system", "content":
                     "根据玩家可见的现场和对话，写玩家本人下一条可以发的消息。"
                     "沿用玩家的口吻、标点和动作写法。可回应、追问或尝试行动。"
                     "不替旁人回答，不预判结果，不引用场外事实。只返回可编辑草稿正文。"},
                    {"role": "user", "content": json.dumps(context, ensure_ascii=False)}]
        text = await ask(messages, call_category=e["suggestion_route"], char_id=slot["char_id"])
        if _drafts.get(uid) is slot:
            slot["text"] = text.strip()
    except Exception as exc:
        logger.info("Dream draft unavailable: %s", type(exc).__name__)
    finally:
        slot["pending"] = False


def project(uid, state):
    did = state.get("dream_id")
    if state.get("status") != "DREAM_ACTIVE" or not did:
        _drafts.pop(uid, None)
        return {}
    if state.get("opening_pending") and not state.get("dream_history_cursor"):
        return {"opening_status": "pending" if (uid, did) in _openings else "retry"}
    e = session_spec.current(state)["effective"]
    if not e["suggestions"]:
        _drafts.pop(uid, None)
        return {}
    from core.model_registry import _resolve_preset_name
    route = _resolve_preset_name(e["suggestion_route"], state["char_id"])
    context = _player_context(uid, state)
    key = session_spec.revision([state["char_id"], did, state.get("dream_epoch"),
                                 state.get("state_version"), context, route])
    slot = _drafts.get(uid)
    if not slot or slot["key"] != key:
        slot = _drafts[uid] = {"key": key, "pending": True, "char_id": state["char_id"], "route": route}
        if "revision" in context:
            slot["revision"] = context["revision"]
        slot["task"] = asyncio.create_task(_prepare(uid, slot, context, e))
    return {"suggestion": {k: v for k, v in slot.items() if k != "task"}}
