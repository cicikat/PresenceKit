from __future__ import annotations
from typing import Any
from core.prompt_language import text as _pt
from core.dream.dream_prompt_scene import _format_relation
_HIDDEN_STATE_TRIGGER_TAGS: frozenset[str] = frozenset({"body_intimate", "physical_closeness"})
def _collect_scene_tags(
    local_state: dict[str, Any],
    context_snapshot: dict[str, Any],
) -> frozenset[str]:
    """Collect scene/lore tags from available sources. Fail-closed → empty set."""
    tags: set[str] = set()
    try:
        scene = local_state.get("scene_state")
        if isinstance(scene, str) and scene.strip():
            tags.add(scene.strip().lower())
        for anchor in (local_state.get("symbolic_anchors") or []):
            if isinstance(anchor, str) and anchor.strip():
                tags.add(anchor.strip().lower())
        for t in (context_snapshot.get("scene_tags") or []):
            if isinstance(t, str) and t.strip():
                tags.add(t.strip().lower())
    except Exception:
        pass
    return frozenset(tags)


def _should_inject_hidden_state_snapshot(
    local_state: dict[str, Any],
    context_snapshot: dict[str, Any],
) -> bool:
    """Return True iff a trigger tag is present in current scene sources.

    Fail-closed: any exception → False (no injection).
    """
    try:
        return bool(_collect_scene_tags(local_state, context_snapshot) & _HIDDEN_STATE_TRIGGER_TAGS)
    except Exception:
        return False


def _format_hidden_state_snapshot(snapshot_data: dict[str, Any]) -> str:
    """Render a hidden-state bucket snapshot as a compact labeled block.

    Contract:
      - No float values are ever emitted.
      - No uid, timestamps, baselines, weights, or update_source fields.
      - Returns '' on any error or malformed input (fail-closed).
      - memory_cues line is omitted when the list is empty.
    """
    try:
        if not isinstance(snapshot_data, dict) or not snapshot_data:
            return ""
        lines: list[str] = ["[user_hidden_state_snapshot]"]
        for key in ("sensitivity", "touch_appetite", "embodied_ease"):
            val = snapshot_data.get(key)
            if not isinstance(val, str) or not val:
                return ""  # malformed — never inject partial data
            if val == "unknown":
                continue  # S5b：置信度不足，不渲染该行
            lines.append(f"{key}: {val}")
        cues = snapshot_data.get("memory_cues")
        if isinstance(cues, list) and cues:
            cue_strs = [str(c) for c in cues if c and str(c).strip()]
            if cue_strs:
                lines.append(f"memory_cues: {', '.join(cue_strs)}")
        return "\n".join(lines)
    except Exception:
        return ""


def _format_snapshot(snapshot: dict[str, Any], *, dream_turn: int = 0, reality_context_full_turns: int = 3) -> str:
    parts: list[str] = []
    if dream_turn < reality_context_full_turns:
        if r := snapshot.get("recent_reality_context"):
            parts.append((_pt('最近现实对话摘要：\n') + f'{r}'))
    else:
        if gist := snapshot.get("recent_reality_gist"):
            parts.append((_pt('（你记得入梦前你们在') + f'{gist}' + '）'))
    if p := snapshot.get("profile_impression"):
        parts.append((_pt('她的印象：') + f'{p}'))
    if e := snapshot.get("episodic_summary"):
        parts.append((_pt('记忆片段：\n') + f'{e}'))
    if m := snapshot.get("mid_term_context"):
        parts.append((_pt('近期互动背景：\n') + f'{m}'))
    if rel := snapshot.get("relationship_state"):
        rel_str = _format_relation(rel)
        if rel_str:
            parts.append((_pt('关系状态：') + f'{rel_str}'))
    if reason := snapshot.get("entry_reason"):
        parts.append((_pt('入梦原因：') + f'{reason}'))
    return "\n\n".join(parts)
