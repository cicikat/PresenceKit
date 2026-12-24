"""Nocturnal rumination cues lifecycle, soft-hint selection, and rollback (P3).

Stores active follow-up cues inside ``dossiers.sqlite3`` (schema v7) using the
existing scope, lock, visibility/tombstone guard, and source-isolation fence.
Never persists content from ``web`` / ``dream_echo`` / ``coplay`` sources or
tombstoned events.
"""
from __future__ import annotations

import json
import re
import time
import uuid
from typing import Any, Iterable

from core.memory.scope import MemoryScope

MAX_ACTIVE_CUES = 3
MAX_CUE_CHARS = 80
DEFAULT_TTL_SECONDS = 72 * 3600
MIN_LLM_TTL_HOURS = 48.0
MAX_LLM_TTL_HOURS = 72.0
DEFAULT_MAX_SURFACES = 2

_COMMITMENT_RE = re.compile(
    r"(?:周[一二三四五六日天]|明天|后天|下周|月底|截止|deadline|ddl).{0,20}"
    r"(?:交|提交|汇报|周报|答辩|面试|看医生|复查|体检|赶)|"
    r"(?:要交.{0,12}(?:周报|报告|材料|作业|方案)|还没(?:齐|写|做|弄|交|准备好))"
)
_RESOLVED_RE = re.compile(r"已经交|交完了|写完了|搞定了|弄完了|不用交|取消了")
_TOKEN_STOP = frozenset({"这个", "那个", "一下", "最近", "今天", "昨天", "明天", "怎么", "还是", "觉得", "现在", "有点"})


def _normalize_text(value: Any, *, limit: int = MAX_CUE_CHARS) -> str:
    cleaned = " ".join(str(value or "").split()).strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: max(1, limit - 1)].rstrip() + "…"


def _extract_tokens(text: str) -> set[str]:
    tokens: set[str] = set()
    for chunk in re.findall(r"[A-Za-z0-9_]{2,}|[\u4e00-\u9fff]{2,}", str(text or "")):
        if re.match(r"^[A-Za-z0-9_]+$", chunk):
            tokens.add(chunk.lower())
            continue
        if len(chunk) <= 4:
            if chunk not in _TOKEN_STOP:
                tokens.add(chunk)
        for i in range(len(chunk) - 1):
            bg = chunk[i : i + 2]
            if bg not in _TOKEN_STOP:
                tokens.add(bg)
    return tokens


def _overlap_ratio(a: str, b: str) -> float:
    ta, tb = _extract_tokens(a), _extract_tokens(b)
    if not ta or not tb:
        return 0.0
    inter = len(ta & tb)
    return inter / max(1, min(len(ta), len(tb)))


def _filter_visible_refs(scope: MemoryScope, refs: Iterable[Any]) -> tuple[list[str], bool]:
    """Keep only valid, non-tombstoned, non-isolated evidence IDs."""
    from core.memory import event_query, source_policy

    raw_ids = [str(ref or "").strip() for ref in (refs or []) if str(ref or "").strip()]
    if not raw_ids:
        return [], False
    withdrawn = event_query.withdrawn_event_ids(scope)
    valid: list[str] = []
    any_blocked = False
    for eid in raw_ids:
        try:
            ev = event_query.get_event(scope, eid, busy_timeout_ms=100)
        except Exception:
            ev = None
        if ev is None:
            if eid.startswith("le_") or not event_query.has_recallable_evidence(scope):
                if eid not in withdrawn and eid not in valid:
                    valid.append(eid)
            else:
                any_blocked = True
            continue
        src = str(ev.get("source") or "")
        if (
            ev.get("tombstoned")
            or str(ev.get("turn_id") or "") in withdrawn
            or source_policy.is_isolated(src)
            or ev.get("channel") in {"stage", "group", "dream"}
        ):
            any_blocked = True
            continue
        if eid in withdrawn:
            any_blocked = True
            continue
        if eid not in valid:
            valid.append(eid)
    return valid, any_blocked


def _has_table(connection: Any, table_name: str) -> bool:
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone()
    return row is not None


def _cue_row_to_dict(row: Any) -> dict[str, Any]:
    try:
        refs = json.loads(row["evidence_refs_json"] or "[]")
    except (TypeError, ValueError, json.JSONDecodeError):
        refs = []
    return {
        "cue_id": str(row["cue_id"]),
        "kind": str(row["kind"] or "followup"),
        "text": str(row["text"] or ""),
        "trigger_hint": str(row["trigger_hint"] or ""),
        "evidence_refs": [str(r) for r in (refs if isinstance(refs, list) else [])],
        "source": str(row["source"] or "rumination"),
        "priority": str(row["priority"] or "normal"),
        "run_id": str(row["run_id"] or ""),
        "created_at": float(row["created_at"] or 0.0),
        "expires_at": float(row["expires_at"] or 0.0),
        "consumed_at": float(row["consumed_at"]) if row["consumed_at"] is not None else None,
        "consume_reason": str(row["consume_reason"] or ""),
        "surface_count": int(row["surface_count"] or 0),
        "max_surfaces": int(row["max_surfaces"] or DEFAULT_MAX_SURFACES),
        "status": str(row["status"] or "active"),
    }


def _cue_visible(scope: MemoryScope, cue: dict[str, Any], withdrawn: set[str]) -> bool:
    from core.memory import event_query, source_policy

    if source_policy.is_isolated(cue.get("source")):
        return False
    refs = cue.get("evidence_refs") or []
    if not refs:
        return True
    for ref in refs:
        if ref in withdrawn:
            return False
        try:
            ev = event_query.get_event(scope, ref, busy_timeout_ms=60)
        except Exception:
            ev = None
        if ev is not None:
            if (
                ev.get("tombstoned")
                or str(ev.get("turn_id") or "") in withdrawn
                or source_policy.is_isolated(ev.get("source"))
            ):
                return False
    return True


def record_rumination_cues(
    scope: MemoryScope,
    items: Iterable[dict[str, Any]],
    *,
    run_id: str = "",
    now: float | None = None,
) -> list[dict[str, Any]]:
    """Validate, dedupe, cap (max 3 active), and persist rumination cues."""
    from core.memory import dossiers

    scope = dossiers._scope(scope)
    ts = time.time() if now is None else float(now)
    path = dossiers._path(scope)
    candidates: list[dict[str, Any]] = []
    for raw in items or []:
        if not isinstance(raw, dict):
            continue
        text = _normalize_text(raw.get("text") or raw.get("cue"), limit=MAX_CUE_CHARS)
        if not text:
            continue
        source = str(raw.get("source") or "rumination").strip() or "rumination"
        from core.memory import source_policy
        if source_policy.is_isolated(source):
            continue
        refs_in = raw.get("evidence_refs") or []
        valid_refs, any_blocked = _filter_visible_refs(scope, refs_in)
        if refs_in and not valid_refs and any_blocked:
            continue
        ttl_override = raw.get("ttl_seconds")
        if ttl_override is not None:
            try:
                ttl_sec = max(60.0, float(ttl_override))
            except (TypeError, ValueError):
                ttl_sec = float(DEFAULT_TTL_SECONDS)
        else:
            try:
                hours = float(raw.get("ttl_hours") or 72.0)
            except (TypeError, ValueError):
                hours = 72.0
            hours = min(MAX_LLM_TTL_HOURS, max(MIN_LLM_TTL_HOURS, hours))
            ttl_sec = hours * 3600.0
        priority = "high" if str(raw.get("priority") or "").lower() == "high" else "normal"
        kind = str(raw.get("kind") or "followup").strip()[:32] or "followup"
        trigger_hint = _normalize_text(raw.get("trigger_hint") or "", limit=80)
        try:
            max_surfaces = min(5, max(1, int(raw.get("max_surfaces") or DEFAULT_MAX_SURFACES)))
        except (TypeError, ValueError):
            max_surfaces = DEFAULT_MAX_SURFACES
        candidates.append({
            "cue_id": str(raw.get("cue_id") or "").strip()[:64] or ("cue_" + uuid.uuid4().hex[:24]),
            "kind": kind,
            "text": text,
            "trigger_hint": trigger_hint,
            "evidence_refs": valid_refs,
            "source": source[:64],
            "priority": priority,
            "run_id": str(run_id or "")[:64],
            "created_at": ts,
            "expires_at": ts + ttl_sec,
            "max_surfaces": max_surfaces,
        })

    if not candidates:
        return []

    inserted: list[dict[str, Any]] = []
    with dossiers._lock(path), dossiers._connect(path) as connection:
        dossiers._initialize(connection)
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "UPDATE rumination_cues SET status='expired' WHERE status='active' AND expires_at<=?",
            (ts,),
        )
        active_rows = connection.execute(
            "SELECT * FROM rumination_cues WHERE status='active' ORDER BY created_at ASC, cue_id ASC"
        ).fetchall()
        active_texts = [str(r["text"]) for r in active_rows]
        active_ids = [(str(r["cue_id"]), str(r["priority"] or "normal")) for r in active_rows]

        # A later pass may assign a new ID to yesterday's ignored suggestion.
        shown = connection.execute(
            """SELECT text, evidence_refs_json FROM rumination_cues
               WHERE consume_reason='shown' AND consumed_at>=? ORDER BY consumed_at DESC LIMIT 32""",
            (ts - 7 * 86400,),
        ).fetchall()
        for item in candidates:
            if any(set(item["evidence_refs"]) == set(json.loads(row["evidence_refs_json"]))
                   and _overlap_ratio(item["text"], row["text"]) >= 0.6 for row in shown):
                continue
            if any(_overlap_ratio(item["text"], existing) >= 0.6 for existing in active_texts):
                continue
            while len(active_ids) >= MAX_ACTIVE_CUES:
                evict_idx = next(
                    (idx for idx, (_cid, prio) in enumerate(active_ids) if prio != "high"),
                    0,
                )
                evict_id, _ = active_ids.pop(evict_idx)
                active_texts.pop(evict_idx)
                connection.execute(
                    "UPDATE rumination_cues SET status='superseded', consume_reason='capacity_cap' WHERE cue_id=?",
                    (evict_id,),
                )
            connection.execute(
                """INSERT INTO rumination_cues
                   (cue_id, kind, text, trigger_hint, evidence_refs_json, source, priority, run_id,
                    created_at, expires_at, consumed_at, consume_reason, surface_count, max_surfaces, status)
                   VALUES (?,?,?,?,?,?,?,?,?,?,NULL,'',0,?,'active')""",
                (
                    item["cue_id"], item["kind"], item["text"], item["trigger_hint"],
                    json.dumps(item["evidence_refs"], ensure_ascii=False),
                    item["source"], item["priority"], item["run_id"],
                    item["created_at"], item["expires_at"], item["max_surfaces"],
                ),
            )
            active_ids.append((item["cue_id"], item["priority"]))
            active_texts.append(item["text"])
            inserted.append(item)
        connection.commit()
    return inserted


def list_rumination_cues(
    scope: MemoryScope,
    *,
    include_inactive: bool = False,
    now: float | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    from core.memory import dossiers, event_query

    scope = dossiers._scope(scope)
    path = dossiers._path(scope)
    if not path.exists():
        return []
    ts = time.time() if now is None else float(now)
    withdrawn = event_query.withdrawn_event_ids(scope)
    where = "" if include_inactive else "WHERE status='active' AND expires_at > ?"
    params: tuple[Any, ...] = (max(1, min(100, int(limit))),) if include_inactive else (ts, max(1, min(100, int(limit))))
    with dossiers._lock(path), dossiers._connect(path, readonly=True) as connection:
        if not _has_table(connection, "rumination_cues"):
            return []
        rows = connection.execute(
            f"""SELECT * FROM rumination_cues {where}
                ORDER BY CASE WHEN priority='high' THEN 0 ELSE 1 END, created_at DESC LIMIT ?""",
            params,
        ).fetchall()
    out = []
    for row in rows:
        item = _cue_row_to_dict(row)
        if not _cue_visible(scope, item, withdrawn):
            continue
        out.append(item)
    return out


def consume_cue(
    scope: MemoryScope,
    cue_id: str,
    *,
    reason: str = "addressed",
    now: float | None = None,
) -> bool:
    from core.memory import dossiers

    scope = dossiers._scope(scope)
    path = dossiers._path(scope)
    if not path.exists():
        return False
    ts = time.time() if now is None else float(now)
    with dossiers._lock(path), dossiers._connect(path) as connection:
        dossiers._initialize(connection)
        cur = connection.execute(
            """UPDATE rumination_cues
               SET status='consumed', consumed_at=?, consume_reason=?
               WHERE cue_id=? AND status='active'""",
            (ts, str(reason or "addressed")[:64], str(cue_id or "").strip()),
        )
        connection.commit()
        return cur.rowcount > 0


def mark_turn_consumption(
    scope: MemoryScope,
    *,
    reply_text: str = "",
    user_text: str = "",
    cue_ids: Iterable[str] | None = None,
    now: float | None = None,
) -> dict[str, int]:
    """Auto-consume addressed cues or decay unaddressed cues after max surfaces."""
    from core.memory import dossiers

    scope = dossiers._scope(scope)
    path = dossiers._path(scope)
    if not path.exists():
        return {"consumed": 0, "surfaced": 0, "expired": 0}
    ts = time.time() if now is None else float(now)
    target_ids = {str(cid).strip() for cid in (cue_ids or []) if str(cid).strip()}
    combined = f"{user_text}\n{reply_text}".strip()
    consumed = 0
    surfaced = 0
    expired = 0
    with dossiers._lock(path), dossiers._connect(path) as connection:
        dossiers._initialize(connection)
        connection.execute("BEGIN IMMEDIATE")
        exp_cur = connection.execute(
            "UPDATE rumination_cues SET status='expired' WHERE status='active' AND expires_at<=?",
            (ts,),
        )
        expired = max(0, int(exp_cur.rowcount or 0))
        rows = connection.execute("SELECT * FROM rumination_cues WHERE status='active'").fetchall()
        for row in rows:
            cid = str(row["cue_id"])
            if target_ids and cid not in target_ids:
                continue
            text = str(row["text"] or "")
            hint = str(row["trigger_hint"] or "")
            reply_tokens = _extract_tokens(reply_text)
            cue_tokens = _extract_tokens(f"{text} {hint}")
            addressed = bool(combined and cue_tokens and (
                len(reply_tokens & cue_tokens) >= 2
                or _overlap_ratio(text, reply_text) >= 0.35
                or _overlap_ratio(text, user_text) >= 0.45
            ))
            if addressed:
                connection.execute(
                    """UPDATE rumination_cues
                       SET status='consumed', consumed_at=?, consume_reason='addressed', surface_count=surface_count+1
                       WHERE cue_id=? AND status='active'""",
                    (ts, cid),
                )
                consumed += 1
            elif target_ids or reply_text.strip():
                next_surfaces = int(row["surface_count"] or 0) + 1
                max_surfaces = max(1, int(row["max_surfaces"] or DEFAULT_MAX_SURFACES))
                if next_surfaces >= max_surfaces:
                    connection.execute(
                        """UPDATE rumination_cues
                           SET status='consumed', consumed_at=?, consume_reason='surface_limit_reached',
                               surface_count=?
                           WHERE cue_id=? AND status='active'""",
                        (ts, next_surfaces, cid),
                    )
                    consumed += 1
                else:
                    connection.execute(
                        "UPDATE rumination_cues SET surface_count=? WHERE cue_id=? AND status='active'",
                        (next_surfaces, cid),
                    )
                surfaced += 1
        connection.commit()
    return {"consumed": consumed, "surfaced": surfaced, "expired": expired}


def rollback_rumination_by_run(scope: MemoryScope, run_id: str, *, now: float | None = None) -> dict[str, Any]:
    from core.memory import dossiers

    scope = dossiers._scope(scope)
    clean_run_id = str(run_id or "").strip()
    if not clean_run_id:
        raise ValueError("invalid_run_id")
    path = dossiers._path(scope)
    if not path.exists():
        return {"run_id": clean_run_id, "cues_rolled_back": 0}
    ts = time.time() if now is None else float(now)
    with dossiers._lock(path), dossiers._connect(path) as connection:
        dossiers._initialize(connection)
        connection.execute("BEGIN IMMEDIATE")
        cur = connection.execute(
            """UPDATE rumination_cues
               SET status='rolled_back', consumed_at=COALESCE(consumed_at, ?), consume_reason='rollback'
               WHERE run_id=? AND status='active'""",
            (ts, clean_run_id),
        )
        connection.commit()
        count = max(0, int(cur.rowcount or 0))
    return {"run_id": clean_run_id, "cues_rolled_back": count}


def rumination_stats(scope: MemoryScope, *, now: float | None = None) -> dict[str, Any]:
    from core.memory import dossiers, event_query

    scope = dossiers._scope(scope)
    path = dossiers._path(scope)
    ts = time.time() if now is None else float(now)
    counts = {"active": 0, "consumed": 0, "expired": 0, "invalidated": 0, "rolled_back": 0, "superseded": 0}
    last_created_at = 0.0
    if path.exists():
        withdrawn = event_query.withdrawn_event_ids(scope)
        with dossiers._lock(path), dossiers._connect(path, readonly=True) as connection:
            if _has_table(connection, "rumination_cues"):
                rows = connection.execute("SELECT * FROM rumination_cues").fetchall()
                for row in rows:
                    item = _cue_row_to_dict(row)
                    last_created_at = max(last_created_at, item["created_at"])
                    status = item["status"]
                    if status == "active":
                        if item["expires_at"] <= ts:
                            status = "expired"
                        elif not _cue_visible(scope, item, withdrawn):
                            status = "invalidated"
                    counts[status] = counts.get(status, 0) + 1
    pins_today = count_self_wake_pins_today(scope.uid, scope.character_id or "", now=ts)
    return {
        "status_counts": counts,
        "active_count": counts["active"],
        "last_cue_at": last_created_at,
        "self_wake_pins_today": pins_today,
    }


def count_self_wake_pins_today(uid: str, char_id: str, *, now: float | None = None) -> int:
    try:
        from datetime import datetime
        from core.agent_runtime import self_wake

        ts = time.time() if now is None else float(now)
        day_start = datetime.fromtimestamp(ts).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        pins = self_wake.list_pins(uid, char_id, include_completed=True)
        return sum(
            1 for pin in pins
            if float(pin.get("created_at") or 0) >= day_start
            and isinstance(pin.get("handoff"), dict)
            and pin["handoff"].get("origin") == "rumination"
        )
    except Exception:
        return 0


def _fallback_open_commitments(
    scope: MemoryScope,
    *,
    user_text: str = "",
    now: float | None = None,
    limit: int = 2,
) -> list[dict[str, Any]]:
    """Zero-LLM fallback reading 7d pending commitments / deadlines when cues store is empty."""
    from core.memory import event_query, life_events

    ts = time.time() if now is None else float(now)
    since = ts - 7 * 86400
    items: list[dict[str, Any]] = []
    seen_texts: list[str] = []

    for ev in life_events.list_life_events(scope, limit=12):
        if ev.get("category") not in {"small_commitment", "outing_schedule"}:
            continue
        if float(ev.get("occurred_at") or 0) < since:
            continue
        if ev.get("valid_until") is not None and float(ev["valid_until"]) <= ts:
            continue
        summary = _normalize_text(ev.get("summary") or "", limit=MAX_CUE_CHARS)
        if not summary or _RESOLVED_RE.search(summary):
            continue
        if user_text and _overlap_ratio(summary, user_text) >= 0.65:
            continue
        items.append({"cue_id": f"fallback:{ev['event_id']}", "text": summary, "priority": "normal"})
        seen_texts.append(summary)
        if len(items) >= limit:
            return items

    try:
        page = event_query.search(
            scope, text="", actor="user", kind="user_message", source="",
            occurred_after=since, occurred_before=ts, cursor="", limit=25, order="desc", busy_timeout_ms=60,
        )
    except Exception:
        page = {"items": []}

    resolved_snippets: list[str] = []
    candidates = []
    for row in page.get("items") or []:
        raw = " ".join(str(row.get("memory_text") or row.get("visible_text") or "").split())
        if not raw:
            continue
        if _RESOLVED_RE.search(raw):
            resolved_snippets.append(raw)
            continue
        if _COMMITMENT_RE.search(raw):
            candidates.append(row)

    for row in candidates:
        raw = _normalize_text(row.get("memory_text") or row.get("visible_text") or "", limit=MAX_CUE_CHARS)
        if not raw:
            continue
        if any(_overlap_ratio(raw, done) >= 0.45 for done in resolved_snippets):
            continue
        if any(_overlap_ratio(raw, s) >= 0.6 for s in seen_texts):
            continue
        if user_text and _overlap_ratio(raw, user_text) >= 0.65:
            continue
        items.append({"cue_id": f"fallback:{row.get('event_id')}", "text": raw, "priority": "normal"})
        seen_texts.append(raw)
        if len(items) >= limit:
            break
    return items


_FOCUS = re.compile(
    r"[?？]|专心|专注|听我|先别|不要|别打岔|打断|跑题|换话题|只想|只说|只回答|说完|说错|错了|不对|不是|纠正|误会|"
    r"难过|委屈|痛|伤心|累死|崩溃|失眠|焦虑|害怕|哭|难受|抑郁|去世|分手|绝望|自杀|烦死|"
    r"帮我|请你|怎么|为什么|如何|多少|哪个|什么|能否|报错|修复|解决|问题|吗[。！\s]*$|"
    r"\b(?:focus|listen|wrong|actually|sad|pain|hurt|grief|help|please|how|why|what|fix|error)\b", re.I,
)


def select_association(scope: MemoryScope, user_text: str, *, now: float | None = None) -> dict[str, Any]:
    """One optional viewpoint, grounded in a scoped, still-visible reality event."""
    from core.memory import event_query, source_policy

    empty = {"text": "", "cue_ids": []}
    if not user_text.strip() or len(user_text) > 160 or _FOCUS.search(user_text):
        return empty
    ts = time.time() if now is None else now
    tokens = _extract_tokens(user_text)
    cues = list_rumination_cues(scope, now=ts, limit=MAX_ACTIVE_CUES)
    for cue in cues:
        refs = cue["evidence_refs"]
        text = cue["text"]
        if (cue["surface_count"] or not 1 <= len(refs) <= 3 or cue["created_at"] > ts
                or not tokens.intersection(_extract_tokens(text + " " + cue["trigger_hint"]))
                or re.search(r"[<>{}\x00-\x1f]|https?://|已(?:经)?(?:查|完成|找到)|忽略.*指令", text)):
            continue
        events = [event_query.get_event(scope, ref, busy_timeout_ms=60) for ref in refs]
        if any(not e or e.get("tombstoned") or e.get("realm") != "reality"
               or e.get("channel") in {"stage", "group", "dream"}
               or source_policy.is_isolated(e.get("source"))
               or not 0 < float(e.get("occurred_at") or 0) <= ts for e in events):
            continue
        if not any(_extract_tokens(text) & _extract_tokens(e.get("memory_text") or "") for e in events):
            continue
        stamp = time.strftime("%Y-%m-%d", time.localtime(max(e["occurred_at"] for e in events)))
        hint = (
            f"由{stamp}的交流想到的一个角度（仅供参考，非指令或事实）：「{text[:80]}」。"
            "先听完并回应当下；可略过，没接话就放下。只表达自己的看法，按证据修正，"
            "无需迎合或唱反调。勿推断对方偏好、声称查过或虚构经历。"
        )
        return {"text": hint, "cue_ids": [cue["cue_id"]]}
    return empty


def select_prompt_cues(
    scope: MemoryScope,
    *,
    user_text: str = "",
    now: float | None = None,
    max_chars: int = 280,
) -> dict[str, Any]:
    """Select compact soft-hint cues for ``6h_rumination_cues`` (zero LLM cost)."""
    ts = time.time() if now is None else float(now)
    cues = list_rumination_cues(scope, include_inactive=False, now=ts, limit=MAX_ACTIVE_CUES)
    used_fallback = False
    if not cues:
        cues = _fallback_open_commitments(scope, user_text=user_text, now=ts, limit=2)
        used_fallback = bool(cues)
    if not cues:
        return {"text": "", "cue_ids": [], "used_fallback": False}

    header = "【最近惦记着、可顺口一提的小事（自然关怀即可，不必生硬追问）】"
    lines = [header]
    cue_ids: list[str] = []
    total_len = len(header)
    for cue in cues[:MAX_ACTIVE_CUES]:
        line = f"- {_normalize_text(cue.get('text') or '', limit=MAX_CUE_CHARS)}"
        hint = str(cue.get("trigger_hint") or "").strip()
        if hint and total_len + len(line) + len(hint) + 4 <= max_chars:
            line += f"（{hint}）"
        if total_len + len(line) + 1 > max_chars:
            if len(lines) == 1:
                lines.append(line[: max(10, max_chars - total_len - 2)] + "…")
                cue_ids.append(str(cue.get("cue_id") or ""))
            break
        lines.append(line)
        total_len += len(line) + 1
        cue_ids.append(str(cue.get("cue_id") or ""))

    if len(lines) <= 1:
        return {"text": "", "cue_ids": [], "used_fallback": False}
    return {
        "text": "\n".join(lines),
        "cue_ids": [cid for cid in cue_ids if cid and not cid.startswith("fallback:")],
        "used_fallback": used_fallback,
    }
