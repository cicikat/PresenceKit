"""Pure mutation primitives for the user hidden-state model; no persistence wiring."""
from __future__ import annotations

import logging
import math
from datetime import datetime

from core.memory.user_hidden_state_schema import *  # noqa: F401,F403

_log = logging.getLogger("core.memory.user_hidden_state")

def _clamp(value: float, lo: float = SCALAR_MIN, hi: float = SCALAR_MAX) -> float:
    """Return value clamped to [lo, hi].

    Pure function.  No state mutation.  No I/O.
    """
    return max(lo, min(hi, value))


def _half_life_factor(elapsed_days: float, half_life_days: float) -> float:
    """Return the fraction of original magnitude remaining after elapsed_days.

    Uses: factor = 0.5 ^ (elapsed_days / half_life_days)
    Returns 1.0 if half_life_days <= 0 (no decay).
    Returns 1.0 if elapsed_days < 0 (negative time is ignored).
    Pure function.  No state mutation.  No I/O.
    """
    if half_life_days <= 0.0 or elapsed_days <= 0.0:
        return 1.0
    return math.pow(0.5, elapsed_days / half_life_days)


def _regress(
    current: float,
    target: float,
    elapsed_days: float,
    half_life_days: float,
) -> float:
    """Move current toward target using exponential half-life decay.

    Returns current + (target - current) * (1 - half_life_factor).
    Pure function.  No state mutation.  No I/O.
    """
    factor = _half_life_factor(elapsed_days, half_life_days)
    return current + (target - current) * (1.0 - factor)


def _logistic_step(x: float, center: float = SCALAR_CENTER, steepness: float = 0.1) -> float:
    """Map x through a logistic sigmoid centered at `center`.

    Returns a value in (0, 1).
    Used for gate calculations (e.g., DREAM_GATE_MIN/MAX scaling).
    Pure function.  No state mutation.  No I/O.
    """
    return 1.0 / (1.0 + math.exp(-steepness * (x - center)))


def _parse_iso_timestamp(value: str) -> datetime:
    """Parse an ISO-8601 timestamp, including the Python 3.10 UTC ``Z`` form.

    ``datetime.fromisoformat`` only gained direct support for a trailing ``Z``
    in Python 3.11.  Keep the compatibility translation in one helper so the
    decay and afterglow readers share the same timestamp contract while
    retaining native handling for explicit offsets and invalid input.
    """
    if not isinstance(value, str):
        raise TypeError("timestamp must be a string")
    if value.endswith("Z"):
        value = f"{value[:-1]}+00:00"
    return datetime.fromisoformat(value)


def apply_time_decay(state: UserHiddenState, now: str) -> UserHiddenState:
    """Apply passive time-based decay to all scalar fields.

    Caller MUST hold a WriteEnvelope with can_write_memory=True before
    invoking this function and persisting the returned state.
    This function itself does not emit a WriteEnvelope stamp.
    It does not write memory, mood, profile, or event_log.

    Dream-derived sources must not call this directly;
    decay is applied by the Reality-side scheduler tick only.

    First-run (last_decay_tick is None): sets last_decay_tick = now, no value changes.
    Clock-rollback (elapsed_days < 0): clamped to 0, no decay applied.
    """
    if state.last_decay_tick is None:
        state.last_decay_tick = now
        return state

    try:
        elapsed_days = (
            _parse_iso_timestamp(now) - _parse_iso_timestamp(state.last_decay_tick)
        ).total_seconds() / 86400.0
    except (ValueError, TypeError):
        elapsed_days = 0.0

    if elapsed_days < 0.0:
        elapsed_days = 0.0

    # sensitivity.current → baseline
    state.sensitivity.current.value = _clamp(_regress(
        state.sensitivity.current.value,
        state.sensitivity.baseline.value,
        elapsed_days, CURRENT_SENS_REGRESS_HL_DAYS,
    ))
    state.sensitivity.current.last_updated = now
    state.sensitivity.current.last_decay_at = now

    # sensitivity.baseline → SCALAR_CENTER
    state.sensitivity.baseline.value = _clamp(_regress(
        state.sensitivity.baseline.value,
        SCALAR_CENTER, elapsed_days, SENS_BASELINE_CENTER_HL_DAYS,
    ))
    state.sensitivity.baseline.last_updated = now
    state.sensitivity.baseline.last_decay_at = now

    # touch_need.deficit → 0
    state.touch_need.deficit.value = _clamp(_regress(
        state.touch_need.deficit.value,
        0.0, elapsed_days, TOUCH_DEFICIT_DECAY_HL_DAYS,
    ))
    state.touch_need.deficit.last_updated = now
    state.touch_need.deficit.last_decay_at = now

    # touch_need.baseline → SCALAR_CENTER
    state.touch_need.baseline.value = _clamp(_regress(
        state.touch_need.baseline.value,
        SCALAR_CENTER, elapsed_days, TOUCH_BASELINE_CENTER_HL_DAYS,
    ))
    state.touch_need.baseline.last_updated = now
    state.touch_need.baseline.last_decay_at = now

    # embodied_ease → SCALAR_CENTER
    state.embodied_ease.value = _clamp(_regress(
        state.embodied_ease.value,
        SCALAR_CENTER, elapsed_days, EMBODIED_EASE_CENTER_HL_DAYS,
    ))
    state.embodied_ease.last_updated = now
    state.embodied_ease.last_decay_at = now

    # body_memory weights → 0 (weights decay but entries are NOT evicted here)
    for entry in state.body_memory.entries:
        entry.weight = _clamp(
            _regress(entry.weight, 0.0, elapsed_days, MEMORY_EXTINCTION_HL_DAYS),
            lo=WEIGHT_MIN, hi=WEIGHT_MAX,
        )

    state.last_decay_tick = now
    return state


def nudge_current_sensitivity(
    state: UserHiddenState,
    delta: float,
    source: UpdateSource,
    now: str,
) -> UserHiddenState:
    """Nudge sensitivity.current by delta, clamped to scalar range.

    Caller MUST hold a WriteEnvelope with can_write_memory=True.
    This function does not emit a WriteEnvelope stamp.
    It does not write memory, mood, profile, or event_log.

    Dream-derived sources (DREAM_AFTERGLOW, DREAM_IMPRESSION,
    DREAM_BODY_EVENT) must only enter via the Reality-side integrator
    at Dream exit — never from a live Dream turn.

    SENSOR_SIGNAL source is accepted as an argument type but must NOT
    be passed unless the caller's WriteEnvelope explicitly grants
    can_write_memory=True for sensor paths.
    """
    if not isinstance(source, UpdateSource):
        raise TypeError(f"source must be UpdateSource, got {type(source).__name__}")
    delta = _clamp(delta, lo=-MAX_NUDGE_PER_EVENT, hi=MAX_NUDGE_PER_EVENT)
    state.sensitivity.current.value = _clamp(state.sensitivity.current.value + delta)
    state.sensitivity.current.last_updated = now
    state.sensitivity.current.last_update_source = source
    return state


def accrue_touch_deficit(
    state: UserHiddenState,
    elapsed_days: float,
    now: str,
) -> UserHiddenState:
    """Increase touch deficit based on elapsed time without touch contact.

    Caller MUST hold a WriteEnvelope with can_write_memory=True.
    This function does not emit a WriteEnvelope stamp.
    It does not write memory, mood, profile, or event_log.

    elapsed_days <= 0 → no-op (no stamp, no mutation).
    """
    if elapsed_days <= 0.0:
        return state
    accrual_per_day = SCALAR_MAX / TOUCH_DEFICIT_DECAY_HL_DAYS  # ~10 points/day
    delta = _clamp(accrual_per_day * elapsed_days, lo=0.0, hi=SCALAR_MAX)
    state.touch_need.deficit.value = _clamp(state.touch_need.deficit.value + delta)
    state.touch_need.deficit.last_updated = now
    state.touch_need.deficit.last_update_source = UpdateSource.REALITY_BEHAVIOR
    return state


def discharge_touch_deficit(
    state: UserHiddenState,
    amount: float,
    source: UpdateSource,
    now: str,
) -> UserHiddenState:
    """Reduce touch deficit by amount (positive amount means deficit decreases).

    Caller MUST hold a WriteEnvelope with can_write_memory=True.
    This function does not emit a WriteEnvelope stamp.
    It does not write memory, mood, profile, or event_log.
    """
    if not isinstance(source, UpdateSource):
        raise TypeError(f"source must be UpdateSource, got {type(source).__name__}")
    state.touch_need.deficit.value = _clamp(state.touch_need.deficit.value - amount)
    state.touch_need.deficit.last_updated = now
    state.touch_need.deficit.last_update_source = source
    return state


def nudge_embodied_ease(
    state: UserHiddenState,
    delta: float,
    source: UpdateSource,
    now: str,
) -> UserHiddenState:
    """Nudge embodied_ease by delta, clamped to scalar range.

    embodied_ease is the user's baseline ease/tension constitution in body-intimate
    contexts.  It regresses toward SCALAR_CENTER (50), not toward 0.

    What this field MEANS:
      "When body-intimate dimensions arise, how readily does this user relax
       at a constitutional level?"

    What this field does NOT mean:
      "How familiar is this user with their companion's body?"
      Relationship-specific somatic familiarity must NOT be written here.

    Call restrictions:
      - Only the Reality-side integrator may call this, after obtaining a
        WriteEnvelope with can_write_memory=True.
      - Dream turns must NOT call this directly.
      - Pure "familiarity with companion's body" exposure must NOT be written here.
      - Baseline / long-term updates must go through consolidation or an
        envelope-gated integrator, not ad-hoc nudges.

    This function does not emit a WriteEnvelope stamp.
    It does not write memory, mood, profile, or event_log.

    Dream-derived sources (DREAM_AFTERGLOW, DREAM_IMPRESSION, DREAM_BODY_EVENT)
    must only enter via the Reality-side integrator at Dream exit.
    """
    if not isinstance(source, UpdateSource):
        raise TypeError(f"source must be UpdateSource, got {type(source).__name__}")
    delta = _clamp(delta, lo=-MAX_NUDGE_PER_EVENT, hi=MAX_NUDGE_PER_EVENT)
    state.embodied_ease.value = _clamp(state.embodied_ease.value + delta)
    state.embodied_ease.last_updated = now
    state.embodied_ease.last_update_source = source
    return state


def reinforce_body_memory(
    state: UserHiddenState,
    cue: str,
    response_tag: str,
    strength: float,
    source: UpdateSource,
    now: str,
) -> UserHiddenState:
    """Upsert a body-memory entry and reinforce its weight.

    If cue already exists, updates weight and last_reinforced.
    If cue is new and body_memory is full, evicts the lowest-weight entry
    that is below MEMORY_EVICT_EPS; if none qualifies, the new entry is dropped.

    Phase 1 requirement:
      Caller MUST hold a WriteEnvelope with can_write_memory=True.
      This function does not emit a WriteEnvelope stamp.
      It does not write memory, mood, profile, or event_log.

    Dream-derived sources must only enter via Reality-side integrator at exit.
    SENSOR_SIGNAL must not be passed without explicit WriteEnvelope grant.

    Long-term layer: valid write path is integrate_body_cue* (Reality-side, Phase 3+).
    """
    if not isinstance(source, UpdateSource):
        raise TypeError(f"source must be UpdateSource, got {type(source).__name__}")

    cue_norm = cue.strip().lower()
    if not cue_norm:
        return state  # empty cue → no-op, no error

    strength = _clamp(strength, lo=WEIGHT_MIN, hi=WEIGHT_MAX)

    existing = next(
        (e for e in state.body_memory.entries if e.cue.strip().lower() == cue_norm),
        None,
    )

    if existing is not None:
        old_w = existing.weight
        existing.weight = _clamp(
            old_w + strength * (WEIGHT_MAX - old_w), lo=WEIGHT_MIN, hi=WEIGHT_MAX
        )
        existing.last_reinforced = now
        existing.response_tag = response_tag
        return state

    new_entry = BodyMemoryEntry(
        cue=cue_norm,
        response_tag=response_tag,
        weight=strength,
        created_at=now,
        last_reinforced=now,
    )

    if len(state.body_memory.entries) < state.body_memory.max_entries:
        state.body_memory.entries.append(new_entry)
        return state

    # Capacity full: evict weakest entry below MEMORY_EVICT_EPS
    evict_candidates = [e for e in state.body_memory.entries if e.weight < MEMORY_EVICT_EPS]
    if not evict_candidates:
        _log.debug(
            "[body_memory] capacity full, no evictable entry — new cue '%s' dropped", cue_norm
        )
        return state

    weakest = min(evict_candidates, key=lambda e: e.weight)
    state.body_memory.entries.remove(weakest)
    state.body_memory.entries.append(new_entry)
    return state


def consolidate_baselines(
    state: UserHiddenState,
    now: str,
) -> UserHiddenState:
    """Nudge sensitivity and touch baselines toward SCALAR_CENTER.

    Intended for infrequent consolidation runs (weekly/monthly).

    Caller MUST hold a WriteEnvelope with can_write_memory=True.
    This function does not emit a WriteEnvelope stamp.
    It does not write memory, mood, profile, or event_log.
    Must not be triggered from within a Dream turn.

    Nudges baselines toward SCALAR_CENTER by BASELINE_LEARN_RATE per call.
    Does not touch sensitivity.current, deficit, embodied_ease, or body_memory.
    """
    sens_b = state.sensitivity.baseline
    sens_b.value = _clamp(sens_b.value + BASELINE_LEARN_RATE * (SCALAR_CENTER - sens_b.value))
    sens_b.last_updated = now
    sens_b.last_update_source = UpdateSource.CONSOLIDATION

    tn_b = state.touch_need.baseline
    tn_b.value = _clamp(tn_b.value + BASELINE_LEARN_RATE * (SCALAR_CENTER - tn_b.value))
    tn_b.last_updated = now
    tn_b.last_update_source = UpdateSource.CONSOLIDATION

    return state
