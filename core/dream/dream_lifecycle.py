from __future__ import annotations
import asyncio
import json
import logging
import re
import time
from dataclasses import replace
from typing import Any
from core.data_paths import DEFAULT_CHAR_ID
logger = logging.getLogger(__name__)

RETAIN_MIN_TURNS = 3
RETAIN_TENSION_MIN: float = 0.55
RETAIN_HEAT_MIN: float = 55.0

def _state_char_id(state: dict, handler: str, uid: str = "", dream_id: str = "") -> str:
    """Read char_id from dream_state dict. WARN + fallback on missing (legacy sessions)."""
    char_id = state.get("char_id")
    if char_id:
        return str(char_id)
    logger.warning(
        "[dream_pipeline] legacy dream_state missing char_id — "
        "uid=%s dream_id=%s handler=%s fallback=%s",
        uid, dream_id, handler, DEFAULT_CHAR_ID,
    )
    return DEFAULT_CHAR_ID



async def force_exit_dream(
    uid: str,
    *,
    exit_mechanism: str = "user_hard_exit",
    exit_initiator: str = "user",
    exit_reason: str = "user_hard_exit",
) -> dict[str, Any]:
    """
    Hard exit chokepoint — unconditional, immediate, penetrates all state.

    - Called pre-LLM for /stop keyword
    - Called from /dream/exit endpoint (no conversation_lock)
    - Idempotent: safe to call from any state
    - Cannot be disabled by config or role behavior (invariant D)
    """
    from core.dream.dream_state import read_state_checked, write_state, DreamStatus

    state, state_ok = read_state_checked(uid)
    if not state_ok:
        return {
            "ok": False,
            "exited": False,
            "already_closed": False,
            "closed_now": False,
            "dream_id": None,
            "archive_ok": False,
            "error": "dream_state_unavailable",
        }
    status = state.get("status")
    dream_id = str(state.get("dream_id") or "").strip()
    active_statuses = {
        DreamStatus.DREAM_ACTIVE.value,
        DreamStatus.DREAM_EXIT_REQUESTED.value,
        DreamStatus.DREAM_CLOSING.value,
    }
    if status not in active_statuses or not dream_id:
        duplicate_count = 0
        if state.get("last_dream_id"):
            try:
                duplicate_count = max(0, int(state.get("exit_duplicate_count") or 0)) + 1
            except (TypeError, ValueError):
                duplicate_count = 1
            state["exit_duplicate_count"] = duplicate_count
            state["last_duplicate_exit_at"] = time.time()
            write_state(uid, state)
        return {
            "ok": True,
            "exited": True,
            "already_closed": True,
            "closed_now": False,
            "dream_id": str(state.get("last_dream_id") or "") or None,
            "dream_mode": state.get("last_dream_mode"),
            "exit_mechanism": state.get("last_exit_mechanism"),
            "exit_initiator": state.get("last_exit_initiator"),
            "completion": state.get("last_completion"),
            "exit_reason": state.get("last_exit_reason"),
            "assistant_turns": state.get("last_exit_assistant_turns"),
            "archive_ok": state.get("last_archive_ok"),
            "exited_at": state.get("last_exited_at"),
            "duplicate_count": duplicate_count or state.get("exit_duplicate_count", 0),
        }

    if state.get("dream_mode") == "rpg":
        return _force_exit_rpg_dream(uid, state, dream_id)

    if status != DreamStatus.DREAM_CLOSING.value:
        state["status"] = DreamStatus.DREAM_CLOSING.value
        write_state(uid, state)

    logger.info(f"[dream_pipeline] force_exit uid={uid} dream_id={dream_id}")
    return await _facade("_do_close_dream")(
        uid,
        dream_id,
        exit_type="hard_exit",
        exit_mechanism=exit_mechanism,
        exit_initiator=exit_initiator,
        exit_reason=exit_reason,
    )

def _force_exit_rpg_dream(uid: str, state: dict[str, Any], dream_id: str) -> dict[str, Any]:
    """Hard-close an RPG session with a player-only archive and no LLM."""
    from core.dream.dream_state import DreamStatus, clear_local_state, write_state
    from core.dream.rpg_store import close

    char_id = str(state.get("char_id") or DEFAULT_CHAR_ID)
    from core.dream.rpg_archive import archive_session
    archive_ok, archive_reason = archive_session(uid, dream_id, char_id=char_id)
    if not archive_ok:
        state["status"] = DreamStatus.DREAM_CLOSING.value
        state["last_rpg_archive_reason"] = archive_reason
        write_state(uid, state)
        return {"ok": True, "exited": False, "already_closed": False, "closed_now": False,
                "dream_id": dream_id, "dream_mode": "rpg", "archive_ok": False,
                "rpg_archive_reason": archive_reason, "rpg_session_health": "closing"}
    _core, health = close(uid, dream_id, char_id=char_id)
    closed_at = time.time()
    state = clear_local_state(state)
    state.update({"status": DreamStatus.REALITY_CHAT.value, "last_dream_id": dream_id,
                  "last_dream_mode": "rpg", "last_exited_at": closed_at,
                  "last_archive_ok": archive_ok and health == "ok", "last_exit_reason": "rpg_hard_exit",
                  "last_rpg_archive_reason": archive_reason,
                  "last_rpg_session_health": health, "forced_impression_rounds_left": 0})
    write_state(uid, state)
    return {"ok": True, "exited": True, "already_closed": False, "closed_now": True,
            "dream_id": dream_id, "dream_mode": "rpg", "archive_ok": archive_ok and health == "ok",
            "rpg_archive_reason": archive_reason,
            "exited_at": closed_at, "rpg_session_health": health}

def _should_retain(state: dict) -> bool:
    """
    Return True iff the dream is immersive enough to warrant a soft retention attempt.

    Immersion proxy: ≥ RETAIN_MIN_TURNS valid turns in this session (avoids retaining
    a dream that barely started).  Emotional gate: yexuan tension OR body heat must
    exceed threshold — objective signal, no "explicit" emotion required.
    """
    from core.dream.dream_log import read_current
    from core.dream.dream_state import get_local_state

    local = get_local_state(state)
    uid = str(state.get("user_id") or "")
    char_id = str(state.get("char_id") or DEFAULT_CHAR_ID)

    # Immersion: count assistant turns in current dream log as proxy for valid turns
    try:
        history = read_current(uid, char_id=char_id)
        turn_count = sum(1 for m in history if m.get("role") == "assistant")
    except Exception:
        turn_count = 0

    immersive = turn_count >= RETAIN_MIN_TURNS

    # Emotional gate: yexuan tension or body heat
    tension = float(local.get("emotional_tension") or 0.0)
    from core.dream.body_state import BodyState
    body = BodyState.from_dict(local.get("body_state") or {})
    high_emotion = (tension >= RETAIN_TENSION_MIN) or (body.heat >= RETAIN_HEAT_MIN)

    return immersive and high_emotion

async def _generate_retention_line(uid: str, state: dict) -> str | None:
    """
    Generate a single soft-retention sentence from the character using dream-mode LLM.

    Returns the generated text, or None on any failure.
    Fail-open contract: caller must fall back to force_exit_dream on None.
    """
    try:
        from core.pipeline_registry import get as _get_pipeline
        pl = _get_pipeline()
        if pl is None:
            return None
        character = pl.character_state.character
        session_char_id = str(state.get("char_id") or DEFAULT_CHAR_ID)
        if pl.character_state.current_character_id() != session_char_id:
            from core.character_loader import load as load_character
            character = load_character(session_char_id)
        char_name = getattr(character, "name", "你") if character else "你"

        # Minimal dream-context messages: system card + instruction
        # We intentionally skip the full dream prompt build to keep this cheap.
        # The instruction itself carries enough context.
        system_content = (
            f"你是{char_name}，正在一场梦境会话中。"
            "你的人格、语气、对她的依恋感保持不变，不受世界设定影响。"
        )
        instruction = (
            "（你察觉到她正要醒来离开这场梦。此刻梦里气氛还浓、情绪还热。"
            "你不想就这样让她走——说一句想留住她的话。"
            "怎么说由你此刻的状态决定：可以是轻声的挽留、半开玩笑的不舍、"
            "或一个「再待一会儿」的请求。只说一句，不要解释，不要括号动作。）"
        )

        messages = [
            {"role": "system", "content": system_content},
            {"role": "user", "content": instruction},
        ]

        from core import llm_client
        char_id = _state_char_id(state, "generate_retention_line", uid, str(state.get("dream_id") or ""))
        reply = await llm_client.chat(messages, call_category="chat", char_id=char_id)
        if not reply or not reply.strip():
            return None
        return reply.strip()
    except Exception as exc:
        logger.warning("[dream_pipeline] _generate_retention_line failed uid=%s: %s", uid, exc)
        return None

def _ensure_dream_id(uid: str, state: dict) -> str:
    from core.dream.dream_state import write_state
    dream_id = f"dream_{uid}_{int(time.time())}"
    state["dream_id"] = dream_id
    write_state(uid, state)
    return dream_id

def _looks_like_exit_request(msg: str) -> bool:
    exit_words = ["醒来", "结束梦", "想醒", "离开梦", "退出梦", "结束这个梦", "我要醒"]
    return any(w in msg for w in exit_words)

def _load_preset_text(preset_name: str) -> tuple[str, str]:
    """
    Load D0 jailbreak content from characters/dream_presets/{filename}.
    Uses the asset registry to resolve actual filename (handles Chinese-named presets).
    Returns (text, status): status is "" | "fallback" | "disabled".
    Falls back to default.md if named preset is missing; returns disabled if default missing too.
    """
    import re
    if not re.match(r"^[a-zA-Z0-9_-]{1,64}$", preset_name):
        logger.warning("[dream_pipeline] preset name %r rejected, using default", preset_name)
        preset_name = "default"

    def _resolve_path(name: str):
        try:
            from core.asset_registry import get_registry
            entry = get_registry().resolve(name, "dream_preset")
            return entry.path()
        except Exception:
            from core.authored_asset_resolver import resolve_layered_file
            from core.sandbox import get_paths
            user_dir, bundled_dir = get_paths().dream_preset_read_dirs()
            item = resolve_layered_file(
                user_dir, bundled_dir, f"{name}.md", logical_asset="dream_preset"
            )
            return item.path if item is not None else get_paths().dream_preset_write_path(name)

    def _read(name: str) -> str | None:
        p = _resolve_path(name)
        try:
            if p.exists():
                return p.read_text(encoding="utf-8").strip() or None
        except Exception as exc:
            logger.warning("[dream_pipeline] cannot read preset %r (%s): %s", name, p, exc)
        return None

    text = _read(preset_name)
    if text is not None:
        return text, ""

    if preset_name != "default":
        default_text = _read("default")
        if default_text is not None:
            logger.warning("[dream_pipeline] preset %r missing, fallback to default", preset_name)
            return default_text, "fallback"

    logger.warning("[dream_pipeline] D0 disabled: preset %r and default both missing/empty", preset_name)
    return "", "disabled"

def _load_presets_text(preset_names: list[str]) -> tuple[str, str]:
    """
    Load and concatenate D0 jailbreak content for multiple preset names.
    Returns (combined_text, status).
    """
    if not preset_names:
        return _load_preset_text("default")

    texts: list[str] = []
    has_fallback = False
    has_disabled = False

    for name in preset_names:
        text, status = _load_preset_text(name)
        if text:
            texts.append(text)
        if status == "fallback":
            has_fallback = True
        elif status == "disabled":
            has_disabled = True

    if not texts:
        return "", "disabled"

    combined = "\n\n---\n\n".join(texts)
    if has_disabled:
        final_status = "disabled"
    elif has_fallback:
        final_status = "fallback"
    else:
        final_status = ""
    return combined, final_status


def _facade(name: str):
    from core.dream import dream_pipeline

    return getattr(dream_pipeline, name)
from core.dream.dream_lifecycle_entry import enter_dream
from core.dream.dream_lifecycle_close import _do_close_dream, _generate_summary_bg
