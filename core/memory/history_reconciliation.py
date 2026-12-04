"""Compatibility facade for history reconciliation.

Public imports and module-level monkeypatch seams are retained; implementation
functions resolve globals dynamically through this module.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from core.memory.path_resolver import resolve_path
from core.memory.scope import MemoryScope
from core.safe_write import safe_write_json

SCHEMA_VERSION = "memory-history-inventory.v2"
SOURCES = ("event_store", "event_log", "mid_term", "episodic", "storyline", "user_identity")
STATES = ("pending", "running", "committed", "retryable_failed", "deferred", "excluded")
RULES_VERSION = "history-reconciliation-rules.v1"
FIRST_NIGHT_WINDOW_SECONDS = 30 * 24 * 3600
CALIBRATION_SCHEMA = "memory-history-calibration.v1"
ADMISSION_SCHEMA = "memory-history-admission.v1"
DEFAULT_COLD_THEME_SHARE = 0.25
HEADROOM_RATE = 0.25
HEADROOM_FAIL = 0.15
HEADROOM_FOREGROUND = 0.20
QUALITY_CLASSES = (
    "duplicate_facts", "feeling_as_fact", "false_discard",
    "classification_fragmentation", "stale_conclusion",
)
RESTORE_STRATEGIES = ("verified_snapshot_rollback",)
PRECONDITION_KEYS = ("brief_258_b_e", "recovery_drill", "spot_check")
_DAY_NAME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.md$")
_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_OFFSET_RE = re.compile(r"^UTC([+-])(\d{2}):(\d{2})$")
_KNOWN_ZONE_OFFSETS = {
    "UTC": 0, "Etc/UTC": 0, "Asia/Shanghai": 8 * 3600,
    "Asia/Hong_Kong": 8 * 3600, "Asia/Taipei": 8 * 3600,
    "Asia/Tokyo": 9 * 3600, "America/New_York": -5 * 3600,
}

from core.memory import reconciliation_inventory as _inventory_impl
from core.memory import reconciliation_manifest as _manifest_impl
from core.memory import reconciliation_runner as _runner_impl
from core.memory import reconciliation_calibration as _calibration_impl
from core.memory import reconciliation_reporting as _reporting_impl
from core.memory import reconciliation_backup as _backup_impl
from core.facade_compat import bind_module_functions

bind_module_functions(globals(), _inventory_impl, _manifest_impl, _runner_impl, _calibration_impl, _reporting_impl, _backup_impl)
