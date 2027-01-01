"""Versioned solo Dream configuration. Keep private snapshots outside public metadata."""
from copy import deepcopy
from hashlib import sha256
import json
from typing import TypedDict

from .dream_settings import _DEFAULTS, _migrate_legacy


class DreamSessionSpec(TypedDict):
    version: int
    revision: int
    gameplay: str
    generation: str
    choices: dict
    effective: dict
    sources: dict
    assets: dict


OPTIONS = {
    "suggestion_route": {"intent": "意图模型", "summary": "摘要模型", "chat": "聊天模型"},
    "identity": {"self": "本人", "role": "本人代入", "immersive": "平行世界",
                 "full": "完全扮演", "npc": "世界原生 NPC"},
    "relationship": {"reality": "现实延续", "first": "初次相识，不沿用现实称呼和共同历史",
                     "story": "按作品设定相处", "custom": "自定义", "world": "延续本世界的关系"},
    "awareness": {"shared": "知道在共同做梦", "quiet": "知道在做梦但不主动点破",
                  "acting": "知道在扮演或游戏", "native": "视本世界为现实，不知道在做梦"},
    "memory_access": {"card_only": "仅人格", "relationship_summary": "近期对话与印象",
                      "full_snapshot": "含情节及中期记忆"},
    "body_view": {"off": "不呈现", "vague": "模糊", "body_perceptible": "感知",
                  "numbers_visible": "数值"},
    "scenario_arc_mode": {"linear": "线性", "arc": "剧情弧线"},
    "scenario_injection_mode": {"strict_stage": "严格阶段", "full_script": "完整剧本"},
}
FLAGS = {"suggestions", "body_simulation", "release_caps", "recall", "include_memory", "enable_dream_lorebook"}
TEXT = {"relationship_text", "role_name", "role_history", "goal", "world_layer"}
LIVE = {"suggestions", "suggestion_route", "body_simulation", "release_caps", "body_view", "enable_dream_lorebook",
        "scenario_arc_mode", "jailbreak_presets", "reality_context_full_turns"}


def validate(values):
    if not isinstance(values, dict):
        raise ValueError("session_choices 需要对象")
    for key, value in values.items():
        if key in OPTIONS:
            valid = isinstance(value, str) and value in OPTIONS[key]
        elif key in FLAGS:
            valid = type(value) is bool
        elif key in TEXT:
            valid = isinstance(value, str)
        elif key == "jailbreak_presets":
            valid = isinstance(value, list) and all(isinstance(i, str) for i in value)
        elif key == "reality_context_full_turns":
            valid = type(value) is int and value >= 0
        else:
            valid = False
        if not valid:
            raise ValueError(f"请检查本场选项 {key}")


def revision(asset):
    return sha256(json.dumps(asset, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def resolve(mode, prefs, choices, *, world=None, performance=None, script=None, legacy=False):
    validate(choices)
    e = {k: deepcopy(prefs.get(k, v)) for k, v in _DEFAULTS.items() if k != "display"}
    sources = {k: ("archive" if legacy else "preference") if k in prefs else "default" for k in e}

    def apply(source, **values):
        e.update(values)
        sources.update(dict.fromkeys(values, source))

    scripted = mode in ("scenario", "rpg")
    apply("default", suggestions=True, suggestion_route="intent")
    release = e["boundary_level"] == "threshold_break"
    apply("boundary_level", release_caps=release, body_view="numbers_visible" if release else e["boundary_level"])
    apply("mode", body_simulation=not scripted or legacy, relationship="story" if scripted else "reality",
          identity="role" if scripted else "self", recall=True, include_memory=True)
    apply("lucid_mode", awareness="native" if e["lucid_mode"] == "non_lucid" else "shared")
    if scripted:
        apply("mode", awareness="native", memory_access="card_only", body_view="off")
    if not performance and choices.get("identity") in {"full", "npc", "immersive"}:
        apply("identity", relationship="story" if scripted else "first", awareness="native", recall=False)
    if performance:
        apply("cast", identity=performance["id"], recall=performance.get("recall") is True,
              relationship="reality" if performance.get("relationship") == "familiar" else "first",
              awareness="shared" if performance.get("lucid") else "native")
        if not performance.get("memory"):
            apply("cast", memory_access="card_only")
    if world:
        if "world_layer" in choices and choices["world_layer"] != world:
            raise ValueError("选角世界与 world_layer 不一致，请修改世界或选角")
        apply("archive" if legacy else "cast", world_layer=world)
    if legacy and "lucid_mode" in prefs:
        apply("archive", awareness="native" if prefs["lucid_mode"] == "non_lucid" else "shared")
    apply("choice", **choices)
    if e["relationship"] == "custom" and not e.get("relationship_text", "").strip():
        raise ValueError("请填写自定义关系 relationship_text")
    if e["relationship"] != "reality" and "memory_access" not in choices and not legacy:
        apply("relationship", memory_access="card_only")
    apply("awareness", lucid_mode="non_lucid" if e["awareness"] == "native" else "lucid_shared")
    apply("body_view", boundary_level=e["body_view"])
    return DreamSessionSpec(version=1, revision=0, gameplay="free" if not scripted else mode,
                            generation="mirror" if mode == "mirror" else "standard",
                            choices=deepcopy(choices), effective=e, sources=sources,
                            assets={"script": revision(script)} if script else {})


def current(state):
    if state.get("session_spec"):
        return state["session_spec"]
    snapshot = state.get("context_snapshot") or {}
    saved = dict(state.get("dream_settings") or {})
    saved.update({k: state[k] for k in ("amnesia", "keep_impression", "jailbreak_preset") if k in state})
    prefs = _migrate_legacy(saved)
    prefs.update({k: state[k] for k in _DEFAULTS if k in state})
    if "memory_access" in snapshot:
        prefs["memory_access"] = snapshot["memory_access"]
    if (state.get("body_state") or {}).get("heat_cap") == 100:
        prefs.setdefault("boundary_level", "threshold_break")
    spec = resolve(state.get("dream_mode", "sandbox"), prefs, {}, world=state.get("frozen_world"),
                   performance=state.get("cast_performance"), script=state.get("frozen_script"), legacy=True)
    spec["assets"]["origin"] = "legacy"
    return spec


def identity_text(e):
    parts = [OPTIONS[k][e[k]] for k in ("identity", "relationship", "awareness")]
    if e["relationship"] == "custom":
        parts.append(e["relationship_text"])
    for key, label in (("role_name", "姓名"), ("role_history", "履历"), ("goal", "当前目标")):
        if e.get(key):
            parts.append(label + " " + e[key])
    return "。".join(parts)


def companion(core):
    from .dream_state import read_state
    state = read_state(core.owner_uid)
    if state.get("dream_id") != core.dream_id or state.get("char_id") != core.char_id:
        return {}
    e = current(state)["effective"]
    result = {"identity": identity_text(e), "resident": e["identity"] not in ("full", "npc"),
              "continuity": e["relationship"] == "reality"}
    if e["include_memory"] and e["memory_access"] != "card_only":
        from .dream_prompt import _format_snapshot
        result["background"] = _format_snapshot(state.get("context_snapshot") or {})
    return result


LABELS = {"suggestions": "回复建议", "suggestion_route": "建议模型", "identity": "身份", "role_name": "本场姓名", "role_history": "本场履历", "goal": "目标",
          "relationship": "关系", "relationship_text": "自定义关系", "awareness": "认知",
          "memory_access": "现实取材", "include_memory": "带入现实片段", "recall": "醒后回忆",
          "body_simulation": "身体模拟", "body_view": "身体感知", "release_caps": "解除数值上限",
          "enable_dream_lorebook": "世界书", "scenario_arc_mode": "剧情节奏",
          "scenario_injection_mode": "剧本范围"}


def fields():
    return [dict(key=k, label=v, live=k in LIVE, options=OPTIONS.get(k), flag=k in FLAGS,
                 modes=(["scenario"] if k.startswith("scenario_") else
                        ["sandbox", "mirror"] if k == "enable_dream_lorebook" else
                        ["sandbox", "mirror", "scenario"] if k in {"body_view", "body_simulation", "release_caps", "recall"}
                        else ["sandbox", "mirror", "scenario", "rpg"]))
            for k, v in LABELS.items()]
