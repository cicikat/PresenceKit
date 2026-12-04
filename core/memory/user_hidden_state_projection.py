"""Evidence views and read-only projections for user hidden state."""
from __future__ import annotations

import logging
import math
from datetime import datetime, timezone
from typing import Any, Optional
from core.data_paths import DEFAULT_CHAR_ID
from core.memory.user_hidden_state_schema import *  # noqa: F401,F403
from core.memory.user_hidden_state_dynamics import _parse_iso_timestamp

_log = logging.getLogger("core.memory.user_hidden_state")

FIELD_NAMES: tuple[str, ...] = (
    "sensitivity.baseline",
    "sensitivity.current",
    "touch_need.baseline",
    "touch_need.deficit",
    "embodied_ease",
)


def _scalar_by_field(state: UserHiddenState, field_name: str) -> Optional[ScalarState]:
    return {
        "sensitivity.baseline": state.sensitivity.baseline,
        "sensitivity.current": state.sensitivity.current,
        "touch_need.baseline": state.touch_need.baseline,
        "touch_need.deficit": state.touch_need.deficit,
        "embodied_ease": state.embodied_ease,
    }.get(field_name)


def append_evidence(
    state: UserHiddenState,
    field_name: str,
    *,
    at: str,
    source: str,
    event_type: str,
    delta: float,
    ref: str = "",
) -> None:
    """向 scalar 追加一条证据（环形缓冲 EVIDENCE_MAX），并刷新 last_confirmed_at。

    只存 ID/指标，不存原文。未知字段（如 body_memory）静默忽略。
    """
    sc = _scalar_by_field(state, field_name)
    if sc is None:
        return
    sc.evidence.append({
        "at": at,
        "source": str(source or ""),
        "event_type": str(event_type or ""),
        "delta": round(float(delta), 4),
        "ref": str(ref or ""),
    })
    if len(sc.evidence) > EVIDENCE_MAX:
        del sc.evidence[: len(sc.evidence) - EVIDENCE_MAX]
    sc.last_confirmed_at = at


def scalar_view(state: UserHiddenState, field_name: str, now: Optional[str] = None) -> dict[str, Any]:
    """读时计算的派生视图（不持久化）。

    confidence = min(1, n_recent / 5) * exp(-days_since_confirmed / 7)；
    无 last_confirmed_at → 0。evidence_refs / counterevidence_refs 按 delta 方向与
    「value 相对中性值的偏离方向」是否同号分组（sensitivity.current 以 baseline 为中性，
    deficit 以 0 为中性，其余以 SCALAR_CENTER）。
    """
    sc = _scalar_by_field(state, field_name)
    if sc is None:
        raise KeyError(field_name)
    if now is None:
        now = datetime.now(timezone.utc).isoformat()
    try:
        now_dt = _parse_iso_timestamp(now)
    except (TypeError, ValueError):
        now_dt = datetime.now(timezone.utc)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)

    def _age_days(ts: Any) -> Optional[float]:
        if not ts:
            return None
        try:
            dt = _parse_iso_timestamp(str(ts))
        except (TypeError, ValueError):
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return max(0.0, (now_dt - dt).total_seconds() / 86400.0)

    n_recent = 0
    for e in sc.evidence:
        age = _age_days(e.get("at"))
        if age is not None and age <= CONFIDENCE_RECENT_DAYS:
            n_recent += 1
    since = _age_days(sc.last_confirmed_at)
    if since is None:
        confidence = 0.0
    else:
        confidence = min(1.0, n_recent / CONFIDENCE_FULL_COUNT) * math.exp(-since / CONFIDENCE_CONFIRM_TAU_DAYS)

    if field_name == "sensitivity.current":
        neutral = state.sensitivity.baseline.value
    elif field_name == "touch_need.deficit":
        neutral = 0.0
    else:
        neutral = SCALAR_CENTER
    dev = sc.value - neutral
    sign = 1 if dev > 0 else (-1 if dev < 0 else 0)
    evidence_refs: list[str] = []
    counter_refs: list[str] = []
    update_source: Optional[str] = None
    for e in sc.evidence:
        d = float(e.get("delta") or 0.0)
        ref = e.get("ref") or ""
        if e.get("source") not in ("time_decay", "consolidation"):
            update_source = e.get("source") or update_source
        if not ref or d == 0.0 or sign == 0:
            continue
        (evidence_refs if (d > 0) == (sign > 0) else counter_refs).append(ref)
    return {
        "value": sc.value,
        "confidence": round(confidence, 4),
        "evidence_refs": evidence_refs,
        "counterevidence_refs": counter_refs,
        "last_confirmed_at": sc.last_confirmed_at,
        "update_source": update_source,
    }


def confidence_gating_settings() -> tuple[bool, float]:
    """读取 hidden_state.confidence_gating / min_confidence（默认关 / 0.3）；fail-open 为关。"""
    try:
        from core.config_loader import get_config
        cfg = (get_config() or {}).get("hidden_state") or {}
        enabled = bool(cfg.get("confidence_gating", False))
        min_conf = float(cfg.get("min_confidence", 0.3))
        return enabled, min_conf
    except Exception:
        return False, 0.3


# ── G. Input event dataclasses ─────────────────────────────────────────────────


@dataclass
class DreamBodyStateEvent:
    """Body-state snapshot captured during a Dream session.

    All fields are raw Dream-internal measurements.
    This dataclass must NOT be consumed directly by any write path.
    It must pass through the Reality-side integrator at Dream exit,
    which is responsible for gating with WriteEnvelope.

    No direct write authority — DREAM_DIRECT_WRITABLE = frozenset().
    """

    heat: float = 0.0
    sensitivity: float = 0.0
    tension: float = 0.0
    arousal: float = 0.0
    duration_min: float = 0.0


@dataclass
class AfterglowResidueInput:
    """Emotional afterglow residue computed after Dream session ends.

    Must enter hidden-state update pipeline only via Reality-side integrator.
    Must not be applied during an active or closing Dream turn.
    """

    emotional_tags: list[str] = field(default_factory=list)
    tone: str = ""
    age_hours: float = 0.0
    mode: str = "sandbox"  # "sandbox" | "mirror" (Brief 90 §3) — provenance only, no gating effect


@dataclass
class ImpressionInput:
    """Distilled impression from a Dream transcript.

    Must enter hidden-state update pipeline only via Reality-side integrator.
    impression_text is stripped plain-text — render tags must be removed upstream.
    """

    impression_text: str = ""
    emotional_tags: list[str] = field(default_factory=list)
    weight: float = 0.0


@dataclass
class SensorSignalInput:
    """Raw sensor / watch signal.

    UNTRUSTED BY DEFAULT.
    This dataclass defines structure only.
    It is NOT wired to any write path in Phase 0.

    Phase 1+ rule: consuming code must hold a WriteEnvelope with
    can_write_memory=True (sensor-granted) before passing this to any
    mutating function.  sensor/watch raw signals may NEVER auto-enter
    long-term state without explicit envelope approval.
    """

    signal_type: str = ""
    value: float = 0.0
    confidence: float = 0.0
    age_seconds: float = 0.0


@dataclass
class IntegratorInput:
    """Aggregated input bundle for the Reality-side integrator.

    The Reality-side integrator is the only authorised entry point for
    turning these inputs into hidden-state mutations.  It is responsible
    for validating and stamping a WriteEnvelope before calling any
    mutating function in this module.

    All Dream-derived fields (body_event, afterglow, impression) must
    only be populated at Dream exit — never during an active Dream turn.
    sensor_signal must be treated as untrusted unless the integrator's
    WriteEnvelope explicitly grants can_write_memory=True.
    reality_signals is a free-form dict for future Reality-turn data.
    now is an ISO-8601 UTC timestamp string.
    """

    body_event: Optional[DreamBodyStateEvent] = None
    afterglow: Optional[AfterglowResidueInput] = None
    impression: Optional[ImpressionInput] = None
    sensor_signal: Optional[SensorSignalInput] = None
    reality_signals: dict[str, Any] = field(default_factory=dict)
    now: str = ""


# ── H. Reader / projection ────────────────────────────────────────────────────

# Bucket thresholds (shared by to_dream_snapshot helpers)
_SNAPSHOT_BUCKET_LOW: float = 35.0
_SNAPSHOT_BUCKET_HIGH: float = 65.0
_SNAPSHOT_TOP_CUES: int = 5


def read_afterglow_residue(uid: str, now: str, *, char_id: str = DEFAULT_CHAR_ID) -> Optional[AfterglowResidueInput]:
    """Return the most recent afterglow residue for uid if within TTL, else None.

    Phase 5 implementation.  Reads from disk via the store (lazy import to
    keep schema module import-order safe).  Applies TTL check (AFTERGLOW_TTL_HOURS).

    Contract:
      - Read-only.  Does NOT write memory, mood, profile, or event_log.
      - Does NOT emit a WriteEnvelope stamp.
      - If the stored residue is absent, corrupt, or expired → returns None.
      - age_hours on the returned object reflects elapsed time since creation.
      - Must not be called from within a live Dream turn.

    TTL window: 0 ~ AFTERGLOW_TTL_HOURS (8 h).  Residues older than TTL
    are silently discarded (returns None).
    """
    from core.memory.user_hidden_state_store import _load_afterglow_raw as _load  # lazy

    raw = _load(uid, char_id=char_id)
    if raw is None:
        return None

    created_at = raw.get("created_at")
    if not created_at:
        _log.debug("[afterglow] uid=%s: no created_at in stored residue — discarding", uid)
        return None

    try:
        age_hours = (
            _parse_iso_timestamp(now) - _parse_iso_timestamp(created_at)
        ).total_seconds() / 3600.0
    except (ValueError, TypeError) as exc:
        _log.warning("[afterglow] uid=%s: cannot parse timestamps (%s) — discarding", uid, exc)
        return None

    if age_hours > AFTERGLOW_TTL_HOURS:
        _log.debug(
            "[afterglow] uid=%s: TTL expired (%.2fh > %.0fh) — returning None",
            uid, age_hours, AFTERGLOW_TTL_HOURS,
        )
        return None

    try:
        return AfterglowResidueInput(
            emotional_tags=list(raw.get("emotional_tags", [])),
            tone=str(raw.get("tone", "")),
            age_hours=max(0.0, age_hours),
            mode=str(raw.get("mode") or "sandbox"),
        )
    except Exception as exc:
        _log.warning("[afterglow] uid=%s: failed to build AfterglowResidueInput: %s", uid, exc)
        return None


def to_dream_snapshot(state: UserHiddenState, now: str) -> dict[str, Any]:
    """Return a coarse-grained bucket snapshot suitable for Dream context injection.

    Contract:
      - Returns low-resolution buckets only (no precise scalar values exposed).
      - Does NOT modify state.
      - Does NOT connect to build_snapshot.
      - Does NOT write memory, mood, profile, or event_log.
      - Does NOT emit a WriteEnvelope stamp.

    SECURITY — fail-closed write-lock:
      DREAM_DIRECT_WRITABLE = frozenset() — no hidden-state field may be written
      from within a Dream turn.  This function is a READ-ONLY projection; it
      carries no WriteEnvelope authority.  All mutations must flow through the
      Reality-side integrator with can_write_memory=True.

      If an unexpected error occurs, a neutral mid/neutral snapshot is returned
      rather than raising, so Dream prompts degrade gracefully.

    Projection rules (Phase 2):
      中期层 → bucket strings only (no raw values):
        sensitivity.current  → "sensitivity"    low / mid / high
        touch_need.deficit   → "touch_appetite" low / mid / high
      长期层 → coarse label only (no raw numbers, no baseline values):
        embodied_ease        → "embodied_ease"  guarded / neutral / easy
        body_memory.entries  → "memory_cues"    top-N cue strings by weight
                                                (weights are NOT included)

    Return shape::

        {
            "sensitivity":     "low" | "mid" | "high",
            "touch_appetite":  "low" | "mid" | "high",
            "embodied_ease":   "guarded" | "neutral" | "easy",
            "memory_cues":     [str, ...],   # top cue strings by weight
        }

    Bucket thresholds:
      sensitivity / touch_appetite:
        low   < 35
        mid   35 – 65  (inclusive both ends)
        high  > 65
      embodied_ease (user's constitutional ease in body-intimate contexts):
        guarded  < 35   — tends toward tension / wariness
        neutral  35 – 65
        easy     > 65   — tends toward relaxed openness
    """
    # Fail-closed: any unexpected error returns a neutral mid/neutral snapshot
    # so the Dream LLM call is never blocked by state-projection errors.
    _NEUTRAL: dict[str, Any] = {
        "sensitivity": "mid",
        "touch_appetite": "mid",
        "embodied_ease": "neutral",
        "memory_cues": [],
    }

    def _lmh(v: float) -> str:
        if v < _SNAPSHOT_BUCKET_LOW:
            return "low"
        return "high" if v > _SNAPSHOT_BUCKET_HIGH else "mid"

    def _ease(v: float) -> str:
        if v < _SNAPSHOT_BUCKET_LOW:
            return "guarded"
        return "easy" if v > _SNAPSHOT_BUCKET_HIGH else "neutral"

    try:
        # 中期层 → buckets (raw values intentionally excluded from output)
        sensitivity_bucket = _lmh(state.sensitivity.current.value)
        appetite_bucket = _lmh(state.touch_need.deficit.value)
        # S5b：开启置信度门控后，证据不足的字段输出 "unknown"（消费端不渲染）
        _gate_on, _gate_min = confidence_gating_settings()
        if _gate_on:
            if scalar_view(state, "sensitivity.current", now)["confidence"] < _gate_min:
                sensitivity_bucket = "unknown"
            if scalar_view(state, "touch_need.deficit", now)["confidence"] < _gate_min:
                appetite_bucket = "unknown"

        # 长期层 → coarse label only (no raw numbers in output)
        ease_label = _ease(state.embodied_ease.value)

        # 长期层 → cue strings only, sorted by weight descending (no weights)
        top_cues = [
            e.cue
            for e in sorted(
                state.body_memory.entries,
                key=lambda e: e.weight,
                reverse=True,
            )[:_SNAPSHOT_TOP_CUES]
            if e.cue
        ]
    except Exception:
        _log.exception("[to_dream_snapshot] unexpected error — returning neutral snapshot")
        return dict(_NEUTRAL)

    return {
        "sensitivity": sensitivity_bucket,
        "touch_appetite": appetite_bucket,
        "embodied_ease": ease_label,
        "memory_cues": top_cues,
    }
