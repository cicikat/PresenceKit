"""Hydrate typed evidence through its owner, sharing one ranked budget."""
import json
import logging

from core.memory import event_query

logger = logging.getLogger(__name__)


def _in_history(row, history):
    return any((item.get("message_id") or item.get("event_id")) == row["event_id"] or (
        (item.get("_turn_id") or item.get("turn_id")) == row.get("turn_id")
        and item.get("role") == row.get("actor")) for item in history)


def reply_event_ids(scope, message_id, *, history=()):
    """Only a canonical visible event ID anchors the bounded Q2 window."""
    window = event_query.window(scope, message_id, before=2, after=2,
                                messages_only=True, busy_timeout_ms=40)
    if not window:
        return []
    target = window["event"]
    neighbors = []
    before, after = list(reversed(window["before"])), window["after"]
    for index in range(2):
        neighbors.extend(rows[index] for rows in (before, after) if index < len(rows))
    return [row["event_id"] for row in [target, *neighbors] if not _in_history(row, history)]


def render_fused_events(scope, candidates, *, max_chars=2000,
                        occurred_after=None, occurred_before=None,
                        task_category=None, space_id=None, fallback_ids=(), history=()):
    admitted = []
    seen = set()
    for candidate in candidates:
        bound = candidate.get("scope")
        if bound is not None and bound != {
                "uid": scope.uid, "char_id": scope.character_id,
                "space_id": str(space_id or "")}:
            continue
        # Only an in-scope hit may claim a typed identity or consume its budget.
        identity = (candidate["source_type"], candidate["source_id"])
        if identity in seen:
            continue
        seen.add(identity)
        admitted.append(candidate)
    rows = {}
    for kind in ("event", "fact", "episode", "life_event"):
        ids = [c["source_id"] for c in admitted if c["source_type"] == kind]
        if not ids:
            continue
        try:
            if kind == "event":
                records = [(r["event_id"], r) for r in event_query.recall_events_by_id(scope, ids)]
            elif kind == "life_event":
                from core.memory.life_events import get_life_events_by_id
                records = [(r["event_id"], r) for r in get_life_events_by_id(scope, ids)]
            elif kind == "fact":
                from core.memory.unified_facts import retrieve_facts
                records = [(r["fact_id"], r) for r in retrieve_facts(
                    scope.uid, char_id=scope.character_id, task_category=task_category)
                    if r["fact_id"] in ids] if task_category else []
                refs = {eid for _, row in records for eid in row.get("source_message_ids") or []}
                live = event_query.visible_evidence_ids(scope, refs)
                records = [(key, row) for key, row in records
                           if all(eid in live for eid in row.get("source_message_ids") or [])]
            else:
                from core.memory.episodic_memory import hydrate_episodes
                records = [(r["id"], r) for r in hydrate_episodes(scope, ids)]
            rows.update({(kind, key): row for key, row in records})
        except Exception as exc:
            logger.debug("[working_recall] %s: %s", kind, type(exc).__name__)
    lines, selected, event_ids, turn_ids, evidence = [], [], [], [], []
    grouped = {"event": [], "fact": [], "episode": [], "fallback": [], "life_event": []}
    fact_reserve = 0
    if max_chars >= 200 and task_category and any((c["source_type"], c["source_id"]) in rows and c["source_type"] == "fact" for c in admitted):
        fact_reserve = min(500, max_chars // 4)
    non_fact_limit = max_chars - fact_reserve
    non_fact_used = 0
    used = 0
    for candidate in admitted:
        kind, key = candidate["source_type"], candidate["source_id"]
        row = rows.get((kind, key))
        if not row:
            continue
        if kind == "event" and _in_history(row, history):
            continue
        if kind != "fact":
            ts = row.get("occurred_at") or row.get("timestamp") or 0
            if occurred_after is not None and ts < occurred_after:
                continue
            if occurred_before is not None and ts >= occurred_before:
                continue
        refs = (row.get("source_event_ids") or [] if kind == "episode" else
                row.get("source_message_ids") or [] if kind == "fact" else
                row.get("evidence_refs") or [] if kind == "life_event" else [key])
        if kind == "fact":
            subject = str(row.get("subject") or "user")
            prefix = f"{subject} " if subject != "user" else ""
            body = f"{prefix}{row['predicate']}: {json.dumps(row['value'], ensure_ascii=False)}"
        elif kind == "episode":
            from core.memory.episodic_memory import format_for_prompt
            body = format_for_prompt([row])
        elif kind == "life_event":
            from core.memory.life_events import format_life_event_line
            body = format_life_event_line(row)
        else:
            body = str(row.get("memory_text") or row.get("visible_text") or "")
        identity = f"event_id={key} " if kind == "event" else ""
        # Rank and query channels describe retrieval, not when the event happened.
        provenance = ""
        if kind == "event":
            from core.reality_clock import evidence_time
            when = evidence_time(ts)
            actor = {"user": "用户", "assistant": "角色"}.get(row.get("actor"), "来源不详")
            stamp = when.strftime("%Y-%m-%d %H:%M") if when else "时间不详"
            provenance = f" {actor} {stamp}"
        header = f"[{identity}source_type={kind} source_id={key}{provenance}] "
        budget_left = (max_chars - used - 1) if kind == "fact" else min(max_chars - used - 1, non_fact_limit - non_fact_used - 1)
        if not body or budget_left <= len(header):
            continue
        line = header + body[:min(400, budget_left - len(header))]
        lines.append(line)
        if kind == "episode":
            group = "fallback" if key in fallback_ids else "episode"
        elif kind == "fact":
            group = "fact"
        elif kind == "life_event":
            group = "life_event"
        else:
            group = "event"
        grouped[group].append(line)
        selected.append({"source_type": kind, "source_id": key,
                         "source_refs": refs, "visibility": "allowed"})
        evidence.append({"ref": selected[-1], "text": line, "excerpt": line[len(header):],
                         "speaker": provenance.strip()})
        if kind == "event":
            event_ids.append(key)
            turn_ids.append(row["turn_id"])
        if kind != "fact":
            non_fact_used += len(line) + 1
        used += len(line) + 1
    return {"text": "\n".join(lines), "typed_refs": selected, "evidence": evidence,
            "event_text": "\n".join(grouped["event"]),
            "fact_text": "\n".join(grouped["fact"]),
            "episode_text": "\n".join(grouped["episode"]),
            "fallback_text": "\n".join(grouped["fallback"]),
            "life_event_text": "\n".join(grouped["life_event"]),
            "event_ids": event_ids, "turn_ids": list(dict.fromkeys(turn_ids))}
