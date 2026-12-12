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
            "self_wake_status", "6b_event_search", "6c_episodic", "thread_anchor", "mid_term",
            "3.6_watch", "3.7_sensor", "3.75_heart_rate", "10.6_hardware_jobs", "6b_reality_timeline"}
_DECISION = re.compile(r"决定|确定|就按|定了|答应|约好|不要|取消|下一步|待办|承诺|改为|改成")


def _shorten(value):
    if len(value) <= 900:
        return value
    middle = [s for s in re.split(r"(?<=[。！？\n])", value) if _DECISION.search(s)
              and s not in value[:300] and s not in value[-300:]]
    decisions = "".join(middle)[:240]
    return value[:300] + "…（中段节选）" + decisions + "…" + value[-300:]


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
        if layer == "thread_anchor" and row.get("_timed_states"):
            row["_thread_states"] = row["_timed_states"]
        if layer == "9_history" and row.get("role") == "assistant":
            value = _shorten(value)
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
