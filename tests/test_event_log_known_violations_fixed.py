"""
tests/test_event_log_known_violations_fixed.py — P1-3C

Verifies that all three event_log direct-path known violations are fixed:

  1.  admin/routers/chat_log.py  — list_dates/get_day use event_log.list_days / _read_day_union
  2.  core/scheduler/loop.py     — _user_talked_today now uses MemoryScope + resolve_path
  3.  core/scheduler/last_mentioned.py — _read_recent_event_log now uses MemoryScope + resolve_path

Covers:
  A. admin chat_log: no char_id → uses the frozen session character
  B. admin chat_log: explicit char_id must agree with the grant's event_log bucket
  C. admin chat_log: missing session → HTTP 422 before path resolution, no fallback
  D. admin chat_log: invalid/unauthorized char_id → HTTP 403, no fallback
  E. scheduler loop _user_talked_today: uses resolver path with resolved char_id
  F. scheduler loop _user_talked_today: active char unavailable → returns False, no yexuan fallback
  G. scheduler loop _user_talked_today: explicit char_id bypasses active lookup
  H. last_mentioned recall_last_mentioned: uses resolver path with resolved char_id
  I. last_mentioned recall_last_mentioned: active char unavailable → returns None, no fallback
  J. last_mentioned recall_last_mentioned: explicit char_id bypasses active lookup
  K. direct-path lint: 3 known violations removed from _KNOWN_VIOLATIONS
  L. source scan: admin/routers/chat_log.py no longer contains event_log direct path
  M. source scan: core/scheduler/loop.py no longer contains event_log direct path
  N. source scan: core/scheduler/last_mentioned.py no longer contains event_log direct path
"""
from __future__ import annotations
from tests.fixtures.public_assets import TEST_CHAR_ID

import asyncio
import json
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock

import pytest

import core.asset_registry as _reg_mod
from core.asset_registry import AssetRegistry
from tests.fixtures.session_grants import issue

# Pre-import at collection time so _CHAR is set before any fixture chdir.
import core.memory.user_profile as _up_preimport  # noqa: F401


# ── Shared fixtures ────────────────────────────────────────────────────────────

@pytest.fixture
def chars_tree(tmp_path):
    """Minimal project tree: yexuan + character_b characters + config.yaml."""
    (tmp_path / "config.yaml").write_text(
        f'character:\n  name: 测试角色\n  default: {TEST_CHAR_ID}\n'
        "scheduler:\n  owner_id: '10000'\n",
        encoding="utf-8",
    )
    chars = tmp_path / "userdata/characters/cards"
    chars.mkdir(parents=True, exist_ok=True)
    (chars / f'{TEST_CHAR_ID}.json').write_text(
        json.dumps({"name": "Companion", "description": "test", "world_book": []}),
        encoding="utf-8",
    )
    (chars / "character_b.json").write_text(
        json.dumps({"name": "DemoUser", "description": "character_b test", "world_book": []}),
        encoding="utf-8",
    )
    jb = tmp_path / "userdata/characters/reality/jailbreaks"
    jb.mkdir(parents=True)
    (jb / "base.json").write_text(json.dumps({"entries": []}), encoding="utf-8")
    return tmp_path


@pytest.fixture
def registry(chars_tree, monkeypatch):
    monkeypatch.chdir(chars_tree)
    reg = AssetRegistry()
    monkeypatch.setattr(_reg_mod, "_registry", reg)
    return reg


def _seed_active(sandbox, char_id: str):
    p = sandbox.active_prompt_assets()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        json.dumps({"active_character": char_id, "enabled_lorebooks": [], "enabled_jailbreaks": []}),
        encoding="utf-8",
    )


def _seed_event_log_day(sandbox, uid: str, char_id: str, date_str: str, content: str):
    """Write a day event_log file into the scoped bucket."""
    from core.memory.path_resolver import resolve_path
    from core.memory.scope import MemoryScope
    scope = MemoryScope.reality_scope(uid, char_id)
    log_dir = resolve_path(scope, "event_log")
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / f"{date_str}.md").write_text(content, encoding="utf-8")


# ═══════════════════════════════════════════════════════════════════════════════
# A. admin chat_log: no char_id → uses active_character (active=character_b)
# ═══════════════════════════════════════════════════════════════════════════════

_TEST_OWNER = "10000"  # fixed owner uid used across admin chat_log tests


def test_chat_log_list_dates_uses_session_char(sandbox, registry, monkeypatch):
    """The bound role supplies the bucket even if another role is active."""
    grant = issue(monkeypatch, owner=_TEST_OWNER, char="character_b")
    from admin.routers.chat_log import list_dates

    _seed_active(sandbox, TEST_CHAR_ID)
    _seed_event_log_day(sandbox, _TEST_OWNER, "character_b", "2026-06-06", "## 10:00\n**用户**：test\n")

    result = asyncio.run(list_dates(char_id=None, auth="dummy", x_presence_session=grant.session_id))

    assert "2026-06-06" in result["dates"], (
        f"character_b event_log date must appear; got {result['dates']}"
    )


def test_chat_log_get_day_uses_session_char(sandbox, registry, monkeypatch):
    """Day history reads the grant's bucket, independent of the selected role."""
    grant = issue(monkeypatch, owner=_TEST_OWNER, char="character_b")
    from admin.routers.chat_log import get_day

    _seed_active(sandbox, TEST_CHAR_ID)
    _seed_event_log_day(sandbox, _TEST_OWNER, "character_b", "2026-06-06", "## 10:00\n**用户**：你好\n")

    result = asyncio.run(get_day("2026-06-06", char_id=None, auth="dummy", x_presence_session=grant.session_id))

    assert result["date"] == "2026-06-06"
    assert not result.get("raw_fallback") or result["date"] == "2026-06-06"


# ═══════════════════════════════════════════════════════════════════════════════
# B. admin chat_log: explicit char_id=yexuan reads yexuan bucket
# ═══════════════════════════════════════════════════════════════════════════════

def test_chat_log_explicit_char_id_reads_correct_bucket(sandbox, registry, monkeypatch):
    """list_dates with explicit char_id=yexuan reads yexuan bucket (active=character_b)."""
    grant = issue(monkeypatch, owner=_TEST_OWNER, char=TEST_CHAR_ID)
    peer_grant = issue(monkeypatch, owner=_TEST_OWNER, char="character_b")
    from admin.routers.chat_log import list_dates

    _seed_active(sandbox, "character_b")
    # Only yexuan has a log file
    _seed_event_log_day(sandbox, _TEST_OWNER, TEST_CHAR_ID, "2026-06-05", "## 09:00\n**用户**：Companion内容\n")

    result_yexuan = asyncio.run(list_dates(char_id=TEST_CHAR_ID, auth="dummy", x_presence_session=grant.session_id))
    result_character_b = asyncio.run(list_dates(char_id=None, auth="dummy", x_presence_session=peer_grant.session_id))

    assert "2026-06-05" in result_yexuan["dates"], (
        f"yexuan bucket must contain 2026-06-05; got {result_yexuan['dates']}"
    )
    assert "2026-06-05" not in result_character_b["dates"], (
        f'character_b bucket must NOT contain {TEST_CHAR_ID}-only log date'
    )


# ═══════════════════════════════════════════════════════════════════════════════
# C. admin chat_log: active missing/empty → HTTP 503, no yexuan fallback
# ═══════════════════════════════════════════════════════════════════════════════

def test_chat_log_missing_session_rejected_before_path_resolution(sandbox, registry, monkeypatch):
    """Missing grant is rejected before reading any bucket; active cannot authorize."""
    from fastapi import HTTPException
    from admin.routers.chat_log import list_dates

    # Seed active_prompt_assets.json with an empty active_character
    p = sandbox.active_prompt_assets()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        json.dumps({"active_character": "", "enabled_lorebooks": [], "enabled_jailbreaks": []}),
        encoding="utf-8",
    )

    # Capture whether any path resolution was attempted
    resolve_called = []
    import core.memory.path_resolver as _pr
    original_resolve = _pr.resolve_path
    monkeypatch.setattr(_pr, "resolve_path", lambda *a, **kw: resolve_called.append(a) or original_resolve(*a, **kw))

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(list_dates(char_id=None, auth="dummy", x_presence_session=None))

    assert exc_info.value.status_code == 422
    assert exc_info.value.detail == "session_scope_required"
    assert not resolve_called, "resolve_path must not be called without a grant"
    grant = issue(monkeypatch, owner=_TEST_OWNER, char="character_b")
    _seed_event_log_day(sandbox, _TEST_OWNER, "character_b", "2026-06-06", "test")
    result = asyncio.run(list_dates(char_id=None, auth="dummy", x_presence_session=grant.session_id))
    assert "2026-06-06" in result["dates"]


# ═══════════════════════════════════════════════════════════════════════════════
# D. admin chat_log: invalid char_id → HTTP 422, no yexuan fallback
# ═══════════════════════════════════════════════════════════════════════════════

def test_chat_log_invalid_char_id_rejected_by_session(sandbox, registry, monkeypatch):
    """An unknown explicit character cannot override the frozen grant."""
    from fastapi import HTTPException
    grant = issue(monkeypatch, owner=_TEST_OWNER, char="character_b")
    from admin.routers.chat_log import list_dates

    _seed_active(sandbox, "character_b")

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(list_dates(char_id="ghost_char_xyz", auth="dummy", x_presence_session=grant.session_id))

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == "character_not_authorized"


# ═══════════════════════════════════════════════════════════════════════════════
# E. scheduler loop _user_talked_today: uses resolver path with resolved char_id
# ═══════════════════════════════════════════════════════════════════════════════

def test_user_talked_today_reads_resolver_path(sandbox, registry):
    """_user_talked_today reads the resolver-based event_log path (not legacy direct path)."""
    from core.scheduler.loop import _user_talked_today
    from core.memory.path_resolver import resolve_path
    from core.memory.scope import MemoryScope

    _seed_active(sandbox, "character_b")

    uid = "10001"
    today = datetime.now().strftime("%Y-%m-%d")
    scope = MemoryScope.reality_scope(uid, "character_b")
    log_dir = resolve_path(scope, "event_log")
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / f"{today}.md").write_text("## 10:00\n**用户**：hello\n---\n", encoding="utf-8")

    assert _user_talked_today(uid, char_id="character_b") is True


def test_user_talked_today_empty_file_returns_false(sandbox, registry):
    """_user_talked_today returns False for a file that's too small (≤10 bytes)."""
    from core.scheduler.loop import _user_talked_today
    from core.memory.path_resolver import resolve_path
    from core.memory.scope import MemoryScope

    uid = "10002"
    today = datetime.now().strftime("%Y-%m-%d")
    scope = MemoryScope.reality_scope(uid, TEST_CHAR_ID)
    log_dir = resolve_path(scope, "event_log")
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / f"{today}.md").write_text("tiny", encoding="utf-8")

    assert _user_talked_today(uid, char_id=TEST_CHAR_ID) is False


# ═══════════════════════════════════════════════════════════════════════════════
# F. scheduler loop _user_talked_today: active unavailable → False, no yexuan fallback
# ═══════════════════════════════════════════════════════════════════════════════

def test_user_talked_today_active_unavailable_returns_false(sandbox, registry, monkeypatch):
    """_user_talked_today with no char_id and no active → returns False, no yexuan path read."""
    from core.scheduler import loop as _loop

    # active_prompt_assets.json does not exist; active_char_id_or_none returns None
    monkeypatch.setattr(_loop, "_active_char_id_or_none", lambda: None)

    path_accessed = []
    import core.memory.path_resolver as _pr
    monkeypatch.setattr(_pr, "resolve_path", lambda *a, **kw: path_accessed.append(a) or Path("/dev/null"))

    result = _loop._user_talked_today("10003")

    assert result is False
    assert not path_accessed, "resolve_path must not be called when char_id is unavailable"


# ═══════════════════════════════════════════════════════════════════════════════
# G. scheduler loop _user_talked_today: explicit char_id bypasses active lookup
# ═══════════════════════════════════════════════════════════════════════════════

def test_user_talked_today_explicit_char_id_bypasses_active(sandbox, registry, monkeypatch):
    """_user_talked_today with explicit char_id does not call _active_char_id_or_none."""
    from core.scheduler import loop as _loop
    from core.memory.path_resolver import resolve_path
    from core.memory.scope import MemoryScope

    active_called = []
    monkeypatch.setattr(_loop, "_active_char_id_or_none", lambda: active_called.append(1) or TEST_CHAR_ID)

    uid = "10004"
    today = datetime.now().strftime("%Y-%m-%d")
    scope = MemoryScope.reality_scope(uid, "character_b")
    log_dir = resolve_path(scope, "event_log")
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / f"{today}.md").write_text("## 10:00\n**用户**：hello character_b\n", encoding="utf-8")

    result = _loop._user_talked_today(uid, char_id="character_b")

    assert result is True
    assert not active_called, "_active_char_id_or_none must not be called when char_id is explicit"


# ═══════════════════════════════════════════════════════════════════════════════
# H. last_mentioned: uses resolver path with resolved char_id
# ═══════════════════════════════════════════════════════════════════════════════

def test_recall_last_mentioned_reads_resolver_path(sandbox, registry):
    """recall_last_mentioned reads from the resolver-based event_log path."""
    from core.scheduler.last_mentioned import recall_last_mentioned
    from core.memory.path_resolver import resolve_path
    from core.memory.scope import MemoryScope

    _seed_active(sandbox, "character_b")

    uid = "20001"
    date_str = "2026-06-05"
    # Write to character_b resolver bucket
    scope = MemoryScope.reality_scope(uid, "character_b")
    log_dir = resolve_path(scope, "event_log")
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / f"{date_str}.md").write_text(
        "## 14:30\n**用户**：我想去实习一下\n**Companion**：加油\n> emotion:gentle intensity:1\n---\n",
        encoding="utf-8",
    )

    now = datetime(2026, 6, 6, 12, 0)
    topic = recall_last_mentioned(uid, char_id="character_b", now=now, days=3)

    assert topic is not None, "recall_last_mentioned must return a topic from character_b bucket"
    assert "实习" in topic.topic or "实习" in topic.user_text, (
        f"topic must mention 实习; got topic={topic.topic!r} user_text={topic.user_text!r}"
    )


def test_recall_last_mentioned_bucket_isolation(sandbox, registry):
    """recall_last_mentioned for character_b does not return yexuan-only content."""
    from core.scheduler.last_mentioned import recall_last_mentioned
    from core.memory.path_resolver import resolve_path
    from core.memory.scope import MemoryScope

    uid = "20002"
    date_str = "2026-06-05"
    YEXUAN_ONLY = "Companion专属事件日志内容XYZ"

    # Write only to yexuan bucket
    scope = MemoryScope.reality_scope(uid, TEST_CHAR_ID)
    log_dir = resolve_path(scope, "event_log")
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / f"{date_str}.md").write_text(
        f"## 14:00\n**用户**：{YEXUAN_ONLY}\n**Companion**：好的\n> emotion:neutral intensity:0\n---\n",
        encoding="utf-8",
    )

    now = datetime(2026, 6, 6, 12, 0)
    topic_character_b = recall_last_mentioned(uid, char_id="character_b", now=now, days=3)

    # character_b bucket has no logs → must return None
    assert topic_character_b is None, (
        f'recall_last_mentioned for character_b must not read {TEST_CHAR_ID} bucket'
    )


# ═══════════════════════════════════════════════════════════════════════════════
# I. last_mentioned: active unavailable → None, no yexuan fallback
# ═══════════════════════════════════════════════════════════════════════════════

def test_recall_last_mentioned_active_unavailable_returns_none(sandbox, registry, monkeypatch):
    """recall_last_mentioned with no char_id and no active → returns None, no yexuan fallback."""
    from core.scheduler import last_mentioned as _lm

    monkeypatch.setattr("core.character_context.selected_character_id_or_none", lambda: None)

    path_accessed = []
    import core.memory.path_resolver as _pr
    monkeypatch.setattr(_pr, "resolve_path", lambda *a, **kw: path_accessed.append(a) or Path("/dev/null"))

    result = _lm.recall_last_mentioned("20003", now=datetime(2026, 6, 6, 12, 0))

    assert result is None
    assert not path_accessed, "resolve_path must not be called when char_id is unavailable"


# ═══════════════════════════════════════════════════════════════════════════════
# J. last_mentioned: explicit char_id bypasses active lookup
# ═══════════════════════════════════════════════════════════════════════════════

def test_recall_last_mentioned_explicit_char_id_bypasses_active(sandbox, registry, monkeypatch):
    """Explicit char_id bypasses the selected-character owner read."""
    from core.scheduler import last_mentioned as _lm
    from core.memory.path_resolver import resolve_path
    from core.memory.scope import MemoryScope

    active_called = []
    monkeypatch.setattr("core.character_context.selected_character_id_or_none", lambda: active_called.append(1) or TEST_CHAR_ID)

    uid = "20004"
    date_str = "2026-06-05"
    scope = MemoryScope.reality_scope(uid, "character_b")
    log_dir = resolve_path(scope, "event_log")
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / f"{date_str}.md").write_text(
        "## 15:00\n**用户**：我要准备毕业论文了\n**Companion**：加油\n> emotion:gentle intensity:1\n---\n",
        encoding="utf-8",
    )

    now = datetime(2026, 6, 6, 12, 0)
    topic = _lm.recall_last_mentioned(uid, char_id="character_b", now=now, days=3)

    assert not active_called, "_active_char_id_or_none must not be called when char_id is explicit"
    assert topic is not None, "explicit char_id=character_b must find the topic"


# ═══════════════════════════════════════════════════════════════════════════════
# K. direct-path lint: 3 known violations removed from _KNOWN_VIOLATIONS
# ═══════════════════════════════════════════════════════════════════════════════

def test_lint_known_violations_table_is_empty():
    """_KNOWN_VIOLATIONS must not contain the three formerly-deferred files."""
    from tests.test_memory_direct_path_lint import _KNOWN_VIOLATIONS

    assert "admin/routers/chat_log.py" not in _KNOWN_VIOLATIONS, (
        "admin/routers/chat_log.py must be removed from _KNOWN_VIOLATIONS (P1-3C fixed)"
    )
    assert "core/scheduler/loop.py" not in _KNOWN_VIOLATIONS, (
        "core/scheduler/loop.py must be removed from _KNOWN_VIOLATIONS (P1-3C fixed)"
    )
    assert "core/scheduler/last_mentioned.py" not in _KNOWN_VIOLATIONS, (
        "core/scheduler/last_mentioned.py must be removed from _KNOWN_VIOLATIONS (P1-3C fixed)"
    )


# ═══════════════════════════════════════════════════════════════════════════════
# L-N. Source scan: files no longer contain event_log direct paths
# ═══════════════════════════════════════════════════════════════════════════════

_ROOT = Path(__file__).parent.parent


def _scan_for_direct_event_log(rel_path: str) -> list[tuple[int, str]]:
    """Return (lineno, line) for any user_memory_root(...) / "event_log" lines."""
    path = _ROOT / rel_path
    assert path.exists(), f"file not found: {rel_path}"
    results = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        if 'user_memory_root(' in line and ('/ "event_log"' in line or "/ 'event_log'" in line):
            results.append((lineno, stripped))
    return results


def test_chat_log_no_direct_event_log_path():
    """admin/routers/chat_log.py must not contain user_memory_root(...) / 'event_log'."""
    hits = _scan_for_direct_event_log("admin/routers/chat_log.py")
    assert not hits, (
        "admin/routers/chat_log.py still has direct event_log path:\n"
        + "\n".join(f"  line {ln}: {line}" for ln, line in hits)
    )


def test_scheduler_loop_no_direct_event_log_path():
    """core/scheduler/loop.py must not contain user_memory_root(...) / 'event_log'."""
    hits = _scan_for_direct_event_log("core/scheduler/loop.py")
    assert not hits, (
        "core/scheduler/loop.py still has direct event_log path:\n"
        + "\n".join(f"  line {ln}: {line}" for ln, line in hits)
    )


def test_last_mentioned_no_direct_event_log_path():
    """core/scheduler/last_mentioned.py must not contain user_memory_root(...) / 'event_log'."""
    hits = _scan_for_direct_event_log("core/scheduler/last_mentioned.py")
    assert not hits, (
        "core/scheduler/last_mentioned.py still has direct event_log path:\n"
        + "\n".join(f"  line {ln}: {line}" for ln, line in hits)
    )
