"""Opt-in sandbox replay checkpoints. Never clone or fetch a Reality snapshot."""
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


def _asset_id(character, world_id, settings, preset):
    from core.dream.world_loader import load_world, load_dream_lore_entries
    world = load_world(world_id)
    if world.world_id != world_id:
        raise ValueError("world unavailable")
    identity = {name: getattr(character, name, None) for name in
                ("name", "gender", "system_prompt", "description", "personality", "presence_ext")}
    return _hash([identity, asdict(world), load_dream_lore_entries(world_id), settings, preset])


def checkpoint(uid, state, character, settings, preset, local, turn, user_msg, reply):
    if state.get("dream_mode") != "sandbox" or state.get("branch_from") or not enabled():
        return None
    try:
        world = state["frozen_world"]
        frame = {"v": 1, "turn": turn, "uid": uid, "char_id": state["char_id"],
                 "world": world, "lucid": state.get("lucid_mode"),
                 "assets": _asset_id(character, world, settings, preset),
                 "local": local}
        frame["digest"] = _hash([state.get("branch_chain", ""), state["dream_id"], frame, user_msg, reply])
        return {"branch_point": frame}
    except Exception as exc:
        logger.warning("Dream checkpoint unavailable: %s", type(exc).__name__)
        return None


def _prefix(rows, uid, char_id, did, *, through=None):
    chain = ""
    for turn in range(1, len(rows) // 2 + 1):
        user, assistant = rows[turn * 2 - 2:turn * 2]
        if (not isinstance(user, dict) or not isinstance(assistant, dict)
                or user.get("role") != "user" or assistant.get("role") != "assistant"
                or not all(row.get("dream_id") == did and row.get("not_memory_source") is True
                           and isinstance(row.get("content"), str) for row in (user, assistant))):
            break
        saved = assistant.get("branch_point")
        if (not isinstance(saved, dict) or saved.get("v") != 1 or saved.get("turn") != turn
                or saved.get("uid") != uid or saved.get("char_id") != char_id):
            break
        frame = saved.copy()
        digest = frame.pop("digest", None)
        if digest != _hash([chain, did, frame, user["content"], assistant["content"]]):
            break
        chain = digest
        yield frame
        if through == turn:
            return


def available(rows, uid, char_id, did):
    return [frame["turn"] for frame in _prefix(rows, uid, char_id, did)]


def fork(uid, char_id, spec, character):
    from core.dream.dream_settings import load
    from core.dream.dream_pipeline import _load_presets_text
    from core.stage.dream_state import has_active_group_dream_for_owner

    if not enabled():
        raise DreamSessionError(409, "dream_branch_disabled")
    if not isinstance(spec, dict) or type(spec.get("turn")) is not int or spec["turn"] <= 0:
        raise DreamSessionError(422, "dream_branch_turn_invalid")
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
                if len(rows) == turn * 2:
                    break
        frame = next((f for f in _prefix(rows, uid, char_id, source, through=turn)
                      if f["turn"] == turn), None)
        if not frame:
            raise DreamSessionError(409, "dream_branch_unavailable")
        settings = load(uid, char_id=char_id)
        presets = settings.get("jailbreak_presets") or [settings.get("jailbreak_preset", "default")]
        if frame["assets"] != _asset_id(character, frame["world"], settings, _load_presets_text(presets)[0]):
            raise DreamSessionError(409, "dream_branch_assets_changed")
        local = dream_state.get_local_state(frame["local"])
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
    origin = {"dream_id": source, "turn": turn}
    copied = [dream_state.apply_dream_artifact_sentinel({
        "dream_id": did, "role": row["role"], "content": row["content"], "ts": row.get("ts"),
        "branch_from": origin,
    }) for row in rows]
    if not safe_write_text(path, "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in copied)):
        raise DreamSessionError(503, "dream_log_write_failed")
    try:
        version = state.get("state_version", 0)
        state = dream_state.clear_local_state(state)
        state.update(local, status="DREAM_ACTIVE", char_id=char_id, dream_id=did, dream_epoch=uuid.uuid4().hex,
                     dream_mode="sandbox", dream_started_at=time.time(), context_snapshot={},
                     frozen_world=frame["world"], lucid_mode=frame["lucid"], branch_from=origin,
                     flow_entries=[])
        if not dream_state.write_state_if_version(uid, state, expected_version=version):
            raise DreamSessionError(409, "dream_session_changed")
    except Exception:
        path.unlink(missing_ok=True)
        raise
    from core.dream.dream_hud import delete_hud_state
    delete_hud_state(uid)
    from core.dream import scene_cards
    return {"ok": True, "dream_id": did, "dream_mode": "sandbox", "branch_from": origin,
            **({"scene_card": scene_cards.card(state)} if state.get("scene_ui") else {})}
