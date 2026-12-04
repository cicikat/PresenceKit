"""Episodic memory compatibility facade. Implementations live in focused modules."""

import json
import logging
import math
import re
import time
import uuid
from datetime import datetime
from pathlib import Path

from core.memory.scope import MemoryScope, require_character_id
from core.memory.path_resolver import resolve_path
from core.sandbox import safe_user_id
from core.safe_write import safe_write_json
from core.llm_output_validator import record_failure
from core.data_paths import DEFAULT_CHAR_ID

logger = logging.getLogger(__name__)
_RETRIEVAL_BOOST_BASE = 0.15
_DECAY_BASE_RATE = 0.03
_OUTCOME_ZH = {"repaired": "已和好", "clarified": "已说清楚", "unresolved": "尚未解决", "paused": "暂时搁置"}
_REPAIR_OUTCOMES = ("repaired", "clarified")
_RECENT_DAYS = 3
_MID_DAYS = 30

class EpisodicCorruptError(Exception):
    """Raised when episodic.json exists but cannot be parsed."""

from core.memory import episodic_store as _store_impl
from core.memory import episodic_write as _write_impl
from core.memory import episodic_retrieval as _retrieval_impl
from core.memory import episodic_spontaneous as _spontaneous_impl
from core.memory import episodic_prompt as _prompt_impl

# Keep class and mutable module state identity, while function globals point here so
# legacy monkeypatches (time.time, _load_memories, _save_memories, etc.) remain live.
for _impl in (_store_impl, _write_impl, _retrieval_impl, _spontaneous_impl, _prompt_impl):
    for _name, _value in vars(_impl).items():
        if not _name.startswith('__') and (_name.startswith('_') or callable(_value)):
            globals().setdefault(_name, _value)
EpisodicCorruptError = _store_impl.EpisodicCorruptError
from core.facade_compat import bind_module_functions
bind_module_functions(globals(), _store_impl, _write_impl, _retrieval_impl, _spontaneous_impl, _prompt_impl)
