"""Per-run pacing for versioned scenarios, separate from prompt disclosure."""
import re

from core.dream import dream_state
from core.dream.session_control import DreamSessionError

NOTES = {
    "free": "自由交谈，跟随用户转向，不催促调查，不用停滞来施压。",
    "guided": "引导模式，可以给一条可拒绝的现场线索，不催促选择，不代替用户行动。",
    "strict": "严格模式，保留必经条件，未实际满足不得推进。允许用户拒绝或休息。",
}
_DECLINE = re.compile(
    r"^(?:我(?:们)?|请)?(?:先|暂时|现在|今天)?(?:拒绝|不想|不要|不愿意?|不|停止|别|暂停)"
    r"(?:再|继续|去)?(?:调查|查案|查了|走主线|推进主线|做任务|参与调查|跟进|接受任务)"
    r"(?:了|吧)?(?:[，。！？、,.!?\s]|$)|^(?:let.?s |i )?(?:stop|don.?t want to|refuse to) investigat",
    re.IGNORECASE,
)


def view(state):
    if (state.get("dream_mode") != "scenario" or not (state.get("frozen_script") or {}).get("graph_version")
            or (state.get("scenario_core") or {}).get("ending_state") == "completed"):
        return None
    if state.get("status") != "DREAM_ACTIVE":
        return None
    return {**state.get("story_pace", {"mode": "guided", "paused": False}), "version": state["state_version"]}


def change(uid, state, body):
    current = view(state)
    value = body.get("pace")
    if (not current or state.get("status") != "DREAM_ACTIVE" or set(body) != {"dream_id", "pace"}
            or body["dream_id"] != state["dream_id"] or not isinstance(value, dict)
            or value.keys() != current.keys() or type(value["version"]) is not int
            or value["version"] != current["version"] or type(value["paused"]) is not bool
            or not isinstance(value["mode"], str) or value["mode"] not in NOTES):
        raise DreamSessionError(409, "dream_pace_unavailable")
    state["story_pace"] = {"mode": value["mode"], "paused": value["paused"]}
    if not dream_state.write_state_if_version(uid, state, expected_version=current["version"]):
        raise DreamSessionError(409, "dream_session_mismatch")
    return {"dream_id": state["dream_id"], "pace": view(state)}


def direction(state, message):
    pace = view(state)
    if not pace:
        return {}
    if pace["paused"]:
        return {"_hold": True, "_pace": "主线已暂停。只回应当下的对话，不催促、不布置任务、不替用户选择。"}
    note = NOTES[pace["mode"]]
    if _DECLINE.match(message.strip()):
        return {"_hold": True, "_pace": note + "用户明确拒绝了调查，尊重拒绝，当前不推进，不另设任务。"}
    return {"_pace": note, "_free": pace["mode"] == "free"}
