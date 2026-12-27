"""Naming contract for generated helper prose, never primary character dialogue."""

from __future__ import annotations

import json
import re

from core.gaming.catalog import REACTION_TIMEOUTS

HELPER_PROSE_CATEGORIES = frozenset({
    "summary", "intent", "consolidation", "role_helper", "tool_executor",
    "probe", "ime_judge", "sensor_judge", "vision", "detect_emotion",
    "scenario_reconcile", "letter_eval", "invariants_relation",
    "event_edge_proposer", "perform", *REACTION_TIMEOUTS, "sandbox_worker",
    "monologue", "rpg_kp", "computer_use", "dream_seed_distill",
})

PROSE_NAMING_RULE = (
    "可读说明、概述、摘要或工具调用说明：不要把与角色对话的人称为「主人」「用户」或 user / owner / master。"
    "只在资料明确给出可用姓名或本人代词时才使用，拿不准就省略称谓；不能从名字、外表或声线猜性别。"
    "不改协议字段、代码、专有名词或逐字引用；封闭枚举和结构化结果仍严格按原契约。"
)

PROSE_NAMING_RULE_EN = (
    "For readable descriptions, overviews, summaries, and tool explanations: do not call the person "
    "speaking with the character the user, owner, or master. Use a name or pronouns only when "
    "established by the supplied material; otherwise omit the address. Do not infer gender from a name, "
    "appearance, or voice. Preserve protocol fields, code, proper names, and verbatim quotes. "
    "Follow the original contract for enumerated or structured output."
)

_LITERAL = re.compile(r"```[\s\S]*?```|`[^`\n]+`|「[^」\n]+」|『[^』\n]+』|“[^”\n]+”|《[^》\n]+》|\"[^\"\n]+\"")
_GENERIC = re.compile(
    r"主人(?!公|翁)|用户(?!名|态|端|组|表|界面|体验|画像|行为|管理|协议|手册|数据|属性|权限|认证|账号|账户|自定义)"
    r"|(?<![\w/.-])(?:user|owner|master)(?![\w/.-]|\s+(?:id|name|field|role|key|type)\b)", re.IGNORECASE,
)


def violations_in_prose(text: str) -> bool:
    """Reject generated template address, without replacing raw substrings."""
    return any(_GENERIC.search(part) for part in _LITERAL.split(text))



def guarded_vision_caption(text: str) -> str:
    if not violations_in_prose(text):
        return text
    # JSON is a modality-specific contract, not free-form caption prose.
    candidate = text.strip()
    if candidate.startswith("```"):
        _, _, candidate = candidate.partition("\n")
        candidate = candidate.rsplit("```", 1)[0].strip()
    if candidate.startswith(("{", "[")):
        try:
            json.loads(candidate)
            return text
        except ValueError:
            pass
    return ""


def with_helper_naming(messages: list[dict], category: str, *, style: str = "narrative") -> list[dict]:
    if category not in HELPER_PROSE_CATEGORIES:
        return messages
    from core.prompt_language import choose

    rule = choose(PROSE_NAMING_RULE, PROSE_NAMING_RULE_EN)
    rendered = f"<helper_prose>{rule}</helper_prose>" if style == "xml" else rule
    for idx, message in enumerate(messages):
        if message.get("role") != "system" or not isinstance(message.get("content"), str):
            continue
        content = message["content"]
        if rule in content:
            return messages
        return [
            *messages[:idx],
            {**message, "content": f"{content}\n\n{rendered}"},
            *messages[idx + 1:],
        ]
    return [{"role": "system", "content": rendered}, *messages]
