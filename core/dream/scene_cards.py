"""First-party solo controls. Only the server can choose text or change local state."""
import hashlib
import json
import secrets
import time

from core.dream import dream_state, scene_events, scene_variables
from core.dream.session_control import DreamSessionError
from core.dream.world_loader import cast_options

_KEY = secrets.token_bytes(32)


def advance(state, turn):
    if state.get("dream_mode") != "sandbox" or not state.get("frozen_world", "").startswith("cast_"):
        return
    previous = state.get("scene_ui") or {}
    local = dict(previous, turn=turn, marked=previous.get("marked", False), state_used=False, sent=False)
    local.pop("receipt", None)
    options = cast_options(state["frozen_world"])
    if options.get("variables"):
        local["values"] = previous["values"] if "values" in previous else scene_variables.initial(options)
    state["scene_ui"] = scene_events.step(options, local, tick=turn > 0)


def _token(state, expiry):
    payload = [state.get(k) for k in ("user_id", "char_id", "dream_id", "dream_epoch", "frozen_world", "scene_ui")]
    digest = hashlib.blake2s(json.dumps([payload, expiry], sort_keys=True).encode(), key=_KEY).hexdigest()
    return f"{expiry}.{digest}"


def card(state, *, live=True):
    local = state.get("scene_ui")
    if not local or state.get("dream_mode") != "sandbox" or state.get("status") != "DREAM_ACTIVE":
        return {}
    options = cast_options(state["frozen_world"])
    allowed = options.get("capabilities", [])
    if not allowed:
        return {}
    turn, marked = local["turn"], local["marked"]
    station = options["label"] == "雨夜车站"
    panel = dict(version=1, turn=turn, chapter=options["label"],
                 location="候车厅" if station else "", time="雨夜" if station else "",
                 status=[], choices=[])
    if "time" in local:
        panel["time"] = scene_events.display(local["time"])
    if "timeline" in local:
        panel["timeline"] = local["timeline"]
    if "status" in allowed:
        panel["status"] = [dict(label="随身物品" if station else "书签",
                                value=("蓝色车票" if station else "已标记") if marked else "无")]
    if "values" in local:
        panel["status"].extend(scene_variables.project(options, local["values"], "player"))
    if live and local.get("receipt"):
        panel["receipt"] = {k: local["receipt"][k] for k in ("id", "turn")}
    if live and "choices" in allowed and not local["sent"]:
        if "values" in local:
            public = scene_variables.project(options, local["values"], "public")
            if public:
                panel["draft_adapter"] = {"version": 1, "rows": public}
        panel["presentation"] = "station-v1" if station else "journal-v1"
        panel.update(dream_id=state["dream_id"], token=_token(state, int(time.time()) + 600))
        if turn and state.get("branch_chain") and not state.get("branch_from"):
            from core.dream import branching
            if branching.enabled():
                panel["can_save"] = True
        panel["choices"] = [
            dict(id="ask", action="fill", label="问一问", text="下一班车什么时候到？" if station else "你怎么看？"),
            dict(id="go", action="send", label="走向站台" if station else "继续往前",
                 text="我向站台走去。" if station else "我继续往前走。"),
        ]
        if not local["state_used"] and "status" in allowed:
            label = ("放下车票" if marked else "收好车票") if station else ("移除书签" if marked else "放入书签")
            panel["choices"].append(dict(id="mark", action="state", label=label, text=""))
        if not local.get("receipt"):
            panel["choices"].extend(dict(id="var_" + action["id"], label=action["label"],
                                         action="state", text="") for action in options.get("actions", [])
                                    if scene_events.allowed(action, local))
    return panel


def claim(uid, state, body, active_char):
    choice = body.get("choice")
    invalid = DreamSessionError(409, "dream_choice_expired")
    if (set(body) != {"dream_id", "choice"} or body["dream_id"] != state.get("dream_id")
            or active_char != state.get("char_id") or not isinstance(choice, dict)
            or set(choice) != {"id", "token", "turn"} or type(choice["turn"]) is not int):
        raise invalid
    token = choice["token"]
    if not isinstance(token, str) or not token.isascii() or len(token) > 80:
        raise invalid
    prefix = token.partition(".")[0]
    if not prefix.isdecimal() or int(prefix) <= time.time():
        raise invalid
    local = state.get("scene_ui") or {}
    receipt = dict(id=choice["id"], turn=choice["turn"], digest=hashlib.sha256(token.encode()).hexdigest())
    if state.get("status") == "DREAM_ACTIVE" and local.get("receipt") == receipt:
        return ""
    if not secrets.compare_digest(token, _token(state, int(prefix))):
        raise invalid
    current = card(state)
    if current.get("can_save") and choice["id"] == "save" and current["turn"] == choice["turn"]:
        from core.dream import branching
        branching.save(uid, state)
        return ""
    selected = next((c for c in current.get("choices", []) if c["id"] == choice["id"]), None)
    if not selected or current["turn"] != choice["turn"] or selected["action"] == "fill":
        raise invalid
    # Commit the single-use action before any network await. A lost reply cannot replay it.
    if selected["id"].startswith("var_"):
        options = cast_options(state["frozen_world"])
        action = next((a for a in options.get("actions", []) if "var_" + a["id"] == selected["id"]), None)
        if not action:
            raise invalid
        try:
            updated = scene_variables.apply(options, local["values"], action["changes"], "player")
            local = scene_events.step(options, dict(local, values=updated), tick=False)
        except ValueError:
            raise DreamSessionError(409, "dream_change_rejected") from None
        state["scene_ui"] = dict(local, receipt=receipt)
    elif selected["action"] == "state":
        local.update(marked=not local["marked"], state_used=True)
    else:
        local["sent"] = True
    if not dream_state.write_state_if_version(uid, state, expected_version=state["state_version"]):
        raise invalid
    return selected["text"]

def replay(view):
    """Never forward bearer tokens, controls, or arbitrary archive metadata."""
    if (type(view.get("turn")) is not int or not isinstance(view.get("status"), list)
            or not all(isinstance(view.get(k), str) and len(view[k]) <= 48
                       for k in ("chapter", "location", "time"))):
        return None
    status = [dict(label=row["label"], value=row["value"]) for row in view["status"][:1]
              if isinstance(row, dict) and row.get("label") in ("随身物品", "书签")
              and row.get("value") in ("蓝色车票", "已标记", "无")]
    # Additional rows were projected for the player when the turn was archived.
    for row in view["status"][1:8]:
        if (isinstance(row, dict) and set(row) == {"label", "value"}
                and all(isinstance(v, str) and len(v) <= 128 and not set("<>") & set(v) for v in row.values())):
            status.append(dict(label=row["label"], value=row["value"]))
    return {**{k: view[k] for k in ("turn", "chapter", "location", "time")},
            "version": 1, "status": status, "choices": []}
