"""Narrow, fail-closed layout for the initial private desktop native tool loop.

This runs after prompt pruning, trust isolation and tool exposure. It neither
fetches data nor adds, drops or sorts schemas. Follow-up tool messages append
to the resulting conversation, never undergo a second reordering pass.
"""
from core.input_provenance import current
from core.owner_chat.models import PromptLayoutRoute


def authenticated_desktop_layout_options():
    # Called after token/session validation on a desktop-specific HTTP route
    # (on shared upload, only for a server-authenticated desktop profile).
    from core.config_loader import get_config
    cfg = get_config().get("tool_loop") or {}
    opts = cfg.get("prompt_orchestration")
    if cfg.get("stable_owner_prompt_prefix") is True or (isinstance(opts, dict) and opts.get("enabled") is True):
        return {"prompt_layout_route": PromptLayoutRoute.AUTHENTICATED_DESKTOP}
    return {}


def enabled_for_turn(turn, context):
    from core.config_loader import get_config
    cfg = get_config()
    return bool((cfg.get("tool_loop") or {}).get("stable_owner_prompt_prefix") is True
                and _admitted(turn, context, cfg))


def layout_options(turn, context):
    """A verified transport marker is independent of the cache optimization."""
    from core.config_loader import get_config
    cfg = get_config()
    if not _admitted(turn, context, cfg):
        return {}
    loop = cfg.get("tool_loop") or {}
    result = {"stable_owner_prompt_prefix": True} if loop.get("stable_owner_prompt_prefix") is True else {}
    opts = loop.get("prompt_orchestration")
    if isinstance(opts, dict) and opts.get("enabled") is True:
        result["authenticated_owner_desktop"] = True
    return result


def _admitted(turn, context, cfg):
    ingress = current()
    # A missing provenance in the legacy HTTP path stays "unknown" in the
    # prompt. Only the private enum from the admitted HTTP route makes that
    # case eligible; neither channel text nor a client-supplied flag suffices.
    admitted = ((ingress is not None and ingress.channel == "desktop" and ingress.source == "owner_channel")
                or (ingress is None and getattr(turn, "prompt_layout_route", None)
                    is PromptLayoutRoute.AUTHENTICATED_DESKTOP))
    return bool(
        admitted
        and turn.provenance_channel == turn.live_origin_channel == "desktop"
        and turn.user_id == str((cfg.get("scheduler") or {}).get("owner_id", "owner"))
        and turn.turn_source == "user_chat" and not turn.provenance_source
        and not turn.prompt_context_note and not context.get("stage_presence")
        and not context.get("stage_transcript") and not context.get("stage_transcript_private")
    )


_LOOP_HEADERS = frozenset({
    "11.6_tool_discovery", "11.3_image_references", "11.4_tool_audit_grounding",
    "11.4_self_management", "11.4_self_action_grounding",
})


def _style_span(rest):
    """Move only a complete, contiguous authored example block across known data."""
    from core.prompt_sections import SECTIONS
    from core.prompt_persona import _pt
    idx = [i for i, m in enumerate(rest) if m.get("_layer") == "7_mes_example_item"]
    if not idx or len(idx) < 3 or idx != list(range(idx[0], idx[-1] + 1)):
        return None
    block = rest[idx[0]:idx[-1] + 1]
    if (block[0]["role"] != "system" or block[-1]["role"] != "system"
            or not isinstance(block[0].get("content"), str)
            or not block[0]["content"].startswith(_pt('<语气示例 note="以下仅为'))
            or block[-1].get("content") != _pt("</语气示例>")
            or any(m.get("role") not in {"user", "assistant"} for m in block[1:-1])):
        return None
    crossable = set().union(*(layers for _, _, layers in SECTIONS))
    crossable.update({"6i_self_agent_md", "6b_reality_timeline", "affective_state",
                      "1.6_speaker_boundary", "3_relation"})
    if any(m.get("_layer") not in crossable for m in rest[:idx[0]]):
        return None  # Unknown control, history or section boundary: never cross it.
    return idx[0], idx[-1] + 1


def arrange_private_prefix(messages):
    """Copy only the verified server boundary split; preserve all other objects."""
    from core.prompt_persona import input_source_declaration
    ingress = current()
    if (not messages or messages[-1].get("role") != "user"
            or messages[-1].get("_layer") != "12_user_message"):
        return messages
    end = len(messages) - 1
    i = 0
    while i < end and messages[i].get("_layer") in _LOOP_HEADERS and messages[i].get("role") == "system":
        i += 1
    headers = messages[:i]
    start = i
    if i < end and messages[i].get("_layer") == "0_jailbreak" and messages[i].get("role") == "system":
        i += 1
    if (i + 1 >= end or messages[i].get("_layer") != "1.5_fact_boundary"
            or messages[i].get("role") != "system" or messages[i+1].get("role") != "system"
            or messages[i+1].get("_layer") != "1_system_prompt"):
        return messages  # e.g. prepended monologue or unknown caller instructions
    boundary = messages[i]
    tail = input_source_declaration(ingress.source if ingress is not None else "unknown")
    content = boundary.get("content")
    if not isinstance(content, str) or not tail or not content.endswith(tail) or len(content) <= len(tail):
        return messages
    base = content[:-len(tail)]
    static = [*messages[start:i], {**boundary, "content": base, "_estimated_tokens": round(len(base)/1.7, 1)},
              messages[i+1]]
    i += 2
    for layer in ("2_char_desc", "2_jailbreak"):
        if i < end and messages[i].get("_layer") == layer and messages[i].get("role") == "system":
            static.append(messages[i])
            i += 1
    rest = messages[i:]
    span = _style_span(rest)
    if span:
        lo, hi = span
        static.extend(rest[lo:hi])
        rest = rest[:lo] + rest[hi:]
    # Preserve original layer authority and wording on both pieces; this is a
    # split of one trusted instruction, not a promotion of reference data.
    source = {**boundary, "content": tail, "_estimated_tokens": round(len(tail)/1.7, 1)}
    return static + [source] + headers + rest
