"""Query-free spontaneous episodic selection."""


def select_spontaneous(memories: list, *, user_id: str, recent_history: list[str],
                       top_k: int = 1, return_trace: bool = False):
    """Existing explicit proactive-memory selection over admitted narratives."""
    now = time.time()
    candidates = []
    for m in memories:
        if m.get("status", "open") in ("resolved", "elapsed", "forgotten", "invalidated"):
            continue
        # 核心记忆只经主相关性召回浮现，不参与 fallback 兜底
        # (confab-fixation-loop fix: is_core episodes must not be unconditionally
        # surfaced by fallback every turn — they should only reach the prompt via
        # keyword-matched retrieve())
        if m.get("is_core"):
            continue
        bucket = _bucket_of(m, now)
        if bucket not in ("long", "repair"):
            continue
        if m.get("strength", 0) < 0.3:
            continue
        summary = m.get("narrative_summary") or m.get("summary", "")
        if any(_is_similar(summary, h) for h in recent_history if h):
            continue
        age_days = max(0.0, (now - _anchor_ts(m, now)) / 86400)
        # 衰减加地板，与主 retrieve 保持一致
        decay = max(0.5, 1.0 / (age_days + 1))
        score = m.get("strength", 0.5) * decay
        expires_at = m.get("expires_at")
        if isinstance(expires_at, (int, float)) and now > expires_at:
            score *= 0.3
        candidates.append((score, m))
    if candidates:
        vals = [c[0] for c in candidates]
        logger.info(
            f"episodic_fallback uid={user_id} pool={len(vals)} "
            f"min={min(vals):.3f} max={max(vals):.3f} "
            f"selected={len([v for v in vals if v >= 0.4])}"
        )
    candidates.sort(key=lambda x: x[0], reverse=True)
    selected = [m for _, m in candidates[:top_k]]
    if return_trace:
        trace_items = [
            {
                "id": m["id"],
                "score": round(score, 4),
                "hop": "fallback",
                "match": "query_free",
                "selected": True,
                "bucket": _bucket_of(m, now),
                "summary": (m.get("narrative_summary") or m.get("summary", ""))[:80],
                "strength": round(m.get("strength", 0.5), 3),
            }
            for score, m in candidates[:top_k]
        ]
        return selected, trace_items
    return selected
