from __future__ import annotations

from core.autonomy.models import Disposition
from core.proactive.ledger import can_send, continuity_status
from core.proactive.dnd import is_dnd
from core.autonomy.runtime_ports import runtime_ports


def schema() -> dict:
    return {"type": "function", "function": {"name": "talk_owner", "description": "Only use for one deliberate concise user-visible proactive message. The text must be grounded in the opportunity, current system facts, recent conversation, or a system-executed memory result. Candidate evidence is not dialogue; without a reliable memory anchor do not claim to remember, quote, or refer to what the owner said before. Tool completion alone is not a reason to speak.", "parameters": {"type": "object", "properties": {"text": {"type": "string", "maxLength": 600}, "reason": {"type": "string", "maxLength": 120, "description": "Short reason naming the grounded fact strength: current observation, recent history, anchored memory, or deliberate no-memory choice."}}, "required": ["text", "reason"]}}}


def confirm_schema() -> dict:
    return {"type": "function", "function": {"name": "confirm_talk", "description": "One-time decision after a soft timing block. cancel ends the talk attempt; send_anyway sends once after hard-policy recheck.", "parameters": {"type": "object", "properties": {"action": {"type": "string", "enum": ["cancel", "send_anyway"]}, "revised_text": {"type": "string", "maxLength": 600}}, "required": ["action"]}}}


def check(uid: str, *, allow_soft: bool = True, call_char_id: str | None = None) -> tuple[str, str]:
    """``call_char_id`` set => camera job in a live call: the per-call cap and gap
    replace the global gap/daily check (hard rules and ledger accounting stay)."""
    continuity = continuity_status(uid)
    if continuity["consecutive_unanswered_talks"] >= 2:
        return "hard", Disposition.SUPPRESSED_UNANSWERED_CAP.value
    from core.character_loader import is_proactive_disabled
    if is_proactive_disabled(): return "hard", Disposition.SUPPRESSED_PROACTIVE_OFF.value
    if is_dnd(uid): return "hard", Disposition.SUPPRESSED_DND.value
    from core.dream.dream_state import DreamGuardStatus, get_reality_guard_status
    try: guard = get_reality_guard_status(uid)
    except Exception: return "hard", Disposition.BLOCKED_DREAM_UNCERTAIN.value
    if guard == DreamGuardStatus.BLOCK_UNCERTAIN: return "hard", Disposition.BLOCKED_DREAM_UNCERTAIN.value
    if guard != DreamGuardStatus.ALLOW: return "hard", Disposition.BLOCKED_DREAM.value
    if call_char_id is not None:
        from core.video_call_presence import talk_check
        mode, why = talk_check(uid, call_char_id)
        if mode == "allow":
            return "allow", "ok"
        return ("soft" if mode == "soft" and allow_soft else "hard"), why
    allowed, why = can_send("autonomy", priority="normal", uid=uid)
    if not allowed:
        if why == "daily_budget_exceeded": return "hard", Disposition.SUPPRESSED_DAILY_BUDGET.value
        return ("soft" if allow_soft else "hard"), why
    return "allow", "ok"


async def send(
    uid: str,
    char_id: str,
    text: str,
    *,
    source: str,
    run_id: str,
    correlation_id: str = "",
    bypass_soft_once: bool = False,
    call_scoped: bool = False,
    source_guard=None,
) -> tuple[bool, str]:
    text = str(text or "").strip()
    if not text or len(text) > 600:
        return False, "empty_text"
    from core.control_markers import strip_control_markers
    from core.response_processor import strip_render_tags
    from core.reality_output_scrubber import scrub_reality_output_text
    text = (scrub_reality_output_text(strip_render_tags(strip_control_markers(text))) or "").strip()
    if not text:
        return False, "empty_text"
    from core.tool_grounding import detect_tool_meta_leak
    if detect_tool_meta_leak(text):
        from core.runtime_signal_observability import record as _record_discovery
        _record_discovery(category="tool_loop_discovery", code="tool_meta_leak", status="attention")
        return False, "tool_meta_leak"
    mode, reason = check(uid, allow_soft=True, call_char_id=char_id if call_scoped else None)
    if mode == "hard" or (mode == "soft" and not bypass_soft_once):
        return False, reason
    operation = runtime_ports().delivery_operation
    if operation is None:
        return False, "delivery_not_configured"
    return await operation(
        uid,
        char_id,
        text,
        source=source,
        run_id=run_id,
        correlation_id=correlation_id,
        bypass_soft_once=bypass_soft_once,
        call_scoped=call_scoped,
        source_guard=source_guard,
        gate_check=check,
    )
