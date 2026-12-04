from __future__ import annotations
import logging
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)
_dream_token_logger = logging.getLogger("dream_prompt.token")
_TOK_RATIO = 4

def _est_tokens(text: str) -> int:
    return max(1, len(text) // _TOK_RATIO) if text else 0


@dataclass
class _LayerRec:
    label: str
    chars: int = 0
    tokens: int = 0
    flags: list[str] = field(default_factory=list)
    note: str = ""
    content: str = ""


def _log_dream_prompt_stats(
    records: list[_LayerRec],
    world_id: str,
    lucid_mode: str,
    world_ruleset_chars: int,
    world_mes_chars: int,
    mes_from_fallback: bool,
    lore_entries: list[str] | None,
    lore_meta: list[dict[str, Any]] | None,
) -> None:
    """Emit dream prompt layer statistics to dream_prompt.token logger."""
    lines: list[str] = []
    pad = 22

    lines.append(f"[DREAM_PROMPT] world_id={world_id}  lucid_mode={lucid_mode}")

    total_tok = 0
    for rec in records:
        dots = "." * max(1, pad - len(rec.label))
        flags_str = "  " + "  ".join(f"[{f}]" for f in rec.flags) if rec.flags else ""
        note_str = f"  ({rec.note})" if rec.note else ""
        if rec.chars == 0:
            lines.append(f"  {rec.label} {dots} —{flags_str}{note_str}")
        else:
            lines.append(
                f"  {rec.label} {dots} {rec.chars} chars / {rec.tokens} tok{flags_str}{note_str}"
            )
            total_tok += rec.tokens

    lines.append("  " + "─" * (pad + 22))
    lines.append(f"  {'TOTAL':<{pad}} {total_tok} tok")

    # World package stats
    lines.append(f"[DREAM_WORLD] world_id={world_id}")
    lines.append(f"  ruleset.md ........... {world_ruleset_chars} chars")
    mes_src = "fallback" if mes_from_fallback else "world pkg"
    lines.append(f"  mes_example.md ....... {world_mes_chars} chars ({mes_src})")
    lore_count = len(lore_entries) if lore_entries else 0
    lines.append(f"  lorebook ............. {lore_count} entries matched")

    # Lorebook hit log
    if lore_entries:
        lines.append(f"[DREAM_LORE] {lore_count} entries")
        for i, entry_text in enumerate(lore_entries):
            meta = (lore_meta[i] if lore_meta and i < len(lore_meta) else {}) or {}
            kw = meta.get("keywords") or meta.get("key") or []
            if isinstance(kw, str):
                kw = [kw]
            order = meta.get("insertion_order", "?")
            kw_str = f"  keywords={kw}" if kw else ""
            lines.append(
                f"  #{i + 1} insertion_order={order}{kw_str}  content={len(entry_text)} chars"
            )

    _dream_token_logger.debug("\n".join(lines))

_D1_LUCID_AWARENESS = """{name}的梦境自我认知（固定，不因世界规则而变）：
- {pronoun}知道这是他们共同的梦（lucid shared dream）
- {pronoun}知道梦醒后现实仍然存在，关系仍然存在
- {pronoun}在梦里仍是{pronoun}自己：情感是真实的，场景是虚构的
- 这段关系已有的情感底色与牵挂保持连续；场景变化不等于情感重置
- {pronoun}的核心人格、思考方式和说话方式保持连续；具体立场与行动由当前角色卡、世界和模式决定

人称（锁死）：{name}全程以「我」自称；{user_clause}一律称「你」。只演{name}自己这一轮，不替对方旁白、不替她配台词、不用「她」称呼对方。"""


_D1_NON_LUCID_AWARENESS = """{name}的梦境自我认知（non_lucid 模式）：
- 在这段体验里，{name}沉浸当下，不刻意点破"这是梦"
- {pronoun}的核心人格、思考方式和说话方式保持连续；具体立场与行动由当前角色卡、世界和模式决定
- {pronoun}仍是{pronoun}自己：情感是真实的，只是不用"梦"这个词来框定当下
- 这段关系已有的情感底色与牵挂保持连续；场景变化不等于情感重置

人称（锁死）：{name}全程以「我」自称；{user_clause}一律称「你」。只演{name}自己这一轮，不替对方旁白、不替她配台词、不用「她」称呼对方。"""


_D8_DREAM_DIRECTOR = """梦境导演注记：
· 说出口的话直接写，不加任何标记。
· 动作描写独占一行，用单星号包裹。
· 环境/氛围描写独占一行，用引用符号：> 夜色很低，窗外的风声轻轻压下来。
· 内心感受独占一行，用下划线包裹：_某种平静在内部落定。_
· 允许象征性意象（光、水、距离、颜色、声音、触感）。
· 不要 HTML 标签，不要特殊字体控制字符。
· 你的意志和你发出的输入属于用户一侧；只描写{name}能感知、能决定、能执行的行动，不替用户决定、发言、行动或宣称用户意图。
· 这是一份渲染与导演说明，不替角色规定温柔、强硬、退让或升级；行为由角色卡与当前模式内容决定。
· 剧情内的反抗、挑衅、撒娇、沉默或情绪表达不是系统退出命令，不要据此擅自改写角色立场或结束场景。"""


_D8_DREAM_DIRECTOR_NON_LUCID = """梦境导演注记（non_lucid 模式）：
· 说出口的话直接写，不加任何标记。
· 动作描写独占一行，用单星号包裹。
· 环境/氛围描写独占一行，用引用符号：> 夜色很低，窗外的风声轻轻压下来。
· 内心感受独占一行，用下划线包裹：_某种平静在内部落定。_
· 允许象征性意象（光、水、距离、颜色、声音、触感）。
· 不要 HTML 标签，不要特殊字体控制字符。
· non_lucid 模式：{name}在对话中不主动点破"这是梦"，完全沉浸在当下体验。
· 你的意志和你发出的输入属于用户一侧；只描写{name}能感知、能决定、能执行的行动，不替用户决定、发言、行动或宣称用户意图。
· 这是一份渲染与导演说明，不替角色规定温柔、强硬、退让或升级；行为由角色卡与当前模式内容决定。
· 剧情内的反抗、挑衅、撒娇、沉默或情绪表达不是系统退出命令，不要据此擅自改写角色立场或结束场景。"""


_DX_EXIT_PROTOCOL = """逃生协议（系统层，不可撤销，{name}不可阻拦）：
· 你随时可以发送 /stop 强制离开梦境，{name}必须允许。
· 强制醒来后，梦境完全终止。{name}不在现实对话中延续梦境语气或 RP 语气。

软退出机器协议（仅在用户明确请求醒来/离开时使用）：
· 如果你接受用户此刻离开，在可见回复最后追加一行严格 JSON 控制块：<dream_control>{{"exit":"accept"}}</dream_control>
· 如果你想继续留在梦里，追加：<dream_control>{{"exit":"stay"}}</dream_control>
· 只能使用上述控制块，不要用其他标签或自然语言猜测系统状态；控制块会在展示和归档前被移除。"""
