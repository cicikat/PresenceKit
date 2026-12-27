"""Disposable owner-chat presentation only. Never mutate captured history or tool results."""
import re
from core.owner_chat.result_clock import fresh, label, project_dates, local
from core.owner_chat.result_presentation import retained, _legacy
from core.owner_chat.result_refs import project_identifiers
from core.prompt_language import choose, text
from core.prompt_sections import SECTIONS
from core.reality_clock import chat_time

_TOOLS = {"10.8_recent_tool_results", "10.9_pinned_tool_results"}
_DERIVED = {"10_tool_result", "10.5_action_trace", "6b_memory_dossiers", "sandbox_status",
            "self_wake_status", "6b_event_search", "6c_episodic", "mid_term",
            "3.6_watch", "3.7_sensor", "3.75_heart_rate", "10.6_hardware_jobs", "6b_reality_timeline"}
_DECISION = re.compile(r"决定|确定|就按|定了|答应|约好|不要|取消|下一步|待办|承诺|改为|改成")


_RELATION = re.compile(r"替|送给|转交|委托|收到|转给|帮.{1,10}(?:买|订)|套餐|[0-9]+(?:元|块|人份)|on behalf of", re.I)


def _shorten(value, terms=None):
    if len(value) <= 900:
        return value
    # Keep source sentences intact, including the subject before the amount.
    sentences = re.split(r"(?<=[。！？\n])", value)
    head, tail, selected = [], [], set()
    used = 0
    for i, sentence in enumerate(sentences):
        if used + len(sentence) > 300:
            break
        head.append(sentence)
        selected.add(i)
        used += len(sentence)
    used = 0
    for i in reversed(range(len(sentences))):
        if used + len(sentences[i]) > 300:
            break
        tail.append(sentences[i])
        selected.add(i)
        used += len(sentences[i])
    middle = {}
    left = 240
    if terms:
        from core.memory.dialogue_focus import matches
        ranked = []
        for i, sentence in enumerate(sentences):
            if i in selected:
                continue
            score = sum((len(t) - 1) ** 2 for t in matches(terms, sentence))
            if score:
                ranked.append((score, i))
        for _, i in sorted(ranked, reverse=True):
            if len(sentences[i]) + 1 > left:
                continue
            for j in (i, i + 1):
                if j < len(sentences) and j not in selected and len(sentences[j]) + 1 <= left:
                    selected.add(j)
                    middle[j] = sentences[j]
                    left -= len(sentences[j]) + 1
    for pattern in (_DECISION, _RELATION):
        for i in reversed(range(len(sentences))):
            sentence = sentences[i]
            if i not in selected and len(sentence) + 1 <= left and pattern.search(sentence):
                selected.add(i)
                middle[i] = sentence
                left -= len(sentence) + 1
    excerpt = "".join(("…" if i - 1 not in middle else "") + middle[i] for i in sorted(middle))
    return ("".join(head) or value[:300]) + "…（中段节选）" + excerpt + "…" + ("".join(reversed(tail)) or value[-300:])


def _unwrap(rows):
    wrappers = []
    for name, guide, layers in SECTIONS:
        if not (layers & (_TOOLS | {"3.6_watch", "3.7_sensor"})):
            continue
        opening = f"【{text(name)}】\n{text(guide)}\n"
        closing = f"\n【/{text(name)}】"
        block = [m for m in rows if m.get("_layer") in layers]
        if block and block[0]["content"].startswith(opening) and block[-1]["content"].endswith(closing):
            block[0]["content"] = block[0]["content"].removeprefix(opening)
            block[-1]["content"] = block[-1]["content"].removesuffix(closing)
            wrappers.append((layers, opening, closing))
    return wrappers


def prepare(rows, refs):
    from core.memory.dialogue_focus import current_question, query_terms
    terms = query_terms(current_question(rows))
    now = refs.now = chat_time()
    wrappers = _unwrap(rows)
    result = []
    for row in rows:
        layer = row.get("_layer")
        value = row.get("content")
        if not isinstance(value, str):
            result.append(row)
            continue
        if layer in _TOOLS:
            receipt = row.get("_safe_receipt")
            if receipt:
                value = retained(refs, receipt, now)
            else:
                if "read_watch" in value and not fresh("read_watch", value, None, now):
                    continue
                value = project_dates(project_identifiers(refs, _legacy(value)), now)
            if not value:
                continue
        if layer in {"3.6_watch", "3.7_sensor"} and not fresh(layer, "", row.get("_observed_at"), now):
            continue
        if layer == "3.75_heart_rate":
            sample = local((row.get("_provenance") or {}).get("received_at"), zone=now.tzinfo)
            if not sample or not 0 <= now.timestamp() - sample.timestamp() <= 30:
                continue
        if layer == "9_history" and row.get("role") == "assistant":
            value = _shorten(value, terms)
        row["content"] = value
        result.append(row)
    for layers, opening, closing in wrappers:
        block = [m for m in result if m.get("_layer") in layers]
        if block:
            block[0]["content"] = opening + block[0]["content"]
            block[-1]["content"] += closing
    return result


def finish(rows, refs):
    now = refs.now
    author = next((m for m in rows if m.get("_layer") == "11_author_note"), None)
    result = []
    for row in rows:
        layer = row.get("_layer")
        value = row.get("content")
        if not isinstance(value, str) or not value:
            result.append(row)
            continue
        if layer == "9_history" and row.get("role") in {"user", "assistant"}:
            dt = local(row.get("_history_ts"), zone=now.tzinfo)
            if dt:
                old_day = row.get("_history_day")
                if row.get("_added_day"):
                    value = value.removeprefix(f"[{old_day}] ")
                value = f"[{label(dt, now)}] " + value
        elif layer == "2.5_time" and f"{now:%H:%M}" in value:
            value = value.replace(f"{now:%H:%M}", label(now, now), 1)
        elif layer in _DERIVED:
            value = project_dates(project_identifiers(refs, value), now)
        elif author is not None and layer == "9_anti_repeat":
            author["content"] += "\n" + choose(
                "追问只接增量、纠错或推进，不整段复读；按要求复述，保留关键事实、安全提示和工具结果。",
                "Address only the follow-up change; preserve requested repetitions, key facts, safety and tool results.")
            continue
        elif author is not None and layer == "12_time_hint":
            if value not in author["content"]:
                author["content"] += "\n" + value
            continue
        row["content"] = value
        result.append(row)
    return result
