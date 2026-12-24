"""Bounded archive excerpts shared by the two post-exit model calls."""

_GAP = "【中间省略】"


def sample_dialogue(turns: list[dict], budget: int) -> str:
    # Keep adjacent user/assistant pairs together, even with an orphan opening.
    rounds = []
    for turn in turns:
        role, body = turn.get("role"), turn.get("content")
        if role not in ("user", "assistant") or not isinstance(body, str) or not body.strip():
            continue
        if role == "assistant" and rounds and rounds[-1][-1][0] == "user":
            rounds[-1].append((role, body))
        else:
            rounds.append([(role, body)])
    if not rounds:
        return ""

    total = sum(len(role) + len(body) + 4 for pair in rounds for role, body in pair)
    n = len(rounds)
    indices = range(n)
    if total > budget and n > 6:
        indices = sorted({0, n // 4, (n - 1) // 2, n // 2, 3 * n // 4, n - 1})
    rows = []
    previous = -1
    for i in indices:
        if i > previous + 1:
            rows.append(("【若干轮省略】", ""))
        rows.extend((f"[{role}] ", body) for role, body in rounds[i])
        previous = i

    available = budget + 1 - sum(len(prefix) + 1 for prefix, _ in rows)
    # Redistribute unused space from short lines to longer speakers.
    lengths = sorted(len(body) for _, body in rows)
    for i, length in enumerate(lengths):
        cap = available // (len(lengths) - i)
        if length > cap:
            break
        available -= length
    lines = []
    for prefix, body in rows:
        if len(body) > cap:
            head = (cap - len(_GAP)) // 2
            body = body[:head] + _GAP + body[-(cap - len(_GAP) - head):]
        lines.append(prefix + body)
    return "\n".join(lines)
