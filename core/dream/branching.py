"""Opt-in sandbox and scenario graph checkpoints. Never clone or fetch a Reality snapshot."""
from __future__ import annotations

import hashlib
import json
import logging
import time
import uuid
from dataclasses import asdict

from core.dream import dream_log, dream_state
from core.dream.session_control import DreamSessionError, new_dream_id, validated_dream_id
from core.safe_write import safe_write_text
from core.sandbox import get_paths

logger = logging.getLogger(__name__)


def enabled():
    from core.config_loader import get_config
    try:
        return (get_config().get("dream") or {}).get("branching_enabled") is True
    except Exception:
        return False


def _hash(data):
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True,
                                      separators=(",", ":")).encode("utf8")).hexdigest()


def _asset_id(character, world_id, settings, preset, *, graph=False):
    from core.dream.world_loader import load_world, load_dream_lore_entries
    identity = {name: getattr(character, name, None) for name in
                ("name", "gender", "system_prompt", "description", "personality", "presence_ext")}
    if graph:
        return _hash([identity, world_id, settings, preset])
    world = load_world(world_id)
    if world.world_id != world_id:
        raise ValueError("world unavailable")
    return _hash([identity, asdict(world), load_dream_lore_entries(world_id), settings, preset])


def checkpoint(uid, state, character, settings, preset, local, turn, user_msg, reply):
    script = state.get("frozen_script") or {}
    graph = state.get("dream_mode") == "scenario" and script.get("graph_version") == 1
    if (not graph and state.get("dream_mode") != "sandbox") or state.get("branch_from") or not enabled():
        return None
    try:
        world = state["frozen_world"]
        frame = {"v": 1, "turn": turn, "uid": uid, "char_id": state["char_id"],
                 "world": world, "lucid": state.get("lucid_mode"),
                 "assets": _asset_id(character, world, settings, preset, graph=graph),
                 "local": local}
        if graph:
            frame.update(v=3, revision=_hash(script), scenario_core=state["scenario_core"],
                         collection_run=state.get("collection_run", {}), pace=state.get("story_pace"))
        elif world.startswith("cast_"):
            from core.dream.world_loader import cast_options
            frame.update(v=2, revision=cast_options(world)["revision"], extensions={})
        frame["digest"] = _hash([state.get("branch_chain", ""), state["dream_id"], frame, user_msg, reply])
        return {"branch_point": frame}
    except Exception as exc:
        logger.warning("Dream checkpoint unavailable: %s", type(exc).__name__)
        return None


def _opening(rows):
    return bool(rows and isinstance(rows[0], dict) and rows[0].get("opening") is True
                and rows[0].get("role") == "assistant" and rows[0].get("msg_id"))


def _prefix(rows, uid, char_id, did, *, through=None):
    if _opening(rows):
        rows = rows[1:]
    chain = ""
    for turn in range(1, len(rows) // 2 + 1):
        user, assistant = rows[turn * 2 - 2:turn * 2]
        if (not isinstance(user, dict) or not isinstance(assistant, dict)
                or user.get("role") != "user" or assistant.get("role") != "assistant"
                or not all(row.get("dream_id") == did and row.get("not_memory_source") is True
                           and isinstance(row.get("content"), str) for row in (user, assistant))):
            break
        saved = assistant.get("branch_point")
        if (not isinstance(saved, dict) or type(saved.get("v")) is not int or saved["v"] not in (1, 2, 3) or saved.get("turn") != turn
                or saved.get("uid") != uid or saved.get("char_id") != char_id):
            break
        frame = saved.copy()
        digest = frame.pop("digest", None)
        if digest != _hash([chain, did, frame, user["content"], assistant["content"]]):
            break
        if not _complete(frame):
            break
        chain = digest
        yield frame
        if through == turn:
            return


def _complete(frame):
    local = frame.get("local")
    world = frame.get("world")
    if not isinstance(local, dict) or not isinstance(world, str) or not {"assets", "lucid"} <= frame.keys():
        return False
    if frame["v"] == 3:
        core = frame.get("scenario_core")
        return (isinstance(core, dict) and isinstance(core.get("visited"), list) and bool(core["visited"])
                and core.get("current_stage_id") == core["visited"][-1] and isinstance(core.get("script_id"), str)
                and isinstance(frame.get("collection_run"), dict) and isinstance(frame.get("revision"), str))
    if not world.startswith("cast_"):
        return frame["v"] == 1
    ui = local.get("scene_ui")
    if (not isinstance(ui, dict) or ui.get("turn") != frame["turn"]
            or any(type(ui.get(k)) is not bool for k in ("marked", "state_used", "sent"))):
        return False
    if frame["v"] == 1:
        return True
    return (frame.get("extensions") == {} and isinstance(frame.get("revision"), str)
            and world == "cast_" + frame["revision"][:24]
            and {"cast_traits", "cast_performance", "cast_opening_index"} <= local.keys())


def _slots(row, frame):
    saves = row.get("saves", [])
    if not isinstance(saves, list) or frame["v"] != 2:
        return
    for slot, save in enumerate(saves[:8], 1):
        if not isinstance(save, dict):
            break
        ui = save.get("scene_ui")
        if save.get("digest") != _hash([row["branch_point"]["digest"], slot, ui]):
            break
        restored = dict(frame, local=dict(frame["local"], scene_ui=ui))
        if not _complete(restored):
            break
        yield slot, restored


def archive_options(rows, uid, char_id, did):
    if _opening(rows):
        rows = rows[1:]
    turns, saves = [], []
    worlds = {}
    graph = False
    incomplete = False
    for frame in _prefix(rows, uid, char_id, did):
        turn = frame["turn"]
        graph = frame["v"] == 3
        turns.append(turn)
        row = rows[2 * turn - 1]
        slots = list(_slots(row, frame))
        try:
            _restore(frame, worlds)
            for _, manual in slots:
                _restore(manual, worlds)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            incomplete = True
            break
        saves.extend(dict(turn=turn, slot=i) for i, _ in slots)
        raw = row.get("saves", [])
        if not isinstance(raw, list) or len(raw) != len(slots):
            incomplete = True
    result = {"branchable_turns": turns, "saves": saves}
    if graph:
        result["scenario_graph_version"] = 1
    if incomplete or not turns or len(turns) * 2 != len(rows):
        return {"branchable_turns": [], "saves": [], "readonly_reason": "存档不完整或世界版本不兼容，仅供回放。"}
    return result


def save(uid, state):
    """Bind only the mutable scene to the verified last turn. Replace the file atomically."""
    did, char = state["dream_id"], state["char_id"]
    ui = state["scene_ui"]
    turn = ui["turn"]
    path = dream_log._tmp_path(uid, char_id=char)
    try:
        if path.is_symlink() or not path.is_file():
            raise ValueError
        lines = path.read_text(encoding="utf8").split("\n")
        if lines and not lines[-1]:
            lines.pop()
        rows = [json.loads(line) for line in lines]
        if len(lines) != turn * 2 + int(_opening(rows)):
            raise ValueError
        frame = next((f for f in _prefix(rows, uid, char, did) if f["turn"] == turn), None)
        if not frame or frame["v"] != 2:
            raise ValueError
        row = rows[-1]
        digest = row["branch_point"]["digest"]
        saves = row.setdefault("saves", [])
        slots = list(_slots(row, frame))
        if digest != state["branch_chain"] or not isinstance(saves, list) or len(slots) != len(saves):
            raise ValueError
        if any(f["local"]["scene_ui"] == ui for _, f in slots):
            return
        if len(saves) >= 8:
            raise ValueError
        saves.append(dict(scene_ui=ui, digest=_hash([digest, len(saves) + 1, ui])))
        lines[-1] = json.dumps(row, ensure_ascii=False)
        if not safe_write_text(path, "\n".join(lines) + "\n"):
            raise DreamSessionError(503, "dream_log_write_failed")
    except DreamSessionError:
        raise
    except (OSError, TypeError, ValueError, KeyError) as exc:
        raise DreamSessionError(409, "dream_save_unavailable") from exc


def _restore(frame, worlds):
    from core.dream import scene_variables, world_loader
    local = dream_state.get_local_state(frame["local"])
    if frame["v"] == 3:
        from core.dream.scenario_loader import load_script
        core = frame["scenario_core"]
        key = core["script_id"]
        if key not in worlds:
            worlds[key] = load_script(key)
        script = worlds[key]
        if script.get("graph_version") != 1 or frame["revision"] != _hash(script):
            raise ValueError("graph revision unavailable")
        stages = {s["id"]: s for s in script["stages"]}
        route = core["visited"]
        if (route[0] != script["stages"][0]["id"] or len(route) > len(stages)
                or any(b not in {e["to"] for e in stages[a]["edges"]} for a, b in zip(route, route[1:]))
                or (script.get("collection") and not frame["collection_run"])):
            raise ValueError("incomplete graph save")
        from core.dream.scenario_collection import validate_run
        validate_run(script, core, frame["collection_run"])
        pace = frame.get("pace")
        if pace is not None:
            from core.dream.scenario_pace import NOTES
            if (not isinstance(pace, dict) or pace.keys() != {"mode", "paused"}
                    or pace["mode"] not in NOTES or type(pace["paused"]) is not bool):
                raise ValueError("invalid story pace")
            local["story_pace"] = pace
        return dict(local, scenario_core=core, frozen_script=script, scenario_injection_mode="strict_stage",
                    collection_run=frame["collection_run"])
    if not frame["world"].startswith("cast_"):
        return local
    world = frame["world"]
    if world not in worlds:
        worlds[world] = world_loader.cast_options(world)
    options = worlds[world]
    if not options or (frame["v"] == 2 and options["revision"] != frame["revision"]):
        raise ValueError("missing world revision")
    ui = dict(local["scene_ui"])
    if options.get("variables"):
        if ui["values"].keys() != scene_variables.initial(options).keys():
            raise ValueError("incomplete variables")
        for definition in options["variables"]:
            variable = scene_variables.Variable.model_validate(definition)
            variable.display(ui["values"][variable.id])
    if options.get("clock") and (type(ui.get("time")) is not int or not 0 <= ui["time"] < 2**53):
        raise ValueError("missing clock")
    if options.get("events"):
        from core.dream.scene_events import validate_history
        validate_history(ui["event_state"], {event["id"] for event in options["events"]}, ui.get("time", 0))
    # Preserve the used action but never honour a receipt from the parent epoch.
    if ui.get("receipt"):
        ui["receipt"] = {k: ui["receipt"][k] for k in ("id", "turn")}
    return dict(local, scene_ui=ui)


def fork(uid, char_id, spec, character, *, graph_version=None):
    from core.dream.dream_settings import load
    from core.dream.dream_pipeline import _load_presets_text
    from core.stage.dream_state import has_active_group_dream_for_owner

    if not enabled():
        raise DreamSessionError(409, "dream_branch_disabled")
    if not isinstance(spec, dict) or type(spec.get("turn")) is not int or spec["turn"] <= 0:
        raise DreamSessionError(422, "dream_branch_turn_invalid")
    if set(spec) - {"turn", "dream_id", "slot"} or ("slot" in spec and (
            type(spec["slot"]) is not int or not 1 <= spec["slot"] <= 8)):
        raise DreamSessionError(422, "dream_branch_slot_invalid")
    turn, source = spec["turn"], validated_dream_id(spec.get("dream_id"))
    state, ok = dream_state.read_state_checked(uid)
    if not ok or state["status"] not in {"REALITY_CHAT", "REALITY_AFTERGLOW", "DREAM_ENTRANCE_AVAILABLE"}:
        raise DreamSessionError(409, "dream_session_busy")
    if has_active_group_dream_for_owner(uid):
        raise DreamSessionError(409, "group_dream_active")
    archive = get_paths().dreams_archive_dir(char_id=char_id) / f"dream_{source}.jsonl"
    if not archive.is_file() or archive.is_symlink():
        raise DreamSessionError(404, "dream_branch_unavailable")
    rows = []
    try:
        with archive.open(encoding="utf8") as stream:
            for line in stream:
                rows.append(json.loads(line))
                if len(rows) == turn * 2 + int(_opening(rows)):
                    break
        frame = next((f for f in _prefix(rows, uid, char_id, source, through=turn)
                      if f["turn"] == turn), None)
        if frame and "slot" in spec:
            frame = next((f for i, f in _slots(rows[-1], frame) if i == spec["slot"]), None)
        if not frame:
            raise DreamSessionError(409, "dream_branch_unavailable")
        spec_saved = frame["local"].get("session_spec")
        settings = spec_saved["effective"] if spec_saved else load(uid, char_id=char_id)
        presets = settings.get("jailbreak_presets", [settings.get("jailbreak_preset", "default")])
        graph = frame["v"] == 3
        if graph and (type(graph_version) is not int or graph_version != 1):
            raise DreamSessionError(409, "请升级客户端以支持此剧情图。")
        if frame["assets"] != _asset_id(character, frame["world"], settings, _load_presets_text(presets)[0],
                                        graph=graph):
            raise DreamSessionError(409, "dream_branch_assets_changed")
        local = _restore(frame, {})
        if spec_saved:
            local["session_spec"] = spec_saved
    except DreamSessionError:
        raise
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise DreamSessionError(409, "dream_branch_unavailable") from exc

    path = dream_log._tmp_path(uid, char_id=char_id)
    if path.exists() or path.is_symlink():
        raise DreamSessionError(409, "dream_transcript_busy")
    did = new_dream_id(uid)
    if did == source or (archive.parent / f"dream_{did}.jsonl").exists():
        raise DreamSessionError(409, "dream_branch_collision")
    mode = "scenario" if graph else "sandbox"
    origin = {"dream_id": source, "turn": turn}
    if "slot" in spec:
        origin["slot"] = spec["slot"]
    copied = [dream_state.apply_dream_artifact_sentinel({
        "dream_id": did, "role": row["role"], "content": row["content"], "ts": row.get("ts"),
        "branch_from": origin,
        **{k: row[k] for k in ("opening", "msg_id", "char_id", "display_content") if k in row},
    }) for row in rows]
    if not safe_write_text(path, "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in copied)):
        raise DreamSessionError(503, "dream_log_write_failed")
    try:
        version = state.get("state_version", 0)
        state = dream_state.clear_local_state(state)
        state.update(local, status="DREAM_ACTIVE", char_id=char_id, dream_id=did, dream_epoch=uuid.uuid4().hex,
                     dream_mode=mode, dream_started_at=time.time(), context_snapshot={},
                     frozen_world=frame["world"], lucid_mode=frame["lucid"], branch_from=origin,
                     flow_entries=[])
        if _opening(copied):
            state["opening_message"] = copied[0]
        from core.dream.handoff import visible_pairs
        state["dream_history_cursor"] = dict(id=did, turns=turn, visible=visible_pairs(rows[-12:]))
        if not dream_state.write_state_if_version(uid, state, expected_version=version):
            raise DreamSessionError(409, "dream_session_changed")
    except Exception:
        path.unlink(missing_ok=True)
        raise
    from core.dream.dream_hud import delete_hud_state
    delete_hud_state(uid)
    from core.dream import scene_cards
    return {"ok": True, "dream_id": did, "dream_mode": mode, "branch_from": origin,
            **({"scene_card": scene_cards.card(state)} if state.get("scene_ui") else {})}
