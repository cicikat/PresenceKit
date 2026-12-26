"""PK-20: turn-local projection of the existing assembly classes at the Path C boundary."""
from __future__ import annotations

import re
from collections import Counter

from core.prompt_assembly import category_of
from core.prompt_language import choose, text
from core.prompt_sections import SECTIONS
from core.prompt_rule_projection import memory_guide

RECALL = 1360
ANCHOR = 510
HISTORY = 6120
RANK = ("6b_event_search", "6c_episodic", "mid_term")
_EVENT_SUFFIX = re.compile(r"（原始证据event_id=\[.*?\]）")
_INTERNAL = {"_thread_states", "_summary_rows", "_typed_evidence", "_history_day", "_event_key",
             "_quoted_target", "_timed_states", "_history_ts", "_added_day", "_safe_receipt", "_observed_at"}


def _history(rows, cap):
    from core.owner_chat.relative_projection import _REFERENCE
    turns = []
    for row in rows:
        if row.get("_layer") != "9_history" or row.get("role") == "system":
            continue
        tid = row.get("_turn_id")
        if (not turns or (tid and tid != turns[-1][-1].get("_turn_id"))
                or (not tid and row.get("role") == "user" and turns[-1][-1]["role"] != "user")):
            turns.append([])
        turns[-1].append(row)
    # Prefer explicit references when a recent but unrelated turn consumes the budget.
    question = next((r["content"] for r in reversed(rows) if r.get("_layer") == "12_user_message"), "")
    cues = set(_REFERENCE.findall(question)) if isinstance(question, str) else set()
    costs = [sum(len(r["content"]) + (13 if r.get("_history_day") else 0) for r in group)
             for group in turns]
    order = list(reversed(range(len(turns))))
    if cues and sum(costs) > cap and len(turns) > 2:
        def relevance(index):
            return max((len(cues.intersection(_REFERENCE.findall(row["content"])))
                        * (2 if row["role"] == "user" else 1) for row in turns[index]), default=0)
        order[1:] = sorted(order[1:], key=relevance, reverse=True)
    selected, used = set(), 0
    for index in order:
        if selected and used + costs[index] > cap:
            if cues:
                continue
            break
        selected.add(index)
        used += costs[index]
    kept = [r for index, group in enumerate(turns) if index in selected for r in group]
    last = None
    for row in kept:
        day = row.get("_history_day")
        if day and last != day and not row["content"].startswith(f"[{day}] "):
            row["content"] = f"[{day}] " + row["content"]
            row["_added_day"] = True
        last = day
    return kept


def _sources(row):
    layer = row.get("_layer")
    if layer == "mid_term":
        for body, ids in reversed(row.get("_summary_rows", ())):
            yield tuple(ids), body
        return
    for ev in row.get("_typed_evidence") or ():
        ref = ev.get("ref") or {}
        kind = ref.get("source_type")
        if (not ev.get("text") or ev["text"] not in row["content"]
                or ref.get("visibility") != "allowed" or not ev.get("excerpt")):
            continue
        if (layer, kind) not in {("6b_event_search", "event"), ("6c_episodic", "episode")}:
            continue
        ids = [ref["source_id"]] if kind == "event" else ref.get("source_refs", [])
        speaker = ev.get("speaker") or choose("情景", "episode")
        yield tuple(ids), speaker + "｜" + _EVENT_SUFFIX.sub("", ev["excerpt"])


def _section(rows):
    # Reattach the same shared trust/authority boundary to surviving leaves only.
    name, guide, layers = next(section for section in SECTIONS if "6b_event_search" in section[2])
    header, footer = f"【{text(name)}】\n{text(guide)}\n", f"\n【/{text(name)}】"
    leaves = [r for r in rows if r.get("_layer") in layers]
    if not leaves or not leaves[0]["content"].startswith(header):
        return [], "", ""
    leaves[0]["content"] = leaves[0]["content"].removeprefix(header)
    leaves[-1]["content"] = leaves[-1]["content"].removesuffix(footer)
    return leaves, f"【{text(name)}】\n{memory_guide()}\n", footer


def project(messages, refs, *, history_cap=HISTORY):
    from core.reply_context import render_reply_context
    from core.reply_focus import in_recent_history
    rows = [dict(m) for m in messages]
    if refs.pk21:
        from core.owner_chat.relative_projection import prepare
        rows = prepare(rows, refs)
    leaves, header, footer = _section(rows)
    for row in rows:
        if row.get("_layer") == "11_author_note" and row.get("_compact_note"):
            row["content"] = row.pop("_compact_note")
    kept = _history(rows, history_cap)
    keep = {id(m) for m in kept}
    ledger, suppressed = {}, Counter()
    occupied = set()
    for row in kept:
        key = row.get("_event_key")
        if isinstance(key, str) and key:
            ledger[key] = "9_history"
        elif row.get("_turn_id"):
            ledger[f"{row['_turn_id']}:{row['role']}"] = "9_history"
        occupied.add(re.sub(r"^\[\d{4}-\d\d-\d\d\] ", "", row["content"]))
    for row in rows:
        if row.get("_layer") == "12_turn_context" and row.get("_quoted_target"):
            quote = row["_quoted_target"]
            row["content"] = render_reply_context(quote, in_recent_history=in_recent_history(quote, kept))
    used = 0
    for layer in RANK:
        for row in rows:
            if row.get("_layer") != layer:
                continue
            title = {"6b_event_search": choose("往事", "Past"),
                     "6c_episodic": choose("情景", "Episode"),
                     "mid_term": choose("概要，非原话", "Summary, not verbatim")}[layer]
            content = ""
            cap = min(RECALL - used, 640) if refs.pk21 and layer == "mid_term" else RECALL - used
            entries = list(_sources(row))
            if not entries and not row.get("_typed_evidence"):
                # Legacy recall remains readable without granting an alias from quoted prose.
                fallback = _EVENT_SUFFIX.sub("", row["content"])
                if len(fallback) <= cap:
                    content = fallback
            for keys, body in entries:
                keys = tuple(k for k in keys if isinstance(k, str) and k)
                if any(k in ledger for k in keys) or body in occupied:
                    suppressed[layer] += 1
                    continue
                mark = f"【{title}】\n" if not content else "\n"
                if len(content) + len(mark) + len(body) + (24 if keys else 0) > cap:
                    suppressed["quota"] += 1
                    continue
                alias = refs.issue(keys)
                content += mark + (alias + "｜" if alias else "") + body
                occupied.add(body)
                for k in keys:
                    ledger[k] = layer
            row["content"] = content
            used += len(content)
    for row in rows:
        if row.get("_layer") == "thread_anchor":
            meta = row.get("_provenance") or {}
            if not (row.get("role") == "user" and meta.get("mode") == "session_working_memory"
                    and meta.get("source") == "user_message" and meta.get("trust") == "untrusted_data"
                    and len(row["content"]) <= ANCHOR):
                row["content"] = ""
        if row.get("_layer") == "9.5_episodic_top" and any(
                item.get("_layer") == "6c_episodic" for item in rows):
            row["content"] = ""
        if row.get("_layer") == "9_history" and row["role"] != "system" and id(row) not in keep:
            row["content"] = ""
        if row.get("_layer") == "10.9_pinned_tool_results":
            # This is a write selector, not a read handle. List pins for a fresh mutation target.
            row["content"] = re.sub(r"result_id=[0-9a-f]{32}[;；]", "", row["content"], count=1)
        # Stable facts keep their content, not database primary keys.
        if category_of(row.get("_layer")) == "user_facts":
            for ev in row.get("_typed_evidence") or ():
                if (ev.get("ref") or {}).get("source_type") == "fact" and ev.get("excerpt") and ev.get("text"):
                    row["content"] = row["content"].replace(ev["text"], ev["excerpt"])
    retained = [r for r in leaves if r["content"]]
    if retained:
        retained[0]["content"] = header + retained[0]["content"]
        retained[-1]["content"] += footer
    if refs.pk21:
        from core.owner_chat.relative_projection import finish
        rows = finish(rows, refs)
    output = []
    for row in rows:
        if not row["content"] and row.get("_layer") in {*RANK, "thread_anchor", "9_history", "9.5_episodic_top"}:
            continue
        for key in _INTERNAL:
            row.pop(key, None)
        row["_estimated_tokens"] = round(len(row["content"]) / 1.7, 1)
        output.append(row)
    receipt = {"kind": "prompt_projection", "unique": dict(Counter(ledger.values())),
               "duplicates_or_quota": dict(suppressed), "recall_chars": used,
               "history_rows": len(kept), "chars": sum(len(r["content"]) for r in output)}
    return output, receipt
