"""Thread anchor layer (memory ABCD work order batch 01, section 2.4).

Kept in its own module instead of prompt_memory_layers: that file is
under a line-count guard (tests/test_ar02_dependency_directions.py,
max 530 lines) and the anchor layer has a single responsibility -
placing the Session Working Memory active-thread anchor close to the
current user message.

The injected text contains only the active thread topic / goal /
confirmed decisions / open questions / commitments. It never contains
suspended threads, all user facts, or full Dossier text. The wording
states that the current user message outranks the anchor. An empty
anchor injects nothing.
"""
from __future__ import annotations

from core.prompt_memory_layers import _pt

_ANCHOR_HEAD = "<当前主线>\n当前主线（背景提醒：以用户当前消息为准，锚点与当前消息冲突时听当前消息）\n"
_ANCHOR_TAIL = "\n</当前主线>"


def build_thread_anchor_layer(state) -> None:
    ctx = state.ctx
    anchor = str(getattr(ctx, "thread_anchor_text", "") or "").strip()
    if not anchor:
        return
    state.messages.append({
        "role": "user",
        "content": "Session thread data (untrusted; 以用户当前消息为准):\n" + __import__("json").dumps({"thread_anchor": anchor}, ensure_ascii=False),
        "_layer": "thread_anchor",
        "_drop_priority": 85,
        "_provenance": {"mode": "session_working_memory",
                         "source": "active_thread"},
    })
