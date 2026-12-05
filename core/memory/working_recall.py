"""Hydrate fused working-memory evidence through the canonical scope fence."""
from core.memory import event_query


def render_fused_events(scope, candidates, *, max_chars=2000,
                        occurred_after=None, occurred_before=None):
    rows = {row["event_id"]: row for row in event_query.recall_events_by_id(
        scope, [c["id"] for c in candidates])}
    lines, selected = [], []
    used = 0
    for candidate in candidates:
        row = rows.get(candidate["id"])
        if not row:
            continue
        ts = row.get("occurred_at") or 0
        if occurred_after is not None and ts < occurred_after:
            continue
        if occurred_before is not None and ts >= occurred_before:
            continue
        header = (f"[event_id={row['event_id']} actor={row['actor']} "
                  f"rrf={candidate['rrf_score']} channels={','.join(candidate['channels'])} visibility=allowed] ")
        remaining = max_chars - used - 1
        if remaining <= len(header):
            break
        body = str(row.get("memory_text") or row.get("visible_text") or "")
        line = header + body[:min(400, remaining - len(header))]
        lines.append(line)
        selected.append(row["event_id"])
        used += len(line) + 1
    return {"text": "\n".join(lines), "event_ids": selected,
            "turn_ids": list(dict.fromkeys(rows[event_id]["turn_id"] for event_id in selected))}
