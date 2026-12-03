"""
core/memory/fixation_pipeline.py — 信息固化显式 pipeline

三个具名 job，每个有明确触发条件、输入、输出、幂等保证、可观测日志：

  capture_turn         — 同步写 short_term + event_log（含 turn_id 血缘）
  summarize_to_midterm — LLM 压缩单轮到 mid_term（slow_queue handler）
  reflect_to_episodic  — mid_term 列表 → episodic entry（slow_queue handler）

晋升关系：turn → mid_term → episodic → identity
所有 IO 走 core/sandbox.get_paths()，写入用 core/safe_write，锁用 core/memory/locks。
"""

import json
import logging
import math
import re
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

from core.error_handler import log_error
from core.memory.path_resolver import resolve_path
from core.memory.scope import MemoryScope, require_character_id
from core.safe_write import rotate_jsonl_if_needed, safe_append_jsonl, safe_write_json, safe_write_text
from core.sandbox import get_paths
from core.data_paths import DEFAULT_CHAR_ID

logger = logging.getLogger(__name__)

# ── 薄门面：实现已拆分到 fixation_state / fixation_capture / fixation_midterm /
# fixation_episodic / fixation_identity 五个同级模块；此处仅 re-export，
# 保证既有导入与 tests monkeypatch（patch 本模块属性）继续生效。
from core.memory.fixation_state import (_HIGH_STRENGTH_THRESHOLD, _CONSOLIDATE_MIN_HIGH_DAYS, _CONSOLIDATE_MIN_STRENGTH_ACC, _CONSOLIDATE_MIN_HOURS, _CONSOLIDATE_MIN_EPISODIC_COUNT, _STATE_DEFAULTS, _episode_day, _state_read_file, _state_write_file, _load_fixation_state, _save_fixation_state, _refresh_fixation_from_evidence, _enqueue_identity_if_due, _should_consolidate, _log_fixation, _WEEKDAY_BY_CN, _DATE_MDY_RE, _validate_growth_content, _TRIGGER_AUDIT_EXTRA_FIELDS, _forward_audit_extras, _bounded_audit_text, _write_trigger_audit_log, _get_scope_from_payload)
from core.memory.fixation_capture import (CONVERSATIONAL_TRIGGERS, _append_event_ledger, capture_turn, handler_capture_turn_retry)
from core.memory.fixation_midterm import (_RUN_CALM_CLOSE_TURNS, _RUN_MAX_LEN, _RUN_IDLE_SECONDS, summarize_to_midterm, _complete_summary_followups, _QUOTE_PER_MSG, _QUOTE_TOTAL, _is_low_conf_voice, _collect_user_quotes, _enqueue_emotional_run, _advance_emotional_run, close_stale_emotional_run, handler_summarize_to_midterm)
from core.memory.fixation_episodic import (_EPISODE_KINDS, _EPISODE_OUTCOMES, _REPAIR_LOOKBACK_SECONDS, _CLOSURE_MATCH_WINDOW_SECONDS, _RESOLVED_STRENGTH_FLOOR, _REFLECT_PROMPT_TEMPLATE, _REFLECT_RUN_ADDENDUM, _validate_episode, _parse_turn_ms, _derive_occurred_at, _batch_occurred_at, _parse_event_time_hint, _resolve_matching_open_episodes, _find_core_duplicate, _attach_repair_to_conflict, reflect_to_episodic, handler_reflect_to_episodic, handler_storyline_evicted_input)
from core.memory.fixation_identity import (_COUNTER_EVIDENCE_HALFLIFE_DAYS, _IDENTITY_SYSTEM_PROMPT, _decay_counter_evidence, _synthesize_identity, consolidate_to_identity, handler_consolidate_to_identity)

__all__ = [
    '_HIGH_STRENGTH_THRESHOLD',
    '_CONSOLIDATE_MIN_HIGH_DAYS',
    '_CONSOLIDATE_MIN_STRENGTH_ACC',
    '_CONSOLIDATE_MIN_HOURS',
    '_CONSOLIDATE_MIN_EPISODIC_COUNT',
    '_STATE_DEFAULTS',
    '_episode_day',
    '_state_read_file',
    '_state_write_file',
    '_load_fixation_state',
    '_save_fixation_state',
    '_refresh_fixation_from_evidence',
    '_enqueue_identity_if_due',
    '_should_consolidate',
    '_log_fixation',
    '_WEEKDAY_BY_CN',
    '_DATE_MDY_RE',
    '_validate_growth_content',
    '_TRIGGER_AUDIT_EXTRA_FIELDS',
    '_forward_audit_extras',
    '_bounded_audit_text',
    '_write_trigger_audit_log',
    '_get_scope_from_payload',
    'CONVERSATIONAL_TRIGGERS',
    '_append_event_ledger',
    'capture_turn',
    'handler_capture_turn_retry',
    '_RUN_CALM_CLOSE_TURNS',
    '_RUN_MAX_LEN',
    '_RUN_IDLE_SECONDS',
    'summarize_to_midterm',
    '_complete_summary_followups',
    '_QUOTE_PER_MSG',
    '_QUOTE_TOTAL',
    '_is_low_conf_voice',
    '_collect_user_quotes',
    '_enqueue_emotional_run',
    '_advance_emotional_run',
    'close_stale_emotional_run',
    'handler_summarize_to_midterm',
    '_EPISODE_KINDS',
    '_EPISODE_OUTCOMES',
    '_REPAIR_LOOKBACK_SECONDS',
    '_CLOSURE_MATCH_WINDOW_SECONDS',
    '_RESOLVED_STRENGTH_FLOOR',
    '_REFLECT_PROMPT_TEMPLATE',
    '_REFLECT_RUN_ADDENDUM',
    '_validate_episode',
    '_parse_turn_ms',
    '_derive_occurred_at',
    '_batch_occurred_at',
    '_parse_event_time_hint',
    '_resolve_matching_open_episodes',
    '_find_core_duplicate',
    '_attach_repair_to_conflict',
    'reflect_to_episodic',
    'handler_reflect_to_episodic',
    'handler_storyline_evicted_input',
    '_COUNTER_EVIDENCE_HALFLIFE_DAYS',
    '_IDENTITY_SYSTEM_PROMPT',
    '_decay_counter_evidence',
    '_synthesize_identity',
    'consolidate_to_identity',
    'handler_consolidate_to_identity',
]
