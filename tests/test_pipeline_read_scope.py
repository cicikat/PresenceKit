from tests.fixtures.public_assets import TEST_CHAR_ID
"""
tests/test_pipeline_read_scope.py

P0-T01: pipeline fetch_context() 读路径透传 char_id 验收测试

Covers:
1.  event_recall.fetch      receives scope.character_id=active_character_id
2.  user_profile.load       receives char_id=active_character_id
3.  mid_term.format_for_prompt  receives char_id=active_character_id
4.  short_term.load_for_prompt  receives char_id=active_character_id
5.  Episodic narratives are read only from the active character and owner
6.  user_identity.format_for_prompt  receives char_id=active_character_id
7.  impression_loader.load_impression_text  receives char_id=active_character_id
8.  Character switch: yexuan → character_b, fetch_context uses new id
9.  Invalid active_character: fetch_context raises, no reader called
"""

import asyncio
import json
import time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import core.asset_registry as _reg_mod
from core.asset_registry import AssetRegistry

# Import all reader modules at module level so their module-level init code
# (e.g. user_profile._CHAR = _char_name()) runs NOW while cwd == project root,
# not lazily inside tests after monkeypatch.chdir() has changed the directory.
import core.memory.event_log          # noqa: F401
import core.memory.user_profile       # noqa: F401
import core.memory.mid_term           # noqa: F401
import core.memory.short_term         # noqa: F401
import core.memory.episodic_memory    # noqa: F401
import core.memory.user_identity      # noqa: F401
import core.dream.impression_loader   # noqa: F401
import core.memory.group_context      # noqa: F401
import core.memory.diary_context      # noqa: F401
import core.tools.reminder            # noqa: F401
import core.memory.mood_state         # noqa: F401
import core.user_relation             # noqa: F401


# ── Fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture
def chars_tree(tmp_path):
    """Minimal characters/ tree with yexuan + character_b."""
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


def _make_pipeline(char_id: str, registry):
    from core.character_loader import load as _load
    from core.pipeline import Pipeline
    char = _load(char_id)
    lore = MagicMock()
    lore.match.return_value = ([], [])
    return Pipeline(char, lore_engine=lore, active_character_id=char_id)


def _write_active(sandbox, char_id: str):
    p = sandbox.active_prompt_assets()
    p.write_text(
        json.dumps({"active_character": char_id, "enabled_lorebooks": [], "enabled_jailbreaks": []}),
        encoding="utf-8",
    )


def _run_fetch(pipeline, user_id="u1", content="hello"):
    return asyncio.run(pipeline.context.fetch(user_id=user_id, content=content))


# ── Shared stub layer ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("next_id", [TEST_CHAR_ID, "character_b"])
async def test_inflight_context_keeps_lore_across_reload(sandbox, monkeypatch, registry, next_id):
    """A reload during embedding must not replace the lore used by an older turn."""
    from types import SimpleNamespace
    from core.pipeline import Pipeline
    from core.lore_engine import LoreEngine
    from core.memory.scope import MemoryScope
    from core.memory import embedding

    old_card = SimpleNamespace(name="Old fixture", world_book=[])
    old_lore = LoreEngine([{"keywords": ["fixture-keyword"], "content": "old lore"}])
    runtime = Pipeline(old_card, old_lore, active_character_id=TEST_CHAR_ID)
    _write_active(sandbox, TEST_CHAR_ID)
    _apply_base_stubs(monkeypatch)
    entered, release = asyncio.Event(), asyncio.Event()
    async def embed(texts):
        entered.set()
        await release.wait()
        return [[] for _ in texts]
    monkeypatch.setattr(embedding, "embed", embed)
    new_card = SimpleNamespace(name="New fixture", world_book=[
        {"keywords": ["fixture-keyword"], "content": "new lore"},
    ])
    monkeypatch.setattr("core.character_loader.load", lambda char_id: new_card)
    task = asyncio.create_task(runtime.context.fetch(
        "fixture-owner", "fixture-keyword details", frozen_scope=MemoryScope.reality_scope("fixture-owner", TEST_CHAR_ID),
    ))
    await asyncio.wait_for(entered.wait(), 3)
    runtime.character_state.reload_character(next_id)
    release.set()
    old = await asyncio.wait_for(task, 5)
    assert old["lore_entries"] == ["old lore"]
    assert old["_scoped_character"] is old_card
    new = await runtime.context.fetch(
        "fixture-owner", "fixture-keyword details", frozen_scope=MemoryScope.reality_scope("fixture-owner", next_id),
    )
    assert new["lore_entries"] == ["new lore"]
    assert new["_scoped_character"] is new_card


def test_failed_lore_reload_keeps_complete_previous_character(sandbox, monkeypatch):
    """Malformed embedded lore must not publish a card or a partially loaded engine."""
    from types import SimpleNamespace
    from core.character_session import CharacterSession
    from core.lore_engine import LoreEngine
    old_card = SimpleNamespace(world_book=[])
    state = CharacterSession(old_card, LoreEngine([
        {"keywords": ["fixture-keyword"], "content": "old lore"},
    ]), TEST_CHAR_ID)
    state.author_note_extra = "pending note"
    _write_active(sandbox, TEST_CHAR_ID)
    monkeypatch.setattr("core.character_loader.load", lambda char_id: SimpleNamespace(world_book=[
        {"keywords": ["fixture-keyword"], "content": "new lore"},
        {"keywords": ["bad"], "content": "bad lore", "insertion_order": "invalid"},
    ]))
    with pytest.raises(ValueError):
        state.reload_character("character_b", clear_note=True)
    assert state.context_snapshot().character is old_card
    assert state.current_character_id() == TEST_CHAR_ID
    assert state.lore_engine.match("fixture-keyword") == ["old lore"]
    assert state.author_note_extra == "pending note"


def test_invalid_lore_file_does_not_publish_empty_reload(sandbox, monkeypatch):
    """A parse failure must retain the previous live lore, rather than publish empty data."""
    from types import SimpleNamespace
    from core.character_session import CharacterSession
    from core.lore_engine import LoreEngine
    import yaml
    _write_active(sandbox, TEST_CHAR_ID)
    card = SimpleNamespace(world_book=[])
    state = CharacterSession(card, LoreEngine([
        {"keywords": ["fixture-keyword"], "content": "old lore"},
    ]), TEST_CHAR_ID)
    path = sandbox.reality_lorebook_write_path(char_id=TEST_CHAR_ID)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("entries: [broken", encoding="utf-8")
    monkeypatch.setattr("core.character_loader.load", lambda char_id: card)
    with pytest.raises(yaml.YAMLError):
        state.reload_character(TEST_CHAR_ID)
    assert state.lore_engine.match("fixture-keyword") == ["old lore"]

def _apply_base_stubs(monkeypatch):
    """
    Monkeypatch all supporting functions that would need real files/LLM.
    Returns nothing; callers layer their own spy on top.
    """
    import core.memory.user_profile as _up
    import core.memory.mid_term as _mt
    import core.memory.short_term as _st
    import core.memory.user_identity as _ui
    import core.dream.impression_loader as _il
    import core.memory.group_context as _gc
    import core.memory.diary_context as _dc

    monkeypatch.setattr(_up, "load", lambda *a, **kw: {})
    monkeypatch.setattr(_mt, "format_for_prompt", lambda *a, **kw: "")
    monkeypatch.setattr(_st, "load_for_prompt", lambda *a, **kw: [])
    monkeypatch.setattr(_ui, "format_for_prompt", AsyncMock(return_value=""))
    monkeypatch.setattr(_il, "load_impression_text", lambda *a, **kw: "")
    monkeypatch.setattr(_gc, "get_recent", lambda *a, **kw: "")

    # diary_context & reminders
    try:
        monkeypatch.setattr(_dc, "load", lambda *a, **kw: "")
    except Exception:
        pass

    import core.tools.reminder as _rem
    try:
        monkeypatch.setattr(_rem, "get_reminders", lambda *a, **kw: [])
    except Exception:
        pass

    import core.memory.mood_state as _ms
    monkeypatch.setattr(_ms, "get_current", lambda *a, **kw: "neutral")
    monkeypatch.setattr(_ms, "update", lambda *a, **kw: None)

    import core.user_relation as _ur
    monkeypatch.setattr(_ur, "get_relation", lambda *a, **kw: {"priority": 1})


# ── Helper: capture char_id kwarg ────────────────────────────────────────────

def _capture_char_id_sync(monkeypatch, module, func_name):
    """Monkeypatch module.func_name (sync) to capture char_id kwarg; return capture list."""
    captured: list[str] = []

    def _spy(*args, **kwargs):
        captured.append(kwargs.get("char_id", "__NOT_PASSED__"))
        return [] if "retrieve" in func_name else ({} if "load" in func_name else "")

    monkeypatch.setattr(module, func_name, _spy)
    return captured


def _capture_char_id_async(monkeypatch, module, func_name):
    """Monkeypatch module.func_name (async) to capture char_id kwarg; return capture list."""
    captured: list[str] = []

    async def _spy(*args, **kwargs):
        captured.append(kwargs.get("char_id", "__NOT_PASSED__"))
        return ""

    monkeypatch.setattr(module, func_name, _spy)
    return captured


# ── 1. event_recall.fetch receives char_id="character_b" ──────────────────────────

def test_fetch_context_passes_char_id_to_event_recall(
    chars_tree, monkeypatch, sandbox, registry
):
    import core.memory.event_recall as _er

    pipeline = _make_pipeline("character_b", registry)
    _write_active(sandbox, "character_b")
    _apply_base_stubs(monkeypatch)

    captured: list[str] = []

    async def _spy_fetch(scope, query, **kwargs):
        captured.append(scope.character_id)
        return {
            "event_search_result": "", "episodic_result": "",
            "memory_dossier_context": "", "episodic_top_bucket": "",
            "event_ids": [], "episode_ids": [], "chars": 0, "estimated_tokens": 0,
            "history_state": "no_retained_activity_observed",
            "semantic_status": "not_needed_no_evidence", "trace": {"status": "empty"},
        }

    monkeypatch.setattr(_er, "fetch", _spy_fetch)

    _run_fetch(pipeline)

    assert len(captured) == 1, "event_recall.fetch should be called once"
    assert captured[0] == "character_b", (
        f"event_recall.fetch must receive scope.character_id='character_b', got {captured[0]!r}"
    )


# ── 2. user_profile.load receives char_id="character_b" ──────────────────────────

def test_fetch_context_passes_char_id_to_user_profile_load(
    chars_tree, monkeypatch, sandbox, registry
):
    import core.memory.user_profile as _up

    pipeline = _make_pipeline("character_b", registry)
    _write_active(sandbox, "character_b")
    _apply_base_stubs(monkeypatch)

    captured: list[str] = []

    def _spy_load(user_id, *, char_id=TEST_CHAR_ID):
        captured.append(char_id)
        return {}

    monkeypatch.setattr(_up, "load", _spy_load)

    _run_fetch(pipeline)

    assert len(captured) >= 1, "user_profile.load should be called"
    assert captured[0] == "character_b", (
        f"user_profile.load must receive char_id='character_b', got {captured[0]!r}"
    )


# ── 3. mid_term.format_for_prompt receives char_id="character_b" ─────────────────

def test_fetch_context_passes_char_id_to_mid_term_format(
    chars_tree, monkeypatch, sandbox, registry
):
    import core.memory.mid_term as _mt

    pipeline = _make_pipeline("character_b", registry)
    _write_active(sandbox, "character_b")
    _apply_base_stubs(monkeypatch)

    captured: list[str] = []

    def _spy_format(uid, *, char_id=TEST_CHAR_ID, history=None):
        captured.append(char_id)
        return ""

    monkeypatch.setattr(_mt, "format_for_prompt", _spy_format)

    _run_fetch(pipeline)

    assert len(captured) >= 1, "mid_term.format_for_prompt should be called"
    assert captured[0] == "character_b", (
        f"mid_term.format_for_prompt must receive char_id='character_b', got {captured[0]!r}"
    )


# ── 4. short_term.load_for_prompt receives char_id="character_b" ─────────────────

def test_fetch_context_passes_char_id_to_short_term_load_for_prompt(
    chars_tree, monkeypatch, sandbox, registry
):
    import core.memory.short_term as _st

    pipeline = _make_pipeline("character_b", registry)
    _write_active(sandbox, "character_b")
    _apply_base_stubs(monkeypatch)

    captured: list[str] = []

    def _spy_load(user_id, *, budget_rounds=None, near_k=5, char_id=TEST_CHAR_ID, query=""):
        assert query == "潮汐厨房周一开吗？"
        captured.append(char_id)
        return []

    monkeypatch.setattr(_st, "load_for_prompt", _spy_load)

    _run_fetch(pipeline, content="潮汐厨房周一开吗？")

    assert len(captured) >= 1, "short_term.load_for_prompt should be called"
    assert captured[0] == "character_b", (
        f"short_term.load_for_prompt must receive char_id='character_b', got {captured[0]!r}"
    )


# ── 5. Episodic narrative ownership ────────────────────────────────────────────

def test_fetch_context_recalls_only_active_character_and_owner(
    chars_tree, monkeypatch, sandbox, registry
):
    import core.memory.episodic_memory as _ep
    import core.memory.event_store as _es
    from core.memory.scope import MemoryScope

    pipeline = _make_pipeline("character_b", registry)
    _write_active(sandbox, "character_b")
    _apply_base_stubs(monkeypatch)

    for uid,char_id,narrative in (
        ('u1','character_b','public active character narrative'),
        ('u1',TEST_CHAR_ID,'foreign character narrative'),
        ('u2','character_b','foreign owner narrative'),
    ):
        scope = MemoryScope.reality_scope(uid, char_id)
        assert _es.append_event(scope, {
            'event_id': 'scoped-ev:user', 'turn_id': 'scoped-ev',
            'occurred_at': time.time() - 3600, 'actor': 'user',
            'kind': 'user_message', 'memory_text': 'coffee evidence',
        }).ok
        _ep._save_memories(uid,[{'id':'scoped-coffee','timestamp':time.time()-3600,
            'topic_keywords':['coffee','evidence'],'raw_facts':['coffee evidence'],
            'narrative_summary':narrative,'strength':0.9,
            'source_event_ids':['scoped-ev:user']}],char_id=char_id)
    context=_run_fetch(pipeline,content='coffee evidence')
    assert 'public active character narrative' in context['episodic_result']
    assert 'foreign character narrative' not in context['episodic_result']
    assert 'foreign owner narrative' not in context['episodic_result']


# ── 6. user_identity.format_for_prompt receives char_id="character_b" ────────────

def test_fetch_context_passes_char_id_to_user_identity_format(
    chars_tree, monkeypatch, sandbox, registry
):
    import core.memory.user_identity as _ui

    pipeline = _make_pipeline("character_b", registry)
    _write_active(sandbox, "character_b")
    _apply_base_stubs(monkeypatch)

    captured: list[str] = []

    async def _spy_format(user_id, min_confidence=0.5, *, char_id=TEST_CHAR_ID):
        captured.append(char_id)
        return ""

    monkeypatch.setattr(_ui, "format_for_prompt", _spy_format)

    _run_fetch(pipeline)

    assert len(captured) >= 1, "user_identity.format_for_prompt should be called"
    assert captured[0] == "character_b", (
        f"user_identity.format_for_prompt must receive char_id='character_b', got {captured[0]!r}"
    )


# ── 7. impression_loader.load_impression_text receives char_id="character_b" ──────

def test_fetch_context_passes_char_id_to_impression_loader(
    chars_tree, monkeypatch, sandbox, registry
):
    """
    load_impression_text(uid, char_id=...) must receive active char_id.
    Note: impression_store._impressions_file path wiring is T-05 territory;
    this test only asserts that the T-01 caller passes char_id down correctly.
    """
    import core.dream.impression_loader as _il

    pipeline = _make_pipeline("character_b", registry)
    _write_active(sandbox, "character_b")
    _apply_base_stubs(monkeypatch)

    captured: list[str] = []

    def _spy_load_imp(uid, *, char_id=TEST_CHAR_ID, **_kwargs):
        captured.append(char_id)
        return ""

    monkeypatch.setattr(_il, "load_impression_text", _spy_load_imp)

    _run_fetch(pipeline)

    assert len(captured) >= 1, "load_impression_text should be called"
    assert captured[0] == "character_b", (
        f"load_impression_text must receive char_id='character_b', got {captured[0]!r}"
    )


# ── 8. Character switch: yexuan → character_b ────────────────────────────────────

def test_fetch_context_uses_new_char_id_after_switch(
    chars_tree, monkeypatch, sandbox, registry
):
    """
    First run with yexuan, then update active_prompt_assets to character_b.
    fetch_context must pass the new char_id after the switch.
    """
    import core.memory.short_term as _st

    pipeline = _make_pipeline(TEST_CHAR_ID, registry)
    _write_active(sandbox, TEST_CHAR_ID)
    _apply_base_stubs(monkeypatch)

    captured: list[str] = []

    def _spy_load(user_id, *, budget_rounds=None, near_k=5, char_id=TEST_CHAR_ID, query=""):
        captured.append(char_id)
        return []

    monkeypatch.setattr(_st, "load_for_prompt", _spy_load)

    # First call: yexuan
    _run_fetch(pipeline)
    assert captured[-1] == TEST_CHAR_ID, f"First call must use yexuan, got {captured[-1]!r}"

    # Switch active to character_b
    _write_active(sandbox, "character_b")

    # Second call: must now use character_b
    _run_fetch(pipeline)
    assert captured[-1] == "character_b", (
        f"After switch, fetch_context must use character_b, got {captured[-1]!r}"
    )


# ── 9. Invalid active_character: raises, no reader called ────────────────────

def test_fetch_context_invalid_active_does_not_call_readers(
    chars_tree, monkeypatch, sandbox, registry
):
    """
    When active_character is unknown, fetch_context must raise and never
    invoke any memory reader.
    """
    import core.memory.short_term as _st

    pipeline = _make_pipeline(TEST_CHAR_ID, registry)

    sandbox.active_prompt_assets().write_text(
        json.dumps({"active_character": "missing_id", "enabled_lorebooks": [],
                    "enabled_jailbreaks": []}),
        encoding="utf-8",
    )

    reader_called = []

    def _spy_load(*args, **kwargs):
        reader_called.append(True)
        return []

    monkeypatch.setattr(_st, "load_for_prompt", _spy_load)

    with pytest.raises((ValueError, RuntimeError)):
        _run_fetch(pipeline)

    assert reader_called == [], (
        "short_term.load_for_prompt must NOT be called when active_character is invalid"
    )


# ── 10. CC 任务 19 · C: recall_policy="none" skips episodic/event_search/web_recall ──

def test_recall_policy_none_skips_episodic_event_search_and_web_recall(
    chars_tree, monkeypatch, sandbox, registry
):
    """主动触发 recall_policy="none" 时，主召回（event_recall）与 web_recall 不得产出或触发查询/embedding。
    identity/profile/mid_term 等状态层不受影响，正常调用。
    """
    import core.memory.embedding as _emb
    import core.memory.event_query as _eq
    import core.memory.event_store as _es
    import core.memory.user_identity as _ui
    from core.memory.scope import MemoryScope

    pipeline = _make_pipeline("character_b", registry)
    _write_active(sandbox, "character_b")
    _apply_base_stubs(monkeypatch)

    scope = MemoryScope.reality_scope("u1", "character_b")
    assert _es.append_event(scope, {
        "event_id": "none-policy:user", "turn_id": "none-policy", "occurred_at": 1000,
        "actor": "user", "kind": "user_message", "memory_text": "今天聊天内容",
    }).ok

    embed_calls: list = []
    seed_calls: list = []
    identity_calls: list = []

    async def _spy_embed(*args, **kwargs):
        embed_calls.append(1)
        return [[0.1, 0.2]]

    def _spy_seeds(*args, **kwargs):
        seed_calls.append(1)
        return {"items": []}

    async def _spy_identity(*args, **kwargs):
        identity_calls.append(1)
        return ""

    monkeypatch.setattr(_emb, "embed", _spy_embed)
    monkeypatch.setattr(_eq, "recall_seeds", _spy_seeds)
    monkeypatch.setattr(_ui, "format_for_prompt", _spy_identity)

    context = asyncio.run(
        pipeline.context.fetch(user_id="u1", content="今天聊天内容", recall_policy="none")
    )

    assert embed_calls == [], "recall_policy=none 时不应调用 embedding.embed"
    assert seed_calls == [], "recall_policy=none 时不应执行 event_query.recall_seeds"
    assert context["episodic_result"] == ""
    assert context["episodic_fallback_result"] == ""
    assert context["event_search_result"] == ""
    assert context["web_recall_result"] == ""
    # 状态层不受影响：user_identity 正常调用
    assert identity_calls == [1], "recall_policy=none 不应影响 user_identity 状态层"


def test_event_recall_trace_stays_out_of_fetch_context_result(
    chars_tree, monkeypatch, sandbox, registry
):
    """Recall trace metadata stays in recall_trace and does not leak raw trace into fetched_context."""
    import core.memory.event_recall as _er
    import core.recall_trace as _trace

    pipeline = _make_pipeline("character_b", registry)
    _write_active(sandbox, "character_b")
    _apply_base_stubs(monkeypatch)
    traces: list[dict] = []
    from core.memory.event_store import append_event
    from core.memory.scope import MemoryScope
    for event_id in ("event-a", "event-b"):
        assert append_event(MemoryScope.reality_scope("u1", "character_b"), {
            "event_id": event_id, "turn_id": "turn-a", "kind": "user_message",
            "actor": "user", "memory_text": "具体话题证据",
        }).ok

    async def _recall_spy(*args, **kwargs):
        return {
            "prompt_text": "rendered", "event_search_result": "rendered-event",
            "episodic_result": "", "memory_dossier_context": "",
            "event_ids": ["event-a", "event-b"], "episode_ids": [],
            "episodic_top_bucket": "", "chars": 14, "estimated_tokens": 4,
            "retrieval_mode": "event_evidence_unified",
            "history_state": "canonical_recallable",
            "semantic_status": "not_requested",
            "trace": {
                "status": "ok", "seed_event_ids": ["event-a"],
                "new_event_ids": ["event-a", "event-b"], "new_turn_ids": ["turn-a"],
                "elapsed_ms": 5, "truncation_reason": "", "timeout_reason": "",
            },
        }

    monkeypatch.setattr(_er, "fetch", _recall_spy)
    monkeypatch.setattr(_trace, "write_trace", lambda _uid, _char_id, record: traces.append(record))
    context = asyncio.run(pipeline.context.fetch(user_id="u1", content="具体话题"))

    assert "event_shadow_recall" not in context
    assert "event_recall" not in context
    assert "event_shadow_recall" not in traces[-1]
    assert traces[-1]["event_recall"]["event_ids"] == ["event-a", "event-b"]


def test_recall_policy_default_recalls_and_none_omits_episodic_memory(
    chars_tree, monkeypatch, sandbox, registry
):
    """Default policy recalls actual narrative; explicit none excludes that same memory."""
    import core.memory.episodic_memory as _ep
    import core.memory.event_store as _es
    from core.memory.scope import MemoryScope

    pipeline = _make_pipeline("character_b", registry)
    _write_active(sandbox, "character_b")
    _apply_base_stubs(monkeypatch)

    scope = MemoryScope.reality_scope("u1", "character_b")
    assert _es.append_event(scope, {
        "event_id": "policy-ev:user", "turn_id": "policy-ev", "occurred_at": time.time() - 3600,
        "actor": "user", "kind": "user_message", "memory_text": "coffee evidence",
    }).ok
    _ep._save_memories('u1',[{'id':'policy-coffee','timestamp':time.time()-3600,
        'topic_keywords':['coffee','evidence'],'raw_facts':['coffee evidence'],
        'narrative_summary':'public default policy narrative','strength':0.9,
        'source_event_ids':['policy-ev:user']}],char_id='character_b')
    default=_run_fetch(pipeline,content='coffee evidence')
    disabled=asyncio.run(pipeline.context.fetch(user_id='u1',content='coffee evidence',recall_policy='none'))
    assert 'public default policy narrative' in default['episodic_result']
    assert disabled['episodic_result']=='' and disabled['episodic_fallback_result']==''
