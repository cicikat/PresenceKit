"""
core/memory/user_hidden_state.py
================================
Phase 0 schema stub — User Hidden State System

=== FIELD ADMISSION TEST ===

  A field belongs in User Hidden State only if it describes the USER'S OWN
  psycho-physical constitution — something that remains meaningful regardless
  of which companion object is involved.

  Ask: "If the companion object changes, does this value reset to zero?"
    YES → it is relationship state. Do NOT put it here.
    NO  → it may belong here.

  Admitted:
    embodied_ease     — user's baseline ease/tension in body-intimate contexts.
                        A constitution-level set-point; regresses to center, not 0.

  Rejected (belong in a future relationship_state module):
    body_familiarity       — resets when the companion changes → relationship state.
    somatic_familiarity    — same reason → relationship state.

=== SECURITY BOUNDARIES (MUST READ BEFORE EXTENDING) ===

  Phase 0 scope:
    - Data structures, constants, function signatures, docstrings only.
    - No pipeline wiring.
    - No disk I/O.
    - No Dream writeback of any kind.
    - No WriteEnvelope stamp emitted here.
    - No direct memory / mood / profile / event_log writes.

  Write permissions:
    - DREAM_DIRECT_WRITABLE   = frozenset()   # Dream cannot directly mutate any field.
    - DIRECT_MEMORY_WRITABLE  = frozenset()   # This module does not write memory.
    - DIRECT_MOOD_WRITABLE    = frozenset()   # This module does not write mood.
    - DIRECT_PROFILE_WRITABLE = frozenset()   # This module does not write profile.
    - DIRECT_EVENT_LOG_WRITABLE = frozenset() # This module does not write event_log.

  Future persistence path:
    - All persistent writes must flow through the Reality-side integrator,
      which must obtain a WriteEnvelope with can_write_memory=True before
      calling any mutating function defined here.
    - Dream-derived update sources (DREAM_AFTERGLOW, DREAM_IMPRESSION,
      DREAM_BODY_EVENT) may only enter via the Reality-side integrator at
      Dream exit — never from within a live Dream turn.

  Sensor / Watch:
    - SENSOR_SIGNAL is defined as an UpdateSource for future extensibility.
    - In Phase 0 and until an explicit WriteEnvelope with can_write_memory=True
      is granted, sensor/watch raw signals must NOT affect long-term state.
    - Do not assume heart-rate, screen text, or activity data auto-enters
      persistent state.

  Render tags:
    - <say> / <thought> / <narration> are desktop render structures.
    - This module must not use render tags as evidence for hidden-state updates.
    - Only stripped plain-text or structured events should be used.

  QQ channel isolation:
    - DREAM_ACTIVE / DREAM_CLOSING: QQ owner messages are rejected upstream.
    - No logic in this module may depend on "QQ补消息 during Dream."

  data/chars retirement:
    - This module must not reference data/chars/{char_id}.
    - Future path access must use user_memory_root(...) — not wired in Phase 0.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional
from core.data_paths import DEFAULT_CHAR_ID

_log = logging.getLogger("core.memory.user_hidden_state")

# ── A. UpdateSource ────────────────────────────────────────────────────────────


class UpdateSource(str, Enum):
    """Origin of a state-mutation event.

    SENSOR_SIGNAL is defined for future extensibility only.
    Phase 0 rule: sensor signals are untrusted by default and must not
    directly write long-term state without an explicit WriteEnvelope grant.
    """

    INIT = "init"
    """Initial value at construction — no external influence."""

    REALITY_BEHAVIOR = "reality_behavior"
    """Observed behavior during a Reality (non-Dream) turn."""

    DREAM_AFTERGLOW = "dream_afterglow"
    """Emotional residue computed after Dream exit.
    Must enter via Reality-side integrator only."""

    DREAM_IMPRESSION = "dream_impression"
    """Distilled impression extracted from Dream transcript.
    Must enter via Reality-side integrator only."""

    DREAM_BODY_EVENT = "dream_body_event"
    """Body-state event that occurred during Dream session.
    Must enter via Reality-side integrator only."""

    SENSOR_SIGNAL = "sensor_signal"
    """Raw sensor / watch signal (heart-rate, screen text, activity, etc.).

    UNTRUSTED by default.  Writing long-term state from this source
    requires an explicit WriteEnvelope with can_write_memory=True,
    granted by the Reality-side integrator — never auto-granted.
    """

    TIME_DECAY = "time_decay"
    """Passive decay applied by the scheduler tick."""

    CONSOLIDATION = "consolidation"
    """Baseline consolidation pass (Reality-side only)."""


# ── B. Dataclasses ─────────────────────────────────────────────────────────────


@dataclass
class ScalarState:
    """A single clamped scalar with provenance metadata.

    value is kept in [SCALAR_MIN, SCALAR_MAX] (0.0–100.0).
    last_updated is an ISO-8601 UTC string or None if never updated.
    """

    value: float = 0.0
    last_updated: Optional[str] = None
    last_update_source: UpdateSource = UpdateSource.INIT
    # schema v2：证据化。evidence 为环形缓冲（EVIDENCE_MAX 条），每条
    # {at, source, event_type, delta, ref}，不存原文/命中词。
    evidence: list[dict] = field(default_factory=list)
    # 最近一次「非衰减、非合并」更新时间；衰减单独记在 last_decay_at。
    last_confirmed_at: Optional[str] = None
    last_decay_at: Optional[str] = None


@dataclass
class BodyMemoryEntry:
    """One conditioned body-cue → response association.

    weight is in [WEIGHT_MIN, WEIGHT_MAX] (0.0–1.0).
    Entries below MEMORY_EVICT_EPS are eligible for eviction.
    """

    cue: str = ""
    response_tag: str = ""
    weight: float = 0.0
    created_at: str = ""
    last_reinforced: str = ""


@dataclass
class SensitivityState:
    """Physical sensitivity expressed as two scalars.

    baseline — slow-moving population-level norm.
    current  — fast-moving session-level value that regresses toward baseline.
    """

    baseline: ScalarState = field(default_factory=ScalarState)
    current: ScalarState = field(default_factory=ScalarState)


@dataclass
class TouchNeedState:
    """Affective touch-need state.

    baseline — individual touch-appetite set-point.
    deficit  — accumulated unmet touch need; decays with time.
    """

    baseline: ScalarState = field(default_factory=ScalarState)
    deficit: ScalarState = field(default_factory=ScalarState)


@dataclass
class BodyMemory:
    """Collection of conditioned body-cue entries with a fixed capacity.

    When entries exceed max_entries, the lowest-weight entry is evicted.
    """

    entries: list[BodyMemoryEntry] = field(default_factory=list)
    max_entries: int = 32


@dataclass
class UserHiddenState:
    """Top-level container for all user hidden state.

    schema_version must be bumped on any breaking field change.
    last_decay_tick is an ISO-8601 UTC string of the most recent
    time-decay pass, or None if decay has never run.

    Immutability contract for Phase 0:
      No field in this object may be written directly by Dream turns,
      sensor signals, render-tag parsers, or QQ message handlers.
      All mutations must go through the Reality-side integrator with
      an explicit WriteEnvelope grant.
    """

    sensitivity: SensitivityState = field(default_factory=SensitivityState)
    touch_need: TouchNeedState = field(default_factory=TouchNeedState)
    embodied_ease: ScalarState = field(default_factory=ScalarState)
    body_memory: BodyMemory = field(default_factory=BodyMemory)
    last_decay_tick: Optional[str] = None
    schema_version: int = 2
    # 运行时标记，不序列化：磁盘数据来自未来版本时为 True，store 拒绝写回，避免覆盖真实文件。
    read_only: bool = False


class HiddenStateVersionError(ValueError):
    """磁盘 schema_version 高于当前代码支持的版本（未来版本）。"""

    def __init__(self, found: Any, supported: int):
        super().__init__(f"hidden_state schema_version {found!r} > supported {supported}")
        self.found = found
        self.supported = supported


def _migrate_v1_to_v2(data: dict[str, Any]) -> dict[str, Any]:
    """v1 → v2：每个 scalar 补 evidence=[] / last_confirmed_at / last_decay_at。

    last_confirmed_at 取原 last_updated（原 source 不是 time_decay / consolidation 时），否则为空。
    """
    def _fix(raw: Any) -> Any:
        if not isinstance(raw, dict):
            return raw
        raw = dict(raw)
        src = raw.get("last_update_source")
        raw.setdefault("evidence", [])
        if "last_confirmed_at" not in raw:
            raw["last_confirmed_at"] = (
                raw.get("last_updated")
                if src not in ("time_decay", "consolidation", "init") else None
            )
        raw.setdefault("last_decay_at", None)
        return raw

    out = dict(data)
    for grp, keys in (("sensitivity", ("baseline", "current")), ("touch_need", ("baseline", "deficit"))):
        g = out.get(grp)
        if isinstance(g, dict):
            g = dict(g)
            for k in keys:
                if k in g:
                    g[k] = _fix(g[k])
            out[grp] = g
    if "embodied_ease" in out:
        out["embodied_ease"] = _fix(out["embodied_ease"])
    return out


# 版本迁移表：_MIGRATIONS[v] 把 v 版 dict 升级为 v+1 版 dict。
_MIGRATIONS: dict[int, Any] = {1: _migrate_v1_to_v2}

# ── 证据化常量（schema v2）──
EVIDENCE_MAX: int = 12
"""每个 scalar 的 evidence 环形缓冲上限。"""
CONFIDENCE_RECENT_DAYS: float = 14.0
"""n_recent 统计窗口：只数最近这么多天内的 evidence。"""
CONFIDENCE_FULL_COUNT: float = 5.0
"""n_recent 达到该条数时「证据量」因子封顶为 1。"""
CONFIDENCE_CONFIRM_TAU_DAYS: float = 7.0
"""距最近一次确认的指数衰减时间常数（天）。
confidence = min(1, n_recent / FULL_COUNT) * exp(-days_since_confirmed / TAU)，
表示「对该估计值的可信度」，不是「强度」。"""


# ── C. Constants ───────────────────────────────────────────────────────────────

# Scalar range
SCALAR_MIN: float = 0.0
SCALAR_MAX: float = 100.0
SCALAR_CENTER: float = 50.0

# Weight range for body-memory entries
WEIGHT_MIN: float = 0.0
WEIGHT_MAX: float = 1.0

# Half-life constants (days)
CURRENT_SENS_REGRESS_HL_DAYS: float = 5.0      # current sensitivity → baseline
SENS_BASELINE_CENTER_HL_DAYS: float = 180.0    # sensitivity baseline → center
TOUCH_DEFICIT_DECAY_HL_DAYS: float = 10.0      # touch deficit → 0
TOUCH_BASELINE_CENTER_HL_DAYS: float = 180.0   # touch baseline → center
EMBODIED_EASE_CENTER_HL_DAYS: float = 90.0     # embodied_ease → SCALAR_CENTER (constitution regression)
MEMORY_EXTINCTION_HL_DAYS: float = 45.0        # body-memory weight decay

# Learning / nudge limits
BASELINE_LEARN_RATE: float = 0.02              # fraction moved per event
MAX_NUDGE_PER_EVENT: float = 6.0               # max single-event delta on any scalar
DREAM_GATE_MIN: float = 0.2                    # minimum Dream-derived update gate
DREAM_GATE_MAX: float = 0.4                    # maximum Dream-derived update gate

# Afterglow TTL
AFTERGLOW_TTL_HOURS: float = 8.0
"""Maximum age (hours) for an afterglow residue to be considered valid.
Residues older than this are rejected by read_afterglow_residue() and
integrate_afterglow() alike."""

# Body memory capacity
BODY_MEMORY_MAX_ENTRIES: int = 32
MEMORY_EVICT_EPS: float = 0.05                 # weight threshold for eviction eligibility

# Write-permission frozensets (all empty — this module has no write authority)
DREAM_DIRECT_WRITABLE: frozenset[str] = frozenset()
"""No field may be written directly from a live Dream turn."""

DIRECT_MEMORY_WRITABLE: frozenset[str] = frozenset()
"""This module does not write to the memory subsystem."""

DIRECT_MOOD_WRITABLE: frozenset[str] = frozenset()
"""This module does not write to mood_state."""

DIRECT_PROFILE_WRITABLE: frozenset[str] = frozenset()
"""This module does not write to user_profile."""

DIRECT_EVENT_LOG_WRITABLE: frozenset[str] = frozenset()
"""This module does not write to event_log."""


# ── D. Default constructor ─────────────────────────────────────────────────────


def default_hidden_state() -> UserHiddenState:
    """Return a zero/center UserHiddenState with no provenance.

    Default values:
      sensitivity.baseline  = 50  (SCALAR_CENTER)
      sensitivity.current   = 50
      touch_need.baseline   = 50
      touch_need.deficit    = 0
      embodied_ease         = 50  (SCALAR_CENTER — constitution neutral)
      body_memory           = empty, max_entries=BODY_MEMORY_MAX_ENTRIES

    This function does not write memory, mood, profile, or event_log.
    It emits no WriteEnvelope stamp.
    """
    return UserHiddenState(
        sensitivity=SensitivityState(
            baseline=ScalarState(value=SCALAR_CENTER, last_update_source=UpdateSource.INIT),
            current=ScalarState(value=SCALAR_CENTER, last_update_source=UpdateSource.INIT),
        ),
        touch_need=TouchNeedState(
            baseline=ScalarState(value=SCALAR_CENTER, last_update_source=UpdateSource.INIT),
            deficit=ScalarState(value=0.0, last_update_source=UpdateSource.INIT),
        ),
        embodied_ease=ScalarState(value=SCALAR_CENTER, last_update_source=UpdateSource.INIT),
        body_memory=BodyMemory(entries=[], max_entries=BODY_MEMORY_MAX_ENTRIES),
        last_decay_tick=None,
        schema_version=2,
    )


# ── E. Primitive helpers ───────────────────────────────────────────────────────

def to_dict(state: UserHiddenState) -> dict[str, Any]:
    """Serialize UserHiddenState to a JSON-compatible dict.

    Does NOT write to disk.  Does NOT write memory, mood, profile, or event_log.
    Caller is responsible for persistence via WriteEnvelope-gated path.
    """
    def _scalar(s: ScalarState) -> dict[str, Any]:
        return {
            "value": s.value,
            "last_updated": s.last_updated,
            "last_update_source": s.last_update_source.value,
            "evidence": [dict(e) for e in s.evidence],
            "last_confirmed_at": s.last_confirmed_at,
            "last_decay_at": s.last_decay_at,
        }

    def _entry(e: BodyMemoryEntry) -> dict[str, Any]:
        return {
            "cue": e.cue,
            "response_tag": e.response_tag,
            "weight": e.weight,
            "created_at": e.created_at,
            "last_reinforced": e.last_reinforced,
        }

    return {
        "schema_version": state.schema_version,
        "last_decay_tick": state.last_decay_tick,
        "sensitivity": {
            "baseline": _scalar(state.sensitivity.baseline),
            "current": _scalar(state.sensitivity.current),
        },
        "touch_need": {
            "baseline": _scalar(state.touch_need.baseline),
            "deficit": _scalar(state.touch_need.deficit),
        },
        "embodied_ease": _scalar(state.embodied_ease),
        "body_memory": {
            "entries": [_entry(e) for e in state.body_memory.entries],
            "max_entries": state.body_memory.max_entries,
        },
    }


def from_dict(data: dict[str, Any]) -> UserHiddenState:
    """Deserialize a dict (from to_dict) back to UserHiddenState.

    Does NOT read from disk.  Does NOT write memory, mood, profile, or event_log.
    Unknown keys are ignored; missing keys fall back to default_hidden_state values.

    schema_version missing  → logs warning, proceeds with lenient deserialization.
    schema_version < current → 依次经 _MIGRATIONS 升级。
    schema_version > current → raise HiddenStateVersionError（调用方不得覆盖原文件）。
    """
    if not isinstance(data, dict):
        _log.warning("[user_hidden_state] from_dict: expected dict, got %r — returning default", type(data).__name__)
        return default_hidden_state()

    defaults = default_hidden_state()

    if "schema_version" not in data:
        _log.warning("[user_hidden_state] from_dict: schema_version key missing — proceeding with lenient deserialization")
    else:
        sv = data["schema_version"]
        try:
            sv_int = int(sv)
        except (TypeError, ValueError):
            _log.warning("[user_hidden_state] from_dict: schema_version %r not an int — returning default", sv)
            return default_hidden_state()
        if sv_int > defaults.schema_version:
            _log.warning(
                "[user_hidden_state] from_dict: schema_version mismatch (got %r, supported %r) — future version",
                sv, defaults.schema_version,
            )
            raise HiddenStateVersionError(sv, defaults.schema_version)
        while sv_int < defaults.schema_version:
            mig = _MIGRATIONS.get(sv_int)
            if mig is None:
                _log.warning("[user_hidden_state] from_dict: no migration from v%r — returning default", sv_int)
                return default_hidden_state()
            data = mig(dict(data))
            sv_int += 1
            data["schema_version"] = sv_int

    def _scalar(raw: Any, dflt: ScalarState) -> ScalarState:
        if not isinstance(raw, dict):
            return dflt
        try:
            source_str = raw.get("last_update_source", dflt.last_update_source.value)
            try:
                source = UpdateSource(source_str)
            except ValueError:
                source = dflt.last_update_source
            ev_raw = raw.get("evidence", [])
            evidence = [
                {
                    "at": str(e.get("at") or ""),
                    "source": str(e.get("source") or ""),
                    "event_type": str(e.get("event_type") or ""),
                    "delta": float(e.get("delta") or 0.0),
                    "ref": str(e.get("ref") or ""),
                }
                for e in (ev_raw if isinstance(ev_raw, list) else [])
                if isinstance(e, dict)
            ][-EVIDENCE_MAX:]
            return ScalarState(
                value=float(raw.get("value", dflt.value)),
                last_updated=raw.get("last_updated", dflt.last_updated),
                last_update_source=source,
                evidence=evidence,
                last_confirmed_at=raw.get("last_confirmed_at"),
                last_decay_at=raw.get("last_decay_at"),
            )
        except Exception:
            return dflt

    def _entry(raw: Any) -> Optional[BodyMemoryEntry]:
        if not isinstance(raw, dict):
            return None
        try:
            return BodyMemoryEntry(
                cue=str(raw.get("cue", "")),
                response_tag=str(raw.get("response_tag", "")),
                weight=float(raw.get("weight", 0.0)),
                created_at=str(raw.get("created_at", "")),
                last_reinforced=str(raw.get("last_reinforced", "")),
            )
        except Exception:
            return None

    sens_raw = data.get("sensitivity")
    if not isinstance(sens_raw, dict):
        sens_raw = {}
    sensitivity = SensitivityState(
        baseline=_scalar(sens_raw.get("baseline"), defaults.sensitivity.baseline),
        current=_scalar(sens_raw.get("current"), defaults.sensitivity.current),
    )

    tn_raw = data.get("touch_need")
    if not isinstance(tn_raw, dict):
        tn_raw = {}
    touch_need = TouchNeedState(
        baseline=_scalar(tn_raw.get("baseline"), defaults.touch_need.baseline),
        deficit=_scalar(tn_raw.get("deficit"), defaults.touch_need.deficit),
    )

    embodied_ease = _scalar(data.get("embodied_ease"), defaults.embodied_ease)

    bm_raw = data.get("body_memory")
    if isinstance(bm_raw, dict):
        entries_raw = bm_raw.get("entries", [])
        entries = [e for e in (_entry(r) for r in (entries_raw if isinstance(entries_raw, list) else [])) if e is not None]
        try:
            max_entries = int(bm_raw.get("max_entries", defaults.body_memory.max_entries))
        except (TypeError, ValueError):
            max_entries = defaults.body_memory.max_entries
    else:
        entries = []
        max_entries = defaults.body_memory.max_entries

    sv_out = data.get("schema_version", defaults.schema_version)
    try:
        sv_out = int(sv_out)
    except (TypeError, ValueError):
        sv_out = defaults.schema_version

    return UserHiddenState(
        sensitivity=sensitivity,
        touch_need=touch_need,
        embodied_ease=embodied_ease,
        body_memory=BodyMemory(entries=entries, max_entries=max_entries),
        last_decay_tick=data.get("last_decay_tick", defaults.last_decay_tick),
        schema_version=sv_out,
    )
