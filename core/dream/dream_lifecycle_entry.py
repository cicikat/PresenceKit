from __future__ import annotations
import logging
import time
from typing import Any
from core.data_paths import DEFAULT_CHAR_ID
logger = logging.getLogger(__name__)

async def enter_dream(
    uid: str, entry_reason: str = "", *, char_id: str = DEFAULT_CHAR_ID,
    dream_mode: str = "sandbox", script_id: str | None = None,
) -> dict[str, Any]:
    """
    Transition uid into DREAM_ACTIVE.

    Builds the frozen context snapshot, assigns a dream_id,
    and writes the new state. Called by the /dream/enter endpoint.

    char_id must be passed explicitly by the production caller (admin router reads
    it from the loaded CharacterSession). The default follows the deployment's
    configured primary character for legacy/test callers.

    dream_mode: "sandbox" | "scenario" | "mirror" — frozen for session lifetime.
    script_id: required when dream_mode == "scenario"; the scenario script to load.
    """
    from core.dream.dream_state import read_state, write_state, DreamStatus, VALID_DREAM_MODES
    from core.dream.dream_context import build_snapshot

    if dream_mode not in VALID_DREAM_MODES:
        return {"ok": False, "error": f"invalid dream_mode={dream_mode!r}"}

    # Brief 100 §3 reverse mutual exclusion: a group dream (Dream Stage) owned by
    # this uid blocks solo /dream/enter, mirroring the forward check in
    # core.stage.dream_state.has_active_group_dream_for_owner() used by
    # /group/{id}/dream/enter.
    try:
        from core.stage.dream_state import has_active_group_dream_for_owner
        if has_active_group_dream_for_owner(uid):
            return {"ok": False, "error": "本群正在进行群聊梦境，无法同时开始单人梦境"}
    except Exception as exc:
        logger.error("[dream_pipeline] group dream cross-check failed uid=%s: %s", uid, exc)
        return {"ok": False, "error": "无法确认群梦状态，暂不能入梦"}

    state = read_state(uid)

    # ── Phase A: dream_mode mid-session write guard ───────────────────────────
    # Fail-loud with a specific error before the generic status barrier, so callers
    # know whether the block is "wrong mode" or "session still open".
    if dream_mode == "rpg":
        from core.dream.dream_state import read_state_checked
        state, state_ok = read_state_checked(uid)
        if not state_ok:
            return {"ok": False, "error": "dream_state_unavailable"}

    _ACTIVE_BARRIER = frozenset({
        DreamStatus.DREAM_ACTIVE.value,
        DreamStatus.DREAM_CLOSING.value,
        DreamStatus.DREAM_EXIT_REQUESTED.value,
    })
    _current_status = state.get("status")
    if _current_status in _ACTIVE_BARRIER:
        if char_id != state.get("char_id"):
            return {
                "ok": False,
                "error": "dream already active; cannot switch character mid-session",
            }
        _current_mode = state.get("dream_mode")
        if dream_mode != _current_mode:
            return {
                "ok": False,
                "error": (
                    f"dream already active with mode={_current_mode!r}; "
                    f"cannot switch to mode={dream_mode!r} mid-session"
                ),
            }
        if dream_mode == "scenario":
            _current_script = (state.get("scenario_core") or {}).get("script_id")
            if script_id and _current_script and script_id != _current_script:
                return {
                    "ok": False,
                    "error": (
                        f"scenario already active with script_id={_current_script!r}; "
                        f"cannot replace with script_id={script_id!r} mid-session"
                    ),
                }
        if dream_mode == "rpg":
            _current_script = (state.get("rpg_session") or {}).get("script_id")
            if script_id and _current_script and script_id != _current_script:
                return {
                    "ok": False,
                    "error": (
                        f"rpg already active with script_id={_current_script!r}; "
                        f"cannot replace with script_id={script_id!r} mid-session"
                    ),
                }
        return {
            "ok": False,
            "error": f"dream session still active (status={_current_status!r}); close first",
        }

    allowed = {
        DreamStatus.REALITY_CHAT.value,
        DreamStatus.DREAM_ENTRANCE_AVAILABLE.value,
        DreamStatus.REALITY_AFTERGLOW.value,
    }
    if state.get("status") not in allowed:
        return {"ok": False, "error": f"cannot enter dream from status={state.get('status')}"}

    if dream_mode == "rpg":
        if not script_id:
            return {"ok": False, "error": "dream_mode=rpg requires script_id"}
        try:
            from core.dream.scenario_loader import load_script
            from core.dream.rpg_models import RpgCore
            from core.dream.rpg_store import create
            load_script(script_id)
        except (FileNotFoundError, ValueError) as exc:
            return {"ok": False, "error": f"rpg scenario load failed: {exc}"}
        dream_id = f"dream_{uid}_{int(time.time())}"
        now = time.time()
        core = RpgCore(dream_id=dream_id, script_id=script_id, owner_uid=str(uid), char_id=char_id, created_at=now, updated_at=now)
        if not create(core):
            return {"ok": False, "error": "rpg_session_create_failed"}
        state.update({"status": DreamStatus.DREAM_ACTIVE.value, "dream_id": dream_id, "dream_started_at": now,
                      "char_id": char_id, "dream_mode": "rpg", "rpg_session": {"script_id": script_id, "status": "active"}})
        for key in ("context_snapshot", "scenario_core", "mirror_core", "frozen_world", "lucid_mode"):
            state.pop(key, None)
        if not write_state(uid, state):
            from core.dream.rpg_store import mark_uncertain
            mark_uncertain(
                uid,
                dream_id,
                char_id=char_id,
                error_code="RPG_DREAM_STATE_WRITE_FAILED",
            )
            return {"ok": False, "error": "rpg_dream_state_write_failed"}
        return {"ok": True, "dream_id": dream_id, "dream_mode": "rpg", "script_id": script_id}

    dream_id = f"dream_{uid}_{int(time.time())}"
    from core.character_name_provider import get_char_name
    char_name = get_char_name(char_id)
    snapshot = await build_snapshot(uid, entry_reason=entry_reason, char_id=char_id, char_name=char_name)

    # Freeze world_layer and lucid_mode from settings for this dream session
    from core.dream.dream_settings import load as _load_settings_enter
    _settings_enter = _load_settings_enter(uid, char_id=char_id)
    frozen_world = _settings_enter.get("world_layer", "reality_derived")
    lucid_mode_entry = _settings_enter.get("lucid_mode", "lucid_shared")
    scenario_injection_mode = _settings_enter.get("scenario_injection_mode", "strict_stage")
    if scenario_injection_mode not in {"strict_stage", "full_script"}:
        scenario_injection_mode = "strict_stage"

    # Build scenario_core if entering scenario mode
    scenario_core_dict: dict | None = None
    # Build mirror_core for mirror mode: read-only snapshot, frozen at entry
    mirror_core_dict: dict | None = None
    if dream_mode == "mirror":
        try:
            from core.dream.mirror_core import build_mirror_core as _build_mc
            _hs_snapshot = snapshot.get("user_hidden_state_snapshot", {})
            mirror_core_dict = _build_mc(_hs_snapshot).to_dict()
        except Exception as _mc_exc:
            logger.warning("[dream_pipeline] mirror_core build failed uid=%s: %s", uid, _mc_exc)
            mirror_core_dict = None

    if dream_mode == "sandbox" or dream_mode == "mirror":
        pass  # no scenario kernel for sandbox/mirror
    elif dream_mode == "scenario":
        if not script_id:
            return {"ok": False, "error": "dream_mode=scenario requires script_id"}
        try:
            from core.dream.scenario_loader import load_script
            from core.dream.scenario_core import ScenarioCore
            script = load_script(script_id)
            if scenario_injection_mode == "full_script":
                from core.dream.scenario_projection import validate_full_script_budget

                budget = validate_full_script_budget(script)
                if not budget["ok"]:
                    return {
                        "ok": False,
                        "error": "scenario full-script projection exceeds configured budget",
                        "error_code": "scenario_full_script_budget_exceeded",
                        "scenario_injection_mode": scenario_injection_mode,
                        "projection": {
                            key: budget[key]
                            for key in (
                                "stage_count", "estimated_chars", "estimated_tokens",
                                "max_stages", "max_chars", "max_tokens", "reasons",
                                "projection_version",
                            )
                        },
                    }
            scenario_core_dict = ScenarioCore.from_script(script).to_dict()
        except (FileNotFoundError, ValueError) as exc:
            return {"ok": False, "error": f"scenario load failed: {exc}"}

    state["status"] = DreamStatus.DREAM_ACTIVE.value
    state["dream_id"] = dream_id
    state["dream_started_at"] = time.time()  # GET /dream/state projection (Brief 94 §2)
    state["char_id"] = char_id   # frozen at enter; close/summary/afterglow read from here
    state["dream_mode"] = dream_mode   # frozen for session lifetime — never overwrite mid-session
    state["context_snapshot"] = snapshot
    if dream_mode == "scenario":
        state["scenario_injection_mode"] = scenario_injection_mode
    else:
        state.pop("scenario_injection_mode", None)
    state["frozen_world"] = frozen_world
    state["lucid_mode"] = lucid_mode_entry
    if scenario_core_dict is not None:
        state["scenario_core"] = scenario_core_dict
    else:
        state.pop("scenario_core", None)
    if mirror_core_dict is not None:
        state["mirror_core"] = mirror_core_dict
    else:
        state.pop("mirror_core", None)
    # Clear all volatile local fields at dream start
    state.pop("emotional_tension", None)
    state.pop("scene_state", None)
    state.pop("symbolic_anchors", None)
    state.pop("body_state", None)
    from core.dream.dream_flow import clear_flow_entries, append_status_shift
    state = clear_flow_entries(state)
    state = append_status_shift(state, "enter")
    write_state(uid, state)

    # Clear any leftover HUD smooth state from a previous interrupted dream
    from core.dream.dream_hud import delete_hud_state
    delete_hud_state(uid)

    logger.info(
        "[dream_pipeline] entered dream uid=%s dream_id=%s char_id=%s dream_mode=%s",
        uid, dream_id, char_id, dream_mode,
    )
    return {
        "ok": True,
        "dream_id": dream_id,
        "dream_mode": dream_mode,
        "scenario_injection_mode": scenario_injection_mode if dream_mode == "scenario" else None,
    }
