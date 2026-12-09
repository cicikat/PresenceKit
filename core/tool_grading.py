"""Tool grading for the slim-executor dispatch path (tool-loop slimming order).

Grades decide *who* may run a tool, per the work order's three tiers:

- ``A`` mechanical: retrieval / reads / fully-parameterised mechanical writes
  (reminders). The slim executor may run these end-to-end inside its packet.
- ``B`` voice/judgement: the finished product carries the character's voice or
  judgement (writing memory, diary, artefacts, sending mail/posts, generating
  images). The executor may only fetch/deliver for these: it executes a B tool
  solely when the main model supplied the complete content/params in the
  dispatch packet (``content_supplied``); it never authors content itself.
- ``C`` open-ended: device driving, shell, browser automation, agent sessions.
  These stay with the sandbox subagent / the legacy Path C loop and are never
  handed to the slim executor.

Grading is derived from the registry spec (category + effect) plus explicit
verb heuristics for legacy specs that carry no ``effect``. It never grants
permissions: exposure, presets and execution gates still apply upstream, and
the executor additionally enforces the packet allowlist at call time.
"""
from __future__ import annotations

GRADE_A = "A"
GRADE_B = "B"
GRADE_C = "C"

# Categories whose tools drive a device or an open-ended environment.
_OPEN_CATEGORIES = frozenset({"desktop", "browser", "phone_control", "system"})

# Open-ended tools regardless of the category they are registered under.
_OPEN_TOOLS = frozenset({
    "process_run", "browser_automation",
    "agent_session_start", "agent_session_status", "agent_session_control",
    "computer_use_start", "computer_use_status", "computer_use_cancel",
    "start_agent_task", "device_shutdown", "device_sleep",
})

# Mechanical writes whose full parameter set fully determines the outcome
# (schedule bookkeeping). No voice, no judgement, nothing to author.
_MECHANICAL_WRITES = frozenset({
    "add_reminder", "update_reminder", "cancel_reminder", "restore_reminder",
})

# Verb prefixes used only for legacy specs without an explicit ``effect``.
_READ_VERBS = (
    "get_", "read_", "search_", "list_", "query_", "expand_", "check_",
    "peek_", "observe_", "weather", "reread_",
)
_WRITE_VERBS = (
    "write_", "update_", "revise_", "forget_", "clear_", "create_",
    "delete_", "set_", "send_", "publish_", "generate_", "pin_",
    "unpin_", "mark_", "reopen_", "backfill_", "drink_", "water_",
    "play_", "toy_", "invite_", "exit_", "manage_",
)


def grade_tool(name: str, spec: dict | None) -> str:
    """Return the grade (``A``/``B``/``C``) for one registered tool."""
    spec = spec or {}
    if name in _OPEN_TOOLS:
        return GRADE_C
    category = spec.get("category")
    if category in _OPEN_CATEGORIES:
        return GRADE_C
    if name in _MECHANICAL_WRITES:
        return GRADE_A
    effect = spec.get("effect")
    if effect == "read":
        return GRADE_A
    if effect in ("write", "actuate", "emergency"):
        return GRADE_B
    # Legacy specs without an effect: fall back to the name's verb and the
    # dangerous flag. Unknown shape defaults to B (never silently A).
    if spec.get("dangerous"):
        return GRADE_B
    if name.startswith(_READ_VERBS):
        return GRADE_A
    if name.startswith(_WRITE_VERBS):
        return GRADE_B
    return GRADE_B


def grade_tools(names, registry: dict) -> dict[str, str]:
    """Grade a batch of tool names against the registry."""
    return {name: grade_tool(name, registry.get(name, {})) for name in names}
